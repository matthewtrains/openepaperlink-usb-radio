"""Keeps a radio connected and does what the tag list asks for.

The main one is the ESP32-S3 for sub-GHz tags. A second one may be an ESP32-C6 for 2.4 GHz tags. With a CC1101 it also
serves the sub-GHz ones while there is no main one. Bluetooth tags go through the S3 if it can, else through the C6."""

from __future__ import annotations

import logging
import struct
import threading
import time

import tagimage
import v2link as v2
from bletags import BleTags
from hub import Hub
from screen import Screen
from store import ADD_ANY, ADD_NONE, ADD_STARTING, Store

log = logging.getLogger("radio")
TTL_MIN = 7 * 24 * 60  # the radio offers a picture this long, then says so and gets it again
PRELOAD = 190_000  # bytes of pictures kept in the radio's memory at most (a C6 has room for less); it asks for the others when a tag wants them
SAVE_S = 60
BLUETOOTH_KB = 112  # what Bluetooth takes from the radio's memory for pictures
BLUETOOTH_PROVEN_S, BLUETOOTH_CRASHES = 60, 3
KEEP_AFTER_S = 10  # new firmware that worked for so long is kept
LOST_S = 60  # after an update, time to find the radio again before the container restarts
FLAGS = {ADD_ANY: 0, ADD_NONE: v2.LOCKED, ADD_STARTING: v2.LEARNING}  # which new tags the radio answers


class RadioService(threading.Thread):
    def __init__(self, store: Store, open_port, channel: int, retry_s: float = 5, kind: str = tagimage.SUBGHZ,
                 bluetooth: bool = False, main: RadioService | None = None):
        super().__init__(name="radio" if main is None else "radio2", daemon=True)
        self.kind, self.bluetooth, self.main = kind, bluetooth, main
        self.changed = store.changed.watch()
        self.ble = BleTags(store)
        self.bluetooth_since, self.bluetooth_crashes, self.bluetooth_note = 0.0, 0, ""
        self.caps = 0
        self.serving: tuple[str, ...] = (kind,)
        self.firmware, self.firmware_number = "", 0  # such as "41-usb"; "" if it cannot be updated from here
        self.image: bytes | None = None  # new firmware to send
        self.progress: float | None = None
        self.update_note = ""
        self.update_ends = 0.0  # it restarts with new firmware; when to stop hoping
        self.store, self.open_port, self.channel, self.retry_s = store, open_port, channel, retry_s
        self.stopping = threading.Event()
        self.state = {"connected": False, "error": "starting", "since": int(time.time()), "reconnects": -1,
                      "uptime_s": 0, "channel": channel, "rx": 0, "tx": 0}
        self.offered: dict[str, bytes] = {}  # mac -> version the radio offers now
        self._channel_now = None
        self.screen = Screen(store)
        self.hub = Hub(store, self.screen)

    def set_channel(self, channel: int) -> None:
        self.channel = channel
        self.store.changed.set()  # the second radio may use it too

    @property
    def updating(self) -> bool:
        return self.image is not None or bool(self.update_ends)

    def update(self, image: bytes) -> None:
        """Sends new firmware to the radio, soon."""
        if not self.state["connected"] or not self.firmware or self.updating:
            raise ValueError("the radio cannot be updated now")
        self.update_note, self.progress, self.image = "", 0, image

    def has_bluetooth(self) -> bool:
        return bool(self.state["connected"] and self.caps & v2.CAP_BLE)

    def _set(self, connected: bool, error: str = "") -> None:
        if (connected, error) != (self.state["connected"], self.state["error"]):
            self.state.update(connected=connected, error=error, since=int(time.time()))
            name = "" if self.main is None else "2.4 GHz "
            # most servers have no second radio, which is nothing to warn about
            level = logging.INFO if connected or self.main and self.state["reconnects"] < 0 else logging.WARNING
            log.log(level, name + ("radio connected" if connected else error))

    def run(self) -> None:
        while not self.stopping.is_set():
            port = None
            try:
                port = self.open_port()
                self._serve(port)
            except (v2.LinkError, OSError) as err:
                self.screen.found = self.hub.found = ""
                self._set(False, f"radio not available: {err}")
                self._after_loss()
            except Exception:  # a bug must not end the service for good
                log.exception("unexpected error")
                self._set(False, "unexpected error, see the log")
            finally:
                if port is not None:
                    try:
                        port.close()
                    except OSError:
                        pass
            if self.main is None:  # one of them is enough
                self._save()
            self.stopping.wait(self.retry_s)

    def _serve(self, port) -> None:
        radio = v2.Radio(port)
        radio.connect()
        self.caps = radio.caps
        kind = tagimage.GHZ24 if radio.caps & v2.CAP_24GHZ else tagimage.SUBGHZ
        if hasattr(port, "is_a"):
            port.is_a(kind)
        if kind != self.kind:
            raise v2.LinkError("that is the 2.4 GHz radio" if kind == tagimage.GHZ24 else "that is the sub-GHz radio")
        if kind == tagimage.SUBGHZ and (radio.wiring != 0x0F or not radio.caps & v2.CAP_SUBGHZ):
            missing = ", ".join(name for bit, name in v2.WIRES if not radio.wiring & bit)
            raise v2.LinkError(f"the radio module has a wiring problem: {missing or 'not detected'}")
        self.offered = {}
        self.screen.restart()
        self.hub.restart()
        self.ble.restart()
        radio.request(v2.HEARTBEAT)
        self._channel_now = None
        trial = self._firmware(radio)
        self.hub.extras = not self.firmware.endswith("-sc01")
        self._sync(radio)
        self.state["reconnects"] += 1
        self._set(True)
        saved = time.monotonic()
        uptime = radio.status.uptime_ms
        try:
            while not self.stopping.is_set():
                if self.image:
                    self._update(radio)
                if trial and time.monotonic() > trial:
                    radio.keep_firmware()
                    trial = self.update_ends = 0
                    self.update_note = f"Updated to version {self.firmware_number}."
                    log.info("the radio keeps its new firmware %s", self.firmware)
                if self.changed.is_set() or self.serving != self._carriers():
                    self._sync(radio)
                event = radio.poll()
                if radio.status.uptime_ms < uptime and uptime - radio.status.uptime_ms < 2 ** 31:
                    raise v2.LinkError("the radio restarted")
                uptime = radio.status.uptime_ms
                self.state.update(uptime_s=uptime // 1000, rx=radio.status.rx_frames, tx=radio.status.tx_frames)
                if event:
                    self._event(radio, *event)
                if radio.caps & v2.CAP_BLE:
                    self.ble.step(radio, self._wants_bluetooth())
                    if not self.ble.scanning:
                        self.bluetooth_since = 0
                    elif not self.bluetooth_since:
                        self.bluetooth_since = time.monotonic()
                    elif time.monotonic() - self.bluetooth_since > BLUETOOTH_PROVEN_S:
                        self.bluetooth_crashes = 0
                ghz24, subghz, _ = self._channel_now
                self.screen.step(radio, [c for c in (subghz, ghz24) if c],
                                 self.serving + ((tagimage.BLE,) if self._wants_bluetooth() and self.has_bluetooth() else ()))
                self.hub.step(radio)
                if time.monotonic() - saved > SAVE_S:
                    self._count(time.monotonic() - saved)
                    saved = time.monotonic()
                    self._save()
        finally:
            self._count(time.monotonic() - saved)
            if self.stopping.is_set():
                try:
                    radio.allow_only([])
                    self._quiet(radio)
                except (v2.LinkError, OSError):
                    pass

    def _count(self, seconds: float) -> None:
        """For the health charts, which know one radio: the second one counts only without the first."""
        if self.main is None or not self.main.state["connected"]:
            self.store.history.online(seconds)

    def _carriers(self) -> tuple[str, ...]:
        """The tags this radio is there for now, besides Bluetooth ones."""
        spare = self.main and self.caps & v2.CAP_SUBGHZ and not self.main.state["connected"]
        return (self.kind, tagimage.SUBGHZ) if spare else (self.kind,)

    def _wants_bluetooth(self) -> bool:
        return self.bluetooth and not (self.main and self.main.has_bluetooth())

    def _quiet(self, radio: v2.Radio) -> None:
        radio.tune(0 if radio.caps & v2.CAP_24GHZ else None, 0 if radio.caps & v2.CAP_SUBGHZ else None)
        if radio.caps & v2.CAP_BLE:
            radio.request(v2.BLE_SCAN, bytes(5))
            radio.request(v2.BLE_DISCONNECT)

    def _after_loss(self) -> None:
        """Called again and again while there is no radio."""
        now = time.monotonic()
        if self.bluetooth_since:
            crashed, self.bluetooth_since = now - self.bluetooth_since < BLUETOOTH_PROVEN_S, 0
            self.bluetooth_crashes += crashed
            if self.bluetooth_crashes >= BLUETOOTH_CRASHES:  # the other tags matter more
                self.bluetooth, self.bluetooth_crashes = False, 0
                self.bluetooth_note = "Switched off by itself: the radio stopped each time right after Bluetooth started."
                self.store.save_config({"ble": 0})
                log.error("Bluetooth is off now, as the radio stopped right after it started")
        if self.update_ends and now > self.update_ends:
            self.update_ends = 0
            self.update_note = "The radio did not come back after its update. Unplug it, plug it in again and restart the container."
            log.error("the radio did not come back after its update")
            try:  # a unit from install.sh restarts the container then, for the radio may have a new USB number
                (self.store.folder / "restart-container").write_text(str(int(time.time())))
            except OSError as err:
                log.error("cannot ask for a restart: %s", err)

    def _firmware(self, radio: v2.Radio) -> float:
        """Looks what the radio runs. -> when to keep it, or 0."""
        self.firmware, on_trial = radio.firmware() if radio.caps & v2.CAP_UPDATE else ("", False)
        number = self.firmware.partition("-")[0]
        self.firmware_number = int(number) if number.isdecimal() else radio.fw_version
        if on_trial:
            self.update_ends = self.update_ends or time.monotonic() + LOST_S  # or this program restarted meanwhile
            return time.monotonic() + KEEP_AFTER_S
        if self.update_ends:
            self.update_ends = 0
            self.update_note = f"The new firmware did not work, so the radio went back to version {self.firmware_number}."
            log.error(self.update_note)
        return 0

    def _update(self, radio: v2.Radio) -> None:
        def progress(part: float) -> None:
            self.progress = part

        image = self.image
        log.info("sending new firmware to the radio, %d bytes", len(image))
        try:
            self._quiet(radio)
            radio.send_firmware(image, progress)
            self.update_ends = time.monotonic() + LOST_S
        except v2.Refused as err:
            self.update_note = f"The radio did not take the new firmware, and keeps the one it has ({err})."
            log.error(self.update_note)
            self._channel_now = None
            self.ble.restart()
            self.changed.set()
            return
        except (v2.LinkError, OSError):
            self.update_note = "The connection broke during the update. The radio keeps the firmware it has."
            raise
        finally:
            self.image = self.progress = None
        raise v2.LinkError("it restarts with its new firmware")

    def _save(self) -> None:
        self.store.history.flush()
        if self.store.unsaved:
            try:
                self.store.save()
            except OSError as err:
                log.error("cannot save the tag list: %s", err)

    def _sync(self, radio: v2.Radio) -> None:
        """Makes the radio's tag list and pictures match the store."""
        self.changed.clear()
        self.serving = self._carriers()
        macs = [v2.parse_mac(m) for m in self.store.reached_by(*self.serving)]
        waiting = self.store.waiting(*self.serving)
        radio.allow_only(macs)
        flags = FLAGS[self.store.new_tags()]
        if self.main is None:
            wanted = None, self.channel, flags
        else:
            subghz = self.main.channel if tagimage.SUBGHZ in self.serving else 0
            wanted = self.channel, subghz if self.caps & v2.CAP_SUBGHZ else None, flags
        if self._channel_now != wanted:
            radio.tune(*wanted)
            self._channel_now = wanted
            self.state["channel"] = self.channel
        for mac in [m for m in self.offered if m not in waiting]:
            radio.cancel(v2.parse_mac(mac))
            del self.offered[mac]
        room = min(PRELOAD, (radio.cache_kb - BLUETOOTH_KB * self._wants_bluetooth()) * 1024 * 3 // 4)
        loaded = sum(len(waiting[m].data) for m in self.offered)
        for mac, offer in waiting.items():
            if self.offered.get(mac) == offer.version:
                continue
            radio.set_pending(v2.parse_mac(mac), offer.version, len(offer.data), offer.kind, TTL_MIN, offer.arg)
            self.offered[mac] = offer.version
            if loaded + len(offer.data) <= room:
                try:
                    radio.send_data(offer.version, offer.data)
                    loaded += len(offer.data)
                except v2.Refused as err:  # the radio asks again when the tag wants it
                    log.info("not stored in advance: %s", err)

    def _event(self, radio: v2.Radio, kind: int, payload: bytes) -> None:
        if self.ble.event(kind, payload):
            return
        if kind == v2.HUB_TOUCH:
            return self.hub.touch(radio, payload)
        mac = v2.format_mac(payload[:8])
        if kind == v2.CHECKIN:
            full = None
            if payload[18] == 0:  # a full check-in, with the tag's own data
                temperature, battery, hw, wakeup, caps, version, channel = struct.unpack_from("<bHBBBHB", payload, 31)
                full = {"battery_mv": battery, "temperature": temperature, "hw": hw, "wakeup": wakeup,
                        "caps": caps, "version": version, "channel": channel}
            rssi, lqi = struct.unpack_from("<bB", payload, 12)
            via = tagimage.SUBGHZ if payload[14] == 1 else self.kind  # which of its radios heard it
            self.store.seen(mac, rssi, lqi, full, via)
            self.screen.checked_in(mac)
            log.debug("%s checked in: we hear it at %d dBm%s, offered type %d", mac, rssi,
                      ", it heard us at %d dBm (quality %d)" % struct.unpack_from("<bB", payload[30:31] + payload[29:30])
                      if payload[18] == 0 else "", payload[27])
        elif kind == v2.DATA_NEEDED:
            version, offset, length = struct.unpack_from("<8sII", payload, 8)
            offer = self.store.offer(mac, version)
            if offer and offer.data:
                self.screen.progress(mac, len(offer.data), offset // v2.BLOCK_SIZE, False)
                try:
                    radio.send_data(version, offer.data, offset, length)
                except v2.Refused as err:
                    log.warning("%s: %s", mac, err)
        elif kind == v2.BLOCK_SERVED:
            offer = self.store.offer(mac, payload[8:16])
            if offer and offer.data:
                self.screen.progress(mac, len(offer.data), payload[16], True)
        elif kind == v2.XFER_COMPLETE:
            version = payload[8:16]
            self.screen.finished(mac)
            if self.offered.get(mac) == version:
                del self.offered[mac]
            if self.store.delivered(mac, version):
                log.info("%s confirmed its update", mac)
        elif kind == v2.XFER_TIMEOUT:
            self.offered.pop(mac, None)
            self.changed.set()

    def stop(self) -> None:
        self.stopping.set()
        self.join(5)

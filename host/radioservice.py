"""Keeps a radio connected and does what the tag list asks for.

The main one is the ESP32-S3 for sub-GHz tags. A second one may be an ESP32-C6 for 2.4 GHz and Bluetooth tags."""

from __future__ import annotations

import logging
import struct
import threading
import time

import tagimage
import v2link as v2
from bletags import BleTags
from screen import Screen
from store import ADD_ANY, ADD_NONE, ADD_STARTING, Store

log = logging.getLogger("radio")
TTL_MIN = 7 * 24 * 60  # the radio offers a picture this long, then says so and gets it again
PRELOAD = 190_000  # bytes of pictures kept in the radio's memory at most (a C6 has room for less); it asks for the others when a tag wants them
SAVE_S = 60
FLAGS = {ADD_ANY: 0, ADD_NONE: v2.LOCKED, ADD_STARTING: v2.LEARNING}  # which new tags the radio answers


class RadioService(threading.Thread):
    def __init__(self, store: Store, open_port, channel: int, retry_s: float = 5, kind: str = tagimage.SUBGHZ,
                 bluetooth: bool = False, main: RadioService | None = None):
        super().__init__(name="radio" if main is None else "radio2", daemon=True)
        self.kind, self.bluetooth, self.main = kind, bluetooth, main
        self.changed = store.changed.watch()
        self.ble = BleTags(store)
        self.store, self.open_port, self.channel, self.retry_s = store, open_port, channel, retry_s
        self.stopping = threading.Event()
        self.state = {"connected": False, "error": "starting", "since": int(time.time()), "reconnects": -1,
                      "uptime_s": 0, "channel": channel, "rx": 0, "tx": 0}
        self.offered: dict[str, bytes] = {}  # mac -> version the radio offers now
        self._channel_now = 0, 0
        self.screen = Screen(store)

    def set_channel(self, channel: int) -> None:
        self.channel = channel
        self.changed.set()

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
                self.screen.found = ""
                self._set(False, f"radio not available: {err}")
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
        self.ble.restart()
        radio.request(v2.HEARTBEAT)
        self._channel_now = 0, 0
        self._sync(radio)
        self.state["reconnects"] += 1
        self._set(True)
        saved = time.monotonic()
        uptime = radio.status.uptime_ms
        try:
            while not self.stopping.is_set():
                if self.changed.is_set():
                    self._sync(radio)
                event = radio.poll()
                if radio.status.uptime_ms < uptime and uptime - radio.status.uptime_ms < 2 ** 31:
                    raise v2.LinkError("the radio restarted")
                uptime = radio.status.uptime_ms
                self.state.update(uptime_s=uptime // 1000, rx=radio.status.rx_frames, tx=radio.status.tx_frames)
                if event:
                    self._event(radio, *event)
                if radio.caps & v2.CAP_BLE:
                    self.ble.step(radio, self.bluetooth)
                self.screen.step(radio, self.state["channel"])
                if time.monotonic() - saved > SAVE_S:
                    self._count(time.monotonic() - saved)
                    saved = time.monotonic()
                    self._save()
        finally:
            self._count(time.monotonic() - saved)
            if self.stopping.is_set():
                try:
                    radio.allow_only([])
                    self._tune(radio, 0)
                    if radio.caps & v2.CAP_BLE:
                        radio.request(v2.BLE_SCAN, bytes(5))
                        radio.request(v2.BLE_DISCONNECT)
                except (v2.LinkError, OSError):
                    pass

    def _count(self, seconds: float) -> None:
        """For the health charts, which know one radio: the second one counts only without the first."""
        if self.main is None or not self.main.state["connected"]:
            self.store.history.online(seconds)

    def _tune(self, radio: v2.Radio, *channel_and_flags) -> None:
        (radio.set_channel if self.kind == tagimage.SUBGHZ else radio.set_channel_24)(*channel_and_flags)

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
        macs = [v2.parse_mac(m) for m in self.store.reached_by(self.kind)]
        waiting = self.store.waiting(self.kind)
        radio.allow_only(macs)
        wanted = self.channel, FLAGS[self.store.new_tags()]
        if self._channel_now != wanted:
            self._tune(radio, *wanted)
            self._channel_now = wanted
            self.state["channel"] = wanted[0]
        for mac in [m for m in self.offered if m not in waiting]:
            radio.cancel(v2.parse_mac(mac))
            del self.offered[mac]
        room = min(PRELOAD, radio.cache_kb * 1024 * 3 // 4)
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
        mac = v2.format_mac(payload[:8])
        if kind == v2.CHECKIN:
            full = None
            if payload[18] == 0:  # a full check-in, with the tag's own data
                temperature, battery, hw, wakeup, caps, version, channel = struct.unpack_from("<bHBBBHB", payload, 31)
                full = {"battery_mv": battery, "temperature": temperature, "hw": hw, "wakeup": wakeup,
                        "caps": caps, "version": version, "channel": channel}
            rssi, lqi = struct.unpack_from("<bB", payload, 12)
            self.store.seen(mac, rssi, lqi, full, self.kind)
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

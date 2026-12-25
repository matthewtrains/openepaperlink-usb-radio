"""Bluetooth tags, through a radio that only carries the bytes (firmware/main/ble.c).

Two kinds, with the protocols of OpenEPaperLink's ble_filter.cpp and ble_writer.cpp (commit fa91c50): tags with its
own Bluetooth firmware, and Gicisky's with the firmware they are sold with. UNTESTED on real tags.
"""

from __future__ import annotations

import logging
import struct
import time

import tagimage
import v2link as v2

log = logging.getLogger("bluetooth")

COMPANY_OEPL, COMPANY_GICISKY = 0x1337, 0x5053
SCAN_EVERY_MS, SCAN_FOR_MS = 320, 160
SCAN_SHARED_MS = 30  # an ESP32-C6 hears its 2.4 GHz tags with the same antenna
AGAIN_S = 30  # the radio could not start Bluetooth
CHECKIN_S = 60  # a tag advertises all the time; it counts as one check-in this often
NEAR_S = 180  # a tag that has not been heard for this long is not tried
CONNECT_S, ANSWER_S, CLOSE_S = 45, 30, 10
RETRY_S, RETRY_LATER_S, TRIES = 30, 600, 5  # after so many failures in a row, wait longer
TO_DATA, CONFIRM = 1, 2
CLOSED, READY = 0, 1

GICISKY_TYPES = {0xA0: 0xBA, 0x08: 0xB0, 0x0B: 0xB1, 0x28: 0xB2, 0x30: 0xB2, 0x2B: 0xB3, 0x2E: 0xBB, 0x33: 0xB3,
                 0x48: 0xB4, 0x4B: 0xB5, 0x40: 0xB6, 0x42: 0xB7, 0x68: 0xB8, 0x6A: 0xB9, 0xEB: 0xBD}
GICISKY_UNKNOWN = 0xBF
GICISKY_SIZES = ((216, 104), (296, 128), (300, 400), (640, 384), (960, 640), (250, 136), (196, 96), (640, 480),
                 (250, 128), (800, 480), (280, 480))
MIRROR = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))
INVERT = bytes(255 - i for i in range(256))


class Failed(Exception):
    """This attempt cannot go on; the tag is tried again later."""


def parse_advertisement(payload: bytes) -> tuple[bytes, dict] | None:
    """BLE_ADV -> the tag's 8-byte address as the original makes it, and what it says about itself."""
    address, data = payload[:6], payload[8:]
    if len(data) < 3:
        return None
    company = data[0] | data[1] << 8
    if company == COMPANY_GICISKY and len(data) == 7:
        # the last two bytes say what kind of display it is, and are needed again to make its picture
        return address + bytes([data[2], data[6]]), {
            "battery_mv": data[3] * 100, "temperature": 0, "hw": GICISKY_TYPES.get(data[2], GICISKY_UNKNOWN),
            "wakeup": 0, "caps": 0, "version": data[4] << 8 | data[5], "channel": 0}
    layout = {1: "<HHHHB", 2: "<HHHHbB"}.get(data[2])
    if company != COMPANY_OEPL or layout is None or len(data) < 3 + struct.calcsize(layout):
        return None
    hw, version, caps, battery, *rest = struct.unpack_from(layout, data, 3)
    return address + data[:2], {"battery_mv": battery, "temperature": rest[0] if data[2] == 2 else 0, "hw": hw & 0xFF,
                                "wakeup": 0, "caps": caps & 0xFF, "version": version, "channel": 0}


def gicisky_picture(address: bytes, data: bytes, packed: bool) -> bytes:
    """Our planes -> what a Gicisky display wants (compress_image in the original)."""
    kind = address[7] << 8 | address[6]
    size = kind >> 5 & 63
    if size >= len(GICISKY_SIZES):
        raise Failed(f"unknown Gicisky display {kind:04X}")
    lines, height = GICISKY_SIZES[size]
    if packed:
        if len(data) != (lines * height + 3) // 4:
            raise Failed(f"the display {kind:04X} has another size than its type")
        return data
    width, coloured = (height + 7) // 8, kind >> 1 & 3
    plane = lines * width
    if len(data) not in (plane, 2 * plane):
        raise Failed(f"the display {kind:04X} has another size than its type")
    head = b"" if kind & 0x4000 else bytes([0x75, width + 7, width, 0, 0, 0, 0])
    out = bytearray()
    for part in (data[:plane].translate(INVERT), data[plane:].ljust(plane, b"\0") if coloured else b""):
        for at in range(0, len(part), width):
            line = part[at:at + width]
            out += head + (line.translate(MIRROR)[::-1] if kind & 0x100 else line)
    return struct.pack("<I", len(out) + 4) + out if head else bytes(out)


class Gicisky:
    service, ctrl, data = 0xFEF0, 0xFEF1, 0xFEF2
    PART = 240
    mtu = PART + 4 + 3

    def __init__(self, address: bytes, offer, packed: bool):
        if not offer.data:
            raise Failed("this display knows no commands")
        self.packed = packed
        self.picture = gicisky_picture(address, offer.data, packed)
        self.sent = 0  # up to here, for the progress

    def first(self) -> tuple[int, bytes]:
        return 0, b"\x01"

    def answer(self, said: bytes) -> tuple[int, bytes] | None | bool:
        """What to write next, None to wait, or True when the tag has it all."""
        if said[:1] == b"\x01":
            return 0, b"\x02" + struct.pack("<I", len(self.picture)) + bytes(3 if self.packed else 1)
        if said[:1] == b"\x02":
            return 0, b"\x03"
        if said[:1] != b"\x05" or len(said) < 2:
            return None
        if said[1] == 8:
            return True
        if len(said) < 6:
            raise Failed("the display asked for nothing")
        part = struct.unpack_from("<I", said, 2)[0]
        piece = self.picture[part * self.PART:(part + 1) * self.PART]
        if not piece:
            raise Failed(f"the display asked for part {part}, which does not exist")
        self.sent = part * self.PART
        return TO_DATA, struct.pack("<I", part) + piece


class Oepl:
    service, ctrl, data = 0x1337, 0x1337, 0
    PART, BLOCK = 230, 4096
    mtu = PART + 5 + 3
    # what the server calls a command -> what a tag with this firmware understands
    COMMANDS = {0: b"\x00\x17", 2: b"\x00\x0a\x12\x34"}
    BLOCK_WANTED, PART_BAD, PART_GOOD, HAS_IT, SHOWS_IT, UPDATED = 198, 196, 197, 199, 200, 201

    def __init__(self, address: bytes, offer, packed: bool):
        self.offer, self.command = offer, None
        if not offer.data:
            self.command = self.COMMANDS.get(offer.arg)
            if self.command is None:
                raise Failed("no such command over Bluetooth")
        self.block, self.part, self.parts, self.errors, self.sent = 0, 0, [], 0, 0

    def first(self) -> tuple[int, bytes]:
        if self.command:
            return CONFIRM, self.command
        o = self.offer
        info = o.version + struct.pack("<IBBH", len(o.data), o.kind, o.arg, 0)
        return CONFIRM, b"\x00\x64" + bytes([sum(info) & 0xFF]) + info

    def _part(self) -> tuple[int, bytes] | None:
        if self.part >= len(self.parts):
            return None  # it has the block and says what is next by itself
        body = bytes([self.block, self.part]) + self.parts[self.part]
        return CONFIRM, b"\x00\x65" + bytes([sum(body) & 0xFF]) + body

    def answer(self, said: bytes) -> tuple[int, bytes] | None | bool:
        if self.command:
            return True
        code = int.from_bytes(said[:2], "big")
        if code == self.BLOCK_WANTED and len(said) == 19:
            self.block, self.part, self.errors = said[11], 0, 0
            data = self.offer.data[self.block * self.BLOCK:(self.block + 1) * self.BLOCK]
            if not data:
                raise Failed(f"the tag asked for block {self.block}, which does not exist")
            block = struct.pack("<HH", len(data), sum(data) & 0xFFFF) + data
            self.parts = [block[i:i + self.PART].ljust(self.PART, b"\0") for i in range(0, len(block), self.PART)]
            self.sent = self.block * self.BLOCK
            return self._part()
        if code == self.PART_GOOD:
            self.part += 1
            self.errors = 0
            return self._part()
        if code == self.PART_BAD:
            self.errors += 1
            if self.errors > 15:
                raise Failed("too many damaged parts")
            return self._part()
        return True if code in (self.HAS_IT, self.SHOWS_IT, self.UPDATED) else None


class BleTags:
    """Runs in the radio's thread: call event() with what the radio reports and step() all the time."""

    def __init__(self, store):
        self.store = store
        self.failures: dict[str, tuple[int, float]] = {}  # tag -> tries in a row, not before
        self.restart()

    def restart(self) -> None:
        """A radio that just connected knows nothing."""
        self.heard: dict[str, tuple[bytes, int, float, float]] = {}  # tag -> address, its type, last heard, last counted
        self.scanning: bool | None = None
        self.next_try = 0.0
        self.job = None  # the protocol of the transfer that runs now
        self.mac = ""
        self.offer = None
        self.state = "idle"  # connecting, open, closing
        self.deadline = 0.0
        self.write: tuple[int, bytes] | None = None  # not taken by the radio yet
        self.error = ""

    # --- what the radio reports ----------------------------------------------------------------

    def event(self, kind: int, payload: bytes) -> bool:
        if kind == v2.BLE_ADV:
            self._heard(payload)
        elif kind == v2.BLE_STATE:
            state, reason, mtu = struct.unpack("<BhH", payload[:5])
            if state == CLOSED:
                self._closed(reason)
            elif self.state == "connecting":
                self.state, self.deadline = "open", time.monotonic() + ANSWER_S
                if mtu < self.job.mtu:
                    self._fail(f"it only takes packets of {mtu} bytes")
                else:
                    self.write = self.job.first()
        elif kind == v2.BLE_NOTIFY:
            if self.state == "open":
                self._answer(payload)
        elif kind == v2.BLE_WRITTEN:
            status, = struct.unpack("<h", payload[:2])
            if status and self.state == "open":
                self._fail(f"it did not take a packet (code {status})")
        else:
            return False
        return True

    def _heard(self, payload: bytes) -> None:
        found = parse_advertisement(payload)
        if not found:
            return
        address, about = found
        mac, now = v2.format_mac(address), time.monotonic()
        counted = self.heard.get(mac, (0, 0, 0, -1e9))[3]
        if now - counted >= CHECKIN_S:
            counted = now
            self.store.seen(mac, struct.unpack_from("<b", payload, 7)[0], 0, about, tagimage.BLE)
        self.heard[mac] = payload[:6], payload[6], now, counted

    def _answer(self, said: bytes) -> None:
        self.deadline = time.monotonic() + ANSWER_S
        try:
            result = self.job.answer(said)
        except Failed as err:
            self._fail(str(err))
            return
        if result is True:
            self._delivered()
        elif result:
            self.write = result

    def _delivered(self) -> None:
        self.failures.pop(self.mac, None)
        self.write, self.state, self.deadline = None, "closing", 0
        if self.store.delivered(self.mac, self.offer.version):
            log.info("%s confirmed its update", self.mac)

    def _fail(self, why: str) -> None:
        self.error, self.write, self.state, self.deadline = why, None, "closing", 0
        tries = self.failures.get(self.mac, (0, 0))[0] + 1
        self.failures[self.mac] = tries, time.monotonic() + (RETRY_S if tries < TRIES else RETRY_LATER_S)
        log.warning("%s: %s", self.mac, why)

    def _closed(self, reason: int) -> None:
        if self.state == "open" and self.job.__class__ is Oepl and self.job.command and self.write is None:
            self._delivered()  # it restarts at once, often before its answer arrives
        elif self.state in ("connecting", "open"):
            self._fail(f"no connection (code {reason})" if self.state == "connecting" else f"the connection broke (code {reason})")
        self.state, self.job = "idle", None

    # --- what the radio should do --------------------------------------------------------------

    def step(self, radio: v2.Radio, wanted: bool) -> None:
        if self.scanning is not wanted:
            if time.monotonic() < self.next_try:
                return
            window = SCAN_SHARED_MS if radio.caps & v2.CAP_24GHZ else SCAN_FOR_MS
            try:
                radio.request(v2.BLE_SCAN, struct.pack("<BHH", wanted, SCAN_EVERY_MS, window))
            except v2.Refused as err:
                self.next_try = time.monotonic() + AGAIN_S
                self.error = "The radio could not start Bluetooth."
                log.warning("cannot start: %s", err)
                return
            self.scanning, self.error = wanted, ""
        now = time.monotonic()
        if self.state == "idle":
            if wanted:
                self._start(radio, now)
        elif self.state == "closing":
            if now > self.deadline:  # also asks again if the radio never said that it is closed
                if self.deadline:
                    self.state, self.job = "idle", None
                    return
                radio.request(v2.BLE_DISCONNECT)
                self.deadline = now + CLOSE_S
        elif now > self.deadline:
            self._fail("it stopped answering" if self.state == "open" else "it did not answer")
        elif self.write:
            flags, data = self.write
            try:
                radio.request(v2.BLE_WRITE, bytes([flags]) + data)
                self.write = None
            except v2.Refused:
                pass  # still busy with the one before; the deadline ends this

    def _start(self, radio: v2.Radio, now: float) -> None:
        near = {m: h for m, h in self.heard.items() if now - h[2] < NEAR_S}
        if not near:
            return
        ready = [(self.failures.get(m, (0, 0))[0], m, o) for m, o in self.store.waiting(tagimage.BLE).items()
                 if m in near and self.failures.get(m, (0, 0))[1] <= now]
        if not ready:
            return
        _, self.mac, self.offer = min(ready, key=lambda r: r[:2])
        address, kind, *_ = near[self.mac]
        protocol = Oepl if self.mac.startswith("1337") else Gicisky
        try:
            self.job = protocol(v2.parse_mac(self.mac), self.offer, self.store.packed(self.mac))
        except Failed as err:
            if self.offer.data:
                self._fail(str(err))
            else:
                log.info("%s: %s", self.mac, err)
                self.store.delivered(self.mac, self.offer.version)  # or it would wait for ever
            self.state = "idle"
            return
        try:
            radio.request(v2.BLE_CONNECT, address + struct.pack("<BHHH", kind, protocol.service, protocol.ctrl, protocol.data))
        except v2.Refused as err:
            self._fail(str(err))
            self.state = "idle"
            return
        self.state, self.deadline, self.write = "connecting", now + CONNECT_S, None

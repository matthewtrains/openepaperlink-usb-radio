"""Computer side of OpenEPaperLink's radio protocol v2 (firmware/main/oepl-radio-v2.h)."""

from __future__ import annotations

import collections
import struct
import time
import zlib
from dataclasses import dataclass

HELLO, HEARTBEAT, SET_CONFIG, SET_PENDING, CANCEL_PENDING, DATA_CHUNK = 1, 2, 3, 4, 5, 6
GET_STATS, ALLOW_CLEAR, ALLOW_ADD = 8, 9, 10
SCREEN_DATA, SCREEN_SHOW, SCREEN_READ = 0x20, 0x21, 0x22
HUB_INFO, HUB_DATA, HUB_DRAW, HUB_SET, HUB_BEEP, HUB_STATS = 0x24, 0x25, 0x26, 0x27, 0x28, 0x29
BLE_SCAN, BLE_CONNECT, BLE_WRITE, BLE_DISCONNECT = 0x30, 0x31, 0x32, 0x33
FW_INFO, FW_BEGIN, FW_DATA, FW_END, FW_KEEP = 0x38, 0x39, 0x3A, 0x3B, 0x3C
CHECKIN, DATA_NEEDED, BLOCK_SERVED, XFER_COMPLETE, XFER_TIMEOUT = 0x40, 0x41, 0x42, 0x43, 0x44
TAG_RETURN_DATA = 0x45
HUB_TOUCH = 0x48
BLE_ADV, BLE_STATE, BLE_NOTIFY, BLE_WRITTEN = 0x50, 0x51, 0x52, 0x53
ACK, NAK, HELLO_REPLY, STATUS = 0x7E, 0x7F, 0x81, 0x82
FLAG_RESPONSE, FLAG_RETRANSMIT = 1, 2
CAP_SUBGHZ = 1 << 2
CAP_SCREEN = 1 << 7
CAP_24GHZ = 1 << 8
CAP_BLE = 1 << 9
CAP_UPDATE = 1 << 10
CAP_HUB = 1 << 11
CAP_HUB_HOLD = 1 << 12
CAP_HUB_STATS = 1 << 13
SCREEN_ON = 1 << 2
HUB_FLIP, HUB_PULSE, HUB_NO_RADIO = 1, 2, 4
HUB_BAND, HUB_PACKED_MAX = 480 * 16, 8192  # pixels in one area at most, and bytes once it is packed
NAK_NAMES = {1: "unknown type", 2: "bad length", 3: "invalid parameter", 4: "no free slot",
             5: "no cache space", 6: "busy"}
BLOCK_SIZE = 4096
CHUNK_MAX = 240
CHUNK_WINDOW = 4
LOCKED = 1 << 1  # SET_CONFIG flags: answer only tags on the allow-list
LEARNING = 2 << 1  # also one that just started up. Without either, it answers every tag
HEARTBEAT_S = 1.0

WIRES = [
    (0x01, "module answers (power, CSN, MISO)"),
    (0x02, "module identifies as a CC1101 (SCK, MOSI)"),
    (0x04, "GDO0"),
    (0x08, "GDO2"),
]


class LinkError(Exception):
    """The radio did not answer, or refused a request."""


class Refused(LinkError):
    """The radio answered, but refused the request. The connection is fine."""


class Busy(Refused):
    """It may take the same request a moment later."""


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def cobs_encode(data: bytes) -> bytes:
    out = bytearray([0])
    code_pos, code = 0, 1
    for byte in data:
        if byte == 0:
            out[code_pos] = code
            code_pos, code = len(out), 1
            out.append(0)
        else:
            out.append(byte)
            code += 1
            if code == 0xFF:
                out[code_pos] = code
                code_pos, code = len(out), 1
                out.append(0)
    out[code_pos] = code
    return bytes(out)


def cobs_decode(data: bytes) -> bytes | None:
    out = bytearray()
    i = 0
    while i < len(data):
        code = data[i]
        i += 1
        part = data[i:i + code - 1]
        if code == 0 or len(part) != code - 1 or 0 in part:
            return None
        out += part
        i += code - 1
        if code != 0xFF and i < len(data):
            out.append(0)
    return bytes(out)


def build_frame(ftype: int, seq: int, flags: int, payload: bytes = b"") -> bytes:
    raw = bytes([ftype, seq, flags]) + payload
    return cobs_encode(raw + struct.pack("<H", crc16(raw))) + b"\0"


def parse_frame(wire: bytes) -> tuple[int, int, int, bytes] | None:
    """One frame without its 0x00 delimiter -> (type, seq, flags, payload), or None if damaged."""
    raw = cobs_decode(wire)
    if raw is None or len(raw) < 5 or struct.unpack("<H", raw[-2:])[0] != crc16(raw[:-2]):
        return None
    return raw[0], raw[1], raw[2], raw[3:-2]


def parse_mac(text: str) -> bytes:
    """A MAC as the access point and the tag show it -> the byte order used over the air."""
    digits = "".join(c for c in text if c not in ":- ")
    if len(digits) == 12:
        digits = "0000" + digits
    if len(digits) != 16:
        raise ValueError("a tag MAC has 16 hex digits (or 12)")
    return bytes.fromhex(digits)[::-1]


def format_mac(mac: bytes) -> str:
    return mac[::-1].hex().upper()


@dataclass
class HubInfo:
    present: bool
    epoch: int
    lux: int | None
    temperature: float | None
    humidity: int | None
    bad: int
    areas: int
    crc: int

    @classmethod
    def parse(cls, payload: bytes) -> "HubInfo":
        present, epoch, lux, temperature, humidity, bad, areas, crc = struct.unpack("<BBHhBBBH", payload[:11])
        warm = temperature != -0x8000
        return cls(bool(present), epoch, None if lux == 0xFFFF else lux, temperature / 100 if warm else None,
                   humidity if warm else None, bad, areas, crc)


@dataclass
class HubStats:
    """How full and how busy the radio is. Sizes in bytes."""
    us: int  # these three start over at 0 after 2 ** 32
    idle0: int
    idle1: int
    ram: int
    ram_free: int
    ram_lowest: int
    extra: int
    extra_free: int
    pictures_kb: int
    pictures_used_kb: int
    main_stack: int
    hub_stack: int

    def busy(self, before: "HubStats") -> tuple[int, int]:
        """Percent of the time since then, for each core."""
        time_us = (self.us - before.us) % 2 ** 32 or 1
        return tuple(max(0, min(100, round(100 - 100 * ((now - then) % 2 ** 32) / time_us)))
                     for now, then in ((self.idle0, before.idle0), (self.idle1, before.idle1)))


@dataclass
class Status:
    uptime_ms: int
    channel: int
    subghz_channel: int
    tx_power: int
    reset_reason: int
    pending: int
    pending_idle: int
    cache_used_kb: int
    rx_frames: int
    tx_frames: int
    late_skipped: int
    crc_errors: int
    overflows: int
    retransmits: int
    events_queued: int

    @classmethod
    def parse(cls, payload: bytes) -> "Status":
        return cls(*struct.unpack("<IBBbBHHHIIHHHHB", payload[:31]))


class Radio:
    """Talks to the radio through `port`, any object with read(n), write(b) and in_waiting."""

    def __init__(self, port, reply_timeout: float = 0.25, retries: int = 3):
        self.port = port
        self.reply_timeout = reply_timeout
        self.retries = retries
        self.events: collections.deque[tuple[int, bytes]] = collections.deque()
        self.status: Status | None = None
        self.wiring = 0
        self.chip_version = 0
        self.caps = 0
        self.cache_kb = 0
        self.fw_version = 0
        self._seq = 0
        self._rx = bytearray()
        self._last_event_seq: int | None = None
        self._replies: dict[int, tuple[int, bytes]] = {}
        self._last_sent = 0.0

    # --- start -------------------------------------------------------------------------------

    def _ascii(self, command: bytes, until: bytes, timeout: float) -> bytes | None:
        self.port.write(command)
        got = bytearray()
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            got += self.port.read(max(1, self.port.in_waiting))
            pos = got.find(until)
            if pos >= 0 and len(got) >= pos + len(until) + (4 if until == b"DIA>" else 0):
                return bytes(got)
        return None

    def connect(self, timeout: float = 12.0) -> None:
        """Starts protocol v2. A radio left in v2 by an earlier run returns to ASCII after 5 s."""
        end = time.monotonic() + timeout
        info = None
        while info is None:
            if time.monotonic() > end:
                raise LinkError("no answer. Is this the right port, and is the test firmware on the board?")
            info = self._ascii(b"NFO?", b"DIA>", 0.5)
        dia = info[info.index(b"DIA>") + 4:][:4]
        self.wiring, self.chip_version = bytes.fromhex(dia.decode("ascii"))
        if self._ascii(b"FRM1", b"ACK>", 1.0) is None:
            raise LinkError("the radio did not switch to protocol v2")
        time.sleep(0.05)  # both sides wait 20 ms before the first frame
        if hasattr(self.port, "baudrate"):
            self.port.baudrate = 2_000_000  # no effect on USB
        self._rx.clear()
        kind, reply = self.request(HELLO, struct.pack("<BBH", 2, 1, 0x7F))
        if kind != HELLO_REPLY:
            raise LinkError("unexpected answer to HELLO")
        _, _, self.fw_version, _, _, self.caps, _, self.cache_kb, _ = struct.unpack("<BBHB8sHHHH", reply[:21])

    # --- frames ------------------------------------------------------------------------------

    def _send(self, frame: bytes) -> None:
        self.port.write(frame)
        self._last_sent = time.monotonic()

    def _pump(self) -> None:
        """Reads what is there (waiting at most the port's own timeout) and answers events."""
        self._rx += self.port.read(max(1, self.port.in_waiting))
        while (end := self._rx.find(0)) >= 0:
            wire = bytes(self._rx[:end])
            del self._rx[:end + 1]
            frame = parse_frame(wire) if wire else None
            if frame is None:
                continue
            ftype, seq, flags, payload = frame
            if flags & FLAG_RESPONSE:
                self._replies[seq] = (ftype, payload)
                if ftype == STATUS:
                    self.status = Status.parse(payload)
                continue
            self.port.write(build_frame(ACK, seq, FLAG_RESPONSE))
            # a resend of an event that was already handled only needs the ACK again
            if not (flags & FLAG_RETRANSMIT and seq == self._last_event_seq):
                self.events.append((ftype, payload))
            self._last_event_seq = seq

    def request(self, ftype: int, payload: bytes = b"") -> tuple[int, bytes]:
        return self._window([(ftype, payload)])[0]

    def _window(self, requests: list[tuple[int, bytes]]) -> list[tuple[int, bytes]]:
        """Sends up to CHUNK_WINDOW requests at once and waits for every reply."""
        seqs = []
        for ftype, payload in requests:
            seqs.append(self._seq)
            self._replies.pop(self._seq, None)
            self._send(build_frame(ftype, self._seq, 0, payload))
            self._seq = (self._seq + 1) & 0xFF
        for attempt in range(self.retries + 1):
            end = time.monotonic() + self.reply_timeout
            while time.monotonic() < end and not all(s in self._replies for s in seqs):
                self._pump()
            missing = [i for i, s in enumerate(seqs) if s not in self._replies]
            if not missing:
                break
            if attempt < self.retries:
                for i in missing:
                    self._send(build_frame(requests[i][0], seqs[i], FLAG_RETRANSMIT, requests[i][1]))
        else:
            raise LinkError("the radio stopped answering")
        replies = [self._replies.pop(s) for s in seqs]
        for kind, reply in replies:
            if kind == NAK:
                code = reply[0] if reply else 0
                raise (Busy if code == 6 else Refused)(f"the radio refused a request: {NAK_NAMES.get(code, code)}")
        return replies

    def poll(self) -> tuple[int, bytes] | None:
        """The next event, or None. Keeps the link alive; call it continuously."""
        if time.monotonic() - self._last_sent > HEARTBEAT_S:
            self.request(HEARTBEAT)
        if not self.events:
            self._pump()
        return self.events.popleft() if self.events else None

    # --- radio functions ---------------------------------------------------------------------

    def set_channel(self, channel: int, flags: int = LOCKED) -> None:
        """Sub-GHz channel; 0 switches the radio off. 2.4 GHz channel and power stay unchanged."""
        self.request(SET_CONFIG, struct.pack("<BBbBBB", 0xFF, channel, 0x7F, flags, 0, 0xFF))

    def tune(self, channel_24: int | None, subghz: int | None, flags: int = LOCKED) -> None:
        """Both channels at once; 0 is off, None leaves one as it is."""
        both = (0xFF if channel is None else channel for channel in (channel_24, subghz))
        self.request(SET_CONFIG, struct.pack("<BBbBBB", *both, 0x7F, flags, 0, 0xFF))

    def firmware(self) -> tuple[str, bool]:
        """-> such as "41-usb" (number and kind of board), and whether it is new and waits for keep_firmware()."""
        reply = self.request(FW_INFO)[1]
        return reply[1:33].split(b"\0")[0].decode("ascii", "replace"), bool(reply[0])

    def send_firmware(self, image: bytes, progress=lambda part: None) -> None:
        """The radio checks it and restarts with it. One piece at a time, as writing its flash stops all else."""
        usual, self.reply_timeout = self.reply_timeout, 3
        try:
            self.request(FW_BEGIN, struct.pack("<I", len(image)))
            for at in range(0, len(image), CHUNK_MAX):
                self.request(FW_DATA, struct.pack("<I", at) + image[at:at + CHUNK_MAX])
                progress(at / len(image))
            self.request(FW_END)
        finally:
            self.reply_timeout = usual

    def keep_firmware(self) -> None:
        """It works. Without this the radio goes back to the version before."""
        self.request(FW_KEEP)

    def screen_address(self) -> int:
        """Where the radio's own screen is on I2C, or 0 if it has none."""
        return self.request(SCREEN_SHOW)[1][0]

    def show_screen(self, picture: bytes, before: bytes | None, flags: int, contrast: int) -> None:
        """1024 bytes, of which only the rows go out that differ from the picture before."""
        rows = [i for i in range(0, 1024, 128) if before is None or picture[i:i + 128] != before[i:i + 128]]
        for i in range(0, len(rows), CHUNK_WINDOW):
            self._window([(SCREEN_DATA, struct.pack("<H", r) + picture[r:r + 128]) for r in rows[i:i + CHUNK_WINDOW]])
        self.request(SCREEN_SHOW, bytes([flags, contrast]))

    def hub_info(self) -> HubInfo:
        return HubInfo.parse(self.request(HUB_INFO)[1])

    def hub_stats(self) -> HubStats:
        return HubStats(*struct.unpack("<8I4H", self.request(HUB_STATS)[1][:40]))

    def hub_draw(self, x: int, y: int, w: int, h: int, pixels: bytes, hold: bool = False) -> None:
        """An area of the color screen: at most HUB_BAND pixels of 2 bytes, the high one first.
        hold: it is shown together with the next one, if the radio can do that."""
        packed = zlib.compress(pixels, 6)
        if len(packed) > HUB_PACKED_MAX:  # colorful: in two halves
            if h > 1:
                parts = (x, y, w, h // 2, pixels[:w * (h // 2) * 2]), (x, y + h // 2, w, h - h // 2, pixels[w * (h // 2) * 2:])
            else:
                parts = (x, y, w // 2, 1, pixels[:w // 2 * 2]), (x + w // 2, y, w - w // 2, 1, pixels[w // 2 * 2:])
            self.hub_draw(*parts[0], True)
            self.hub_draw(*parts[1], hold)
            return
        chunks = [(HUB_DATA, struct.pack("<H", i) + packed[i:i + CHUNK_MAX]) for i in range(0, len(packed), CHUNK_MAX)]
        for i in range(0, len(chunks), CHUNK_WINDOW):
            self._window(chunks[i:i + CHUNK_WINDOW])
        end = time.monotonic() + 1
        while True:
            try:
                self.request(HUB_DRAW, struct.pack("<HHHHH", x, y, w, h, len(packed) | (0x8000 if hold and self.caps & CAP_HUB_HOLD else 0)))
                return
            except Busy:  # still drawing the one before, which takes a few milliseconds
                if time.monotonic() > end:
                    raise
                time.sleep(0.002)

    def hub_set(self, flags: int, backlight: int, color: tuple[int, int, int]) -> None:
        self.request(HUB_SET, bytes([flags, backlight, *color]))

    def hub_beep(self, notes: list[tuple[int, int]]) -> None:
        """(Hz, ms) each, at most 16; 0 Hz is a pause."""
        self.request(HUB_BEEP, b"".join(struct.pack("<HH", *note) for note in notes))

    def allow_only(self, macs: list[bytes]) -> None:
        self.request(ALLOW_CLEAR)
        for i in range(0, len(macs), 30):  # one request holds 30 MACs
            self.request(ALLOW_ADD, b"".join(macs[i:i + 30]))

    def set_pending(self, mac: bytes, version: bytes, size: int, dtype: int, ttl_min: int,
                    arg: int = 0) -> None:
        self.request(SET_PENDING, struct.pack("<8s8sIBBHHB", mac, version, size, dtype, arg, 0, ttl_min,
                                              1 if size else 0))

    def cancel(self, mac: bytes) -> None:
        self.request(CANCEL_PENDING, mac)

    def send_data(self, version: bytes, data: bytes, start: int = 0, length: int | None = None) -> None:
        stop = len(data) if length is None else min(len(data), start + length)
        chunks = []
        for block in range(start, stop, BLOCK_SIZE):
            block_end = min(stop, block + BLOCK_SIZE)
            for pos in range(block, block_end, CHUNK_MAX):
                part = data[pos:min(pos + CHUNK_MAX, block_end)]
                chunks.append((DATA_CHUNK, struct.pack("<8sII", version, pos, len(data)) + part))
        for i in range(0, len(chunks), CHUNK_WINDOW):
            self._window(chunks[i:i + CHUNK_WINDOW])

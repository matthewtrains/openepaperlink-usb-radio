"""Tests without hardware: python -m unittest test_host   (run in the host folder)"""

import struct
import time
import unittest

import oepl_usb
import tagimage
import v2link as v2
from PIL import Image

MAC = v2.parse_mac("0011223344556677")


class FakeRadio:
    """The radio's side of the link plus one tag, written from the protocol document."""

    in_waiting = 0

    caps = 0x4F
    locks = (v2.LOCKED,)  # the command line tool never answers other tags

    def __init__(self, preload_lost=False, drop_every=0):
        self.out = bytearray()
        self.v2 = False
        self.rx = bytearray()
        self.cache = {}
        self.pending = None
        self.allowed = []
        self.channel = 0
        self.events = []
        self.event_seq = 0
        self.waiting_ack = False
        self.event_sent = 0.0
        self.preload_lost = preload_lost
        self.drop_every, self.count = drop_every, 0
        self.last_seq, self.last_reply = None, b""
        self.received = None
        self.asked = False

    def read(self, n):
        self.step()
        got = bytes(self.out[:max(n, 4096)])
        del self.out[:len(got)]
        return got

    def write(self, data):
        if not self.v2:
            if data == b"NFO?":
                self.out += b"ESP-ROM noise\r\nACK>TYP>C6VER>0025CAP>004FDIA>0F14"
            elif data == b"FRM1":
                self.out += b"ACK>"
                self.v2 = True
            return
        self.rx += data
        while (end := self.rx.find(0)) >= 0:
            frame = v2.parse_frame(bytes(self.rx[:end]))
            del self.rx[:end + 1]
            self.count += 1
            if self.drop_every and self.count % self.drop_every == 0:
                continue  # lost on the way
            self.handle(*frame)

    def handle(self, ftype, seq, flags, payload):
        if flags & v2.FLAG_RESPONSE:
            if self.waiting_ack and seq == self.event_seq & 0xFF:
                self.events.pop(0)
                self.event_seq += 1
                self.waiting_ack = False
            return
        if seq == self.last_seq and ftype != v2.HELLO:
            self.out += self.last_reply
            return
        kind, reply = v2.ACK, b""
        if ftype == v2.HELLO:
            kind, reply = v2.HELLO_REPLY, struct.pack("<BBHB8sHHHH", 2, 1, 0x25, 0xC6, bytes(8), self.caps, 256, 256, 250)
        elif ftype == v2.HEARTBEAT:
            kind, reply = v2.STATUS, struct.pack("<IBBbBHHHIIHHHHB", *([0] * 15))
        elif ftype == v2.ALLOW_CLEAR:
            self.allowed = []
        elif ftype == v2.ALLOW_ADD:
            self.allowed += [payload[i:i + 8] for i in range(0, len(payload), 8)]
        elif ftype == v2.SET_CONFIG:
            self.channel = payload[1]
            self.lock = payload[3] & 6
            assert self.lock in self.locks
        elif ftype == v2.DATA_CHUNK:
            ver, offset, total = struct.unpack("<8sII", payload[:16])
            assert (offset % 4096) % 240 == 0 and offset // 4096 == (offset + len(payload) - 17) // 4096
            if not (self.preload_lost and self.pending is None):
                self.cache[offset] = payload[16:]
        elif ftype == v2.SET_PENDING:
            assert self.allowed == [payload[:8]] and self.channel
            self.pending = payload
            self.events += [(v2.CHECKIN, MAC + bytes(4) + struct.pack("<b", -60) + bytes(14) + b"\x21" + bytes(21))]
        elif ftype == v2.CANCEL_PENDING:
            self.pending = None
        self.last_seq, self.last_reply = seq, v2.build_frame(kind, seq, v2.FLAG_RESPONSE, reply)
        self.out += self.last_reply

    def step(self):
        if self.pending and self.received is None:
            size = struct.unpack_from("<I", self.pending, 16)[0]
            data = b"".join(self.cache[k] for k in sorted(self.cache))
            if len(data) == size:
                self.received = data
                self.events.append((v2.XFER_COMPLETE, self.pending[:16]))
            elif not self.asked:
                self.asked = True
                for off in range(0, size, 4096):
                    self.events.append((v2.DATA_NEEDED, self.pending[:16] + struct.pack("<IIH", off, min(4096, size - off), 140)))
        late = time.monotonic() - self.event_sent > 0.03
        if self.events and (not self.waiting_ack or late):
            flags = v2.FLAG_RETRANSMIT if self.waiting_ack else 0
            self.out += v2.build_frame(self.events[0][0], self.event_seq & 0xFF, flags, self.events[0][1])
            self.waiting_ack, self.event_sent = True, time.monotonic()


class Framing(unittest.TestCase):
    def test_known_values(self):
        self.assertEqual(v2.crc16(b"123456789"), 0x29B1)  # published CRC-16/CCITT-FALSE check value
        self.assertEqual(v2.cobs_encode(b"\x11\x22\x00\x33"), b"\x03\x11\x22\x02\x33")
        self.assertEqual(v2.cobs_encode(bytes(range(1, 255))), b"\xff" + bytes(range(1, 255)) + b"\x01")

    def test_round_trip(self):
        for n in range(0, 257):
            for payload in (bytes(n), bytes([7]) * n, bytes(i % 256 for i in range(n))):
                self.assertEqual(v2.parse_frame(v2.build_frame(6, 9, 2, payload)[:-1]), (6, 9, 2, payload))

    def test_damage_is_noticed(self):
        frame = bytearray(v2.build_frame(6, 9, 0, b"hello")[:-1])
        frame[4] ^= 1
        self.assertIsNone(v2.parse_frame(bytes(frame)))

    def test_mac_order(self):
        self.assertEqual(MAC, bytes.fromhex("7766554433221100"))
        self.assertEqual(v2.format_mac(MAC), "0011223344556677")


class Images(unittest.TestCase):
    def test_layout_matches_access_point(self):
        """Against the loop in OpenEPaperLink's quantizeImage(), rotate 3."""
        img = Image.new("RGB", (296, 128), "white")
        for x, y, c in [(0, 0, "black"), (295, 0, "red"), (0, 127, "red"), (100, 7, "black"), (290, 120, "black")]:
            img.putpixel((x, y), {"black": (0, 0, 0), "red": (255, 0, 0)}[c])
        black, red = bytearray(4736), bytearray(4736)
        for y in range(296):
            for x in range(128):
                v = img.getpixel((295 - y, x))
                if v == (0, 0, 0):
                    black[y * 16 + x // 8] |= 0x80 >> (x % 8)
                if v == (255, 0, 0):
                    red[y * 16 + x // 8] |= 0x80 >> (x % 8)
        self.assertEqual(tagimage.encode(img), (0x21, bytes(black + red)))

    def test_no_red_is_one_plane(self):
        kind, data = tagimage.encode(Image.new("RGB", (296, 128), "black"))
        self.assertEqual((kind, data), (0x20, b"\xff" * 4736))

    def test_every_type_matches_access_point(self):
        """Against quantizeImage(): turned for the types with rotatebuffer 1, rows filled up to whole bytes."""
        for kind in tagimage.TYPES.values():
            img = Image.new("RGB", kind.size, "white")
            for i in range(0, kind.width * kind.height, 37):
                img.putpixel((i % kind.width, i // kind.width), kind.palette[1 + i % (len(kind.palette) - 1)])
            wide, high = kind.size[::-1] if kind.turn % 2 else kind.size
            row, px = (wide + 7) // 8, img.load()
            planes = [bytearray(row * high), bytearray(row * high)]
            for y in range(high):
                for x in range(wide):
                    v = px[[(x, y), (kind.width - 1 - y, x), (wide - 1 - x, high - 1 - y), (y, wide - 1 - x)][kind.turn]]
                    best = kind.palette.index(v)
                    for plane in (0, 1):
                        if best >> plane & 1:
                            planes[plane][y * row + x // 8] |= 0x80 >> (x % 8)
            with self.subTest(kind.name):
                if kind.packed:
                    order = [tagimage.BLACK, tagimage.WHITE, tagimage.YELLOW, tagimage.RED]
                    data, got = tagimage.encode(img, kind)[1], []
                    for byte in data:
                        got += [order[byte >> s & 3] for s in (6, 4, 2, 0)]
                    self.assertEqual(got, [px[kind.width - 1 - y, x] for y in range(high) for x in range(wide)])
                elif kind.extras:
                    self.assertEqual(tagimage.encode(img, kind), (0x21, bytes(planes[0] + planes[1])))
                else:
                    self.assertEqual(tagimage.encode(img, kind), (0x20, bytes(planes[0])))
                self.assertEqual(tagimage.test_image(1, "now", kind=kind).size, kind.size)

    def test_test_images_differ(self):
        a, b = (tagimage.encode(tagimage.test_image(n, "now"))[1] for n in (1, 2))
        self.assertEqual(len(a), 9472)
        self.assertNotEqual(tagimage.version(a), tagimage.version(b))


class Delivery(unittest.TestCase):
    def run_delivery(self, fake):
        radio = v2.Radio(fake, reply_timeout=0.05)
        radio.connect()
        self.assertTrue(oepl_usb.wiring_report(radio))
        radio.allow_only([MAC])
        radio.set_channel(203)
        kind, data = tagimage.encode(tagimage.test_image(1, "now"))
        self.assertTrue(oepl_usb.deliver(radio, MAC, kind, data, 0.2))
        self.assertEqual(fake.received, data)

    def test_preloaded(self):
        self.run_delivery(FakeRadio())

    def test_radio_asks_for_data(self):
        self.run_delivery(FakeRadio(preload_lost=True))

    def test_lossy_link(self):
        self.run_delivery(FakeRadio(drop_every=7))


if __name__ == "__main__":
    unittest.main()

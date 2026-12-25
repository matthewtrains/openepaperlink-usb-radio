"""The second radio (an ESP32-C6 for 2.4 GHz and Bluetooth tags) with simulated tags. They follow the original's
source code, not real hardware: nobody has tried real tags yet. python3 -m unittest test_second_radio"""

import asyncio
import io
import logging
import struct
import tempfile
import time
import unittest
from unittest import mock

from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

import bletags
import radioservice
import server
import store as store_module
import tagimage
import usbport
import v2link as v2
from test_server import A, FakeSite, picture

logging.disable(logging.CRITICAL)
D = "4467090000000009"  # a 2.4 GHz tag


class OeplTag:
    """A tag with OpenEPaperLink's Bluetooth firmware."""
    mac, uuids, mtu = "1337AABBCCDDEE01", (0x1337, 0x1337, 0), 247

    def __init__(self, hw=0x55, lost_parts=0):
        self.hw, self.lost_parts = hw, lost_parts
        self.info, self.blocks, self.parts, self.got, self.commands, self.writes = None, {}, {}, None, [], 0

    def advertisement(self):
        return struct.pack("<HBHHHHbB", 0x1337, 2, self.hw, 0x30, 0, 2900, 23, 1)

    def _ask(self, block):
        request = self.info[1:9] + bytes([block, 0]) + b"\xff" * 6
        return struct.pack(">H", 198) + bytes([sum(request) & 0xFF]) + request

    def written(self, flags, data):
        self.writes += 1
        code, body = data[:2], data[2:]
        if code == b"\0\x64":
            assert body[0] == sum(body[1:]) & 0xFF and len(body) == 17
            self.info = body
            return self._ask(0)
        if code == b"\0\x65":
            assert len(data) == 235 and body[0] == sum(body[1:]) & 0xFF
            if self.lost_parts:
                self.lost_parts -= 1
                return struct.pack(">H", 196)
            block, part = body[1], body[2]
            self.parts[part] = body[3:]
            size = struct.unpack_from("<I", self.info, 9)[0]
            want = min(4096, size - block * 4096)
            if len(self.parts) < (want + 4 + 229) // 230:
                return struct.pack(">H", 197)
            whole = b"".join(self.parts[i] for i in range(len(self.parts)))
            length, check = struct.unpack_from("<HH", whole)
            data = whole[4:4 + length]
            assert length == want and check == sum(data) & 0xFFFF
            self.blocks[block], self.parts = data, {}
            if (block + 1) * 4096 < size:
                return self._ask(block + 1)
            self.got = self.info[13], b"".join(self.blocks[i] for i in range(block + 1))
            return struct.pack(">H", 199)
        self.commands.append(bytes(data))
        return None  # it is gone before it answers

    leaves_after_command = True


class GiciskyTag:
    """A 2.13 inch one, 250 x 128, black, white and red: type 0B, compressed, mirrored."""
    uuids, mtu, leaves_after_command = (0xFEF0, 0xFEF1, 0xFEF2), 255, False
    kind = 0x010B
    mac = "010BAABBCCDDEE02"

    def __init__(self):
        self.size, self.data, self.got, self.writes = 0, b"", None, 0

    def advertisement(self):
        return struct.pack("<H", 0x5053) + bytes([self.kind & 0xFF, 29, 0, 1, self.kind >> 8])

    def written(self, flags, data):
        self.writes += 1
        if not flags & bletags.TO_DATA:
            if data == b"\x01":
                return b"\x01\xf4\x00"
            if data[0] == 2:
                assert len(data) == 6
                self.size = struct.unpack_from("<I", data, 1)[0]
                return b"\x02\x00"
            assert data == b"\x03"
            return b"\x05\x00" + struct.pack("<I", 0)
        part, piece = struct.unpack_from("<I", data)[0], data[4:]
        assert part * 240 == len(self.data) and len(piece) == min(240, self.size - len(self.data))
        self.data += piece
        if len(self.data) < self.size:
            return b"\x05\x00" + struct.pack("<I", part + 1)
        self.got = self._unpack()
        return b"\x05\x08"

    def _unpack(self):
        """Back to the planes that the picture was made of."""
        assert struct.unpack_from("<I", self.data)[0] == len(self.data) == 4 + 2 * 250 * 23
        planes = [b"", b""]
        for line in range(500):
            at = 4 + line * 23
            assert self.data[at:at + 7] == bytes([0x75, 23, 16, 0, 0, 0, 0])
            row = bytes(int(f"{b:08b}"[::-1], 2) for b in reversed(self.data[at + 7:at + 23]))
            planes[line // 250] += row if line >= 250 else bytes(255 - b for b in row)
        return planes[0] + planes[1]


class FakeC6(FakeSite):
    """An ESP32-C6: 2.4 GHz tags as FakeSite has them, and Bluetooth ones."""
    hw = {v2.parse_mac(D): 0x36}

    subghz = 0

    def __init__(self, tags=(D,), ble=(), unreachable=False, cc1101=False):
        super().__init__(tags, caps=0x4B | v2.CAP_24GHZ | v2.CAP_BLE | (v2.CAP_SUBGHZ if cc1101 else 0))
        self.ble, self.unreachable, self.link, self.scan, self.next_adv = ble, unreachable, None, 0, 0
        self.asked_for = []

    def write(self, data):
        if not self.v2 and data == b"NFO?":
            self.out += b"ACK>TYP>C6VER>0027CAP>034BDIA>0000"
            return
        super().write(data)

    def handle(self, ftype, seq, flags, payload):
        if ftype == v2.SET_CONFIG:
            assert (payload[1] == 0xFF) == (not self.caps & v2.CAP_SUBGHZ)
            self.subghz = 0 if payload[1] == 0xFF else payload[1]
            payload = payload[:1] + payload[:1] + payload[2:]
        if not 0x30 <= ftype <= 0x33 or flags & v2.FLAG_RESPONSE:
            return super().handle(ftype, seq, flags, payload)
        if seq != self.last_seq:
            self._ble(ftype, payload)
            self._ack(seq)
        else:
            self.out += self.last_reply

    def _checkin(self, mac):
        if mac in self.hw:
            return super()._checkin(mac)
        if self.subghz:  # the CC1101 heard this one
            before = len(self.events)
            super()._checkin(mac)
            kind, data = self.events[before]
            self.events[before] = kind, data[:14] + b"\x01" + data[15:]

    def _ble(self, ftype, payload):
        if ftype == v2.BLE_SCAN:
            self.scan = payload[0]
        elif ftype == v2.BLE_CONNECT:
            assert self.link is None
            tag = next(t for t in self.ble if v2.parse_mac(t.mac)[:6] == payload[:6])
            self.asked_for.append(tag.mac)
            assert payload[6] == 1 and struct.unpack("<HHH", payload[7:]) == tag.uuids
            if self.unreachable:
                self.events.append((v2.BLE_STATE, struct.pack("<BhH", 0, 13, 0)))
                return
            self.link = tag
            self.events.append((v2.BLE_STATE, struct.pack("<BhH", 1, 0, tag.mtu)))
        elif ftype == v2.BLE_WRITE:
            answer = self.link.written(payload[0], payload[1:])
            if payload[0] & bletags.CONFIRM:
                self.events.append((v2.BLE_WRITTEN, bytes(2)))
            if answer:
                self.events.append((v2.BLE_NOTIFY, answer))
            elif self.link.leaves_after_command:
                self._close()
        elif self.link:
            self._close()

    def _close(self):
        self.link = None
        self.events.append((v2.BLE_STATE, struct.pack("<BhH", 0, 0x213, 0)))

    def step(self):
        if self.v2 and self.scan and not self.link and time.monotonic() > self.next_adv:
            self.next_adv = time.monotonic() + 0.02
            for tag in self.ble:
                self.events.append((v2.BLE_ADV, v2.parse_mac(tag.mac)[:6] + struct.pack("<Bb", 1, -61) + tag.advertisement()))
        super().step()


class FakeS3(FakeC6):
    """An ESP32-S3 whose firmware can do Bluetooth and updates."""
    hw = {}

    def __init__(self, tags=(A,), ble=(), firmware="41-usb", works=True, dies_with_bluetooth=False):
        super().__init__(tags, ble)
        self.caps = 0x4F | v2.CAP_BLE | v2.CAP_UPDATE
        self.firmware, self.works, self.dies_with_bluetooth = firmware, works, dies_with_bluetooth
        self.trial, self.kept_new, self.image, self.size, self.scans = False, False, b"", 0, 0

    def write(self, data):
        FakeSite.write(self, data)

    def step(self):
        super().step()

    def handle(self, ftype, seq, flags, payload):
        if ftype == v2.SET_CONFIG:
            assert payload[0] == 0xFF
            self.subghz = payload[1]
            return FakeSite.handle(self, ftype, seq, flags, payload)
        if ftype == v2.BLE_SCAN and payload[0] and self.dies_with_bluetooth:
            self.scans += 1
            self.scan = 1
            self._ack(seq)
            self.next_death = time.monotonic() + 0.05
            return
        if not v2.FW_INFO <= ftype <= v2.FW_KEEP or flags & v2.FLAG_RESPONSE:
            return super().handle(ftype, seq, flags, payload)
        if seq == self.last_seq:
            self.out += self.last_reply
            return
        reply, kind = b"", v2.ACK
        if ftype == v2.FW_INFO:
            reply = bytes([self.trial]) + self.firmware.encode().ljust(32, b"\0")
        elif ftype == v2.FW_BEGIN:
            assert not self.channel and not self.scan  # nothing else goes on
            self.size, self.image = struct.unpack("<I", payload)[0], b""
        elif ftype == v2.FW_DATA:
            assert struct.unpack_from("<I", payload)[0] == len(self.image)
            self.image += payload[4:]
        elif ftype == v2.FW_END:
            assert len(self.image) == self.size
            if self.works is None:
                kind, reply = v2.NAK, b"\3"
            else:
                self.reboot = True
        else:
            self.trial, self.kept_new = False, True
        self.last_seq, self.last_reply = seq, v2.build_frame(kind, seq, v2.FLAG_RESPONSE, reply)
        self.out += self.last_reply

    next_death, reboot = 0, False

    def read(self, n):
        if self.next_death and time.monotonic() > self.next_death:
            self.next_death = 0
            raise OSError("it crashed")
        return super().read(n)

    def restart(self):
        self.v2, self.last_seq = False, None
        if self.reboot and self.works:
            self.firmware, self.trial = self.image[48:80].split(b"\0")[0].decode(), True
        self.reboot = False


class SecondRadio(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.store = store_module.Store(self.folder.name)
        self.services = []

    def start(self, second, bluetooth=True, new_tags=0, main=None):
        self.store.config.update(lock=new_tags, ble=int(bluetooth))
        self.s3, self.c6 = main or FakeSite(tags=(A,)), second

        def plug(radio):
            def connect():
                if radio is False:
                    raise OSError("not there")
                if isinstance(radio, FakeS3):
                    radio.restart()
                radio.v2 = False
                radio.last_seq = None
                return radio
            return connect
        main = radioservice.RadioService(self.store, plug(self.s3 if main is not False else False), 203, retry_s=0.05, bluetooth=bluetooth)
        other = radioservice.RadioService(self.store, plug(self.c6), 25, retry_s=0.05, kind=tagimage.GHZ24,
                                          bluetooth=bluetooth, main=main)
        self.services = [main, other]
        for service in self.services:
            service.start()

    def tearDown(self):
        for service in self.services:
            service.stop()
        self.store.save()
        self.store.history.close()
        self.folder.cleanup()

    async def until(self, condition, seconds=10):
        end = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), end, "timed out")
            await asyncio.sleep(0.01)

    def send(self, mac):
        kind = self.store._kind(mac)
        out = io.BytesIO()
        img = picture("black", kind.size)
        if kind.extras:
            img.paste(kind.extras[-1], (0, 0, 40, 40))
        img.save(out, "PNG")
        self.store.set_picture(mac, out.getvalue())
        with Image.open(self.store.image_path(mac)) as shown:
            return tagimage.encode(shown.convert("RGB"), kind)

    async def test_each_radio_gets_its_own_tags(self):
        self.start(FakeC6())
        await self.until(lambda: {A, D} <= set(self.store.tags) and all(self.store.tags[m].get("via") for m in (A, D)))
        wanted = {mac: self.send(mac) for mac in (A, D)}
        self.assertEqual(len(wanted[D][1]), 96000)
        await self.until(lambda: all(not self.store.record(m)["pending"] for m in (A, D)))
        self.assertEqual(self.s3.got, [(A, *wanted[A])])
        self.assertEqual(self.c6.got, [(D, *wanted[D])])
        self.assertEqual((self.s3.channel, self.c6.channel), (203, 25))
        await self.until(lambda: v2.parse_mac(D) not in self.s3.allowed and v2.parse_mac(A) not in self.c6.allowed)

    async def test_every_kind_of_display(self):
        """One 2.4 GHz type for each combination of colours and turn."""
        kinds = {(k.turn, k.extras): hw for hw, k in tagimage.TYPES.items()
                 if hw not in tagimage.SUBGHZ_TYPES and hw & 0xF0 != 0xB0}
        self.assertGreater(len(kinds), 8)
        macs = {f"44670900000000{hw:02X}": hw for hw in kinds.values()}
        site = FakeC6(tags=tuple(macs))
        site.hw = {v2.parse_mac(mac): hw for mac, hw in macs.items()}
        self.start(site)
        await self.until(lambda: all(self.store.tags.get(m, {}).get("hw") is not None for m in macs))
        wanted = {mac: self.send(mac) for mac in macs}
        await self.until(lambda: not any(self.store.record(m)["pending"] for m in macs), 25)
        got = {mac: (dtype, data) for mac, dtype, data in site.got}
        for mac, hw in macs.items():
            with self.subTest(tagimage.TYPES[hw].name):
                self.assertEqual(got[mac], wanted[mac])
                self.assertEqual(len(self.store.raw(mac)), tagimage.TYPES[hw].width * tagimage.TYPES[hw].height // (4 if tagimage.TYPES[hw].extras else 8))

    async def test_bluetooth_pictures(self):
        oepl, gicisky = OeplTag(lost_parts=3), GiciskyTag()
        self.start(FakeC6(ble=(oepl, gicisky)))
        await self.until(lambda: {oepl.mac, gicisky.mac} <= set(self.store.tags))
        record = self.store.record(gicisky.mac)
        self.assertEqual((record["hwType"], record["batteryMv"], record["RSSI"], record["supported"]), (0xB1, 2900, -61, True))
        self.assertEqual(self.store.record(oepl.mac)["temperature"], 23)
        first, second = self.send(oepl.mac), self.send(gicisky.mac)
        await self.until(lambda: not any(self.store.record(t.mac)["pending"] for t in (oepl, gicisky)))
        self.assertEqual(oepl.got, first)
        self.assertEqual(gicisky.got, second[1])
        await self.until(lambda: self.c6.link is None)
        self.assertFalse(self.c6.allowed and v2.parse_mac(oepl.mac) in self.c6.allowed)

    async def test_bluetooth_command(self):
        tag = OeplTag()
        self.start(FakeC6(ble=(tag,)))
        await self.until(lambda: tag.mac in self.store.tags)
        self.store.command(tag.mac, "reboot")
        await self.until(lambda: not self.store.record(tag.mac)["pending"])
        self.assertEqual(tag.commands, [b"\0\x17"])
        self.store.command(tag.mac, "scan")  # there is none over Bluetooth; it must not wait for ever
        await self.until(lambda: not self.store.record(tag.mac)["pending"])

    async def test_unreachable_tag_is_left_alone_for_a_while(self):
        tag = OeplTag()
        self.start(FakeC6(ble=(tag,), unreachable=True))
        await self.until(lambda: tag.mac in self.store.tags)
        self.send(tag.mac)
        await self.until(lambda: self.c6.asked_for)
        await asyncio.sleep(0.3)
        self.assertEqual(self.c6.asked_for, [tag.mac])
        self.assertEqual(self.store.record(tag.mac)["pending"], 1)
        self.assertTrue(self.services[1].state["connected"])

    async def test_bluetooth_off_and_new_tags_off(self):
        tag = OeplTag()
        self.start(FakeC6(ble=(tag,)), bluetooth=False)
        await self.until(lambda: D in self.store.tags)
        self.assertEqual((self.c6.scan, tag.mac in self.store.tags), (0, False))

    async def test_settings(self):
        self.start(FakeC6())
        async with TestClient(TestServer(server.Server(self.store, *self.services).app())) as http:
            await self.until(lambda: self.services[1].state["connected"] and self.c6.scan)
            config = await (await http.get("/get_ap_config")).json(content_type=None)
            self.assertEqual((config["channel"], config["ble"], config["subghzchannel"]), (25, 1, 203))
            info = await (await http.get("/sysinfo")).json()
            self.assertEqual(info["radio2"], {"found": True, "connected": True, "error": "", "subghz": False})
            self.assertEqual(info["bluetooth"], {"found": True, "note": ""})
            self.assertEqual((await http.post("/save_apcfg", data={"channel": "27"})).status, 400)
            self.assertEqual((await http.post("/save_apcfg", data={"channel": "15", "ble": "0"})).status, 200)
            await self.until(lambda: self.c6.channel == 15 and not self.c6.scan)
            self.assertEqual((self.store.config["channel"], self.store.config["ble"], self.s3.channel), (15, 0, 203))

    async def test_c6_alone_serves_everything(self):
        tag = OeplTag()
        self.start(FakeC6(tags=(A, D), ble=(tag,), cc1101=True), main=False)
        await self.until(lambda: {A, D, tag.mac} <= set(self.store.tags))
        wanted = {mac: self.send(mac) for mac in (A, D, tag.mac)}
        await self.until(lambda: not any(self.store.record(m)["pending"] for m in wanted))
        self.assertEqual({(m, k, d) for m, k, d in self.c6.got}, {(m, *wanted[m]) for m in (A, D)})
        self.assertEqual(tag.got, wanted[tag.mac])
        self.assertEqual((self.c6.channel, self.c6.subghz), (25, 203))
        self.assertEqual((self.store.tags[A]["via"], self.store.tags[D]["via"]), ("subghz", "24ghz"))
        self.services[0].set_channel(100)  # its setting counts for the C6 too
        await self.until(lambda: self.c6.subghz == 100)

    async def test_screen_on_the_c6(self):
        c6 = FakeC6(cc1101=True)
        c6.caps |= v2.CAP_SCREEN
        self.store.config["screen"] = 1
        self.start(c6, main=False)
        web = server.Server(self.store, *self.services)
        await self.until(lambda: web.screen_found() == "yes" and self.services[1].screen.sent)
        drawn = self.services[1].screen
        self.assertEqual((drawn.channel, set(drawn.carriers) >= {"24ghz", "subghz"}), ("203/25", True))

    async def test_s3_goes_before_the_c6(self):
        tag = OeplTag()
        self.start(FakeC6(tags=(A, D), ble=(tag,), cc1101=True), main=FakeS3(ble=(tag,)))
        await self.until(lambda: all(s.state["connected"] for s in self.services) and self.s3.scan)
        await self.until(lambda: self.c6.subghz == 0 and not self.c6.scan and self.c6.channel == 25)
        wanted = self.send(A) if A in self.store.tags else None
        await self.until(lambda: tag.mac in self.store.tags)
        picture_ = self.send(tag.mac)
        await self.until(lambda: not self.store.record(tag.mac)["pending"])
        self.assertEqual((tag.got, self.s3.asked_for[0]), (picture_, tag.mac))
        self.assertEqual(self.s3.subghz, 203)
        self.assertTrue(wanted is None or self.store.tags[A]["via"] == "subghz")

    async def test_bluetooth_that_crashes_the_radio_is_switched_off(self):
        self.start(FakeC6(), main=FakeS3(dies_with_bluetooth=True))
        await self.until(lambda: self.s3.scans == 3 and not self.services[0].bluetooth)
        await self.until(lambda: self.services[0].state["connected"] and self.s3.subghz == 203)
        await asyncio.sleep(0.4)
        self.assertEqual((self.s3.scans, self.store.config["ble"]), (3, 0))
        self.assertIn("by itself", self.services[0].bluetooth_note)

    async def update(self, **kwargs):
        with mock.patch.multiple(radioservice, KEEP_AFTER_S=0.2, LOST_S=kwargs.pop("lost", 5)):
            self.start(FakeC6(tags=()), main=FakeS3(firmware="40-usb", **kwargs))
            async with TestClient(TestServer(server.Server(self.store, *self.services).app())) as http:
                async def state():
                    return (await (await http.get("/radio_firmware")).json())[0]
                await self.until(lambda: self.services[0].state["connected"])
                before = await state()
                self.assertEqual((before["version"], before["by_hand"], before["updating"]), (40, False, False))
                self.assertEqual((await http.post("/radio_update", data={"key": "other"})).status, 400)
                r = await http.post("/radio_update", data={"key": "main"})
                self.assertEqual((r.status, await r.text()), (200, "OK, updating"))
                await self.until(lambda: self.services[0].update_note)
                return await state()

    async def test_update(self):
        after = await self.update()
        self.assertIn("Updated", after["note"])
        self.assertGreaterEqual(after["newest"], 41)
        self.assertEqual(after["version"], after["newest"])
        self.assertEqual((self.s3.firmware, self.s3.kept_new, after["updating"]), (f"{after['newest']}-usb", True, False))
        self.assertEqual(self.s3.image, (server.WWW / "firmware" / "usb.bin").read_bytes())
        await self.until(lambda: self.s3.subghz == 203)
        self.assertFalse((self.store.folder / "restart-container").exists())

    async def test_update_that_does_not_work(self):
        after = await self.update(works=False)
        self.assertIn("went back", after["note"])
        self.assertEqual((self.s3.firmware, after["updating"]), ("40-usb", False))

    async def test_update_that_is_refused(self):
        after = await self.update(works=None)
        self.assertIn("did not take", after["note"])
        await self.until(lambda: self.s3.subghz == 203)  # goes on as before

    async def test_radio_lost_after_an_update(self):
        with mock.patch.object(FakeS3, "write", autospec=True, side_effect=lambda s, d: self.gone(s, d)):
            after = await self.update(lost=0.5)
        self.assertIn("did not come back", after["note"])
        self.assertTrue((self.store.folder / "restart-container").exists())

    @staticmethod
    def gone(site, data):
        if site.trial:
            raise OSError("no such device")
        FakeSite.write(site, data)

    async def test_wrong_radio_is_refused(self):
        self.start(FakeSite(tags=()))
        await self.until(lambda: "sub-GHz" in self.services[1].state["error"])
        self.assertTrue(self.services[0].state["connected"] or self.services[0].state["error"])


class Advertisements(unittest.TestCase):
    def test_others_are_ignored(self):
        for data in (b"", b"\x4c\x00\x02\x15", b"\x37\x13", b"\x37\x13\x02\x55", b"\x37\x13\x09" + bytes(20), b"SP" + bytes(9)):
            self.assertIsNone(bletags.parse_advertisement(bytes(8) + data))


class UsbDevices(unittest.TestCase):
    def setUp(self):
        self.usb = usbport
        for known in (usbport.kinds, usbport.tried, usbport.in_use):
            known.clear()

    def test_who_opens_what(self):
        u, a, b = self.usb, (1, 5), (1, 6)
        self.assertEqual(u.choose([a], "subghz", True), a)
        self.assertIsNone(u.choose([a], "24ghz", False))
        u.kinds[a] = "subghz"
        u.in_use.add(a)
        self.assertIsNone(u.choose([a], "24ghz", True))
        self.assertEqual(u.choose([a, b], "24ghz", True), b)  # a stranger, once the main radio is connected
        u.kinds[b] = "24ghz"
        self.assertEqual(u.choose([a, b], "24ghz", False), b)
        self.assertIsNone(u.choose([a, b], "subghz", True))

    def test_a_stranger_that_never_answers_does_not_block(self):
        u, a, b = self.usb, (1, 5), (1, 6)
        self.assertEqual({u.choose([a, b], "subghz", True), u.choose([a, b], "subghz", True)}, {a, b})

    def test_replugged_is_asked_again(self):
        u, a, b = self.usb, (1, 5), (1, 7)
        u.kinds[a] = "24ghz"
        self.assertEqual(u.choose([b], "subghz", True), b)
        self.assertEqual(u.kinds, {})


if __name__ == "__main__":
    unittest.main()

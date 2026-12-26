"""The server against a simulated radio and tags, driven by the library the Home Assistant integration
uses (py-oepl). Needs aiohttp and py-oepl: python3 -m unittest test_server"""

import asyncio
import datetime
import io
import json
import logging
import pathlib
import struct
import tempfile
import time
import unittest
from unittest import mock

import aiohttp
from aiohttp import web
from oepl import OEPLClient, TagCommand
from PIL import Image

import history
import radioservice
import screen
import server
import store as store_module
import tagimage
import v2link as v2
from test_host import FakeRadio

A, B, C = "4467090000000001", "4467090000000002", "4467090000000003"
logging.disable(logging.CRITICAL)


class FakeSite(FakeRadio):
    """A radio with tags that check in all the time; keeps what they receive."""
    hw = {}  # tag -> its type, when it is not the usual one
    locks = (0, v2.LOCKED, v2.LEARNING)
    starting = ()  # tags that just started up

    def __init__(self, tags=(A, B), cache_blocks=64, caps=0x4F):
        super().__init__()
        self.caps = caps
        self.tags = [v2.parse_mac(t) for t in tags]
        self.offers, self.blocks, self.got, self.commands = {}, {}, [], []
        self.cache_blocks = cache_blocks
        self.next_checkin = time.monotonic()
        self.uptime = 1000
        self.dead = False
        self.answered = set()
        self.screen, self.shown, self.rows = bytearray(1024), [], 0  # its own screen: arriving, what it showed
        self.asked_at = {}  # as the firmware, does not ask again for a block that is on its way
        self.kept = {}  # blocks a tag already has: (mac, version, block) -> bytes

    def read(self, n):
        if self.dead:
            raise OSError("unplugged")
        time.sleep(0.0005)
        return super().read(n)

    def close(self):
        pass

    def handle(self, ftype, seq, flags, payload):
        new = seq != self.last_seq
        if ftype == v2.HEARTBEAT and new:
            self.uptime += 1000
            status = struct.pack("<IBBbBHHHIIHHHHB", self.uptime, 25, self.channel, 0, 1, len(self.offers), 0, 0, 5, 6, 0, 0, 0, 0, 0)
            self.last_seq, self.last_reply = seq, v2.build_frame(v2.STATUS, seq, v2.FLAG_RESPONSE, status)
            self.out += self.last_reply
            return
        if ftype in (v2.SCREEN_DATA, v2.SCREEN_SHOW):
            assert self.caps & v2.CAP_SCREEN
            if new and ftype == v2.SCREEN_DATA:
                at = struct.unpack("<H", payload[:2])[0]
                self.screen[at:at + len(payload) - 2] = payload[2:]
                self.rows += 1
            elif new and payload:
                self.shown.append((bytes(self.screen), *payload))
            if new:
                self.last_seq = seq
                self.last_reply = v2.build_frame(v2.ACK, seq, v2.FLAG_RESPONSE, b"\x3c" if ftype == v2.SCREEN_SHOW else b"")
            self.out += self.last_reply
            return
        if new and not flags & v2.FLAG_RESPONSE:
            if ftype == v2.SET_PENDING:
                assert payload[:8] in self.allowed
                self.offers[payload[:8]] = payload
            elif ftype == v2.CANCEL_PENDING:
                self.offers.pop(payload[:8], None)
            elif ftype == v2.DATA_CHUNK:
                ver, offset, _ = struct.unpack("<8sII", payload[:16])
                self.blocks.setdefault((ver, offset // 4096), {})[offset] = payload[16:]
                while len(self.blocks) > self.cache_blocks:
                    del self.blocks[next(iter(self.blocks))]
        saved = self.pending
        super().handle(ftype, seq, flags, payload) if ftype != v2.SET_PENDING else self._ack(seq)
        self.pending = saved  # the parent's own single tag stays unused

    def _ack(self, seq):
        self.last_seq, self.last_reply = seq, v2.build_frame(v2.ACK, seq, v2.FLAG_RESPONSE)
        self.out += self.last_reply

    def step(self):
        if self.v2 and self.channel and time.monotonic() > self.next_checkin and len(self.events) < 4:
            self.next_checkin = time.monotonic() + 0.03
            for mac in self.tags:
                if mac in self.allowed or self.lock == 0 or self.lock == v2.LEARNING and mac in self.starting:
                    self.answered.add(mac)
                    self._checkin(mac)
        super().step()

    def _checkin(self, mac):
        offer = self.offers.get(mac)
        kind = offer[20] if offer else 0
        adr = struct.pack("<BBbbHBBBHBB", 0, 0, 0, 21, 2950, self.hw.get(mac, 0x82), 0xFC if mac in self.starting else 0, 0, 0x17, 203, 0) + bytes(8)
        self.events.append((v2.CHECKIN, mac + bytes(4) + struct.pack("<bB", -55, 200) + bytes(4) + b"\0" +
                            (offer[8:16] if offer else bytes(8)) + bytes([kind]) + adr))
        if not offer:
            return
        ver, size = offer[8:16], struct.unpack_from("<I", offer, 16)[0]
        if kind == store_module.COMMAND_DATA:
            self.commands.append((v2.format_mac(mac), offer[21]))
        else:
            data = b""
            for block in range((size + 4095) // 4096):
                want = min(4096, size - block * 4096)
                parts = self.blocks.get((ver, block), {})
                part = self.kept.get((mac, ver, block)) or b"".join(parts[k] for k in sorted(parts))
                if len(part) != want:
                    if time.monotonic() - self.asked_at.get((mac, ver, block), -1) < 0.3:
                        return
                    self.asked_at[mac, ver, block] = time.monotonic()
                    self.events.append((v2.DATA_NEEDED, mac + ver + struct.pack("<IIH", block * 4096, want, 140)))
                    return
                self.kept[mac, ver, block] = part
                data += part
            self.got.append((v2.format_mac(mac), kind, data))
        del self.offers[mac]
        self.events.append((v2.XFER_COMPLETE, mac + ver))


def picture(colour="red", size=(296, 128)):
    img = Image.new("RGB", size, "white")
    img.paste(colour, (0, 0, size[0] // 2, size[1]))
    return img


class ServerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.radios = []
        await self.start()

    async def start(self, new_tags=1, **kwargs):
        def connect():
            self.radios.append(FakeSite(**kwargs))
            return self.radios[-1]

        self.store = store_module.Store(self.folder.name)
        if new_tags is not None:
            self.store.config["lock"] = new_tags
        self.service = radioservice.RadioService(self.store, connect, 203, retry_s=0.05)
        self.server = server.Server(self.store, self.service)
        self.runner = web.AppRunner(self.server.app())
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.host = "127.0.0.1:%d" % site._server.sockets[0].getsockname()[1]
        self.service.start()
        self.http = aiohttp.ClientSession()
        self.client = OEPLClient(self.host, session=self.http)

    async def halt(self):
        await self.client.disconnect()
        await self.http.close()
        await asyncio.to_thread(self.service.stop)
        await self.runner.cleanup()
        self.store.save()
        self.store.history.close()

    async def asyncTearDown(self):
        await self.halt()
        self.folder.cleanup()

    async def until(self, condition, seconds=8):
        end = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), end, "timed out")
            await asyncio.sleep(0.01)

    async def post(self, path, headers=None, **form):
        async with self.http.post(f"http://{self.host}/{path}", data=form, headers=headers) as r:
            return r.status, await r.text()

    async def test_integration_setup(self):
        """What the Home Assistant integration asks for when it starts."""
        info, config = await self.client.get_sysinfo(), await self.client.get_ap_config()
        self.assertEqual((info.alias, config.subghz_channel, config.has_sub_ghz), ("OpenEPaperLink", 203, True))
        self.assertRegex(await self.client.get_ap_mac(), r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$")
        self.store.add(A, "Kitchen")
        await self.until(lambda: self.store.tags[A].get("seen"))
        tag, = await self.client.get_tags()
        self.assertEqual((tag.mac, tag.alias, tag.battery_mv, tag.temperature, tag.rssi, tag.hw_type),
                         (A, "Kitchen", 2950, 21, -55, 0x82))
        kind = await self.client.get_tag_type(tag.hw_type)
        self.assertEqual((kind.width, kind.height), (296, 128))

    async def test_picture_from_home_assistant(self):
        self.store.add(A)
        updates = []
        self.client.on_tag_update(updates.append)
        await self.client.connect()
        await self.until(lambda: self.client.connected)
        kind = await self.client.get_tag_type(0x82)
        await self.client.tag(A).upload_image(picture(), tag_type=kind, wait=True, wait_timeout=8)
        mac, dtype, data = self.radios[0].got[0]
        expected = tagimage.encode(picture())
        self.assertEqual((mac, dtype, len(data)), (A, expected[0], len(expected[1])))
        wrong = sum((x ^ y).bit_count() for x, y in zip(data, expected[1]))
        self.assertLess(wrong, 300)  # it sends a JPEG, which blurs the edge between the colours a little
        self.assertTrue(updates)
        shown = (await self.client.get_image(A)).convert("RGB")
        self.assertEqual(shown.size, (296, 128))
        self.assertGreater(shown.getpixel((20, 64))[0], 200)
        self.assertLess(shown.getpixel((20, 64))[1], 60)
        self.assertGreater(min(shown.getpixel((250, 64))), 200)

    async def test_only_listed_tags_are_answered(self):
        self.store.add(A)
        await self.until(lambda: self.store.tags[A].get("seen"))
        self.assertEqual(self.radios[0].answered, {v2.parse_mac(A)})
        self.store.remove(A)
        await self.until(lambda: self.radios[0].allowed == [])

    async def test_commands(self):
        self.store.add(A)
        await self.client.send_tag_cmd(A, TagCommand.REBOOT)
        await self.until(lambda: self.radios[0].commands)
        self.assertEqual(self.radios[0].commands, [(A, 0)])
        await self.until(lambda: self.store.record(A)["pending"] == 0)
        self.assertEqual((await self.post("tag_cmd", mac=A, cmd="deepsleep"))[0], 400)
        self.assertEqual((await self.post("tag_cmd", mac=B, cmd="reboot"))[0], 400)

    async def test_picture_behind_a_command_and_newest_wins(self):
        self.store.add(A)
        self.store.command(A, "scan")
        for colour in ("black", "red", "black"):
            self.store.set_picture(A, self.png(picture(colour)))
        await self.until(lambda: self.store.record(A)["pending"] == 0)
        self.assertEqual(self.radios[0].got[-1][1:], tagimage.encode(picture("black")))

    @staticmethod
    def png(img):
        out = io.BytesIO()
        img.save(out, "PNG")
        return out.getvalue()

    async def test_radio_unplugged_and_back(self):
        self.store.add(A)
        await self.until(lambda: self.service.state["connected"])
        self.radios[0].dead = True
        await self.until(lambda: not self.service.state["connected"])
        self.assertIn("unplugged", self.service.state["error"])
        self.store.set_picture(A, self.png(picture()))
        await self.until(lambda: self.store.record(A)["pending"] == 0)
        self.assertGreaterEqual(len(self.radios), 2)

    async def test_radio_restart_is_noticed(self):
        self.store.add(A)
        await self.until(lambda: self.service.state["connected"])
        self.radios[0].uptime = 10 ** 6
        await self.until(lambda: self.service.state["uptime_s"] >= 1000, 5)
        self.radios[0].uptime = 0
        await self.until(lambda: len(self.radios) == 2, 5)

    async def test_restart_keeps_everything(self):
        self.store.add(A, "Kitchen")
        self.store.set_picture(A, self.png(picture()))
        await self.until(lambda: self.store.record(A)["pending"] == 0)
        before = self.store.record(A)
        await self.halt()
        self.assertEqual((self.radios[0].channel, self.radios[0].allowed), (0, []))  # switched off
        self.radios.clear()
        await self.start()
        after = self.store.record(A)
        self.assertEqual((after["alias"], after["hash"], after["pending"]), ("Kitchen", before["hash"], 0))
        await self.until(lambda: self.radios and self.radios[0].answered)
        await asyncio.sleep(0.2)
        self.assertEqual(self.radios[0].got, [])  # not sent a second time

    async def test_screen(self):
        self.assertEqual(self.server.config()["screen"], 0)
        await self.until(lambda: self.service.screen.found == "old firmware")
        await self.halt()
        self.radios.clear()
        await self.start(caps=0x4F | v2.CAP_SCREEN)
        await self.until(lambda: self.service.screen.found == "yes" and self.radios[0].shown)
        radio = self.radios[0]
        self.assertFalse(radio.shown[-1][1] & v2.SCREEN_ON)  # off until someone switches it on
        for key, value in (("screen", "2"), ("screen_from", "24:00"), ("screen_to", "7:00"), ("screen_layout", "-1")):
            self.assertEqual((await self.post("save_apcfg", **{key: value}))[0], 400)
        await self.post("save_apcfg", screen="1", screen_layout="2", screen_from="00:00", screen_to="23:59", screen_night="0",
                        screen_checkin="0", screen_light="2")
        await self.until(lambda: radio.shown[-1][1:] == (v2.SCREEN_ON | screen.VERTICAL, 0xCF))
        self.assertTrue(any(radio.shown[-1][0]))
        rows = radio.rows
        await self.post("add_tag", mac=A, alias="Kitchen")
        await self.until(lambda: radio.rows > rows)
        self.assertLessEqual(radio.rows - rows, 4)  # only what changed
        self.store.set_picture(A, self.png(picture()))
        await self.until(lambda: self.store.record(A)["updatecount"] == 1)
        self.assertEqual(self.service.screen.sending["part"], 1)
        await self.post("save_apcfg", screen_night="2", screen_to="00:00")
        self.service.screen.night = lambda now: True
        await self.until(lambda: not radio.shown[-1][1] & v2.SCREEN_ON)
        async with self.http.get(f"http://{self.host}/sysinfo") as r:
            self.assertEqual((await r.json())["screen"], "yes")

    async def test_holidays(self):
        config = {"timezone": "EST5EDT,M3.2.0,M11.1.0"}
        at = lambda text: datetime.datetime.fromisoformat(text + "-05:00").timestamp()
        for text, name in (("2026-12-23T23:59", ""), ("2026-12-24T00:00", "christmas_eve"), ("2026-12-25T00:00", "christmas"),
                           ("2026-12-25T23:59", "christmas"), ("2026-12-26T00:00", ""), ("2026-11-25T12:00", ""),
                           ("2026-12-31T12:00", "newyear_eve"), ("2027-01-01T12:00", "newyear"), ("2027-02-14T12:00", "valentine"),
                           ("2027-03-17T12:00", "patrick"), ("2027-07-04T12:00", "july"), ("2027-10-31T12:00", "halloween"),
                           ("2026-11-26T12:00", "thanks"), ("2027-11-25T12:00", "thanks"), ("2029-11-22T12:00", "thanks"),
                           ("2028-11-23T12:00", "thanks"), ("2027-11-18T12:00", ""), ("2027-03-28T12:00", "easter"), ("2027-03-27T12:00", "")):
            self.assertEqual(screen.holiday(config, at(text)), name, text)
        for day in ("2024-03-31", "2025-04-20", "2026-04-05", "2028-04-16", "2029-04-01", "2038-04-25"):
            self.assertEqual(str(screen.easter(int(day[:4]))), day)
        self.assertEqual(screen.holiday(config | {"holidays": 0}, at("2026-12-25T12:00")), "")
        self.assertEqual(screen.holiday(config | {"holiday_christmas": 0}, at("2026-12-25T12:00")), "")
        self.assertEqual(screen.holiday(config | {"holiday_christmas": 0}, at("2026-12-24T12:00")), "")
        self.assertEqual((await self.post("save_apcfg", holiday_easter="2"))[0], 400)
        self.assertEqual((await self.post("save_apcfg", holidays="2"))[0], 400)
        self.assertEqual((await self.post("save_apcfg", holidays="1", timezone=config["timezone"]))[0], 200)
        self.assertIn(self.server.sys()["holiday"].removesuffix("_eve"), ("", *screen.HOLIDAYS))
        for i in range(120):
            self.store.add(f"44670900000002{i:02X}", "A name that is far too long for it")
        drawn = screen.Screen(self.store)
        for tag in self.store.tags.values():
            tag["seen"] = at("2027-12-01T12:00")
        drawn.last, drawn.channel = f"{0x4467090000000200:016X}", 203
        self.store.tags[drawn.last] |= {"seen": at("2026-12-25T12:00"), "rssi": -100, "battery_mv": 3000}
        waits = list(self.store.tags)
        for layout, clock in (("0", "0"), ("2", "0"), ("0", "1"), ("2", "1")):
            await self.post("save_apcfg", screen_layout=layout, screen_clock=clock)
            for text in (f"{day}T{time}" for time in ("00:00", "23:59") for day in (
                    "2026-12-24", "2026-12-25", "2026-12-31", "2027-01-01", "2027-02-14", "2027-03-17", "2027-03-28", "2027-07-04", "2027-10-31", "2027-11-25")):
                for self.store.waiting in (lambda: [], lambda: waits):
                    for second in (0, 15, 30):  # each page
                        drawn.page(at(text) + second)
                    for part in (0, 0.5, 0.999, 1.0):
                        drawn.sending = {"mac": drawn.last, "blocks": 99, "block": 99, "part": part, "until": at(text) + 60}
                        drawn.page(at(text))
                    drawn.sending = None
            plain = {}
            for holidays in ("0", "1"):
                await self.post("save_apcfg", holidays=holidays)
                plain[holidays] = drawn.page(at("2026-12-25T12:00") + 15).wire(0)
            self.assertNotEqual(plain["0"], plain["1"])

    async def test_twelve_hour_clock(self):
        at = lambda text: datetime.datetime.fromisoformat("2026-11-04T" + text + "+00:00").timestamp()
        self.store.config |= {"timezone": "UTC0", "screen_from": "22:00", "screen_to": "07:00"}
        self.assertEqual((await self.post("save_apcfg", screen_clock="2"))[0], 400)
        drawn = screen.Screen(self.store)
        self.assertEqual(self.server.config()["screen_clock"], 1)  # unless someone chooses the other
        self.assertEqual(drawn._time(at("17:04")), "5:04 PM")
        self.assertEqual((await self.post("save_apcfg", screen_clock="0"))[0], 200)
        self.assertEqual(drawn._time(at("17:04")), "17:04")
        self.assertEqual((await self.post("save_apcfg", screen_clock="1"))[0], 200)
        for given, wanted in (("00:00", "12:00 AM"), ("09:05", "9:05 AM"), ("12:00", "12:00 PM"), ("17:04", "5:04 PM"), ("23:59", "11:59 PM")):
            self.assertEqual(drawn._time(at(given)), wanted)
        for given, night in (("21:59", False), ("22:00", True), ("06:59", True), ("07:00", False), ("10:30", False)):
            self.assertEqual(drawn.night(at(given)), night, given)  # night still goes by its own times

    async def test_screen_counts_the_tags_that_talk(self):
        now = 1_800_000_000
        self.store.tags = {f"44670900000003{i:02X}": {"name": "", "delivered": "", "rssi": -60, "hw": 0x82} for i in range(31)}
        tags = list(self.store.tags.values())
        for tag in tags[:17]:
            tag["seen"] = now - 60
        tags[16]["seen"] = now - screen.SILENT_S - 1
        self.store.config["holidays"] = 0
        drawn = screen.Screen(self.store)

        def shown(waiting=()):
            self.store.waiting = lambda *carriers: dict.fromkeys(waiting)
            with mock.patch.object(screen.Page, "text", autospec=True, return_value=0) as text:
                drawn.page(now + 60 - now % 60 + 15)
            return {str(call.args[3]) for call in text.call_args_list}
        self.assertLessEqual({"16", "tags", "1 quiet"}, shown())
        macs = list(self.store.tags)
        self.assertIn("2 waiting", shown([macs[0], macs[1], macs[16], macs[30]]))  # not the ones that cannot get it
        tags[16]["seen"] = now
        self.assertLessEqual({"17", "Up to date"}, shown())
        tags[0]["via"] = "24ghz"  # another radio's
        drawn.carriers = ("subghz",)
        self.assertIn("16", shown())
        drawn.carriers, drawn.channel = ("24ghz", "ble"), "25"
        self.assertLessEqual({"1", "tag", "CH 25"}, shown())

    async def test_new_tags_join_by_themselves(self):
        await self.halt()
        self.radios.clear()
        await self.start(new_tags=None)  # as installed
        await self.until(lambda: set(self.store.tags) == {A, B})
        self.assertEqual(self.server.config()["lock"], 0)
        self.assertIn(f"New tag found: {A}", [e["text"] for e in self.server.events])
        self.assertIn(A, json.loads((pathlib.Path(self.folder.name) / "tags.json").read_text()))
        self.assertEqual(self.store.record(A)["model"], tagimage.TYPES[0x82].name)
        await self.until(lambda: len(self.radios[0].allowed) == 2)
        self.store.set_picture(A, self.png(picture()))
        await self.until(lambda: self.store.record(A)["updatecount"] == 1)
        self.store.remove(A)  # still in reach, so it is found again, without its old picture
        await self.until(lambda: A in self.store.tags)
        self.assertEqual(self.store.record(A)["hash"], "0" * 32)

        async def choose(value):
            async with self.http.post(f"http://{self.host}/save_apcfg", data={"lock": value}) as r:
                return r.status
        self.assertEqual(await choose("7"), 400)
        self.assertEqual(await choose("1"), 200)
        await self.until(lambda: self.radios[0].lock == v2.LOCKED)
        self.store.remove(A)
        await asyncio.sleep(0.3)
        self.assertEqual(list(self.store.tags), [B])
        self.assertEqual(await choose("2"), 200)
        await self.until(lambda: self.radios[0].lock == v2.LEARNING)
        await asyncio.sleep(0.3)
        self.assertEqual(list(self.store.tags), [B])  # it has not started up
        self.radios[0].starting = (v2.parse_mac(A),)
        await self.until(lambda: A in self.store.tags)

    async def test_many_tags_more_than_the_radio_can_store(self):
        await self.halt()
        self.radios.clear()
        macs = [f"44670900000001{i:02X}" for i in range(60)]
        await self.start(tags=macs, cache_blocks=64)
        for i, mac in enumerate(macs):
            self.store.add(mac)
            img = picture()
            img.putpixel((i, 100), (0, 0, 0))
            img.putpixel((200, i), (0, 0, 0))
            self.store.set_picture(mac, self.png(img))
        await self.until(lambda: all(r["pending"] == 0 for r in self.store.records()), 25)
        self.assertEqual(len({g[0] for g in self.radios[0].got}), 60)
        self.assertEqual(len({g[2] for g in self.radios[0].got}), 60)

    async def test_every_tag_type(self):
        """A picture sent before the server knows the type is made again from the original once the tag has said it."""
        FakeSite.hw = {v2.parse_mac(f"44670900000000{hw:02X}"): hw for hw in tagimage.SUBGHZ_TYPES}
        self.addCleanup(setattr, FakeSite, "hw", {})
        await self.halt()
        self.radios.clear()
        await self.start(tags=[v2.format_mac(mac) for mac in FakeSite.hw], cache_blocks=20)  # less than one 7.4" picture
        original = Image.new("RGB", (1200, 700), "white")
        original.paste((0, 0, 0), (0, 0, 600, 350))
        for hw, kind in ((n, tagimage.TYPES[n]) for n in tagimage.SUBGHZ_TYPES):
            original.paste(kind.accent, (600, 350, 1200, 700))
            self.store.add(f"44670900000000{hw:02X}")
            self.store.set_picture(f"44670900000000{hw:02X}", self.png(original), dither=False)
        await self.until(lambda: all(r["model"] and not r["pending"] for r in self.store.records()), 25)
        got = {mac: (dtype, data) for mac, dtype, data in self.radios[0].got}  # the last one each tag took
        for hw, kind in ((n, tagimage.TYPES[n]) for n in tagimage.SUBGHZ_TYPES):
            mac = f"44670900000000{hw:02X}"
            with self.subTest(kind.name):
                record = self.store.record(mac)
                self.assertEqual((record["hwType"], record["model"], record["width"], record["height"]), (hw, kind.name, *kind.size))
                original.paste(kind.accent, (600, 350, 1200, 700))
                expected = Image.open(io.BytesIO(store_module.convert_picture(self.png(original), False, 0, False, kind)))
                self.assertEqual(got[mac], tagimage.encode(expected, kind))
                self.assertEqual(len(self.store.raw(mac)), kind.width * kind.height // 4)
                seen = await self.client.get_tag_type(hw)
                self.assertEqual((seen.width, seen.height), kind.size)

    async def test_other_radio_types_get_nothing(self):
        FakeSite.hw = {v2.parse_mac(A): 0xE0}
        self.addCleanup(setattr, FakeSite, "hw", {})
        self.store.add(A)
        await self.until(lambda: self.store.record(A)["model"] == "Type E0")
        self.assertFalse(self.store.record(A)["supported"])
        self.store.set_picture(A, self.png(picture()))
        await asyncio.sleep(0.3)
        self.assertEqual(self.radios[0].got, [])

    async def test_old_tag_list(self):
        old = [[{"mac": A, "alias": "<b>Kitchen</b>", "hwType": 0x82}], [{"mac": B, "alias": "Other", "hwType": 0xE0},
                                                                              {"mac": C, "alias": "Big", "hwType": 0x83}]]
        form = aiohttp.FormData()
        form.add_field("file", json.dumps(old).encode(), filename="tagDB.json")
        async with self.http.post(f"http://{self.host}/restore_db", data=form) as r:
            self.assertEqual((r.status, await r.text()), (200, "2 tag(s) added or updated, 1 skipped"))
        self.assertEqual(self.store.record(A)["alias"], "bKitchen/b")
        self.assertEqual(self.store.record(C)["width"], 400)
        async with self.http.get(f"http://{self.host}/backup_db") as r:
            self.assertEqual((await r.json(content_type=None))[0][0]["mac"], A)

    async def test_bad_input(self):
        self.assertEqual((await self.post("add_tag", mac="nonsense"))[0], 400)
        self.assertEqual((await self.post("save_apcfg", subghzchannel="99"))[0], 400)
        self.store.add(A)
        form = aiohttp.FormData({"mac": A})
        form.add_field("file", b"not a picture", filename="x.jpg")
        async with self.http.post(f"http://{self.host}/imgupload", data=form) as r:
            self.assertEqual(r.status, 400)
        async with self.http.get(f"http://{self.host}/../server.py") as r:
            self.assertEqual(r.status, 404)
        async with self.http.get(f"http://{self.host}/%2e%2e/server.py") as r:
            self.assertIn(r.status, (403, 404))

    async def test_other_websites_are_refused(self):
        self.assertEqual((await self.post("add_tag", {"Origin": "http://evil.example"}, mac=A))[0], 403)
        self.assertEqual((await self.post("add_tag", {"Host": "evil.example"}, mac=A))[0], 403)
        self.assertEqual((await self.post("add_tag", {"Origin": f"http://{self.host}"}, mac=A))[0], 200)

    async def test_settings(self):
        await self.client.set_ap_config_item("alias", "Homelab")
        self.assertEqual((await self.client.get_sysinfo()).alias, "Homelab")
        await self.until(lambda: self.service.state["connected"])
        self.assertEqual((await self.post("save_apcfg", subghzchannel="204"))[0], 200)
        await self.until(lambda: self.radios[0].channel == 204)

    async def get(self, path, **kw):
        async with self.http.get(f"http://{self.host}/{path}", **kw) as r:
            return r.status, await r.read()

    async def test_layout_choice(self):
        self.assertIn(b"modern.js", (await self.get(""))[1])
        self.assertIn(b"modern.js", (await self.get("", headers={"Cookie": "layout=modern"}))[1])
        classic = (await self.get("", headers={"Cookie": "layout=classic"}))[1]
        # each version has its own file addresses, so no browser shows an old page after an update
        modern, version = (await self.get(""))[1], (server.WWW.parent / "VERSION").read_text().strip().encode()
        for page, files in ((modern, (b"modern.js", b"modern.css")), (classic, (b"usb-server.js",))):
            for name in files:
                self.assertIn(name + b"?" + version + b'"', page if isinstance(page, bytes) else page.encode())
        self.assertIn(b"usb-server.js", classic)
        self.assertNotIn(b"modern.js", classic)

    async def test_picture_on_the_tag_stays_while_a_new_one_waits(self):
        self.store.add(A, "Kitchen")
        self.store.set_picture(A, self.png(picture("red")))
        await self.until(lambda: self.store.record(A)["pending"] == 0)
        first = (await self.get(f"shown/{A}.png"))[1]
        self.assertEqual(first, (await self.get(f"picture/{A}.png"))[1])
        self.radios[0].tags = []  # the tag is out of reach
        await asyncio.sleep(0.1)
        self.store.set_picture(A, self.png(picture("black")))
        self.store.command(A, "refresh")
        tag = self.store.record(A)
        self.assertEqual((tag["pending"], tag["hash"].startswith(tag["shown"])), (1, False))
        self.store.command(A, "clear")
        self.assertNotEqual(self.store.record(A)["shown"], self.store.record(A)["hash"][:16])
        self.assertEqual((await self.get(f"shown/{A}.png"))[1], first)
        self.assertNotEqual((await self.get(f"picture/{A}.png"))[1], first)
        self.assertEqual((await self.get(f"shown/{B}.png"))[0], 404)
        self.store.remove(A)
        self.assertEqual((await self.get(f"shown/{A}.png"))[0], 404)

    async def test_tag_list_from_before_rooms(self):
        """An installed server's data: no room, and nothing that says what the tag shows."""
        self.store.add(A, "Kitchen")
        self.store.set_picture(A, self.png(picture()))
        await self.until(lambda: self.store.record(A)["pending"] == 0)
        await self.halt()
        del self.store.tags[A]["shown"]
        self.store.save()
        self.store.shown_path(A).unlink()
        again = store_module.Store(self.store.folder)
        tag = again.record(A)
        self.assertEqual((tag["room"], tag["pending"], tag["shown"]), ("", 0, tag["hash"][:16]))
        self.assertTrue(again.shown_path(A).exists())
        again.history.close()
        await self.start()

    async def test_rooms(self):
        self.assertEqual((await self.post("add_tag", mac=A, alias="Fridge", room="<i>Kitchen"))[0], 200)
        self.assertEqual(self.store.record(A)["room"], "iKitchen")
        await self.post("save_cfg", mac=A, contentmode="0", alias="Fridge")  # the classic page sends no room
        self.assertEqual(self.store.record(A)["room"], "iKitchen")
        await self.post("save_cfg", mac=A, contentmode="0", alias="Fridge", room="Garage")
        saved = (await self.get("backup_db"))[1]
        self.store.remove(A)
        self.assertEqual(self.store.import_tags(saved), (1, 0))
        self.assertEqual(self.store.record(A)["room"], "Garage")

    async def test_activity(self):
        self.store.add(A, "Kitchen")
        self.store.set_picture(A, self.png(picture()))
        await self.until(lambda: self.store.record(A)["pending"] == 0)
        await asyncio.sleep(0.1)
        log = json.loads((await self.get("activity"))[1])
        texts = [e["text"] for e in log["events"]]
        for text in ("Kitchen was added", "Kitchen is showing its new picture"):
            self.assertIn(text, texts)
        self.assertTrue(log["checkins"])
        self.server.known[A]["lastseen"] = 1
        self.server._note_quiet()
        self.server._note_quiet()
        self.assertEqual([e["text"] for e in self.server.events].count("Kitchen has not checked in for an hour"), 1)
        await self.post("tag_cmd", mac=A, cmd="del")
        self.assertEqual(self.server.events[-1]["text"], "Kitchen was removed")

    async def test_history(self):
        self.store.add(A, "Kitchen")
        await self.until(lambda: self.store.record(A)["lastseen"])
        for days, step in ((1, 3600), (7, 3600), (30, 21600), (365, 86400)):
            status, text = await self.get(f"history/{A}?days={days}")
            report = json.loads(text)
            self.assertEqual((status, report["step"], (report["end"] - report["start"]) // step), (200, step, days * 86400 // step))
            self.assertEqual([(p["n"], p["rssi"], p["mv"]) for p in report["points"]], [(1, -55, 2950)])  # repeats count once
        self.assertEqual((await self.get(f"history/{A}?days=3"))[0], 400)
        self.assertEqual((await self.get(f"history/{B}"))[0], 400)
        await self.halt()
        await self.start()
        report = json.loads((await self.get(f"history/{A}?days=1"))[1])
        self.assertTrue(report["points"] and report["radio"])  # kept over a restart
        await self.post("tag_cmd", mac=A, cmd="del")
        self.store.add(A)
        self.store.history.hours.clear()
        self.assertEqual(self.store.history.db.execute("SELECT count(*) FROM hours").fetchone(), (0,))


class HistoryTest(unittest.TestCase):
    HOUR = 500_000

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.folder.name) / "history.db"
        self.history = history.History(self.path)

    def tearDown(self):
        self.history.close()
        self.folder.cleanup()

    def fill(self, first, count, radio=3600, tag=True):
        for hour in range(first, first + count):
            self.history.online(radio, hour * 3600 + 1800)
            for minute in range(0, 60, 20) if tag else ():
                self.history.checkin(A, -60 - minute, 2900, hour * 3600 + minute * 60)

    def report(self, days, hour):
        return self.history.report(A, days, 2400, hour * 3600 + 5)

    def test_hours(self):
        h = self.HOUR
        self.fill(h, 5)
        self.history.flush()
        self.fill(h + 5, 2, tag=False)  # out of reach
        self.fill(h + 7, 2, radio=600, tag=False)  # radio off most of the time
        self.history.checkin(A, -50, 1337, (h + 9) * 3600)
        self.history.checkin(A, -90, None, (h + 9) * 3600 + 3)  # asked again
        r = self.report(1, h + 9)
        self.assertEqual(r["points"][0], {"t": h * 3600, "n": 3, "rssi": -80, "min": -100, "max": -60, "mv": 2900})
        self.assertEqual(r["points"][-1], {"t": (h + 9) * 3600, "n": 1, "rssi": -50, "min": -90, "max": -50, "mv": None})
        self.assertEqual((r["heard"], r["possible"], len(r["points"])), (4, 6, 6))
        self.assertEqual(sum(p["n"] for p in self.report(30, h + 9)["points"]), 16)
        self.assertEqual(sum(p["n"] for p in self.report(365, h + 9)["points"]), 16)

    def test_split_hour_is_added_up(self):
        for part in range(3):
            self.history.checkin(A, -60 - part, 2900 - part, self.HOUR * 3600 + part * 60)
            self.history.flush()
        self.assertEqual(self.report(1, self.HOUR)["points"], [{"t": self.HOUR * 3600, "n": 3, "rssi": -61, "min": -62, "max": -60, "mv": 2898}])

    def test_forecast(self):
        f = history.forecast
        self.assertEqual(f([], 2400), {"state": "unknown"})
        self.assertEqual(f([(d, 2900) for d in range(5)], 2400), {"state": "learning", "days": 10})
        self.assertEqual(f([(d, 2900 + d % 2 * 10) for d in range(30)], 2400), {"state": "steady"})
        self.assertEqual(f([(d, 2900 - 5 * d) for d in range(41)], 2400), {"state": "falling", "days": 60})
        self.assertEqual(f([(0, 2390)], 2400), {"state": "low"})
        self.assertEqual(f([(d, 2500 - 5 * d) for d in range(20)] + [(20 + d, 3000) for d in range(3)], 2400)["state"], "learning")

    def test_damaged_or_unusable_file(self):
        self.history.close()
        self.path.write_bytes(b"not a database" * 100)
        self.history = history.History(self.path)
        self.fill(self.HOUR, 1)
        self.assertEqual(len(self.report(1, self.HOUR)["points"]), 1)
        self.assertTrue(self.path.with_suffix(".damaged").exists())
        broken = history.History(pathlib.Path(self.folder.name) / "missing" / "history.db")
        broken.checkin(A, -60)
        broken.online(60)
        broken.forget(A)
        self.assertEqual(broken.report(A, 7, 2400)["points"], [])


if __name__ == "__main__":
    unittest.main()

"""The hub's touchscreen, simulated: a radio that puts the areas it gets on a panel of its own, and is touched.
It follows the firmware's source, not real parts: nobody has built one yet. python3 -m unittest test_hub"""

import asyncio
import logging
import struct
import tempfile
import time
import unittest
import zlib
from unittest import mock

from PIL import Image

import hub
import radioservice
import screen
import server
import store as store_module
import tagimage
import v2link as v2
from test_server import A, B, FakeSite, picture

logging.disable(logging.CRITICAL)


class FakeHub(FakeSite):
    def __init__(self, tags=(A, B), present=True, lux=0xFFFF, temperature=-0x8000, humidity=0, busy_every=0, hold=True, stats=False):
        super().__init__(tags, caps=0x4F | v2.CAP_HUB | (v2.CAP_HUB_HOLD if hold else 0) | (v2.CAP_HUB_STATS if stats else 0))
        self.us, self.idle = 2 ** 32 - 3_000_000, [0, 2 ** 32 - 1_000_000]  # they start over at 0 during the test
        self.hidden, self.shows = {}, 0
        self.present, self.sensors, self.busy_every = present, (lux, temperature, humidity), busy_every
        self.epoch, self.areas, self.draws, self.bytes = 1, 0, 0, 0
        self.packed = bytearray(8192)
        self.panel = bytearray(b"\xf8\x1f" * 480 * 320)  # pink where nothing was drawn
        self.sets, self.beeps = [], []

    def handle(self, ftype, seq, flags, payload):
        if flags & v2.FLAG_RESPONSE or not v2.HUB_INFO <= ftype <= v2.HUB_STATS:
            return super().handle(ftype, seq, flags, payload)
        if seq != self.last_seq:
            kind, reply = v2.ACK, b""
            if ftype == v2.HUB_INFO:
                reply = struct.pack("<BBHhBBBH", self.present, self.epoch, *self.sensors, 0, self.areas & 255, 0)
            elif ftype == v2.HUB_STATS:
                assert self.caps & v2.CAP_HUB_STATS
                reply = struct.pack("<8I4H", self.us, *self.idle, 300 * 1024, 60 * 1024, 48 * 1024, 2 ** 21, 2 ** 21 - 307200, 100, 40, 3000, 900)
                self.us = (self.us + 2_000_000) % 2 ** 32
                self.idle = [(i + n) % 2 ** 32 for i, n in zip(self.idle, (1_900_000, 1_000_000))]
            elif ftype == v2.HUB_DATA:
                at = struct.unpack_from("<H", payload)[0]
                assert at + len(payload) - 2 <= 8192 and len(payload) <= 242
                self.packed[at:at + len(payload) - 2] = payload[2:]
            elif ftype == v2.HUB_DRAW:
                self.draws += 1
                if self.busy_every and self.draws % self.busy_every == 0:
                    kind, reply = v2.NAK, b"\6"
                else:
                    self.put(*struct.unpack("<HHHHH", payload))
            elif ftype == v2.HUB_SET:
                self.sets.append((payload[0], payload[1], tuple(payload[2:5])))
            else:
                self.beeps.append([struct.unpack_from("<HH", payload, i) for i in range(0, len(payload), 4)])
            self.last_seq, self.last_reply = seq, v2.build_frame(kind, seq, v2.FLAG_RESPONSE, reply)
        self.out += self.last_reply

    def put(self, x, y, w, h, size):
        hold, size = size & 0x8000, size & 0x7FFF
        assert not hold or self.caps & v2.CAP_HUB_HOLD
        assert w and h and x + w <= 480 and y + h <= 320 and w * h <= v2.HUB_BAND
        pixels = zlib.decompress(bytes(self.packed[:size]))
        assert len(pixels) == w * h * 2
        for row in range(h):
            at = ((y + row) * 480 + x) * 2
            self.hidden[at] = pixels[row * w * 2:(row + 1) * w * 2]
        if not hold:
            for at, line in self.hidden.items():
                self.panel[at:at + len(line)] = line
            self.hidden, self.shows = {}, self.shows + 1
        self.areas += 1
        self.bytes += size

    def finger(self, down, x, y):
        self.events.append((v2.HUB_TOUCH, struct.pack("<BHH", down, x, y)))

    def tap(self, x, y):
        self.finger(1, x, y)
        self.finger(0, x + 2, y - 1)


class HubTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        by_day = mock.patch.object(screen.Screen, "night", return_value=False)  # whenever the test runs
        by_day.start()
        self.addCleanup(by_day.stop)

    async def start(self, config=None, tags=(A, B), prepare=lambda store: None, **kwargs):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.site = FakeHub(tags, **kwargs)
        self.store = store_module.Store(self.folder.name)
        self.store.config.update(config or {})
        for mac, name in ((A, "Fridge"), (B, "Freezer")):
            self.store.add(mac, name)
        prepare(self.store)
        self.service = radioservice.RadioService(self.store, lambda: self.site, 203, retry_s=0.05)
        self.hub = self.service.hub
        self.server = server.Server(self.store, self.service)
        self.service.start()
        self.addCleanup(self.store.history.close)
        self.addCleanup(self.service.stop)
        await self.until(lambda: self.hub.found and (self.hub.found == "no" or self.is_shown()))

    async def until(self, condition, seconds=8):
        end = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), end, "nothing happened")
            await asyncio.sleep(0.01)

    def is_shown(self):
        frame = self.hub.frame
        return bool(frame and not self.hub.todo and bytes(self.site.panel) == hub.rgb565(frame))

    async def tap(self, action, arg=None, page=None):
        """Touches the middle of a button, and waits for the page after it."""
        button = next(b for b in self.hub.buttons if b.action == action and arg in (None, b.arg))
        x0, y0, x1, y1 = button.box
        self.site.tap((x0 + x1) // 2, (y0 + y1) // 2)
        if page:
            await self.until(lambda: self.hub.model and self.hub.model[0][0] == page and self.is_shown())

    async def test_pages(self):
        await self.start({"hub_sound": hub.SOUND_ALL}, lux=300, temperature=2240, humidity=41)
        self.assertEqual(self.server.hub_info(), {"found": True, "extras": True, "temperature": 22.4, "humidity": 41, "lux": 300})
        self.assertEqual(self.hub.model[0][0], "home")
        await self.tap("go", "tags", "tags")
        self.assertEqual([r[1] for r in self.hub.model[0][2]], ["Freezer", "Fridge"])
        await self.tap("tag", A, "tag")
        self.assertIn([(2600, 12)], self.site.beeps)
        await self.tap("back", page="tags")
        await self.tap("back", page="home")
        await self.tap("go", "activity", "activity")
        self.site.finger(1, 100, 160)  # a swipe to the right goes back as well
        self.site.finger(0, 300, 170)
        await self.until(lambda: self.hub.page == "home")
        await self.tap("go", "settings", "settings")
        await self.tap("set", "hub_light 0")
        await self.until(lambda: self.store.config.get("hub_light") == 0 and self.site.sets[-1][1] == 90)

    async def test_only_changes_are_sent(self):
        await self.start(tags=())
        self.assertLess(self.site.bytes, 40000)
        await asyncio.sleep(0.6)
        areas, size = self.site.areas, self.site.bytes
        self.assertEqual(areas, 20)
        self.service.screen.sending = {"mac": A, "part": 0.5, "blocks": 2, "block": 1, "until": time.time() + 9}
        await self.until(lambda: self.site.areas > areas and self.is_shown())
        self.assertLessEqual(self.site.areas - areas, 3)
        self.assertLess(self.site.bytes - size, 6000)
        self.assertEqual(self.site.sets[-1][::2], (v2.HUB_PULSE, (0, 40, 120)))

    async def test_what_a_touch_does_to_a_tag(self):
        def with_picture(store):
            store.tags[A]["hw"] = tagimage.DEFAULT
            import io
            data = io.BytesIO()
            picture().save(data, "PNG")
            store.set_picture(A, data.getvalue())

        await self.start(prepare=with_picture)
        await self.until(lambda: self.store.tags[A].get("updates") == 1)
        await self.until(lambda: self.hub.model[0][0] == "home" and self.hub.model[0][6] and self.is_shown())
        await self.tap("tag", A, "tag")
        await self.tap("refresh")
        await self.until(lambda: self.store.tags[A]["updates"] == 2)
        await self.until(self.is_shown)
        await self.tap("reboot")
        await self.until(lambda: self.hub.sure[0] == "reboot")
        self.assertEqual(self.site.commands, [])
        await self.until(self.is_shown)
        await self.tap("reboot")
        await self.until(lambda: self.site.commands == [(A, 0)])
        await self.tap("mute")
        await self.until(lambda: self.store.tags[A].get("hub_mute") == 1)

    async def test_tags_are_served_while_it_draws(self):
        await self.start(busy_every=3)
        self.service.hub.epoch = -5  # everything again
        self.service.hub.next_info = 0
        before, end, longest, last = self.site.answered, time.monotonic() + 1.5, 0, time.monotonic()
        count = self.store.tags[A]["seen"]
        with mock.patch.object(self.service.store, "seen", side_effect=self.store.seen) as seen:
            while time.monotonic() < end:
                calls = seen.call_count
                await asyncio.sleep(0.01)
                if seen.call_count > calls:
                    longest, last = max(longest, time.monotonic() - last), time.monotonic()
        self.assertTrue(before and count)
        self.assertGreater(seen.call_count, 20)
        self.assertLess(longest, 0.4)
        await self.until(self.is_shown)

    async def test_alerts(self):
        def before(store):
            store.tags[B].update(seen=int(time.time()) - 9000, battery_mv=2900)  # has long been quiet: no alarm for it

        await self.start({"timezone": "UTC0"}, tags=(), prepare=before)
        self.assertEqual((self.hub.model[0][0], self.hub.alerts), ("home", []))
        self.assertEqual(self.site.sets[-1][2], (90, 34, 0))
        with self.store.lock:
            self.store.tags[A].update(seen=int(time.time()) - 3700, battery_mv=2900)
        await self.until(lambda: self.hub.model[0][0] == "alert" and self.is_shown())
        self.assertEqual(self.site.beeps[-1], hub.CHIME)
        await self.until(lambda: self.site.sets[-1][::2] == (v2.HUB_PULSE, (120, 0, 0)))
        await self.tap("open", A, "tag")
        with self.store.lock:
            self.store.tags[A].update(seen=int(time.time()))
        await self.until(lambda: A not in self.hub.quiet)
        with self.store.lock:
            self.store.tags[A]["battery_mv"] = 2300
        await self.until(lambda: self.hub.alerts == [(A, "low")])
        with self.store.lock:
            self.store.tags[A]["battery_mv"] = 2420  # hardly better, so it stays on the list without another alarm
        await self.tap_when_shown("dismiss")
        await self.until(lambda: not self.hub.alerts)
        await asyncio.sleep(0.6)
        self.assertEqual((self.hub.alerts, self.hub.low), ([], {A}))

    async def tap_when_shown(self, action):
        await self.until(lambda: any(b.action == action for b in self.hub.buttons) and self.is_shown())
        await self.tap(action)

    async def test_night(self):
        with mock.patch.object(screen.Screen, "night", return_value=True):
            await self.start({"hub_night": screen.DARK}, tags=())
            self.assertEqual(self.site.sets[-1], (0, 0, (0, 0, 0)))
            with self.store.lock:
                self.store.tags[A].update(seen=int(time.time()) - 3700)
            await self.until(lambda: self.hub.model[0][0] == "alert")
            self.assertEqual(self.site.beeps, [])  # nobody is woken
            self.hub.alerts = []
            await self.until(lambda: self.hub.model[0][0] == "home" and self.is_shown())
            await self.tap("go", "tags")  # the first touch only wakes it
            await self.until(lambda: self.site.sets[-1][1] == 255)
            self.assertEqual(self.hub.page, "home")
            await self.until(self.is_shown)
            await self.tap("go", "tags", "tags")

    async def test_picture_lost_and_turned(self):
        await self.start({"hub_touch": 3}, tags=())
        self.site.panel[:] = bytes(len(self.site.panel))
        self.site.epoch += 1
        await self.until(self.is_shown)
        x0, y0, x1, y1 = next(b.box for b in self.hub.buttons if b.arg == "settings")
        self.site.tap(479 - (x0 + x1) // 2, 319 - (y0 + y1) // 2)
        await self.until(lambda: self.hub.page == "settings")
        self.store.save_config({"hub_flip": 1})
        await self.until(lambda: self.site.sets[-1][0] & v2.HUB_FLIP)
        self.store.save_config({"hub": 0})
        await self.until(lambda: self.site.sets[-1][1:] == (0, (0, 0, 0)))

    async def test_page_comes_at_once(self):
        await self.start(tags=())
        await asyncio.sleep(0.6)
        shows, areas = self.site.shows, self.site.areas
        await self.tap("go", "tags", "tags")
        self.assertGreater(self.site.areas - areas, 10)
        self.assertLessEqual(self.site.shows - shows, 2)  # the button and the page
        # part of a page has gone out when it is not needed any more
        self.hub.held = (0, 0, 480, 16)
        shows = self.site.shows
        await self.until(lambda: self.site.shows > shows and self.is_shown())
        self.assertIsNone(self.hub.held)

    async def test_radio_that_shows_each_area(self):
        await self.start(tags=(), hold=False)
        await self.tap("go", "settings", "settings")
        self.assertEqual(self.site.shows, self.site.areas)

    async def test_scroll_bar(self):
        def many(store):
            for i in range(15):
                store.add(f"44670900000001{i:02X}", f"Shelf {i:02}")

        await self.start(tags=(), prepare=many)
        await self.tap("go", "activity", "activity")
        self.assertNotIn("scroll", [b.action for b in self.hub.buttons])  # all of it fits
        await self.tap("back", page="home")
        await self.tap("go", "tags", "tags")
        for start, end, at in ((60, 315, 3), (300, 45, 0), (150, 150, 1), (310, 312, 3), (60, 0, 0)):  # dragged or tapped
            self.site.finger(1, 472, start)
            self.site.finger(0, 470, end)
            await self.until(lambda: not self.site.events and self.hub.at == at and self.hub.model[0][3] == at and self.is_shown())
            self.assertEqual(self.hub.page, "tags")
        self.site.finger(1, 200, 250)  # a swipe goes the other way
        self.site.finger(0, 200, 100)
        await self.until(lambda: self.hub.at == 1)

    async def test_debug_page(self):
        with mock.patch.object(hub, "INFO_S", 0.05):
            await self.start(tags=(), stats=True)
            await self.tap("go", "settings", "settings")
            await self.tap("go", "debug", "debug")
            await self.until(lambda: len(self.hub.load) == hub.LOAD)
            self.assertEqual(set(self.hub.load), {(5, 50)})
            self.hub.touched = time.monotonic() - 999  # it stays, to be watched
            await asyncio.sleep(0.6)
            self.assertEqual(self.hub.page, "debug")
            await self.until(self.is_shown)
            await self.tap("back", page="settings")
            await self.tap("back", page="home")

    async def test_no_debug_page_without_numbers(self):
        await self.start(tags=())
        await self.tap("go", "settings", "settings")
        self.assertNotIn("debug", [b.arg for b in self.hub.buttons])

    async def test_without_a_touchscreen(self):
        await self.start(present=False)
        await asyncio.sleep(0.5)
        self.assertEqual((self.site.areas, self.site.sets, self.server.hub_info()["found"]), (0, [], False))

    async def test_board_without_light_bar_and_buzzer(self):
        def firmware(service, _radio):
            service.firmware, service.firmware_number = "44-sc01", 44
            return 0

        with mock.patch.object(radioservice.RadioService, "_firmware", firmware):
            await self.start(tags=())
        self.assertIs(self.server.hub_info()["extras"], False)
        await self.tap("go", "settings", "settings")
        self.assertEqual({b.arg.split()[0] for b in self.hub.buttons if b.action == "set"}, {"hub_light", "hub_night", "hub_flip", "hub_alerts"})
        await self.tap("set", "hub_flip 1")
        await self.until(lambda: self.site.sets[-1][0] & v2.HUB_FLIP)
        number, image = server.newest_firmware("44-sc01")
        self.assertEqual((number >= 44, image[:1]), (True, b"\xe9"))

    async def test_long_lists_and_names(self):
        def many(store):
            for i in range(23):
                store.tags[f"44670900000001{i:02X}"] = {"name": "W" * 60 if i % 2 else "", "delivered": "", "seen": int(time.time()), "rssi": -50}
        await self.start(tags=(), prepare=many)
        await self.tap("go", "tags", "tags")
        for _ in range(4):
            at = self.hub.at
            self.site.finger(1, 200, 250)
            self.site.finger(0, 210, 100)
            await self.until(lambda: self.hub.at == at + 1 and self.is_shown())
        self.site.finger(1, 200, 250)
        self.site.finger(0, 210, 100)
        await asyncio.sleep(0.4)
        self.assertEqual((self.hub.at, len(self.hub.model[0][2])), (4, 5))
        await self.tap("next")
        await self.until(lambda: self.hub.at == 0 and self.is_shown())


class TryScreen(unittest.TestCase):
    def test_pages_without_a_radio(self):
        import try_screen
        site = FakeHub(())
        with tempfile.TemporaryDirectory() as folder:
            h = try_screen.example(folder)
            radio = v2.Radio(site)
            radio.connect()
            end = time.monotonic() + 8
            shown = lambda: h.frame and not h.todo and bytes(site.panel) == hub.rgb565(h.frame)
            with mock.patch("builtins.print"):
                try_screen.show(radio, h, lambda: time.monotonic() < end and not shown())
                self.assertTrue(shown())
                self.assertEqual((h.model[0][2:4], site.sets[-1][0] & v2.HUB_NO_RADIO), ((16, 1), v2.HUB_NO_RADIO))
            h.store.history.close()


class Drawing(unittest.TestCase):
    def test_colors(self):
        img = Image.new("RGB", (3, 1))
        for x, c in enumerate(((255, 0, 0), (0, 255, 0), (8, 4, 8))):
            img.putpixel((x, 0), c)
        self.assertEqual(hub.rgb565(img).hex(), "f80007e00821")

    def test_settings(self):
        self.assertEqual(hub.clean_setting("hub_light", "2"), 2)
        for key, value in (("hub_light", "3"), ("hub", "-1"), ("hub_offset", "21"), ("hub_flip", "x")):
            with self.assertRaises(ValueError):
                hub.clean_setting(key, value)

    def test_every_holiday_fits(self):
        with tempfile.TemporaryDirectory() as folder:
            store = store_module.Store(folder)
            small = screen.Screen(store)
            h = hub.Hub(store, small)
            h.quiet = set()
            for day in list(screen.HOLIDAYS) + [k + "_eve" for k, v in screen.HOLIDAYS.items() if "eve" in v]:
                with mock.patch.object(screen, "holiday", return_value=day):
                    h.draw(time.time())
                self.assertEqual(h.model[0][-1], day)
            store.history.close()


if __name__ == "__main__":
    unittest.main()

"""The hub's color touchscreen (480 x 320, optional; see the folder hub): draws its pages, sends the areas that
changed, and does what a touch asks for. Also its light bar, buzzer and sensors. A WT32-SC01 Plus (see the folder
hub-sc01) has the same screen without those, and is the only one tried on real parts."""

from __future__ import annotations

import collections
import functools
import logging
import pathlib
import time
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageDraw, ImageFont

import screen
import v2link as v2

log = logging.getLogger("hub")
WIDTH, HEIGHT, BAND = 480, 320, 16
CELSIUS, FAHRENHEIT = 0, 1
SOUND_OFF, SOUND_ALERTS, SOUND_ALL = range(3)
DEFAULTS = {"hub": 1, "hub_flip": 0, "hub_touch": 0, "hub_light": 2, "hub_auto": 1, "hub_night": screen.DIM, "hub_sound": SOUND_ALL,
            "hub_lights": 1, "hub_alerts": 1, "hub_unit": FAHRENHEIT, "hub_offset": 0}
CHOICES = {"hub": 2, "hub_flip": 2, "hub_touch": 4, "hub_light": 3, "hub_auto": 2, "hub_night": 3, "hub_sound": 3,
           "hub_lights": 2, "hub_alerts": 2, "hub_unit": 2, "hub_offset": 21}  # the last in steps of 0.5 °C
BACKLIGHT = [90, 160, 255]
NIGHT_BACKLIGHT = 24
AWAKE_S = 30  # after a touch at night
HOME_AFTER_S = 60  # back to the first page
CONFIRM_S = 4
INFO_S = 2
FRAME_S = 0.25
DRAW_S = 0.025  # for areas in a row, before it looks after the tags again
ROWS = 5  # in a list
SWIPE = 40
LOAD = 60  # measurements in the debug page's graphs, one every INFO_S

BACK, BAR, CARD, LINE = "#151817", "#0c0f0d", "#262a28", "#333835"
INK, SOFT = "#f1f2ef", "#b3b7b2"
GREEN, AMBER, ORANGE, RED = "#4fd37e", "#ffb45e", "#e8792b", "#a8120c"
CLICK = [(2600, 12)]
CHIME = [(880, 110), (0, 40), (1175, 110), (0, 40), (880, 180)]


def clean_setting(key: str, value: str) -> int:
    number = int(value)
    if not 0 <= number < CHOICES[key]:
        raise ValueError("no such setting for the hub")
    return number


@functools.lru_cache
def font(size: int):
    try:
        return ImageFont.truetype(str(pathlib.Path(__file__).with_name("www") / "fonts" / "Signika-SemiBold.ttf"), size)
    except OSError:
        return ImageFont.load_default(size)


def fit(text: str, size: int, width: int) -> str:
    if font(size).getlength(text) <= width:
        return text
    while text and font(size).getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


def ago(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 2:
        return "now"
    if minutes < 60:
        return f"{minutes} min ago"
    return f"{minutes // 60} h ago" if minutes < 48 * 60 else f"{minutes // 1440} days ago"


HIGH, HIGH2 = [i & 0xF8 for i in range(256)], [i >> 5 for i in range(256)]
LOW, LOW2 = [(i & 0x1C) << 3 for i in range(256)], [i >> 3 for i in range(256)]


def rgb565(img: Image.Image) -> bytes:
    """2 bytes a pixel, the high one first."""
    r, g, b = img.split()
    return Image.merge("LA", (ImageChops.add(r.point(HIGH), g.point(HIGH2)), ImageChops.add(g.point(LOW), b.point(LOW2)))).tobytes()


@dataclass(frozen=True)
class Button:
    box: tuple[int, int, int, int]
    action: str
    arg: str = ""


class Canvas:
    def __init__(self, pressed: Button | None):
        self.image = Image.new("RGB", (WIDTH, HEIGHT), BACK)
        self.draw = ImageDraw.Draw(self.image)
        self.buttons: list[Button] = []
        self.pressed = pressed

    def text(self, x: int, y: int, text: str, size: int, color: str = INK, side: str = "l", width: int = 0) -> float:
        """y is the middle of capital letters. Returns where it ends."""
        text = fit(text, size, width) if width else text
        # placed on the line below the letters, or a g would move the word up
        self.draw.text((x, y + round(size * 0.35)), text, fill=color, font=font(size), anchor=side + "s")
        return x + font(size).getlength(text)

    def button(self, box, label: str, action: str, arg: str = "", color: str = CARD, ink: str = INK, size: int = 21) -> None:
        button = Button(tuple(box), action, arg)
        self.buttons.append(button)
        if button == self.pressed:
            color, ink = INK, BACK
        self.draw.rounded_rectangle(box, 9, fill=color)
        self.text((box[0] + box[2]) // 2, (box[1] + box[3]) // 2, label, size, ink, "m", box[2] - box[0] - 12)

    def area(self, box, action: str, arg: str = "") -> bool:
        """Something to touch without a look of its own. True while it is touched."""
        button = Button(tuple(box), action, arg)
        self.buttons.append(button)
        return button == self.pressed

    def signal(self, x: int, y: int, rssi: int) -> None:
        """rssi 0 = gone quiet"""
        level = 0 if not rssi else 4 if rssi >= -60 else 3 if rssi >= -70 else 2 if rssi >= -80 else 1
        for i in range(4):
            self.draw.rectangle((x + 7 * i, y + 9 - 5 - 4 * i, x + 7 * i + 4, y + 9), fill=GREEN if i < level else "#4a504c")

    def back(self, x: int, y: int) -> None:
        self.draw.line((x + 7, y - 8, x, y, x + 7, y + 8), fill=INK, width=3, joint="curve")


class Hub:
    """The radio's thread is the only one that uses it, apart from `found`, `lux`, `temperature` and `humidity`."""

    def __init__(self, store, small: screen.Screen, clock=time.time):
        self.store, self.small, self.clock = store, small, clock
        self.events = lambda: []  # the server's list of what happened
        self.found = ""  # for the settings page: "yes" or "no", or empty without a radio that can have one
        self.extras = True  # a light bar and a buzzer can be there, which a WT32-SC01 Plus has no pins for
        self.without_radio = False  # only try_screen.py: shows the pages although the CC1101 is missing
        self.lux: int | None = None
        self.temperature: float | None = None  # in degrees Celsius, corrected
        self.humidity: int | None = None
        self.quiet: set[str] | None = None  # known at the start, so without an alert
        self.low: set[str] = set()
        self.alerts: list[tuple[str, str]] = []
        self.thumbs: dict[str, tuple] = {}
        self.restart()

    def restart(self) -> None:
        """A radio that just connected shows nothing of ours."""
        self.found = ""
        self.stats: v2.HubStats | None = None  # how busy the radio is, if it can tell
        self.load: collections.deque[tuple[int, int]] = collections.deque(maxlen=LOAD)
        self.sent: Image.Image | None = None  # what is on the panel
        self.frame: Image.Image | None = None  # what is to be there
        self.todo: list[tuple[int, int, int, int]] = []
        self.held: tuple[int, int, int, int] | None = None  # sent, but to be shown with the next one
        self.model = None
        self.buttons: list[Button] = []
        self.set: tuple | None = None
        self.epoch = -1
        self.next = self.next_info = 0.0
        self.pressed: Button | None = None
        self.start: tuple[int, int] | None = None
        self.go("home")
        self.touched = 0.0
        self.bright = None

    def setting(self, key: str):
        return self.store.config.get(key, DEFAULTS[key])

    def go(self, page: str, arg: str = "", at: int = 0) -> None:
        self.page, self.arg, self.at = page, arg, at
        self.sure = ("", 0.0)  # a button that asks once more, and until when
        self.done = ("", 0.0)  # one that has just worked

    # --- what goes on --------------------------------------------------------------------------

    def _watch(self, now: float) -> None:
        """Finds the tags that have just gone quiet or low on battery."""
        tags = self.store.tags
        quiet = {m for m, t in tags.items() if t.get("seen") and now - t["seen"] > screen.SILENT_S}
        limit = self.store.config.get("lowbatt", 2400)
        low = {m for m, t in tags.items() if 0 < t.get("battery_mv", 0) < limit}
        # a little more than the limit is needed to count as good again, or it would tell of it time after time
        low |= {m for m in self.low if 0 < tags.get(m, {}).get("battery_mv", 0) < limit + 50}
        if self.quiet is None:
            self.quiet, self.low = quiet, low
            return
        new = [(m, "quiet") for m in sorted(quiet - self.quiet)] + [(m, "low") for m in sorted(low - self.low)]
        self.quiet, self.low = quiet, low
        self.alerts = [(m, kind) for m, kind in self.alerts if m in (quiet if kind == "quiet" else low)]
        for mac, kind in new:
            if self.setting("hub_alerts") and not tags[mac].get("hub_mute"):
                self.alerts.append((mac, kind))
                self.chime = True

    chime = False

    def _look_again(self) -> list[str]:
        """The tags that make the light bar orange."""
        return [m for m in {*(self.quiet or ()), *self.low} if m in self.store.tags and not self.store.tags[m].get("hub_mute")]

    def _dark(self, now: float) -> int:
        return self.setting("hub_night") if self.small.night(now) else screen.SAME

    def _backlight(self, now: float) -> int:
        if not self.setting("hub"):
            return 0
        full, night = BACKLIGHT[self.setting("hub_light")], self._dark(now)
        if night and time.monotonic() - self.touched > AWAKE_S:
            return 0 if night == screen.DARK else NIGHT_BACKLIGHT
        if not self.setting("hub_auto") or self.lux is None:
            self.bright = None
            return full
        # from 1 lux (a dark room) to 200 (a lit one). It only follows clear changes, or it would flicker
        want = max(NIGHT_BACKLIGHT, min(full, round(full * (0.2 + 0.8 * min(1, self.lux / 200)))))
        if self.bright is None or abs(want - self.bright) > 25 or want == full:
            self.bright = min(want, full)
        return self.bright

    def _lights(self, now: float) -> tuple[int, tuple[int, int, int]]:
        if not self.setting("hub_lights") or not self.setting("hub"):
            return 0, (0, 0, 0)
        flags, color = 0, (0, 60, 14)
        if self.alerts:
            flags, color = v2.HUB_PULSE, (120, 0, 0)
        elif self.small.sending:
            flags, color = v2.HUB_PULSE, (0, 40, 120)
        elif self._look_again():
            color = (90, 34, 0)
        if self._dark(now):
            if self._dark(now) == screen.DARK:
                return 0, (0, 0, 0)
            color = tuple(-(-c // 10) for c in color)
        return flags, color

    # --- pages ---------------------------------------------------------------------------------

    def _tags(self) -> list[str]:
        """The quiet ones first, then by name."""
        tags = self.store.tags
        return sorted(tags, key=lambda m: (m not in (self.quiet or ()), not tags[m].get("seen"), not tags[m]["name"], tags[m]["name"].lower(), m))

    def _title(self, mac: str) -> str:
        return self.store.tags[mac]["name"] or mac[-8:]

    def _version(self, mac: str) -> str:
        """Of the picture that the tag shows, or of the one it is to get."""
        tag, picture = self.store.tags[mac], self.store.pictures.get(mac)
        return "s" + tag["shown"] if tag.get("shown") else "p" + picture.version.hex() if picture else ""

    def _thumb(self, mac: str, version: str, width: int, height: int) -> Image.Image | None:
        """The tag's picture in this size."""
        key = f"{mac}{width}"
        if key not in self.thumbs or self.thumbs[key][0] != version:
            img = None
            if version:
                try:
                    path = (self.store.shown_path if version[0] == "s" else self.store.image_path)(mac)
                    with Image.open(path) as file:
                        img = file.convert("RGB")
                    img.thumbnail((width, height), Image.Resampling.LANCZOS)
                except (OSError, SyntaxError, ValueError):
                    img = None
            if len(self.thumbs) > 50:
                self.thumbs.clear()
            self.thumbs[key] = version, img
        return self.thumbs[key][1]

    def _indoor(self) -> str:
        if self.temperature is None:
            return ""
        return f"{self.temperature * 1.8 + 32:.0f} °F" if self.setting("hub_unit") else f"{self.temperature:.1f} °C"

    def _model(self, now: float) -> tuple:
        """Everything the page depends on, so it is only drawn when that changes."""
        tags, small = self.store.tags, self.small
        if self.page == "tag" and self.arg not in tags:
            self.go("tags")
        clock = small._time(now)
        if self.alerts:
            mac, kind = self.alerts[0]
            tag = tags[mac]
            return ("alert", mac, kind, self._title(mac), small._time(tag["seen"]), ago(now - tag["seen"]),
                    tag.get("battery_mv", 0), len(self.alerts), clock)
        s = small.sending
        sending = (self._title(s["mac"]), round(100 * s["part"])) if s and s["mac"] in tags else None
        head = clock, sending
        if self.page == "tags":
            macs = self._tags()
            self.at = max(0, min(self.at, (len(macs) - 1) // ROWS))
            rows = tuple((m, self._title(m), 0 if m in self.quiet else tags[m].get("rssi", 0), m in self.low,
                          ago(now - tags[m]["seen"]) if tags[m].get("seen") else "not heard yet")
                         for m in macs[self.at * ROWS:(self.at + 1) * ROWS])
            return "tags", head, rows, self.at, len(macs)
        if self.page == "tag":
            tag, waiting = tags[self.arg], self.arg in self.store.waiting()
            state = "Waiting" if waiting else "Gone quiet" if self.arg in self.quiet else "Up to date" if tag.get("seen") else "Not heard yet"
            # picked here, as it goes away with time
            sure = self.sure[0] if time.monotonic() < self.sure[1] else ""
            done = self.done[0] if time.monotonic() < self.done[1] else ""
            return ("tag", head, self.arg, self._title(self.arg), tag.get("room", ""), state, self._version(self.arg), tag.get("rssi", 0),
                    tag.get("battery_mv", 0), self.arg in self.low, small._next(self.arg, now) if tag.get("seen") else "", sure, done,
                    bool(tag.get("hub_mute")), self.arg in self.store.pictures)
        if self.page == "activity":
            try:
                events = list(self.events())
            except RuntimeError:  # the server added one just now
                events = []
            events = events[::-1]
            self.at = max(0, min(self.at, (len(events) - 1) // ROWS))
            return "activity", head, tuple((small._time(e["time"]), e["text"], e["bad"]) for e in events[self.at * ROWS:(self.at + 1) * ROWS]), self.at, len(events)
        if self.page == "settings":
            rows = [("Brightness", "hub_light", ("Low", "Medium", "High"))]
            if self.extras:
                rows += [("Sound", "hub_sound", ("Off", "Alerts", "All")), ("Light bar", "hub_lights", ("Off", "On"))]
            else:
                rows += [("At night", "hub_night", ("Same", "Dim", "Off")), ("Picture", "hub_flip", ("Normal", "Turned"))]
            rows.append(("Alerts", "hub_alerts", ("Off", "On")))
            return ("settings", head, tuple((*row, self.setting(row[1])) for row in rows),
                    self._indoor(), self.humidity, small.channel, self.stats is not None)
        if self.page == "debug" and self.stats:
            s = self.stats
            return ("debug", head, tuple(self.load), (s.ram, s.ram_free, s.ram_lowest), (s.extra, s.extra_free),
                    (s.pictures_kb, s.pictures_used_kb))
        heard = [m for m in tags if tags[m].get("seen")]
        latest = sorted((m for m in tags if self._version(m)), key=lambda m: -tags[m].get("sent_at", 0))[:3]
        day = screen.holiday(self.store.config, now)
        return ("home", head, len(heard) - len(self.quiet), len(self.quiet), len(self.store.waiting()), len(self.low),
                tuple((m, self._title(m), self._version(m)) for m in latest), self._indoor(), day)

    def _bar(self, c: Canvas, head: tuple, title: str = "", right: str = "") -> None:
        clock, sending = head
        c.draw.rectangle((0, 0, WIDTH, 39), fill=BAR)
        if title:
            c.area((0, 0, 200, 52), "back")
            c.back(15, 20)
            x = 36
        else:
            c.draw.ellipse((15, 14, 26, 25), fill=GREEN)
            title, x = "Server online", 36
        end = c.text(WIDTH - 14, 20, right or clock, 19, SOFT, "r") and WIDTH - 14 - font(19).getlength(right or clock)
        if sending:
            title = title if title != "Server online" else f"Sending to {sending[0]}"
            c.draw.rectangle((0, 37, WIDTH, 39), fill=CARD)
            c.draw.rectangle((0, 37, WIDTH * sending[1] // 100, 39), fill="#4aa3ff")
        c.text(x, 20, title, 19, width=round(end - x - 12))

    def _home(self, c: Canvas, head, talking, quiet, waiting, low, latest, indoor, day) -> None:
        self._bar(c, head)
        end = c.text(16, 86, str(talking), 74)
        c.text(round(end) + 12, 74, "tag" if talking == 1 else "tags", 23)
        c.text(round(end) + 12, 100, "talking", 23)
        chips = [(str(waiting), "waiting", INK)] if waiting else []
        chips += [(str(quiet), "quiet", AMBER)] if quiet else [(str(low), "low", AMBER)] if low else []
        if len(chips) < 2 and indoor:
            chips.append((indoor, "in here", INK))
        x = WIDTH - 14
        for number, word, color in reversed(chips or [("OK", "up to date", GREEN)]):
            width = max(76, round(max(font(25).getlength(number), font(17).getlength(word))) + 24)
            c.draw.rounded_rectangle((x - width, 56, x, 116), 9, fill=CARD)
            c.text(x - width + 12, 75, number, 25, color)
            c.text(x - width + 12, 101, word, 17, SOFT)
            x -= width + 8
        festive = screen.HOLIDAYS.get(day.removesuffix("_eve"))
        if festive:
            icon, colors = festive["icon"], festive["colors"]
            width = 3 * len(icon[0])
            left = round(end) + 12 + round(font(23).getlength("talking")) + 14
            if left + width < x:
                for j, row in enumerate(icon):
                    for i, pixel in enumerate(row):
                        if pixel in "#o+-":
                            at = left + 3 * i, 86 - 3 * len(icon) // 2 + 3 * j
                            c.draw.rectangle((*at, at[0] + 2, at[1] + 2), fill=colors["#o+-".index(pixel) % len(colors)])
            c.text(15, 140, festive["eve"]["title"].capitalize() if day.endswith("_eve") else festive["greeting"][0], 17, AMBER)
        else:
            c.text(15, 140, "Latest pictures" if latest else "No tag has a picture yet", 17, SOFT)
        for i, (mac, name, version) in enumerate(latest):
            box = 14 + 154 * i, 157, 14 + 154 * i + 144, 251
            hit = c.area(box, "tag", mac)
            c.draw.rounded_rectangle(box, 7, fill=INK if hit else CARD)
            thumb = self._thumb(mac, version, 136, 64)
            if thumb:
                c.image.paste(thumb, (box[0] + (144 - thumb.width) // 2 + 1, box[1] + 4 + (64 - thumb.height) // 2))
            c.text((box[0] + box[2]) // 2, 239, name, 16, BACK if hit else INK, "m", 134)
        for i, (label, page) in enumerate((("Tags", "tags"), ("Activity", "activity"), ("Settings", "settings"))):
            c.button((14 + 154 * i, 264, 14 + 154 * i + 144, 308), label, "go", page)

    def _pages(self, c: Canvas, at: int, count: int) -> str:
        """Under a finger's swipe, and in the corner for those who do not know. -> such as "6-10 of 17"."""
        if count <= ROWS:
            return ""
        c.area((200, 0, 480, 40), "next")
        return f"{at * ROWS + 1}-{min(count, (at + 1) * ROWS)} of {count}  ›"

    def _scrollbar(self, c: Canvas, at: int, count: int) -> int:
        """At the right edge if there is more than fits, and to drag or tap. -> where the rows have to end."""
        if count <= ROWS:
            return WIDTH - 16
        hit = c.area((WIDTH - 20, 40, WIDTH, HEIGHT), "scroll")  # before the rows, or a touch would go to them
        top, bottom, last = 46, HEIGHT - 6, (count - 1) // ROWS
        size = max(30, (bottom - top) * ROWS // count)
        y = top + (bottom - top - size) * at // last
        c.draw.rounded_rectangle((WIDTH - 11, top, WIDTH - 6, bottom), 2, fill=CARD)
        c.draw.rounded_rectangle((WIDTH - 11, y, WIDTH - 6, y + size), 2, fill=INK if hit else "#878d88")
        return WIDTH - 24

    def _list(self, c: Canvas, head, rows, at, count) -> None:
        self._bar(c, head, "Tags", self._pages(c, at, count))
        right = self._scrollbar(c, at, count)
        if not rows:
            c.text(240, 170, "No tags yet", 23, SOFT, "m")
        for i, (mac, name, rssi, low, seen) in enumerate(rows):
            y = 40 + 56 * i
            if c.area((0, y, WIDTH, y + 55), "tag", mac):
                c.draw.rectangle((0, y, right + 6 if count > ROWS else WIDTH, y + 55), fill=CARD)
            c.signal(16, y + 28, rssi)
            color = AMBER if not rssi or low else SOFT
            seen = "low battery" if low and rssi else seen
            c.text(right, y + 28, seen, 18, color, "r")
            c.text(56, y + 28, name, 22, width=round(right - font(18).getlength(seen) - 14 - 56))
            c.draw.line((0, y + 55, right + 6 if count > ROWS else WIDTH, y + 55), fill=LINE)

    def _tag(self, c: Canvas, head, mac, name, room, state, version, rssi, battery, low, when, sure, done, mute, picture) -> None:
        self._bar(c, head, name, state)
        c.draw.rounded_rectangle((14, 54, 288, 188), 9, fill=CARD)
        thumb = self._thumb(mac, version, 262, 122)
        if thumb:
            c.image.paste(thumb, (20 + (262 - thumb.width) // 2, 60 + (122 - thumb.height) // 2))
        else:
            c.text(151, 121, "No picture yet", 19, SOFT, "m")
        facts = [("Signal", f"{rssi} dBm" if rssi else "-", INK), ("Battery", f"{battery / 1000:.1f} V" if battery else "-", AMBER if low else INK),
                 ("Next check-in", {"?": "unknown", "": "-"}.get(when, when), INK)]
        for i, (word, value, color) in enumerate(facts):
            c.text(306, 64 + 47 * i, word, 16, SOFT)
            c.text(306, 85 + 47 * i, value, 21, color, width=162)
        c.text(15, 208, room, 17, SOFT, width=270)
        c.button((14, 226, 236, 268), "It goes out again" if done == "refresh" else "Send picture again" if picture else "No picture to send", "refresh" if picture else "", mac,
                 ORANGE if picture else CARD, "#1a0d03" if picture else SOFT)
        c.button((244, 226, 466, 268), "Restarts when it wakes" if done == "reboot" else "Tap again to restart" if sure == "reboot" else "Restart tag", "reboot", mac,
                 RED if sure == "reboot" else CARD, size=20)
        c.button((14, 275, 466, 312), "Alerts for this tag: " + ("off" if mute else "on"), "mute", mac, size=19)

    def _activity(self, c: Canvas, head, rows, at, count) -> None:
        self._bar(c, head, "Activity", self._pages(c, at, count))
        right = self._scrollbar(c, at, count)
        if not rows:
            c.text(240, 170, "Nothing has happened yet", 23, SOFT, "m")
        for i, (when, text, bad) in enumerate(rows):
            y = 40 + 56 * i
            c.text(16, y + 28, when, 17, SOFT)
            c.text(100, y + 28, text, 20, AMBER if bad else INK, width=right - 100)
            c.draw.line((0, y + 55, right + 6 if count > ROWS else WIDTH, y + 55), fill=LINE)

    def _settings(self, c: Canvas, head, rows, indoor, humidity, channel, debug) -> None:
        self._bar(c, head, "Settings")
        for i, (word, key, names, value) in enumerate(rows):
            y = 48 + 56 * i
            c.text(16, y + 23, word, 21)
            width = 312 // len(names)
            for n, name in enumerate(names):
                on = n == value
                c.button((154 + width * n, y, 154 + width * (n + 1) - 6, y + 46), name, "set", f"{key} {n}", ORANGE if on else CARD, "#1a0d03" if on else INK, 19)
        facts = [f"Channel {channel}" if channel else "Radio off"] + ([f"{indoor} and {humidity}% humidity in here"] if indoor else [])
        c.text(16, 294, "    ".join(facts), 17, SOFT, width=340 if debug else 450)
        if debug:
            c.button((362, 274, 460, 312), "Debug", "go", "debug", size=19)

    def _debug(self, c: Canvas, head, load, ram, extra, pictures) -> None:
        self._bar(c, head, "Debug")
        for core, job in enumerate(("radio and USB", "touchscreen")):
            x = 14 + 230 * core
            c.draw.rounded_rectangle((x, 48, x + 222, 166), 9, fill=CARD)
            c.text(x + 12, 67, f"Core {core + 1}", 19)
            c.text(x + 12, 90, job, 16, SOFT)
            busy = load[-1][core] if load else 0
            c.text(x + 210, 78, f"{busy}%" if load else "-", 34, AMBER if busy >= 80 else INK, "r")
            top, bottom = 108, 156  # 100% and 0%
            c.draw.rectangle((x + 12, top, x + 210, bottom), fill=BAR)
            line = [(x + 210 - round(198 * (len(load) - 1 - i) / (LOAD - 1)), bottom - 1 - (bottom - top - 2) * both[core] // 100)
                    for i, both in enumerate(load)]
            if len(line) > 1:
                c.draw.polygon([(line[0][0], bottom), *line, (line[-1][0], bottom)], fill="#1f4a2f")
                c.draw.line(line, fill=GREEN, width=2)
        kb = lambda size: f"{size / 1048576:.1f} MB" if size >= 1048576 else f"{size // 1024} KB"
        kept = pictures[0] * 1024
        rows = [("RAM", f"{kb(ram[1])} free of {kb(ram[0])}, lowest {kb(ram[2])}", ram[0], (ram[0] - ram[1] - kept, GREEN), (kept, "#4aa3ff")),
                ("Extra RAM", f"{kb(extra[1])} free of {kb(extra[0])}" if extra[0] else "none", extra[0], (extra[0] - extra[1], GREEN)),
                ("Tag pictures", f"{pictures[1]} of {pictures[0]} KB of the RAM in use", kept, (pictures[1] * 1024, "#4aa3ff"))]
        for i, (word, value, total, *parts) in enumerate(rows):
            y = 187 + 46 * i
            c.text(16, y, word, 19)
            c.text(464, y, value, 17, SOFT, "r")
            c.draw.rectangle((16, y + 14, 464, y + 21), fill=CARD)
            x = 16
            for size, color in parts:
                end = x + (448 * size // total if total else 0)
                if end > x:
                    c.draw.rectangle((x, y + 14, end, y + 21), fill=color)
                x = end

    def _alert(self, c: Canvas, mac, kind, name, seen, since, battery, count, clock) -> None:
        c.draw.rectangle((0, 0, WIDTH, HEIGHT), fill=RED)
        c.text(24, 30, clock, 19, "#ffd9d4")
        if count > 1:
            c.text(WIDTH - 24, 30, f"1 of {count}", 19, "#ffd9d4", "r")
        c.text(24, 86, name, 44, "#ffffff", width=432)
        c.text(24, 136, "has gone quiet" if kind == "quiet" else "has a low battery", 40, "#ffffff")
        volts = f"Its battery {'was' if kind == 'quiet' else 'is'} at {battery / 1000:.1f} V." if battery else ""
        c.text(24, 186, f"Last heard at {seen}, {since}." if kind == "quiet" else volts, 21, "#ffe9e6", width=432)
        if kind == "quiet":
            c.text(24, 214, volts, 21, "#ffe9e6")
        c.button((24, 250, 236, 302), "Open tag", "open", mac, "#ffffff", RED)
        c.button((244, 250, 456, 302), "OK", "dismiss", mac, "#7d0b07", "#ffffff")

    def draw(self, now: float) -> None:
        """Makes the page if something on it changed."""
        with self.store.lock:
            model = self._model(now), self.pressed
            if model == self.model:
                return
            canvas = Canvas(self.pressed)
            (name, *rest), _ = model
            {"home": self._home, "tags": self._list, "tag": self._tag, "activity": self._activity,
             "settings": self._settings, "debug": self._debug, "alert": self._alert}[name](canvas, *rest)
        self.model, self.frame, self.buttons = model, canvas.image, canvas.buttons
        self._compare()

    def _compare(self) -> None:
        """Which areas have to be sent."""
        self.todo = []
        for y in range(0, HEIGHT, BAND):
            band = 0, y, WIDTH, y + BAND
            box = band if self.sent is None else ImageChops.difference(self.sent.crop(band), self.frame.crop(band)).getbbox()
            if box:
                self.todo.append(box if self.sent is None else (box[0], y + box[1], box[2], y + box[3]))

    # --- touches -------------------------------------------------------------------------------

    def touch(self, radio: v2.Radio, payload: bytes) -> None:
        kind = payload[0]
        x, y = int.from_bytes(payload[1:3], "little"), int.from_bytes(payload[3:5], "little")
        if self.setting("hub_touch") & 1:
            x = WIDTH - 1 - x
        if self.setting("hub_touch") & 2:
            y = HEIGHT - 1 - y
        if not self.setting("hub"):
            return
        self.next = 0
        if kind:
            asleep = self.set is None or self.set[1] == 0
            self.touched = time.monotonic()
            self.start = None if asleep else (x, y)  # that touch only wakes it
            self.pressed = None if asleep else next((b for b in self.buttons if self._on(b, x, y)), None)
            return
        start, pressed, self.start, self.pressed = self.start, self.pressed, None, None
        self.touched = time.monotonic()
        if start is None:
            return
        if pressed and pressed.action == "scroll" and not self.alerts and self.page in ("tags", "activity"):
            pages = -(-self.model[0][-1] // ROWS)  # to where the finger let go of the bar
            self.at = max(0, min(pages - 1, (y - 40) * pages // (HEIGHT - 40)))
            return
        dx, dy = x - start[0], y - start[1]
        if max(abs(dx), abs(dy)) > SWIPE:
            if self.alerts:
                return
            if abs(dy) > abs(dx) and self.page in ("tags", "activity"):
                self.at = max(0, self.at + (1 if dy < 0 else -1))
            elif dx > abs(dy) and self.page != "home":
                self.act("back", "")
            return
        if pressed and pressed.action:
            if self.setting("hub_sound") == SOUND_ALL:
                radio.hub_beep(CLICK)
            self.act(pressed.action, pressed.arg)

    @staticmethod
    def _on(button: Button, x: int, y: int) -> bool:
        x0, y0, x1, y1 = button.box
        return x0 - 3 <= x <= x1 + 3 and y0 - 3 <= y <= y1 + 3

    def act(self, action: str, arg: str) -> None:
        now = time.monotonic()
        if action == "go":
            self.go(arg)
        elif action == "back":
            if self.page == "debug":
                self.go("settings")
            else:
                self.go("tags", at=self.came) if self.page == "tag" and self.came is not None else self.go("home")
        elif action == "next":
            count = self.model[0][-1]
            self.at = (self.at + 1) % -(-count // ROWS)
        elif action == "tag":
            self.came = self.at if self.page == "tags" else None
            self.go("tag", arg)
        elif action == "set":
            key, value = arg.split()
            self.store.save_config({key: clean_setting(key, value)})
        elif action in ("open", "dismiss"):
            self.alerts = [a for a in self.alerts if a[0] != arg]
            if action == "open":
                self.came = None
                self.go("tag", arg)
        elif arg not in self.store.tags:
            return
        elif action == "refresh":
            self.store.command(arg, "refresh")
            self.done = "refresh", now + CONFIRM_S
        elif action == "reboot":
            if self.sure[0] == "reboot" and now < self.sure[1]:
                self.store.command(arg, "reboot")
                self.sure, self.done = ("", 0.0), ("reboot", now + CONFIRM_S)
            else:
                self.sure = "reboot", now + CONFIRM_S
        elif action == "mute":
            with self.store.lock:
                tag = self.store.tags[arg]
                tag["hub_mute"] = int(not tag.get("hub_mute"))
                self.store.save()

    came: int | None = None

    # --- sending it ----------------------------------------------------------------------------

    def step(self, radio: v2.Radio) -> None:
        """Called all the time. It never takes long, for tags must not wait."""
        if not radio.caps & v2.CAP_HUB or radio.events:
            return
        now = time.monotonic()
        if now > self.next_info:
            self.next_info = now + INFO_S
            info = radio.hub_info()
            if info.present and info.epoch != self.epoch:  # it has started, or drew something by itself
                self.epoch, self.sent, self.held, self.model, self.set = info.epoch, None, None, None, None
            self.found = "yes" if info.present else "no"
            if radio.caps & v2.CAP_HUB_STATS:
                before, self.stats = self.stats, radio.hub_stats()
                if before:
                    self.load.append(self.stats.busy(before))
            self.lux, self.humidity = info.lux, info.humidity
            self.temperature = None if info.temperature is None else info.temperature - self.setting("hub_offset") / 2
            return
        if self.found != "yes":
            return
        if now >= self.next:
            self.next = now + FRAME_S
            try:
                self._think(radio)
            except (v2.LinkError, OSError):
                raise
            except Exception:  # a page that cannot be drawn must not stop the radio
                log.exception("drawing the hub's screen")
                self.go("home")
                self.todo, self.next = [], now + 60
                return
        if self.held and not self.todo:
            self.todo = [self.held]  # the rest is not needed after all
        end = time.monotonic() + DRAW_S
        while self.todo and not radio.events and time.monotonic() < end:
            if self.sent is None:
                self.sent = Image.new("RGB", (WIDTH, HEIGHT))
            box = self.todo.pop(0)
            part = self.frame.crop(box)
            radio.hub_draw(box[0], box[1], box[2] - box[0], box[3] - box[1], rgb565(part), bool(self.todo))
            self.held = box if self.todo else None
            self.sent.paste(part, box[:2])

    def _think(self, radio: v2.Radio) -> None:
        now = self.clock()
        with self.store.lock:
            sending = self.small.sending
            if sending and (now > sending["until"] or sending["mac"] not in self.store.tags):
                self.small.sending = None
            self._watch(now)
        if self.page not in ("home", "debug") and time.monotonic() - self.touched > HOME_AFTER_S:
            self.go("home")
        flags, color = self._lights(now)
        flags |= (v2.HUB_FLIP if self.setting("hub_flip") else 0) | (v2.HUB_NO_RADIO if self.without_radio else 0)
        look = flags, self._backlight(now), color
        if look != self.set:
            if self.set and (look[0] ^ self.set[0]) & v2.HUB_FLIP:
                self.next_info = 0  # it has to be drawn again
            radio.hub_set(*look)
            self.set = look
        if self.chime:
            self.chime = False
            if self.setting("hub") and self.setting("hub_sound") and not self._dark(now):
                radio.hub_beep(CHIME)
        if self.setting("hub"):
            self.draw(now)

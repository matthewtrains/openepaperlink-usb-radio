"""Draws what the radio's small screen shows (128 x 64, optional) and sends it when it changes."""

from __future__ import annotations

import datetime
import functools
import io
import json
import logging
import math
import pathlib
import re
import struct
import time
import unicodedata
import zoneinfo

from PIL import Image, ImageDraw

import v2link as v2

log = logging.getLogger("screen")
HORIZONTAL, HORIZONTAL_FLIPPED, VERTICAL, VERTICAL_FLIPPED = range(4)
SAME, DIM, DARK = range(3)
# How each one looks, here and on the web page. In its pictures # o + are lit, and - only has a color on the page.
HOLIDAYS = json.loads((pathlib.Path(__file__).with_name("www") / "holidays.json").read_text(encoding="utf-8"))
DAYS = {(1, 1): "newyear", (2, 14): "valentine", (3, 17): "patrick", (7, 4): "july", (10, 31): "halloween", (12, 25): "christmas"}
# What the settings page can change; kept with the other settings in config.json
DEFAULTS = {"screen": 0, "screen_layout": HORIZONTAL, "screen_clock": 0, "screen_light": 1, "screen_night": DIM, "screen_from": "22:00",
            "screen_to": "07:00", "screen_checkin": 1, "screen_sending": 1, "screen_waiting": 1,
            "holidays": 1} | {f"holiday_{key}": 1 for key in HOLIDAYS}  # these are for the web page too
CHOICES = {"screen": 2, "screen_layout": 4, "screen_clock": 2, "screen_light": 3, "screen_night": 3, "screen_checkin": 2,
           "screen_sending": 2, "screen_waiting": 2, "holidays": 2} | {f"holiday_{key}": 2 for key in HOLIDAYS}
CONTRAST = [0x10, 0x60, 0xCF]
NIGHT_CONTRAST = 1
CYCLE_S, PAGE_S = 60, 6  # once in a cycle, the other pages take a turn this long
SENDING_S, SENT_S = 15, 3  # a transfer without news ends; a finished one stays for a moment
SILENT_S = 3600  # as on the web page: a tag has gone quiet then

CHARS = ' !"#%&\'()*+,-./0123456789:=?ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz'
FONT = bytes.fromhex(
    "000000000000005f00000007000700147f147f14231308646236495620500008070300001c2241000041221c002a1c7f1c2a"
    "08083e080800807030000808080808000060600020100804023e5149453e00427f400072494949462141494d331814127f10"
    "27454545393c4a49493141211109073649494936464949291e0036360000141414141402015909067c1211127c7f49494936"
    "3e414141227f4141413e7f494949417f090909013e414151737f0808087f00417f41002040413f017f081422417f40404040"
    "7f021c027f7f0408107f3e4141413e7f090909063e4151215e7f09192946264949493203017f01033f4040403f1f2040201f"
    "3f4038403f631408146303047804036159494d43404040404020545478407f284444383844444428384444287f3854545418"
    "00087e090218a4a49c787f0804047800447d40002040403d007f1028440000417f40007c047804787c080404783844444438"
    "fc1824241818242418fc7c08040408485454542404043f44243c4040207c1c2040201c3c4030403c44281028444c9090907c"
    "4464544c44")

def clean_setting(key: str, value: str) -> int | str:
    if key in CHOICES:
        number = int(value)
        if not 0 <= number < CHOICES[key]:
            raise ValueError("no such setting for the screen")
        return number
    if not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("not a time")
    return value


@functools.lru_cache
def zone(posix: str) -> datetime.tzinfo:
    """The page's time zones are rules such as EST5EDT,M3.2.0,M11.1.0, which Python reads only from a file."""
    block = b"TZif2" + bytes(15) + struct.pack(">6l", 0, 0, 0, 0, 1, 4) + struct.pack(">lBB", 0, 0, 0) + b"UTC\0"
    try:
        return zoneinfo.ZoneInfo.from_file(io.BytesIO(block * 2 + b"\n" + posix.encode() + b"\n"))
    except (ValueError, UnicodeError):
        return datetime.timezone.utc


def local(config: dict, when: float) -> datetime.datetime:
    return datetime.datetime.fromtimestamp(when, zone(config.get("timezone", "UTC0")))


def easter(year: int) -> datetime.date:
    """The Sunday in the Gregorian calendar, as Meeus gives it."""
    a, (b, c) = year % 19, divmod(year, 100)
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    month, day = divmod(h + k - 7 * ((a + 11 * h + 22 * k) // 451) + 114, 31)
    return datetime.date(year, month, day + 1)


def holiday(config: dict, now: float) -> str:
    """A key of HOLIDAYS, one with "_eve" for the day before it if it has one, or empty."""
    def on(day: datetime.date) -> str:
        key = DAYS.get((day.month, day.day), "")
        if day.month == 11 and day.weekday() == 3 and 22 <= day.day <= 28:
            key = "thanks"
        elif day == easter(day.year):
            key = "easter"
        return key if config.get("holiday_" + key, 1) else ""

    if not config.get("holidays", DEFAULTS["holidays"]):
        return ""
    today = local(config, now).date()
    tomorrow = on(today + datetime.timedelta(1))
    return on(today) or (tomorrow + "_eve" if "eve" in HOLIDAYS.get(tomorrow, {}) else "")


def plain(text: str) -> str:
    """Only characters that the font has."""
    text = unicodedata.normalize("NFKD", text.replace("ß", "ss").replace("ø", "o").replace("Ø", "O"))
    return "".join(c if c in CHARS else "?" for c in text if not unicodedata.combining(c))


@functools.lru_cache(maxsize=256)
def glyphs(text: str, doublings: int = 0) -> Image.Image:
    img = Image.new("1", (6 * len(text) - 1, 8))
    for n, char in enumerate(text):
        at = CHARS.index(char) * 5
        for x, column in enumerate(FONT[at:at + 5]):
            for y in range(8):
                if column >> y & 1:
                    img.putpixel((6 * n + x, y), 1)
    for _ in range(doublings):  # Scale2x: doubles without stairs
        small, (w, h) = img, img.size
        img = Image.new("1", (2 * w, 2 * h))

        def at(x, y):
            return small.getpixel((x, y)) if 0 <= x < w and 0 <= y < h else 0

        for y in range(h):
            for x in range(w):
                p, up, right, left, down = at(x, y), at(x, y - 1), at(x + 1, y), at(x - 1, y), at(x, y + 1)
                for i, value in enumerate((
                        up if left == up and left != down and up != right else p,
                        right if up == right and up != left and right != down else p,
                        left if down == left and down != right and left != up else p,
                        down if right == down and right != up and down != left else p)):
                    img.putpixel((2 * x + i % 2, 2 * y + i // 2), value)
    return img


def cut(text: str, length: int) -> str:
    text = plain(text)
    return text if len(text) <= length else text[:length - 2].rstrip() + ".."


def two_lines(text: str, length: int = 10) -> list[str]:
    """For the narrow layout."""
    text = plain(text)
    if len(text) <= length:
        return [text]
    space = text.rfind(" ", 0, length + 1)
    if space < 1:
        return [text[:length], cut(text[length:], length)]
    return [text[:space], cut(text[space + 1:], length)]


class Page:
    """A picture as the user sees it. Its last row and column stay empty, for the radio's shift against burn-in."""

    def __init__(self, vertical: bool):
        self.vertical = vertical
        self.width, self.height = (63, 127) if vertical else (127, 63)
        self.image = Image.new("1", (self.width + 1, self.height + 1))
        self.draw = ImageDraw.Draw(self.image)

    def text(self, x: int, y: int, text: str, side: str = "left", doublings: int = 0) -> int:
        """`side` says which point of the text x is. Returns where it ends."""
        img = glyphs(text, doublings)
        x -= {"left": 0, "center": img.width // 2, "right": img.width}[side]
        self.draw.bitmap((x, y), img, fill=1)
        return x + img.width

    def center(self, y: int, text: str, doublings: int = 0) -> None:
        self.text(self.width // 2, y, text, "center", doublings)

    def line(self, y: int, margin: int = 0) -> None:
        self.draw.line((margin, y, self.width - 1 - margin, y), fill=1)

    def head(self, title: str, right: str = "") -> None:
        self.text(2, 1, title)
        self.line(10)
        if right:
            self.text(self.width - 1, 1, right, "right")

    def bar(self, x: int, y: int, width: int, height: int, part: float) -> None:
        self.draw.rectangle((x, y, x + width - 1, y + height - 1), outline=1)
        if part > 0:
            self.draw.rectangle((x + 2, y + 2, x + 2 + int((width - 5) * part), y + height - 3), fill=1)

    def signal(self, x: int, y: int, rssi: int) -> None:
        level = 4 if rssi >= -60 else 3 if rssi >= -70 else 2 if rssi >= -80 else 1
        for i in range(4):
            top = y + 6 - 2 * i if i < level else y + 7
            self.draw.rectangle((x + 3 * i, top, x + 3 * i + 1, y + 7), fill=1)

    def tick(self, x: int, y: int) -> None:
        for d in (0, 1):
            self.draw.line((x, y + 3 + d, x + 2, y + 5 + d), fill=1)
            self.draw.line((x + 2, y + 5 + d, x + 7, y + d), fill=1)

    def picture(self, x: int, y: int, rows: list[str]) -> None:
        for j, row in enumerate(rows):
            for i, pixel in enumerate(row):
                if pixel in "#o+":
                    self.image.putpixel((x + i, y + j), 1)

    def snow(self, start: int, end: int, depth: float) -> None:
        """A heap of it on the ground, highest in the middle."""
        for x in range(start, end):
            high = round(depth * math.sin(math.pi * (x - start) / (end - start - 1)) * (0.85 + 0.15 * math.sin(0.9 * x)))
            self.draw.line((x, self.height - 1 - high, x, self.height - 1), fill=1)

    def wire(self, layout: int) -> bytes:
        """As the SSD1306 has it: 8 rows of 128 columns, bit 0 at the top."""
        img = self.image
        if layout == HORIZONTAL_FLIPPED:
            img = img.transpose(Image.Transpose.ROTATE_180)
        elif layout == VERTICAL:
            img = img.transpose(Image.Transpose.ROTATE_270)
        elif layout == VERTICAL_FLIPPED:
            img = img.transpose(Image.Transpose.ROTATE_90)
        # turned on its side, every column of 8 pixels is a byte, the lowest pixel first
        side = img.transpose(Image.Transpose.ROTATE_270).tobytes()  # rows of 8 bytes, one per column
        return bytes(side[column * 8 + 7 - row] for row in range(8) for column in range(128))


class Screen:
    """The thread of the radio is the only one that uses it, apart from `found`."""

    def __init__(self, store, clock=time.time):
        self.store, self.clock = store, clock
        self.found = ""  # for the settings page: "yes", "no", "old firmware", or empty without a radio
        self.last = ""  # the tag that checked in last
        self.sending: dict | None = None
        self.restart()

    def restart(self) -> None:
        """A radio that just connected shows nothing of ours."""
        self.sent: bytes | None = None
        self.look: tuple[int, int] | None = None
        self.next = self.next_question = 0.0
        self.sending = None

    def setting(self, key: str):
        return self.store.config.get(key, DEFAULTS[key])

    # --- what the radio reports ----------------------------------------------------------------

    def checked_in(self, mac: str) -> None:
        if mac in self.store.tags:
            self.last = mac

    def progress(self, mac: str, size: int, block: int, now_done: bool) -> None:
        """A tag asked for a block (4 KB) of its picture, or has just been sent it."""
        blocks = max(1, -(-size // v2.BLOCK_SIZE))
        self.sending = {"mac": mac, "blocks": blocks, "block": min(block + 1, blocks),
                        "part": min(1.0, (block + now_done) / blocks), "until": self.clock() + SENDING_S}

    def finished(self, mac: str) -> None:
        if self.sending and self.sending["mac"] == mac:
            self.sending |= {"part": 1.0, "block": self.sending["blocks"], "until": self.clock() + SENT_S}

    # --- pages ---------------------------------------------------------------------------------

    def _local(self, when: float) -> datetime.datetime:
        return local(self.store.config, when)

    def _time(self, when: float) -> str:
        clock = self._local(when)
        if self.setting("screen_clock"):
            return f"{clock.hour % 12 or 12}:{clock.minute:02} {'PM' if clock.hour >= 12 else 'AM'}"
        return clock.strftime("%H:%M")

    def _head(self, page: Page, title: str, short: str, when: float) -> None:
        """A long title leaves no room for a time with AM or PM."""
        page.head(short if self.setting("screen_clock") and len(title) > 12 else title, self._time(when))

    def _name(self, mac: str) -> str:
        return self.store.tags[mac]["name"] or mac[-8:]

    def _next(self, mac: str, now: float) -> str:
        """When a tag should check in again: about a minute after the last time."""
        seen = self.store.tags[mac].get("seen", 0)
        if now - seen > SILENT_S:
            return "?"
        return self._time(seen + 60) if seen + 60 > now else "soon"

    def _mine(self) -> list[str]:
        """The tags of the radio that has this screen"""
        return self.store.reached_by(*self.carriers) if self.carriers else list(self.store.tags)

    def _home(self, page: Page, now: float, waiting: list[str]) -> None:
        heard = [t["seen"] for t in map(self.store.tags.get, self._mine()) if t.get("seen")]
        talking = sum(now - seen <= SILENT_S for seen in heard)
        waiting = [m for m in waiting if now - self.store.tags[m].get("seen", 0) <= SILENT_S]
        count, channel = str(talking), f"CH {self.channel}" if self.channel else "Radio off"
        size, word = 2 if len(count) < 3 else 1, "tag" if count == "1" else "tags"
        quiet = min(999, len(heard) - talking)
        wait = f"{min(999, len(waiting))} waiting" if waiting else f"{quiet} quiet" if quiet else "Up to date"
        clock = self._time(now)
        day = holiday(self.store.config, now) if self.channel else ""  # not while something is wrong
        festive = HOLIDAYS.get(day.removesuffix("_eve"))
        if festive and waiting:
            wait = f"{min(999, len(waiting))} {festive['one' if len(waiting) == 1 else 'many']}"
        if festive and day.endswith("_eve"):
            self._eve(page, now, wait, festive)
        elif page.vertical:
            page.head("OEPL")
            up = 4 if festive else 0
            page.center((22 if size == 2 else 28) - up, count, size)
            page.center(56 - up, word)
            page.center(70 - 2 * up, wait)
            if festive:
                self._picture(page, 31, 78, festive["icon"])
                if not festive["small"]:
                    for start in (0, 47):
                        page.snow(start, start + 16, 1 + 6 * self._day(now))
            else:
                page.line(84)
                page.center(89, channel)
            page.text(16, 103 - up // 2, "Server")
            page.tick(5, 103 - up // 2)
            page.center(116, clock)
        else:
            page.head("OEPL", channel)
            end = page.text(4, 18 if size == 2 else 24, count, doublings=size)
            page.text(max(58, end + 6), 19, word)
            page.text(max(58, end + 6), 31, wait)
            if festive:
                page.picture(126 - len(festive["icon"][0]), 13, festive["icon"])
                self._gather(page, now, festive["small"])
            else:
                page.line(51)
            page.tick(2, 54)
            page.text(13, 54, "Server")
            page.text(page.width - 1, 54, clock, "right")

    @staticmethod
    def _picture(page: Page, middle: int, y: int, rows: list[str]) -> None:
        page.picture(middle - len(rows[0]) // 2, y, rows)

    def _day(self, now: float) -> float:
        """How much of it is over."""
        clock = self._local(now)
        return (60 * clock.hour + clock.minute) / 1440

    def _gather(self, page: Page, now: float, small: list[str]) -> None:
        """Between the server and the clock: more of them, or deeper snow, as the day goes on."""
        end = 77 if self.setting("screen_clock") else 96  # where the clock begins
        if not small:
            return page.snow(50, end, 1 + 8 * self._day(now))
        step = len(small[0]) + 3
        for i in range(1 + int(self._day(now) * ((end - 49) // step))):
            if 52 + i * step + len(small[0]) <= end:
                page.picture(52 + i * step, 62 - len(small), small)

    def _eve(self, page: Page, now: float, wait: str, festive: dict) -> None:
        clock, eve, icon = self._local(now), festive["eve"], festive["icon"]
        hours, minutes = divmod(1440 - 60 * clock.hour - clock.minute, 60)
        left = [f"{hours}h", f"{minutes:02}m"] if hours else [f"{minutes}", "min"]
        if page.vertical:
            page.head(eve["short"])
            self._picture(page, 31, 15, icon)
            page.center(38, left[0], 1)
            page.center(57, left[1], 1)
            page.center(77, eve["until2"][0])
            page.center(88, eve["until2"][1])
            page.center(102, wait)
            page.center(116, self._time(now))
        else:
            self._head(page, eve["title"], eve["short"], now)
            page.picture(2, 20, icon)
            page.picture(125 - len(icon[0]), 20, icon)
            page.center(20, " ".join(left), 1)
            page.center(41, eve["until"])
            page.center(54, wait)

    def _check_in(self, page: Page, now: float) -> None:
        tag, name = self.store.tags[self.last], self._name(self.last)
        rssi, battery = tag.get("rssi", 0), tag.get("battery_mv", 0)
        volts = f"{battery / 1000:.1f} V" if battery else ""
        festive = HOLIDAYS.get(holiday(self.store.config, now))
        if page.vertical:
            page.head(festive["check_in"][1] if festive else "CHECK-IN")
            lines = two_lines(name)
            page.center(15, self._time(tag["seen"]))
            for i, text in enumerate(lines):
                page.center(29 + 11 * i, text)
            page.line(52, 10)
            page.signal(3, 58, rssi)
            page.text(18, 58, f"{rssi} dBm")
            if volts:
                page.center(71, volts)
            page.line(83, 10)
            page.center(90, "Next")
            page.center(102, self._next(self.last, now))
        else:
            self._head(page, *(festive["check_in"] if festive else ("LAST CHECK-IN", "CHECK-IN")), tag["seen"])
            if len(plain(name)) <= 10:
                page.text(2, 17, plain(name), doublings=1)
            else:
                page.text(2, 21, cut(name, 20))
            page.signal(3, 41, rssi)
            page.text(20, 41, f"{rssi} dBm")
            if volts:
                page.text(page.width - 1, 41, volts, "right")
            page.text(2, 54, "Next: " + self._next(self.last, now))

    def _sending(self, page: Page) -> None:
        s = self.sending
        name, percent = self._name(s["mac"]), f"{round(100 * s['part'])}%"
        if page.vertical:
            page.head("SENDING")
            for i, text in enumerate(two_lines(name)):
                page.center(17 + 12 * i, text)
            page.center(47, percent, 1)
            page.bar(2, 75, 59, 12, s["part"])
            page.center(97, "Part")
            page.center(109, f"{s['block']} of {s['blocks']}")
        else:
            page.head("SENDING", percent)
            page.center(17, cut(name, 20))
            page.bar(3, 31, 121, 12, s["part"])
            page.center(51, f"Part {s['block']} of {s['blocks']}")

    def _delivery(self, page: Page, festive: dict) -> None:
        """Sending on a holiday: someone brings the picture, and arrives when the tag has all of it."""
        s = self.sending
        name, percent, part = self._name(s["mac"]), f"{round(100 * s['part'])}%", f"{s['block']} of {s['blocks']}"
        if s["part"] == 1:
            end = festive.get("end", festive["icon"])
            page.head("DELIVERED")
            if page.vertical:
                self._picture(page, 31, 20, end)
                for i, text in enumerate(two_lines(name)):
                    page.center(48 + 12 * i, text)
                page.center(86, festive["greeting"][1])
                page.center(98, festive["greeting"][2])
            else:
                page.center(15, cut(name, 20))
                page.picture(3, 28, end)
                page.picture(124 - len(end[0]), 28, end)
                page.center(31, "is ready")
                page.center(51, festive["greeting"][0])
            return
        goal, mover = festive.get("goal", festive["icon"]), festive["mover"]
        step = s["block"] % 2
        lift = {"air": 4 + 3 * step, "hop": 3 * step, "ground": 0}[festive["moves"]]
        ground = 88 if page.vertical else 48
        if page.vertical:
            mover = festive.get("mover2", mover)
            page.head(festive["sending"][1])
            for i, text in enumerate(two_lines(name)):
                page.center(15 + 11 * i, text)
            page.center(40, percent, 1)
            page.center(97, "Part")
            page.center(109, part)
        else:
            page.head(festive["sending"][0], percent)
            page.center(13, cut(name, 20))
            page.center(53, "Part " + part)
        page.line(ground)
        way = page.width - 3 - len(goal[0]) - len(mover[0])
        page.picture(page.width - 1 - len(goal[0]), ground - len(goal), goal)
        page.picture(1 + int(way * s["part"]), ground - len(mover) - lift, mover)

    def _waiting(self, page: Page, now: float, waiting: list[str]) -> None:
        festive = HOLIDAYS.get(holiday(self.store.config, now))
        page.head(festive["many"].upper() if festive else "WAITING", str(min(999, len(waiting))))
        for i, mac in enumerate(waiting[:2]):
            when = self._next(mac, now)
            if page.vertical:
                y = 15 + 33 * i
                for j, text in enumerate(two_lines(self._name(mac))):
                    page.text(2, y + 9 * j, text)
                page.text(page.width - 1, y + 19, when, "right")
                page.line(y + 29)
            else:
                page.text(2, 18 + 15 * i, cut(self._name(mac), 12 if self.setting("screen_clock") else 14))
                page.text(page.width - 1, 18 + 15 * i, when, "right")
        if page.vertical:
            page.center(93, "Sent when")
            page.center(105, "they wake")
        else:
            page.text(2, 54, "Sent when they wake")

    def page(self, now: float) -> Page:
        """The page for this moment."""
        page = Page(self.setting("screen_layout") in (VERTICAL, VERTICAL_FLIPPED))
        with self.store.lock:
            tags = self.store.tags
            waiting = sorted(self.store.waiting(*self.carriers), key=lambda m: -tags[m].get("seen", 0))
            if self.sending and (now > self.sending["until"] or self.sending["mac"] not in tags):
                self.sending = None
            moment = now % CYCLE_S
            if self.sending and self.setting("screen_sending"):
                festive = HOLIDAYS.get(holiday(self.store.config, now))
                self._delivery(page, festive) if festive else self._sending(page)
            elif self.setting("screen_checkin") and moment < PAGE_S and tags.get(self.last, {}).get("seen"):
                self._check_in(page, now)
            elif self.setting("screen_waiting") and CYCLE_S / 2 <= moment < CYCLE_S / 2 + PAGE_S and waiting:
                self._waiting(page, now, waiting)
            else:
                self._home(page, now, waiting)
        return page

    def night(self, now: float) -> bool:
        clock, start, end = self._local(now).strftime("%H:%M"), self.setting("screen_from"), self.setting("screen_to")
        return start <= clock < end if start <= end else clock >= start or clock < end

    # --- sending it ----------------------------------------------------------------------------

    channel = ""
    carriers: tuple[str, ...] = ()

    def step(self, radio: v2.Radio, channels: list[int], carriers: tuple[str, ...]) -> None:
        """Called all the time; does something about twice a second at most."""
        if not radio.caps & v2.CAP_SCREEN:
            self.found = "old firmware"
            return
        if time.monotonic() < self.next or radio.events:  # tags first
            return
        self.next = time.monotonic() + 0.5
        self.channel, self.carriers = "/".join(map(str, channels)), carriers
        if time.monotonic() > self.next_question:
            self.next_question = time.monotonic() + 10
            self.found = "yes" if radio.screen_address() else "no"
        now, layout = self.clock(), self.setting("screen_layout")
        night = self.setting("screen_night") if self.night(now) else SAME
        on = self.setting("screen") and night != DARK
        look = layout | (v2.SCREEN_ON if on else 0), NIGHT_CONTRAST if night == DIM else CONTRAST[self.setting("screen_light")]
        try:
            picture = self.page(now).wire(layout) if on else self.sent or bytes(1024)
        except Exception:  # a page that cannot be drawn must not stop the radio
            log.exception("drawing the screen")
            self.next += 60
            return
        if (picture, look) != (self.sent, self.look):
            radio.show_screen(picture, self.sent, *look)
            self.sent, self.look = picture, look

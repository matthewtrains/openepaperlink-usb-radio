"""The server's tag list and pictures, kept in one folder."""

from __future__ import annotations

import io
import json
import os
import pathlib
import threading
import time
import warnings
from dataclasses import dataclass

from PIL import Image, ImageOps

import tagimage
import v2link as v2
from history import History

MAX_PIXELS = 50_000_000
COMMAND_DATA = 0xAF
COMMANDS = {"reboot": 0, "scan": 1, "reset": 2}
CONTENT_NONE, CONTENT_IMAGE = 0, 24
ADD_ANY, ADD_NONE, ADD_STARTING = 0, 1, 2  # the original's "Lock tag inventory" setting
MAX_FOUND = 1000  # new tags are no longer added by themselves above this; the radio's list holds 1024
FIRST_BOOT = 0xFC  # the wakeup reason of a tag that just started up


class Changes:
    """The radio services have to be told something. Each one clears its own event."""

    def __init__(self):
        self.events: list[threading.Event] = []

    def watch(self) -> threading.Event:
        self.events.append(threading.Event())
        return self.events[-1]

    def set(self) -> None:
        for event in self.events:
            event.set()


@dataclass(frozen=True)
class Offer:
    """What the radio gives a tag at its next check-in."""
    kind: int
    version: bytes
    data: bytes
    arg: int = 0


def write_atomic(path: pathlib.Path, data: bytes) -> None:
    """A power cut leaves either the old or the new file, never half of one."""
    tmp = path.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def clean_mac(text: str) -> str:
    return v2.format_mac(v2.parse_mac(text))


def clean_name(text) -> str:
    # OpenEPaperLink's page inserts names as HTML
    return " ".join(str(text or "").replace("<", "").replace(">", "").split())[:60]


def convert_picture(data: bytes, dither: bool, rotate: int, invert: bool,
                    kind: tagimage.TagType = tagimage.TYPES[tagimage.DEFAULT]) -> bytes:
    """Any picture -> the PNG the tag will show, with only its three colours."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > MAX_PIXELS:
            raise ValueError("the picture is too large")
        img = ImageOps.exif_transpose(img).convert("RGBA")
    img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img).convert("RGB")
    if rotate % 4:
        img = img.rotate(-90 * (rotate % 4), expand=True)
    if img.size != kind.size:
        img = ImageOps.pad(img, kind.size, color="white")
    if invert:
        img = ImageOps.invert(img)
    out = io.BytesIO()
    tagimage.reduce_colours(img, dither, kind).convert("RGB").save(out, "PNG")
    return out.getvalue()


class Store:
    def __init__(self, folder: str | pathlib.Path):
        self.folder = pathlib.Path(folder)
        (self.folder / "images").mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.changed = Changes()
        self.notify = lambda mac: None  # the web page has to be told something
        self.unsaved = False
        self.pictures: dict[str, Offer] = {}
        self.commands: dict[str, Offer] = {}
        self.originals: dict[str, tuple[bytes, bool]] = {}  # pictures for tags that have not said their type yet
        self.tags: dict[str, dict] = self._load("tags.json")
        self.config: dict = self._load("config.json")
        self.history = History(self.folder / "history.db")
        for mac, tag in self.tags.items():
            if self.image_path(mac).exists():
                self._encode(mac)
                if "shown" not in tag and tag["delivered"] == self.pictures[mac].version.hex():
                    self._keep_shown(mac)  # a tag list from before this was kept

    def _load(self, name: str) -> dict:
        try:
            return json.loads((self.folder / name).read_text("utf-8"))
        except FileNotFoundError:
            return {}

    def image_path(self, mac: str) -> pathlib.Path:
        return self.folder / "images" / f"{mac}.png"

    def shown_path(self, mac: str) -> pathlib.Path:
        """The picture the tag confirmed last, which stays while a newer one waits."""
        return self.folder / "images" / f"{mac}.shown.png"

    def _keep_shown(self, mac: str) -> None:
        write_atomic(self.shown_path(mac), self.image_path(mac).read_bytes())
        self.tags[mac]["shown"] = self.pictures[mac].version.hex()

    def _kind(self, mac: str) -> tagimage.TagType:
        """The tag's type. One that is not supported gets no pictures, so it does not matter for that."""
        return tagimage.TYPES.get(self.tags[mac].get("hw"), tagimage.TYPES[tagimage.DEFAULT])

    def _encode(self, mac: str) -> None:
        kind = self._kind(mac)
        with Image.open(self.image_path(mac)) as img:
            img.load()
        if img.size != kind.size:  # made before the tag said what it is
            write_atomic(self.image_path(mac), convert_picture(self.image_path(mac).read_bytes(), False, 0, False, kind))
            with Image.open(self.image_path(mac)) as img:
                img.load()
        dtype, data = tagimage.encode(img, kind)
        self.pictures[mac] = Offer(dtype, tagimage.version(data), data)

    def _refit(self, mac: str) -> None:
        """The tag turned out to be of another type than its picture was made for."""
        tag, original = self.tags[mac], self.originals.pop(mac, None)
        if mac not in self.pictures or tag["hw"] not in tagimage.TYPES:
            return
        before = self.pictures[mac].version
        if original:
            write_atomic(self.image_path(mac), convert_picture(
                *original, tag.get("rotate", 0), tag.get("invert", 0) == 1, self._kind(mac)))
        self._encode(mac)
        if self.pictures[mac].version != before:
            tag["delivered"] = ""

    def save(self) -> None:
        with self.lock:
            write_atomic(self.folder / "tags.json", json.dumps(self.tags, indent=1).encode())
            self.unsaved = False

    def save_config(self, values: dict) -> None:
        with self.lock:
            self.config.update(values)
            write_atomic(self.folder / "config.json", json.dumps(self.config, indent=1).encode())

    def _touch(self, mac: str) -> None:
        self.changed.set()
        self.notify(mac)

    def add(self, mac_text: str, name: str = "", room: str = "") -> str:
        mac = clean_mac(mac_text)
        with self.lock:
            tag = self.tags.setdefault(mac, {"name": "", "delivered": ""})
            tag["name"] = clean_name(name) or tag["name"]
            if clean_name(room):
                tag["room"] = clean_name(room)
            self.save()
        self._touch(mac)
        return mac

    def new_tags(self) -> int:
        return self.config.get("lock", ADD_ANY)

    def _found(self, mac: str, full: dict | None) -> bool:
        """A tag that is not in the list checked in. True if it is now."""
        mode = self.new_tags()
        if len(self.tags) >= MAX_FOUND or mode == ADD_NONE or mode == ADD_STARTING and (full or {}).get("wakeup") != FIRST_BOOT:
            return False
        self.tags[mac] = {"name": "", "delivered": ""}
        self.changed.set()
        return True

    def configure(self, mac: str, form: dict) -> None:
        """Fields of the original's /save_cfg and /imgupload that only describe the tag."""
        with self.lock:
            tag = self.tags[mac]
            if "alias" in form:
                tag["name"] = clean_name(form["alias"])
            if "room" in form:
                tag["room"] = clean_name(form["room"])
            for key in ("rotate", "lut", "invert"):
                if key in form:
                    tag[key] = int(form[key])
            self.save()
        self.notify(mac)

    def remove(self, mac: str) -> None:
        with self.lock:
            del self.tags[mac]
            self.pictures.pop(mac, None)
            self.commands.pop(mac, None)
            self.originals.pop(mac, None)
            self.image_path(mac).unlink(missing_ok=True)
            self.shown_path(mac).unlink(missing_ok=True)
            self.save()
        self.history.forget(mac)
        self.changed.set()

    def set_picture(self, mac: str, picture: bytes, dither: bool = True, mode: int = CONTENT_IMAGE) -> None:
        with self.lock:
            tag, kind = dict(self.tags[mac]), self._kind(mac)
        png = convert_picture(picture, dither, tag.get("rotate", 0), tag.get("invert", 0) == 1, kind)
        with self.lock:
            tag = self.tags[mac]
            if "hw" not in tag:
                self.originals[mac] = picture, dither
            else:
                self.originals.pop(mac, None)
            write_atomic(self.image_path(mac), png)
            self._encode(mac)
            tag.update(delivered="", mode=mode)
            self.save()
        self._touch(mac)

    def command(self, mac: str, name: str) -> None:
        with self.lock:
            tag = self.tags[mac]
            if name == "refresh":
                tag["delivered"] = ""
            elif name == "clear":
                self.commands.pop(mac, None)
                if mac in self.pictures:
                    tag["delivered"] = self.pictures[mac].version.hex()
            else:
                # the number only tells this command from others when the tag confirms it
                self.commands[mac] = Offer(COMMAND_DATA, os.urandom(8), b"", COMMANDS[name])
            self.save()
        self._touch(mac)

    def import_tags(self, text: bytes) -> tuple[int, int]:
        """The old access point's tag list (a backup or /get_db) -> (added or updated, skipped)."""
        found: list[dict] = []

        def walk(node, depth: int = 0) -> None:
            if isinstance(node, dict) and "mac" in node:
                found.append(node)
            elif isinstance(node, (dict, list)) and depth < 6:
                for value in node.values() if isinstance(node, dict) else node:
                    walk(value, depth + 1)

        walk(json.loads(text))
        added = skipped = 0
        with self.lock:
            for item in found:
                try:
                    hw = int(item.get("hwType", -1))
                    if hw not in tagimage.TYPES:
                        raise ValueError
                    mac = clean_mac(str(item["mac"]))
                except (ValueError, TypeError):
                    skipped += 1
                    continue
                tag = self.tags.setdefault(mac, {"name": "", "delivered": ""})
                if "hw" not in tag:
                    tag["hw"] = hw
                    self._refit(mac)
                tag["name"] = clean_name(item.get("alias")) or tag["name"]
                if clean_name(item.get("room")):
                    tag["room"] = clean_name(item["room"])
                added += 1
            self.save()
        self.changed.set()
        for item in found:
            self.notify(str(item["mac"]).upper())
        return added, skipped

    def carrier(self, mac: str) -> str | None:
        """Which radio reaches a tag: the one that heard it last, else what its address and type say."""
        tag = self.tags[mac]
        hw = tag.get("hw")
        if tag.get("via"):
            return tag["via"]
        if mac.startswith("1337") or hw is not None and hw & 0xF0 == 0xB0:
            return tagimage.BLE
        return None if hw is None else tagimage.SUBGHZ if hw in tagimage.SUBGHZ_TYPES else tagimage.GHZ24

    def packed(self, mac: str) -> bool:
        with self.lock:
            return self._kind(mac).packed

    def reached_by(self, carrier: str) -> list[str]:
        """The tags this radio may have to answer; one that nobody has heard yet counts for all but Bluetooth."""
        with self.lock:
            fits = (carrier,) if carrier == tagimage.BLE else (carrier, None)
            return [mac for mac in self.tags if self.carrier(mac) in fits]

    def waiting(self, carrier: str | None = None) -> dict[str, Offer]:
        """What the tags do not have yet; a command goes before a picture."""
        with self.lock:
            if carrier:
                mine = set(self.reached_by(carrier))
                return {mac: offer for mac, offer in self.waiting().items() if mac in mine}
            out = {mac: p for mac, p in self.pictures.items()
                   if self.tags[mac]["delivered"] != p.version.hex()
                   and self.tags[mac].get("hw", tagimage.DEFAULT) in tagimage.TYPES}
            out.update(self.commands)
            return out

    def offer(self, mac: str, version: bytes) -> Offer | None:
        with self.lock:
            for source in (self.pictures, self.commands):
                if mac in source and source[mac].version == version:
                    return source[mac]
        return None

    def seen(self, mac: str, rssi: int, lqi: int, full: dict | None, via: str = tagimage.SUBGHZ) -> None:
        with self.lock:
            new = mac not in self.tags
            if new and not self._found(mac, full):
                return
            tag = self.tags[mac]
            moved = tag.get("via", via) != via or "hw" not in tag and "via" not in tag
            tag.update(seen=int(time.time()), rssi=rssi, lqi=lqi, via=via)
            if moved:
                self.changed.set()  # it belongs to another radio
            if full:
                changed = full["hw"] != tag.get("hw", tagimage.DEFAULT)
                tag.update(full)
                self.originals.pop(mac, None) if not changed else self._refit(mac)
                if changed:
                    self.changed.set()
            self.unsaved = True
            if new:
                self.save()
        self.history.checkin(mac, rssi, full["battery_mv"] if full else None)
        self.notify(mac)

    def delivered(self, mac: str, version: bytes) -> bool:
        with self.lock:
            if mac in self.commands and self.commands[mac].version == version:
                del self.commands[mac]
                self.changed.set()  # a picture may have waited behind it
            elif mac in self.pictures and self.pictures[mac].version == version:
                tag = self.tags[mac]
                self._keep_shown(mac)
                tag.update(delivered=version.hex(), sent_at=int(time.time()), updates=tag.get("updates", 0) + 1)
                self.save()
            else:
                return False  # something newer arrived meanwhile
        self.notify(mac)
        return True

    def raw(self, mac: str) -> bytes:
        """The picture as the original serves it: always both colour planes."""
        with self.lock:
            return self.pictures[mac].data.ljust(self._kind(mac).width * self._kind(mac).height // (4 if self._kind(mac).extras else 8), b"\0")

    def record(self, mac: str) -> dict:
        """One tag as the original's /get_db shows it (fillNode in tag_db.cpp)."""
        with self.lock:
            tag, picture = self.tags[mac], self.pictures.get(mac)
            pending = (mac in self.commands) + bool(picture and tag["delivered"] != picture.version.hex())
            seen, hw, kind = tag.get("seen", 0), tag.get("hw", tagimage.DEFAULT), self._kind(mac)
            return {
                "mac": mac, "hash": picture.version.hex() + "0" * 16 if picture else "0" * 32, "lastseen": seen,
                "nextupdate": 3216153600, "nextcheckin": seen + 60 if seen else 0, "pending": pending,
                "alias": tag["name"], "contentMode": tag.get("mode", CONTENT_IMAGE) if picture else CONTENT_NONE,
                "LQI": tag.get("lqi", 0), "RSSI": tag.get("rssi", 0), "temperature": tag.get("temperature", 0),
                "batteryMv": tag.get("battery_mv", 0), "hwType": hw,
                "wakeupReason": tag.get("wakeup", 0), "capabilities": tag.get("caps", 0), "modecfgjson": "",
                "isexternal": False, "apip": "0.0.0.0", "rotate": tag.get("rotate", 0), "lut": tag.get("lut", 0),
                "invert": tag.get("invert", 0), "updatecount": tag.get("updates", 0),
                "updatelast": tag.get("sent_at", 0), "ch": tag.get("channel", 0), "ver": tag.get("version", 0),
                "imgtype": (tagimage.RAW_2BPP if kind.extras else tagimage.RAW_1BPP) if picture else 0, "imgcrc": -1,
                # only this server has these
                "room": tag.get("room", ""), "shown": tag.get("shown", ""), "width": kind.width, "height": kind.height,
                "accent": kind.accent_name, "supported": hw in tagimage.TYPES,
                "model": "" if "hw" not in tag else kind.name if hw in tagimage.TYPES else f"Type {hw:02X}",
            }

    def records(self) -> list[dict]:
        with self.lock:
            return [self.record(mac) for mac in self.tags]

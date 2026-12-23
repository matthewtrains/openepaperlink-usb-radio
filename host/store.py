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

CHROMA29 = 0x82
MAX_PIXELS = 50_000_000
COMMAND_DATA = 0xAF
COMMANDS = {"reboot": 0, "scan": 1, "reset": 2}
CONTENT_NONE, CONTENT_IMAGE = 0, 24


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


def convert_picture(data: bytes, dither: bool, rotate: int, invert: bool) -> bytes:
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
    size = (tagimage.WIDTH, tagimage.HEIGHT)
    if img.size != size:
        img = ImageOps.pad(img, size, color="white")
    if invert:
        img = ImageOps.invert(img)
    out = io.BytesIO()
    tagimage.reduce_colours(img, dither).convert("RGB").save(out, "PNG")
    return out.getvalue()


class Store:
    def __init__(self, folder: str | pathlib.Path):
        self.folder = pathlib.Path(folder)
        (self.folder / "images").mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.changed = threading.Event()  # the radio has to be told something
        self.notify = lambda mac: None  # the web page has to be told something
        self.unsaved = False
        self.pictures: dict[str, Offer] = {}
        self.commands: dict[str, Offer] = {}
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

    def _encode(self, mac: str) -> None:
        with Image.open(self.image_path(mac)) as img:
            kind, data = tagimage.encode(img)
        self.pictures[mac] = Offer(kind, tagimage.version(data), data)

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
            self.image_path(mac).unlink(missing_ok=True)
            self.shown_path(mac).unlink(missing_ok=True)
            self.save()
        self.history.forget(mac)
        self.changed.set()

    def set_picture(self, mac: str, picture: bytes, dither: bool = True, mode: int = CONTENT_IMAGE) -> None:
        with self.lock:
            tag = dict(self.tags[mac])
        png = convert_picture(picture, dither, tag.get("rotate", 0), tag.get("invert", 0) == 1)
        with self.lock:
            tag = self.tags[mac]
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
                    if int(item.get("hwType", -1)) != CHROMA29:
                        raise ValueError
                    mac = clean_mac(str(item["mac"]))
                except (ValueError, TypeError):
                    skipped += 1
                    continue
                tag = self.tags.setdefault(mac, {"name": "", "delivered": ""})
                tag["name"] = clean_name(item.get("alias")) or tag["name"]
                if clean_name(item.get("room")):
                    tag["room"] = clean_name(item["room"])
                added += 1
            self.save()
        self.changed.set()
        for item in found:
            self.notify(str(item["mac"]).upper())
        return added, skipped

    def waiting(self) -> dict[str, Offer]:
        """What the tags do not have yet; a command goes before a picture."""
        with self.lock:
            out = {mac: p for mac, p in self.pictures.items()
                   if self.tags[mac]["delivered"] != p.version.hex()
                   and self.tags[mac].get("hw", CHROMA29) == CHROMA29}
            out.update(self.commands)
            return out

    def offer(self, mac: str, version: bytes) -> Offer | None:
        with self.lock:
            for source in (self.pictures, self.commands):
                if mac in source and source[mac].version == version:
                    return source[mac]
        return None

    def seen(self, mac: str, rssi: int, lqi: int, full: dict | None) -> None:
        with self.lock:
            tag = self.tags.get(mac)
            if tag is None:
                return
            tag.update(seen=int(time.time()), rssi=rssi, lqi=lqi)
            if full:
                if full["hw"] != tag.get("hw", CHROMA29):
                    self.changed.set()
                tag.update(full)
            self.unsaved = True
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
            return self.pictures[mac].data.ljust(tagimage.WIDTH * tagimage.HEIGHT // 4, b"\0")

    def record(self, mac: str) -> dict:
        """One tag as the original's /get_db shows it (fillNode in tag_db.cpp)."""
        with self.lock:
            tag, picture = self.tags[mac], self.pictures.get(mac)
            pending = (mac in self.commands) + bool(picture and tag["delivered"] != picture.version.hex())
            seen = tag.get("seen", 0)
            return {
                "mac": mac, "hash": picture.version.hex() + "0" * 16 if picture else "0" * 32, "lastseen": seen,
                "nextupdate": 3216153600, "nextcheckin": seen + 60 if seen else 0, "pending": pending,
                "alias": tag["name"], "contentMode": tag.get("mode", CONTENT_IMAGE) if picture else CONTENT_NONE,
                "LQI": tag.get("lqi", 0), "RSSI": tag.get("rssi", 0), "temperature": tag.get("temperature", 0),
                "batteryMv": tag.get("battery_mv", 0), "hwType": tag.get("hw", CHROMA29),
                "wakeupReason": tag.get("wakeup", 0), "capabilities": tag.get("caps", 0), "modecfgjson": "",
                "isexternal": False, "apip": "0.0.0.0", "rotate": tag.get("rotate", 0), "lut": tag.get("lut", 0),
                "invert": tag.get("invert", 0), "updatecount": tag.get("updates", 0),
                "updatelast": tag.get("sent_at", 0), "ch": tag.get("channel", 0), "ver": tag.get("version", 0),
                "imgtype": tagimage.RAW_2BPP if picture else 0, "imgcrc": -1,
                "room": tag.get("room", ""), "shown": tag.get("shown", ""),  # only this server has these
            }

    def records(self) -> list[dict]:
        with self.lock:
            return [self.record(mac) for mac in self.tags]

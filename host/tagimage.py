"""Images for the tag types of OpenEPaperLink, as its access point makes them."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont, ImageOps

RAW_1BPP, RAW_2BPP = 0x20, 0x21
WHITE, BLACK, RED, YELLOW, GREY = (255, 255, 255), (0, 0, 0), (255, 0, 0), (255, 255, 0), (150, 150, 150)
NAMES = {RED: "red", YELLOW: "yellow", GREY: "gray"}
SUBGHZ, GHZ24, BLE = "subghz", "24ghz", "ble"  # how a tag talks


PACKED_ORDER = ("black", "white", "yellow", "red")


@dataclass(frozen=True)
class TagType:
    name: str
    width: int
    height: int
    turn: int = 0  # how the panel is wired against how the tag is looked at (rotatebuffer in the original)
    extras: tuple[tuple[int, int, int], ...] = (RED,)  # the colours besides white and black
    shortlut: int = 0
    packed: bool = False  # two bits for each pixel instead of one plane after the other

    @property
    def size(self) -> tuple[int, int]:
        return self.width, self.height

    @property
    def palette(self) -> list[tuple[int, int, int]]:
        return [WHITE, BLACK, *self.extras]

    @property
    def accent(self) -> tuple[int, int, int]:
        return self.extras[0] if self.extras else BLACK

    @property
    def accent_name(self) -> str:
        return NAMES.get(self.accent, "")

    def as_json(self) -> dict:
        """The type file OpenEPaperLink's page and the Home Assistant integration ask for."""
        colours = {"white": list(WHITE), "black": list(BLACK)} | {NAMES[c]: list(c) for c in self.extras}
        if self.packed:  # the numbers in its pictures follow this order
            colours = {name: colours[name] for name in PACKED_ORDER}
        return {"version": 3, "name": self.name, "width": self.width, "height": self.height,
                "rotatebuffer": self.turn, "bpp": 5 if self.packed else 2 if self.extras else 1, "colortable": colours,
                "shortlut": self.shortlut, "contentids": [24, 25], "usetemplate": 0}


# From resources/tagtypes in OpenEPaperLink. First the sub-GHz ones.
TYPES = {
    0x80: TagType('Chroma 7.4"', 640, 384, shortlut=1),
    0x81: TagType('Chroma Aeon 74 7.4"', 800, 480),
    0x82: TagType('Chroma29 2.9"', 296, 128, turn=1),
    0x83: TagType('Chroma42 4.2"', 400, 300),
    0x84: TagType('Chroma60 5.8"', 600, 448),
    0x85: TagType('Chroma21 2.1"', 212, 104, turn=1, extras=(YELLOW,)),
}
SUBGHZ_TYPES = frozenset(TYPES)

# 2.4 GHz and Bluetooth, through an ESP32-C6. UNTESTED on real tags. Left out: types with more than four colours,
# segments or a TFT, and the original's own experiments. Name, width, height, turn, extra colours, shortlut.
_MORE = {
    0x00: ('M2 1.54"', 152, 152, 0, 'r', 2),
    0x01: ('M2 2.9"', 296, 128, 1, 'r', 2),
    0x02: ('M2 4.2"', 400, 300, 0, 'r', 1),
    0x03: ('M2 2.2"', 212, 104, 1, 'r', 2),
    0x04: ('M2 2.6"', 296, 152, 1, 'r', 2),
    0x05: ('M2 7.4"', 640, 384, 0, 'r', 1),
    0x06: ('Opticon 2.2"', 250, 128, 3, 'ry', 0),
    0x07: ('Opticon 2.9"', 296, 128, 3, 'ry', 2),
    0x08: ('Opticon 4.2"', 400, 300, 2, 'r', 1),
    0x09: ('Opticon 7.5"', 640, 384, 2, 'r', 1),
    0x11: ('M2 2.9" (UC8151)', 296, 128, 1, 'r', 0),
    0x12: ('M2 4.2" UC', 400, 300, 0, 'r', 1),
    0x21: ('ST-GM29XXF 2.9"', 296, 128, 1, '', 0),
    0x22: ('M2 2.7"', 264, 176, 1, 'r', 0),
    0x26: ('M2 7.5" BW', 640, 384, 0, '', 1),
    0x27: ('ST-GM29MT1 2.9"', 296, 128, 1, '', 0),
    0x28: ('M3 1.6" BWRY', 168, 168, 0, 'ry', 2),
    0x29: ('M3 2.4" BWRY', 296, 168, 3, 'ry', 2),
    0x2A: ('M3 3.0" BWRY', 400, 168, 3, 'ry', 2),
    0x2B: ('M3 2.9" BWRY', 384, 168, 3, 'ry', 0),
    0x2C: ('M3 4.3" BWRY', 522, 152, 3, 'ry', 0),
    0x2D: ('M3 12.2"', 960, 768, 2, 'r', 2),
    0x2E: ('M3 9.7"', 960, 672, 2, 'r', 2),
    0x2F: ('M3 4.3"', 522, 152, 3, 'r', 0),
    0x30: ('M3 1.6"', 200, 200, 0, 'r', 0),
    0x31: ('M3 2.2"', 296, 160, 3, 'r', 0),
    0x32: ('M3 2.6"', 360, 184, 3, 'r', 0),
    0x33: ('M3 2.9"', 384, 168, 3, 'r', 2),
    0x34: ('M3 4.2"', 400, 300, 0, 'r', 0),
    0x35: ('M3 6.0"', 600, 448, 0, 'r', 0),
    0x36: ('M3 7.5"', 800, 480, 0, 'r', 0),
    0x37: ('M3 11.6"', 960, 640, 2, 'r', 0),
    0x38: ('M3 8.2" BWRY', 1024, 576, 2, 'ry', 0),
    0x3C: ('M3 4.2" BWY', 400, 300, 0, 'y', 0),
    0x40: ('M3 2.9" BW', 384, 168, 3, '', 0),
    0x41: ('M3 5.85"', 792, 272, 0, 'r', 0),
    0x42: ('M3 5.85" BW', 792, 272, 0, '', 0),
    0x43: ('M3 1.3" Peghook', 144, 200, 0, 'r', 0),
    0x44: ('M3 5.81" BW', 720, 256, 1, '', 0),
    0x45: ('M3 2.2 Lite"', 250, 128, 3, 'r', 0),
    0x46: ('M3 2.2" BW', 296, 160, 3, '', 0),
    0x47: ('M3 2.7"', 300, 200, 3, 'r', 0),
    0x48: ('M3 5.81" BWR', 720, 256, 1, 'r', 0),
    0x49: ('M3 5.81" V2 BWR', 720, 256, 0, 'r', 0),
    0x4A: ('M3 1.6" 200px BWRY', 200, 200, 0, 'ry', 0),
    0x4B: ('M3 2.2" BWRY', 296, 160, 3, 'ry', 0),
    0x4C: ('M3 7.5" BWRY', 800, 480, 0, 'ry', 0),
    0x4D: ('M3 11.6" BWRY', 960, 640, 0, 'ry', 0),
    0x4E: ('M3 2.6" BW', 360, 184, 3, '', 0),
    0x4F: ('M3 2.6" BWRY', 360, 184, 3, 'ry', 0),
    0x50: ('HD150 5.83" BWR', 648, 480, 0, 'r', 0),
    0x53: ('M3 3.5" BWRY RTL', 480, 224, 3, 'ry', 0),
    0x54: ('HS BW 2.13"', 256, 128, 1, '', 0),
    0x55: ('HS BWR 2.13"', 256, 128, 1, 'r', 0),
    0x56: ('HS BWR 2.66"', 296, 152, 1, 'r', 0),
    0x57: ('TLSR BWR 1.54"', 200, 200, 1, 'r', 2),
    0x58: ('TLSR BW 2.13"', 256, 128, 1, '', 0),
    0x59: ('TLSR BWR 2.13"', 264, 136, 1, 'rg', 0),
    0x5A: ('HS BW 2.13" LowRes', 212, 104, 1, '', 0),
    0x60: ('HS BWY 3.5"', 384, 184, 1, 'y', 0),
    0x61: ('HS BWR 3.5"', 384, 184, 1, 'r', 0),
    0x62: ('HS BW 3.5"', 384, 184, 1, '', 0),
    0x63: ('TLSR BWR 4.2"', 400, 300, 0, 'r', 0),
    0x66: ('HS BWY 7.5"', 800, 480, 2, 'y', 0),
    0x67: ('HS 2.00" BWY', 152, 200, 1, 'y', 2),
    0x68: ('HS BWY 3.46"', 480, 176, 1, 'y', 0),
    0x69: ('TLSR BW 2.13"', 250, 136, 1, '', 0),
    0x6A: ('HS BWR 5.83"', 648, 480, 0, 'r', 0),
    0x6B: ('HS BWRY 7.5"', 800, 480, 2, 'ry', 0),
    0x6C: ('HS BWRY 2.00"', 152, 200, 1, 'ry', 0),
    0x6D: ('HS BWRY 3.5"', 384, 184, 1, 'ry', 0),
    0x6E: ('HS BWRY 2.9"', 296, 128, 1, 'ry', 0),
    0x6F: ('HS BWRY 2.60"', 296, 152, 1, 'ry', 0),
    0x70: ('HS 2.9" HighRes', 384, 168, 1, 'r', 0),
    0x71: ('HS 2.13" BWR High Res', 296, 144, 1, 'r', 2),
    0x72: ('11.6" BWR', 960, 640, 0, 'r', 0),
    0x73: ('7.5" BWR', 880, 528, 0, 'r', 0),
    0x74: ('13.3" BWR', 960, 680, 0, 'r', 0),
    0x90: ('M3 4.2" BWRY', 400, 300, 0, 'ry', 0),
    0x91: ('M3 1.6" 200px BWRY', 200, 200, 3, 'ry', 0),
    0x92: ('M3 3.5" BWRY', 384, 184, 3, 'ry', 0),
    0x93: ('M3 6.0" BWRY', 600, 448, 0, 'ry', 0),
    0x94: ('M3 5.85" BWRY', 792, 272, 0, 'ry', 0),
    0xB0: ('Gicisky BLE EPD BW 2.13"', 250, 128, 3, '', 0),
    0xB1: ('Gicisky BLE EPD BWR 2.13"', 250, 128, 3, 'r', 0),
    0xB2: ('Gicisky BLE EPD BW 2.9"', 296, 128, 1, '', 0),
    0xB3: ('Gicisky BLE EPD BWR 2.9"', 296, 128, 1, 'r', 0),
    0xB5: ('Gicisky BLE EPD BWR 4.2"', 400, 300, 0, 'r', 0),
    0xBA: ('Gicisky BLE TFT 2.13"', 250, 136, 1, '', 0),
    0xBB: ('Gicisky BLE EPD BWRY 2.9"', 296, 128, 1, 'yr', 0),
    0xBD: ('BLE EPD BWR 2.9" Silabs', 384, 168, 1, 'r', 0),
}
_LETTERS = {"r": RED, "y": YELLOW, "g": GREY}
TYPES |= {number: TagType(name, width, height, turn, tuple(_LETTERS[c] for c in extras), lut, packed=number == 0xBB)
          for number, (name, width, height, turn, extras, lut) in _MORE.items()}
DEFAULT = 0x82  # assumed until a tag has said what it is


def test_image(number: int, stamp: str, title: str = "USB radio test", kind: TagType = TYPES[DEFAULT]) -> Image.Image:
    WIDTH, HEIGHT = kind.size
    img = Image.new("RGB", kind.size, "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, WIDTH - 1, 30), fill=kind.accent)
    draw.text((8, 5), title, font=ImageFont.load_default(20),
              fill="black" if kind.accent in (YELLOW, GREY) else "white")
    draw.text((8, 38), f"Image {number}", font=ImageFont.load_default(36), fill="black")
    draw.text((8, 80), stamp, font=ImageFont.load_default(18), fill="black")
    draw.rectangle((WIDTH - 40, HEIGHT - 40, WIDTH - 8, HEIGHT - 8), fill="black")  # shows orientation
    draw.rectangle((0, 0, WIDTH - 1, HEIGHT - 1), outline="black")
    return img


def load_image(path: str, kind: TagType = TYPES[DEFAULT]) -> Image.Image:
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    return ImageOps.pad(img, kind.size, color="white")


def reduce_colours(img: Image.Image, dither: bool = True, kind: TagType = TYPES[DEFAULT]) -> Image.Image:
    pal = Image.new("P", (1, 1))
    pal.putpalette([c for rgb in kind.palette for c in rgb] + [255, 255, 255] * (256 - len(kind.palette)))
    return img.convert("RGB").quantize(
        palette=pal, dither=Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE)


def encode(img: Image.Image, kind: TagType = TYPES[DEFAULT]) -> tuple[int, bytes]:
    """-> (data type, data): the black plane, then the red or yellow plane if it has anything in it.

    A fourth colour is a pixel that is set in both planes."""
    if img.size != kind.size:
        raise ValueError(f"image must be {kind.width} x {kind.height}")
    indexed = reduce_colours(img, kind=kind)
    if kind.turn:  # 1 is a quarter counter-clockwise, 3 clockwise
        indexed = indexed.transpose((Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270)[kind.turn - 1])
    if kind.packed:
        number = [PACKED_ORDER.index({WHITE: "white", BLACK: "black"}.get(c) or NAMES[c]) for c in kind.palette]
        pixels = indexed.point(number + [1] * (256 - len(number))).tobytes()
        return RAW_2BPP, bytes(pixels[i] << 6 | pixels[i + 1] << 4 | pixels[i + 2] << 2 | pixels[i + 3]
                               for i in range(0, len(pixels), 4))
    # one bit for each pixel, the first in the highest bit, every row filled up to whole bytes
    planes = [indexed.point([255 * (value in colour) for value in range(256)], "1").tobytes()
              for colour in ((1, 3), (2, 3))]
    if any(planes[1]):
        return RAW_2BPP, planes[0] + planes[1]
    return RAW_1BPP, planes[0]


def version(data: bytes) -> bytes:
    """What the tag compares to see whether an image is new."""
    return hashlib.md5(data).digest()[:8]

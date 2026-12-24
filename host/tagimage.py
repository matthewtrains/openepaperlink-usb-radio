"""Images for every sub-GHz tag type of OpenEPaperLink, as its access point makes them."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont, ImageOps

RAW_1BPP, RAW_2BPP = 0x20, 0x21
WHITE, BLACK, RED, YELLOW = (255, 255, 255), (0, 0, 0), (255, 0, 0), (255, 255, 0)


@dataclass(frozen=True)
class TagType:
    name: str
    width: int
    height: int
    sideways: bool = False  # the panel is wired a quarter turn from how the tag is looked at
    accent: tuple[int, int, int] = RED
    shortlut: int = 0

    @property
    def size(self) -> tuple[int, int]:
        return self.width, self.height

    @property
    def palette(self) -> list[tuple[int, int, int]]:
        return [WHITE, BLACK, self.accent]

    @property
    def accent_name(self) -> str:
        return "yellow" if self.accent == YELLOW else "red"

    def as_json(self) -> dict:
        """The type file OpenEPaperLink's page and the Home Assistant integration ask for."""
        return {"version": 3, "name": self.name, "width": self.width, "height": self.height,
                "rotatebuffer": int(self.sideways), "bpp": 2,
                "colortable": {"white": list(WHITE), "black": list(BLACK), self.accent_name: list(self.accent)},
                "shortlut": self.shortlut, "contentids": [24, 25], "usetemplate": 0}


# From resources/tagtypes in OpenEPaperLink. Its other types use 2.4 GHz or Bluetooth, which this radio does not have.
TYPES = {
    0x80: TagType('Chroma 7.4"', 640, 384, shortlut=1),
    0x81: TagType('Chroma Aeon 74 7.4"', 800, 480),
    0x82: TagType('Chroma29 2.9"', 296, 128, sideways=True),
    0x83: TagType('Chroma42 4.2"', 400, 300),
    0x84: TagType('Chroma60 5.8"', 600, 448),
    0x85: TagType('Chroma21 2.1"', 212, 104, sideways=True, accent=YELLOW),
}
DEFAULT = 0x82  # assumed until a tag has said what it is


def test_image(number: int, stamp: str, title: str = "USB radio test", kind: TagType = TYPES[DEFAULT]) -> Image.Image:
    WIDTH, HEIGHT = kind.size
    img = Image.new("RGB", kind.size, "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, WIDTH - 1, 30), fill=kind.accent)
    draw.text((8, 5), title, font=ImageFont.load_default(20),
              fill="black" if kind.accent == YELLOW else "white")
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
    pal.putpalette([c for rgb in kind.palette for c in rgb] + [255, 255, 255] * 253)
    return img.convert("RGB").quantize(
        palette=pal, dither=Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE)


def encode(img: Image.Image, kind: TagType = TYPES[DEFAULT]) -> tuple[int, bytes]:
    """-> (data type, data): the black plane, then the red or yellow plane if it has anything in it."""
    if img.size != kind.size:
        raise ValueError(f"image must be {kind.width} x {kind.height}")
    indexed = reduce_colours(img, kind=kind)
    if kind.sideways:  # a quarter counter-clockwise
        indexed = indexed.transpose(Image.Transpose.ROTATE_90)
    # one bit for each pixel, the first in the highest bit, every row filled up to whole bytes
    planes = [indexed.point([255 * (value == colour) for value in range(256)], "1").tobytes() for colour in (1, 2)]
    if any(planes[1]):
        return RAW_2BPP, planes[0] + planes[1]
    return RAW_1BPP, planes[0]


def version(data: bytes) -> bytes:
    """What the tag compares to see whether an image is new."""
    return hashlib.md5(data).digest()[:8]

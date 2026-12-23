"""Images for the Chroma29 (296 x 128, black/white/red), as OpenEPaperLink's access point makes them."""

from __future__ import annotations

import hashlib

from PIL import Image, ImageDraw, ImageFont, ImageOps

WIDTH, HEIGHT = 296, 128
RAW_1BPP, RAW_2BPP = 0x20, 0x21
PALETTE = [(255, 255, 255), (0, 0, 0), (255, 0, 0)]  # white, black, red


def test_image(number: int, stamp: str, title: str = "USB radio test") -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, WIDTH - 1, 30), fill=PALETTE[2])
    draw.text((8, 5), title, font=ImageFont.load_default(20), fill="white")
    draw.text((8, 38), f"Image {number}", font=ImageFont.load_default(36), fill="black")
    draw.text((8, 92), stamp, font=ImageFont.load_default(18), fill="black")
    draw.rectangle((WIDTH - 40, HEIGHT - 40, WIDTH - 8, HEIGHT - 8), fill="black")  # shows orientation
    draw.rectangle((0, 0, WIDTH - 1, HEIGHT - 1), outline="black")
    return img


def load_image(path: str) -> Image.Image:
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    return ImageOps.pad(img, (WIDTH, HEIGHT), color="white")


def reduce_colours(img: Image.Image, dither: bool = True) -> Image.Image:
    pal = Image.new("P", (1, 1))
    pal.putpalette([c for rgb in PALETTE for c in rgb] + [255, 255, 255] * 253)
    return img.convert("RGB").quantize(
        palette=pal, dither=Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE)


def encode(img: Image.Image) -> tuple[int, bytes]:
    """-> (data type, data): the black plane, then the red plane if there is any red."""
    if img.size != (WIDTH, HEIGHT):
        raise ValueError(f"image must be {WIDTH} x {HEIGHT}")
    indexed = reduce_colours(img)
    # The panel is 128 wide and 296 high: turn the image a quarter counter-clockwise
    indexed = indexed.transpose(Image.Transpose.ROTATE_90)
    pixels = indexed.tobytes()
    planes = []
    for colour in (1, 2):
        plane = bytearray(len(pixels) // 8)
        for i, value in enumerate(pixels):
            if value == colour:
                plane[i // 8] |= 0x80 >> (i % 8)
        planes.append(bytes(plane))
    if any(planes[1]):
        return RAW_2BPP, planes[0] + planes[1]
    return RAW_1BPP, planes[0]


def version(data: bytes) -> bytes:
    """What the tag compares to see whether an image is new."""
    return hashlib.md5(data).digest()[:8]

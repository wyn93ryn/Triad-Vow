"""Floral corner sprays joined by a thin vine, drawn by the firmware over every frame.

Two 1-bit layers for the black/white/red panel: red blossoms, and black leaves,
stems, vine and flower centres. At 296x128 shapes have to be placed pixel by
pixel to read as flowers, so the spray is pixel art (R = red, K = black). It is
drawn once for the top-left corner and mirrored into the other three.
"""
from __future__ import annotations

from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from layout import HEIGHT, WIDTH

TILE_W, TILE_H = 48, 40  # corner spray size in pixels
VINE = 3  # vine line distance from the panel edge, in pixels
GAP = 3  # minimum clear space between text and the border, in pixels

# The pause badge, drawn by the firmware in the bottom-right corner when the
# frame is paused: a red 11 px square with two white bars, ringed in white.
# Inside the corner spray, so it covers no flowers; text keeps off it too.
PAUSE_X, PAUSE_Y, PAUSE_SIZE = 274, 104, 11

BIG = """
.....RRR.....
....RRRRR....
.RR.RRRRR.RR.
RRRR.RRR.RRRR
RRRRR.R.RRRRR
.RRRR.K.RRRR.
..RR.KKK.RR..
....RRKRR....
...RRR.RRR...
..RRRR.RRRR..
..RRRR.RRRR..
...RRR.RRR...
....R...R....
"""

SMALL = """
..RRR..
.RRRRR.
RR.R.RR
RRRKRRR
RR.R.RR
.RRRRR.
..RRR..
"""

LEAF = """
.....KKK
...KKKKK
.KKKKKK.
KKKKK...
KK......
"""

BUD = """
.RR.
RRRR
.KK.
"""


def _rows(sprite: str, transpose: bool = False) -> list[str]:
    rows = sprite.strip("\n").split("\n")
    return ["".join(r[i] for r in rows) for i in range(len(rows[0]))] if transpose else rows


def _stamp(black: Image.Image, red: Image.Image, sprite: str, x: int, y: int, transpose: bool = False) -> None:
    """Draw a sprite; a later sprite replaces whatever ink is under its own pixels."""
    for j, row in enumerate(_rows(sprite, transpose)):
        for i, c in enumerate(row):
            if c == "R":
                red.putpixel((x + i, y + j), 0)
                black.putpixel((x + i, y + j), 255)
            elif c == "K":
                black.putpixel((x + i, y + j), 0)
                red.putpixel((x + i, y + j), 255)


def _tile() -> tuple[Image.Image, Image.Image]:
    """Top-left spray as (black, red) mode 'L' images, 0 = ink."""
    black = Image.new("L", (TILE_W, TILE_H), 255)
    red = Image.new("L", black.size, 255)
    stems = ImageDraw.Draw(black)
    # Stems from the big blossom out to where the vine line takes over.
    stems.line([(13, 6), (18, 4), (24, VINE), (TILE_W - 1, VINE)], fill=0)
    stems.line([(6, 13), (4, 18), (VINE, 24), (VINE, TILE_H - 1)], fill=0)
    _stamp(black, red, LEAF, 14, 3)
    _stamp(black, red, LEAF, 3, 14, transpose=True)
    _stamp(black, red, SMALL, 24, 1)
    _stamp(black, red, SMALL, 0, 22)
    _stamp(black, red, BIG, 1, 1)
    _stamp(black, red, BUD, 34, 0)
    _stamp(black, red, BUD, 0, 33, transpose=True)
    return black, red


def _place(tile: Image.Image) -> Image.Image:
    """Mirror the top-left tile into all four corners of a full-size image."""
    full = Image.new("L", (WIDTH, HEIGHT), 255)
    lr, tb = Image.Transpose.FLIP_LEFT_RIGHT, Image.Transpose.FLIP_TOP_BOTTOM
    full.paste(tile, (0, 0))
    full.paste(tile.transpose(lr), (WIDTH - TILE_W, 0))
    full.paste(tile.transpose(tb), (0, HEIGHT - TILE_H))
    full.paste(tile.transpose(lr).transpose(tb), (WIDTH - TILE_W, HEIGHT - TILE_H))
    return full


def _to_1bit(image: Image.Image) -> Image.Image:
    return image.convert("1", dither=Image.Dither.NONE)


@lru_cache(maxsize=None)
def layers() -> tuple[Image.Image, Image.Image]:
    """(black, red) as mode '1' images, 0 = ink, like layout.render(). They never overlap."""
    tile_black, tile_red = _tile()
    black, red = _place(tile_black), _place(tile_red)
    vine = ImageDraw.Draw(black)
    vine.line([(TILE_W, VINE), (WIDTH - TILE_W - 1, VINE)], fill=0)
    vine.line([(TILE_W, HEIGHT - 1 - VINE), (WIDTH - TILE_W - 1, HEIGHT - 1 - VINE)], fill=0)
    vine.line([(VINE, TILE_H), (VINE, HEIGHT - TILE_H - 1)], fill=0)
    vine.line([(WIDTH - 1 - VINE, TILE_H), (WIDTH - 1 - VINE, HEIGHT - TILE_H - 1)], fill=0)
    return _to_1bit(black), _to_1bit(red)


def pause_box() -> tuple[int, int, int, int]:
    """The pause badge with its white ring, inclusive (x0, y0, x1, y1)."""
    return (PAUSE_X - 1, PAUSE_Y - 1, PAUSE_X + PAUSE_SIZE, PAUSE_Y + PAUSE_SIZE)


@lru_cache(maxsize=None)
def keepout() -> Image.Image:
    """Mode '1' mask, 1 = text must not ink here: the border and the pause badge,
    grown by GAP pixels."""
    black, red = layers()
    ink = ImageChops.invert(ImageChops.multiply(black.convert("L"), red.convert("L")))
    ImageDraw.Draw(ink).rectangle(pause_box(), fill=255)
    return _to_1bit(ink.filter(ImageFilter.MaxFilter(2 * GAP + 1)))


def preview(text: Image.Image) -> Image.Image:
    """RGB picture of what the 3-colour panel shows: text plus border."""
    black, red = layers()
    out = Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255))
    out.paste((200, 30, 30), mask=ImageChops.invert(red.convert("L")))
    ink = ImageChops.multiply(text.convert("L"), black.convert("L"))
    out.paste((0, 0, 0), mask=ImageChops.invert(ink))
    return out

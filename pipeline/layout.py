"""Text layout and 1-bit rasterisation for the 296x128 panel."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import Image, ImageChops, ImageDraw, ImageFont

WIDTH, HEIGHT = 296, 128
FRAME_BYTES = WIDTH * HEIGHT // 8  # 4736

FONTS = Path(__file__).resolve().parent.parent / "fonts"
# Pretendard GOV: even strokes that stay clear on a 1-bit panel (fonts/LICENSE-pretendard.txt).
QUOTE_FONT = FONTS / "PretendardGOV-Bold.ttf"
AUTHOR_FONT = FONTS / "PretendardGOV-Medium.ttf"

MARGIN_X, MARGIN_Y = 14, 9
MAX_SIZE, MIN_SIZE = 32, 17
AUTHOR_SIZE = 13
AUTHOR_GAP = 9
LINE_SPACING = 1.32
# English under the Korean (a quote's "en"): smaller, in the author font.
EN_FONT = AUTHOR_FONT
KO_MAX_WITH_EN = 24
EN_SIZES = (12, 11)  # below 11 px Latin is too small to read on the panel
# Pretendard has no hinting: from 12 px smooth-and-cut spaces letters evenly,
# at 11 px FreeType's 1-bit autohinting keeps strokes whole.
EN_SMOOTH_FROM = 12
EN_LINE_SPACING = 1.25
EN_GAP = 5
# Rasterise anti-aliased, then cut to 1 bit. Above 128 keeps thin strokes solid.
THRESHOLD = 150


class LayoutError(ValueError):
    """The text cannot be shown properly on the panel."""


@dataclass(frozen=True)
class Layout:
    size: int
    lines: list[str]


@lru_cache(maxsize=None)
def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


@lru_cache(maxsize=None)
def _codepoints(path: Path) -> frozenset[int]:
    return frozenset(TTFont(path).getBestCmap())


def check_glyphs(text: str, path: Path) -> None:
    """Fail loudly instead of drawing missing-glyph boxes."""
    missing = sorted({c for c in text if c != "\n" and ord(c) not in _codepoints(path)})
    if missing:
        raise LayoutError(f"{path.name} has no glyph for {missing} in {text!r}")


def _wrap(paragraph: str, font: ImageFont.FreeTypeFont, width: float) -> list[str] | None:
    """Greedy wrap at spaces only: Korean reads badly when a word is split."""
    lines, current = [], ""
    for word in paragraph.split():
        if font.getlength(word) > width:
            return None
        candidate = f"{current} {word}".strip()
        if font.getlength(candidate) <= width:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _wrap_balanced(paragraph: str, font: ImageFont.FreeTypeFont, width: int) -> list[str] | None:
    """Fewest lines that fit, then the narrowest width that keeps that count."""
    best = _wrap(paragraph, font, width)
    if not best or len(best) == 1:
        return best
    lo, hi = 1, width
    while lo < hi:
        mid = (lo + hi) // 2
        lines = _wrap(paragraph, font, mid)
        if lines is not None and len(lines) <= len(best):
            hi = mid
        else:
            lo = mid + 1
    return _wrap(paragraph, font, lo)


def _lines(text: str, path: Path, size: int, max_w: int, balanced: bool = True) -> list[str] | None:
    """`text` wrapped at `size`, keeping its own line breaks; None if a word is too wide.

    balanced=False is the quick greedy wrap. It gives the same number of lines,
    so callers use it to rule sizes out before paying for the balanced one.
    """
    font = _font(path, size)
    wrap = _wrap_balanced if balanced else _wrap
    lines: list[str] = []
    for paragraph in text.split("\n"):
        wrapped = wrap(paragraph, font, max_w)
        if wrapped is None:
            return None
        lines += wrapped
    return lines


def fit(text: str, max_w: int, max_h: int, path: Path = QUOTE_FONT, max_size: int = MAX_SIZE) -> Layout:
    for size in range(max_size, MIN_SIZE - 1, -1):
        quick = _lines(text, path, size, max_w, balanced=False)
        if quick is not None and len(quick) * size * LINE_SPACING <= max_h:
            return Layout(size, _lines(text, path, size, max_w))
    raise LayoutError(f"does not fit even at {MIN_SIZE}px, shorten it: {text!r}")


def render(
    text: str, author: str = "", dash: str = "— ", avoid: Image.Image | None = None, en: str = ""
) -> Image.Image:
    """Return a mode-'1' image: black text on white paper.

    `avoid` is a mode-'1' mask (1 = keep clear), e.g. border.keepout(): the
    largest size whose text stays off it is used. `en` is an English line set
    smaller under the Korean.
    """
    text, author = text.strip(), author.strip()
    if not text:
        raise LayoutError("empty quote")
    check_glyphs(text, QUOTE_FONT)
    footer = f"{dash}{author}" if author else ""
    check_glyphs(footer, AUTHOR_FONT)

    footer_h = AUTHOR_SIZE + AUTHOR_GAP if footer else 0
    if en.strip():
        return _render_bilingual(text, en.strip(), footer, footer_h, avoid)
    size = MAX_SIZE
    while True:
        layout = fit(text, WIDTH - 2 * MARGIN_X, HEIGHT - 2 * MARGIN_Y - footer_h, max_size=size)
        image = _draw(layout, footer, footer_h)
        if avoid is None or not touches(image, avoid):
            return image
        if layout.size == MIN_SIZE:
            raise LayoutError(f"runs into the border even at {MIN_SIZE}px, shorten it: {text!r}")
        size = layout.size - 1


def _draw(layout: Layout, footer: str, footer_h: int) -> Image.Image:
    gray = Image.new("L", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(gray)
    font = _font(QUOTE_FONT, layout.size)
    step = layout.size * LINE_SPACING
    block_h = step * len(layout.lines) + footer_h
    y = (HEIGHT - block_h) / 2 + step / 2
    for line in layout.lines:
        draw.text((WIDTH // 2, round(y)), line, font=font, fill=0, anchor="mm")
        y += step
    if footer:
        y += AUTHOR_GAP + AUTHOR_SIZE / 2 - step / 2
        draw.text((WIDTH // 2, round(y)), footer, font=_font(AUTHOR_FONT, AUTHOR_SIZE), fill=0, anchor="mm")
    return gray.point(lambda v: 255 if v >= THRESHOLD else 0).convert("1", dither=Image.Dither.NONE)


def _render_bilingual(text: str, en: str, footer: str, footer_h: int, avoid: Image.Image | None) -> Image.Image:
    """Largest Korean size, then largest English size, that fit and stay off `avoid`."""
    check_glyphs(en, EN_FONT)
    max_w, max_h = WIDTH - 2 * MARGIN_X, HEIGHT - 2 * MARGIN_Y - footer_h
    for ko_size in range(KO_MAX_WITH_EN, MIN_SIZE - 1, -1):
        ko = _lines(text, QUOTE_FONT, ko_size, max_w, balanced=False)
        if ko is None:
            continue
        for en_size in EN_SIZES:
            en_lines = _lines(en, EN_FONT, en_size, max_w, balanced=False)
            if en_lines is None:
                continue
            h = len(ko) * ko_size * LINE_SPACING + EN_GAP + len(en_lines) * en_size * EN_LINE_SPACING
            if h > max_h:
                continue
            ko_layout = Layout(ko_size, _lines(text, QUOTE_FONT, ko_size, max_w))
            en_layout = Layout(en_size, _lines(en, EN_FONT, en_size, max_w))
            image = _draw_bilingual(ko_layout, en_layout, footer, footer_h)
            if avoid is None or not touches(image, avoid):
                return image
    raise LayoutError(f"Korean and English do not fit together, shorten one: {text!r} / {en!r}")


def _draw_bilingual(ko: Layout, en: Layout, footer: str, footer_h: int) -> Image.Image:
    gray = Image.new("L", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(gray)
    ko_step, en_step = ko.size * LINE_SPACING, en.size * EN_LINE_SPACING
    block_h = ko_step * len(ko.lines) + EN_GAP + en_step * len(en.lines) + footer_h
    y = (HEIGHT - block_h) / 2
    font = _font(QUOTE_FONT, ko.size)
    for line in ko.lines:
        draw.text((WIDTH // 2, round(y + ko_step / 2)), line, font=font, fill=0, anchor="mm")
        y += ko_step
    y += EN_GAP
    draw.fontmode = "L" if en.size >= EN_SMOOTH_FROM else "1"
    font = _font(EN_FONT, en.size)
    for line in en.lines:
        draw.text((WIDTH // 2, round(y + en_step / 2)), line, font=font, fill=0, anchor="mm")
        y += en_step
    draw.fontmode = "L"
    if footer:
        y += AUTHOR_GAP
        draw.text((WIDTH // 2, round(y + AUTHOR_SIZE / 2)), footer, font=_font(AUTHOR_FONT, AUTHOR_SIZE), fill=0, anchor="mm")
    return gray.point(lambda v: 255 if v >= THRESHOLD else 0).convert("1", dither=Image.Dither.NONE)


def touches(image: Image.Image, avoid: Image.Image) -> bool:
    """True if any ink of `image` (0 = ink) falls on the mask (1 = keep clear)."""
    ink = ImageChops.invert(image.convert("L")).convert("1", dither=Image.Dither.NONE)
    return ImageChops.logical_and(ink, avoid).getbbox() is not None


def pack(image: Image.Image) -> bytes:
    """Row-major, MSB first, 1 = black ink: what Adafruit_GFX drawBitmap() expects."""
    if image.mode != "1" or image.size != (WIDTH, HEIGHT):
        raise ValueError(f"need a 1-bit {WIDTH}x{HEIGHT} image, got {image.mode} {image.size}")
    data = bytes(b ^ 0xFF for b in image.tobytes())
    assert len(data) == FRAME_BYTES
    return data


def unpack(data: bytes) -> Image.Image:
    return Image.frombytes("1", (WIDTH, HEIGHT), bytes(b ^ 0xFF for b in data))

"""Bauhaus-grid weekly calendar for the 2.9" black/white/red panel.

    uv run pipeline/weekcal.py 2026-12-23 --preview cal.png   # look at one day

Left: a grid panel with a floral sprig in the frame's border style (red
blossoms, black leaves, pixel art) and CALENDAR set vertically. Right: a black
month bar with the ISO week, the seven days Monday to Sunday, holidays and
Sundays in red, and today as a red block with a black bar under it.

Each day is one frame of two layers (black, red), drawn by the firmware with
no floral border of its own: the calendar carries its own decoration.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from functools import lru_cache
from pathlib import Path

import holidays
from PIL import Image, ImageChops, ImageDraw

import border
import layout
import weather as weather_mod

W, H = layout.WIDTH, layout.HEIGHT
BOLD, MEDIUM = layout.QUOTE_FONT, layout.AUTHOR_FONT
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

PANEL_W = 70  # left panel, then a 3 px rule
GRID_X0, GRID_X1 = 78, 292  # seven 29 px columns, 2 px rules between them
COL_W = 29
RULE = 2
BAR_Y0, BAR_Y1 = 4, 30  # month bar
NAME_Y = 42  # day-name row centre
NAME_RULE_Y = 52
ICON_Y0, ICON_Y1 = 55, 66  # weather icon band, above the date
NUM_Y = 81  # day-number centre
TODAY_Y0, TODAY_Y1 = 69, 93
TODAY_BAR = 3  # black bar under today, 2 px below the red block
BOTTOM = 124
TEMP_HI_Y, TEMP_LO_Y = 108, 118  # high over low, under the date

# Weather icons, pixel art like the border: R red, K black, W white (clears
# what is under it), . see-through.
SUN = """
......R......
.R.........R.
....RRRRR....
...RRRRRRR...
R.RRRRRRRRR.R
...RRRRRRR...
....RRRRR....
.R.........R.
......R......
"""
SUN_SMALL = """
...R...
.R.R.R.
..RRR..
RRRRRRR
..RRR..
.R.R.R.
...R...
"""
CLOUD = """
......KKKK.......
....KKWWWWKKKK...
...KWWWWWWWWWWK..
.KKWWWWWWWWWWWWK.
KWWWWWWWWWWWWWWWK
KWWWWWWWWWWWWWWWK
.KKKKKKKKKKKKKKK.
"""
RAIN = """
...K....K....K...
..K....K....K....
"""
SNOW = """
..K.....K.....K..
.K.K...K.K...K.K.
..K.....K.....K..
"""
BOLT = """
........RR.......
.......RR........
......RRRR.......
........R........
.......R.........
"""
FOG = """
KKKKKKKKKKKKKKK
...............
.KKKKKKKKKKKKK.
...............
KKKKKKKKKKKKKKK
"""

# Leaves for the sprig, larger than the border's so they read beside the grid.
LEAF_R = """
.......KK
....KKKKK
..KKKKKKK
.KKKKKKK.
KKKKKK...
KK.......
"""
LEAF_L = "\n".join(row[::-1] for row in LEAF_R.strip("\n").split("\n"))


def _sprite(text: str) -> list[str]:
    return text.strip("\n").split("\n")


def _icon(kind: str) -> list[str]:
    """A weather icon as rows of R/K/W/., built from the sprites above."""
    def blank(w, h):
        return [["."] * w for _ in range(h)]

    def put(canvas, sprite, x, y):
        for j, row in enumerate(_sprite(sprite)):
            for i, c in enumerate(row):
                if c != ".":
                    canvas[y + j][x + i] = c

    if kind == "sun":
        return _sprite(SUN)
    if kind == "fog":
        return _sprite(FOG)
    if kind == "partly":
        c = blank(17, 11)
        put(c, SUN_SMALL, 9, 0)
        put(c, CLOUD, 0, 4)
        return ["".join(r) for r in c]
    under = {"rain": RAIN, "snow": SNOW, "storm": BOLT}.get(kind)
    if under is None:
        return _sprite(CLOUD)
    gap = 8 if kind != "storm" else 6  # rain and snow fall below the cloud; the bolt cuts through
    c = blank(17, gap + len(_sprite(under)))
    put(c, CLOUD, 0, 0)
    put(c, under, 0, gap)
    return ["".join(r) for r in c]


def _stamp_icon(black: Image.Image, red: Image.Image, rows: list[str], cx: int, cy: float | None = None) -> None:
    """Centre an icon on column centre `cx`, in the icon band (or on row `cy`)."""
    w, h = len(rows[0]), len(rows)
    x0 = cx - w // 2
    y0 = ICON_Y0 + (ICON_Y1 - ICON_Y0 + 1 - h) // 2 if cy is None else round(cy - h / 2)
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            xy = (x0 + i, y0 + j)
            if ch == "R":
                red.putpixel(xy, 0)
                black.putpixel(xy, 255)
            elif ch == "K":
                black.putpixel(xy, 0)
                red.putpixel(xy, 255)
            elif ch == "W":
                black.putpixel(xy, 255)
                red.putpixel(xy, 255)


def temp_text(t: float) -> str:
    return f"{round(t) + 0}°"  # + 0 turns -0 into 0


def holiday_names(year: int) -> holidays.HolidayBase:
    return holidays.KR(years=[year - 1, year, year + 1])


def is_red(day: dt.date, kr: holidays.HolidayBase) -> bool:
    return day.weekday() == 6 or day in kr


def _font(path: Path, size: int):
    return layout._font(path, size)


def _text(draw: ImageDraw.ImageDraw, xy, text: str, path: Path, size: int, anchor: str = "mm") -> None:
    """Bitmap (hinted, 1-bit) text: crisp at these small sizes."""
    draw.fontmode = "1"
    draw.text(xy, text, font=_font(path, size), fill=0, anchor=anchor)


def _ink(layer: Image.Image, other: Image.Image, shape) -> None:
    """Draw `shape(draw)` on `layer` and clear the same pixels from `other`."""
    mask = Image.new("L", (W, H), 255)
    shape(ImageDraw.Draw(mask))
    layer.paste(0, mask=ImageChops.invert(mask))
    other.paste(255, mask=ImageChops.invert(mask))


@lru_cache(maxsize=None)
def panel() -> tuple[Image.Image, Image.Image]:
    """The left panel, the same every day: (black, red) mode 'L', 0 = ink."""
    black = Image.new("L", (W, H), 255)
    red = Image.new("L", (W, H), 255)
    k = ImageDraw.Draw(black)
    r = ImageDraw.Draw(red)
    x0, y0, x1, y1 = 3, 3, PANEL_W - 3, H - 4

    # Grid: a frame, a heavier inner frame broken into L brackets, rules.
    k.rectangle([x0, y0, x1, y1], outline=0)
    k.rectangle([x0 + 3, y0 + 3, x1 - 3, y1 - 3], outline=0)
    k.line([(x0 + 3, 16), (36, 16)], fill=0)  # top strip
    k.line([(x0 + 3, H - 18), (40, H - 18)], fill=0)  # bottom strip
    k.line([(x1 - 13, y0 + 3), (x1 - 13, y1 - 3)], fill=0)  # lettering column
    for (ax, ay, dx, dy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
        k.line([(ax, ay), (ax + 10 * dx, ay)], fill=0, width=3)
        k.line([(ax, ay), (ax, ay + 10 * dy)], fill=0, width=3)

    # Bauhaus blocks: squares, a circle, red bars.
    k.rectangle([12, 9, 17, 13], fill=0)
    r.rectangle([21, 9, 26, 13], fill=0)
    k.rectangle([30, 9, 33, 13], outline=0)
    k.ellipse([39, 7, 48, 16], fill=0)
    r.rectangle([x1 - 9, y0 + 6, x1 - 6, 30], fill=0)  # right of the letters, top
    r.rectangle([x1 - 9, H - 32, x1 - 6, y1 - 6], fill=0)  # and bottom
    r.rectangle([x0 + 3, 76, x0 + 6, 92], fill=0)  # left edge block
    k.rectangle([x0 + 3, 50, x0 + 6, 53], fill=0)
    k.ellipse([10, H - 15, 17, H - 8], fill=0)
    r.ellipse([22, H - 14, 26, H - 10], fill=0)
    k.rectangle([x1 - 12, H - 15, x1 - 6, y1 - 3], fill=0)
    k.rectangle([x1 - 10, H - 13, x1 - 8, y1 - 5], fill=255)

    # CALENDAR, one letter under the other.
    letters = "CALENDAR"
    cx = x1 - 6 - 1
    top, step = 36, 7.6
    for n, ch in enumerate(letters):
        _text(k, (cx - 2, round(top + n * step)), ch, MEDIUM, 9)

    _sprig(black, red)

    # Red ink wins nowhere it overlaps black: clear red under black.
    red.paste(255, mask=ImageChops.invert(black))
    return black, red


def _sprig(black: Image.Image, red: Image.Image) -> None:
    """A stem with alternating black leaves and red berries, like the border."""
    stem_x, top, bottom = 28, 22, H - 21
    k = ImageDraw.Draw(black)
    k.line([(stem_x, top + 10), (stem_x, bottom)], fill=0, width=2)
    k.line([(stem_x, bottom - 5), (stem_x - 6, bottom)], fill=0)  # root fork
    k.line([(stem_x + 1, bottom - 5), (stem_x + 7, bottom)], fill=0)
    for y in (top + 22, top + 46, top + 70):
        border._stamp(black, red, LEAF_R, stem_x + 2, y)
    for y in (top + 34, top + 58):
        border._stamp(black, red, LEAF_L, stem_x - 10, y)
    for y in (top + 16, top + 40, top + 64):  # blossoms on twigs, left
        k.line([(stem_x, y + 8), (stem_x - 9, y + 4)], fill=0)
        border._stamp(black, red, border.SMALL, stem_x - 16, y)
    for y in (top + 28, top + 52):  # and right
        k.line([(stem_x + 1, y + 8), (stem_x + 10, y + 4)], fill=0)
        border._stamp(black, red, border.SMALL, stem_x + 10, y)
    border._stamp(black, red, border.BIG, stem_x - 6, top - 2)  # the border's big blossom on top


def month_bar(black: Image.Image, red: Image.Image, day: dt.date, place: str, tab: str) -> None:
    """The black month bar across the right side: white month and year, the
    weather's place (if any) small before a white tab holding `tab` in red,
    and a small tri-colour marker. Shared by the weekly and daily pages."""
    k = ImageDraw.Draw(black)
    k.rectangle([GRID_X0, BAR_Y0, GRID_X1, BAR_Y1], fill=0)
    bar = Image.new("L", (W, H), 255)
    _text(ImageDraw.Draw(bar), (GRID_X0 + 8, (BAR_Y0 + BAR_Y1) // 2 + 1), f"{MONTHS[day.month - 1]} {day.year}",
          BOLD, 17, anchor="lm")
    if place:
        # Where the weather is for, small and right-aligned before the marker.
        name = place.upper()
        font = layout._font(MEDIUM, 9)
        while name and font.getlength(name) > 48:
            name = name[:-1]
        _text(ImageDraw.Draw(bar), (GRID_X1 - 56, (BAR_Y0 + BAR_Y1) // 2 + 1), name, MEDIUM, 9, anchor="rm")
    black.paste(255, mask=ImageChops.invert(bar))  # knock the letters out of the bar
    tab_x1, tab_x0 = GRID_X1 - 4, GRID_X1 - 41
    k.rectangle([tab_x0, BAR_Y0 + 4, tab_x1, BAR_Y1 - 4], fill=255)
    tab_ink = Image.new("L", (W, H), 255)
    _text(ImageDraw.Draw(tab_ink), ((tab_x0 + tab_x1) // 2 + 1, (BAR_Y0 + BAR_Y1) // 2 + 1), tab, BOLD, 14)
    red.paste(0, mask=ImageChops.invert(tab_ink))
    # A small tri-colour marker beside the tab: white, black, red.
    mx = tab_x0 - 9
    k.rectangle([mx, BAR_Y0 + 5, mx + 4, BAR_Y1 - 5], fill=255)
    k.rectangle([mx + 1, BAR_Y0 + 6, mx + 3, BAR_Y0 + 9], fill=0)
    k.rectangle([mx + 1, BAR_Y1 - 11, mx + 3, BAR_Y1 - 6], fill=255)
    red_marker = Image.new("L", (W, H), 255)
    ImageDraw.Draw(red_marker).rectangle([mx + 1, BAR_Y1 - 11, mx + 3, BAR_Y1 - 6], fill=0)
    red.paste(0, mask=ImageChops.invert(red_marker))


def render(day: dt.date, kr: holidays.HolidayBase | None = None, weather: dict | None = None,
           place: str = "") -> tuple[Image.Image, Image.Image]:
    """(black, red) mode '1' images, 0 = ink, for the week that holds `day`.

    `weather` maps dates to weather.Day: an icon above each date that has one
    and the high/low under it. Days without weather are left plain.
    """
    weather = weather or {}
    kr = kr if kr is not None else holiday_names(day.year)
    pb, pr = panel()
    black, red = pb.copy(), pr.copy()
    k = ImageDraw.Draw(black)

    # Rule between the panel and the week.
    k.rectangle([PANEL_W + 1, 0, PANEL_W + 3, H - 1], fill=0)

    month_bar(black, red, day, place if weather else "", f"W{day.isocalendar().week:02d}")

    # Grid rules.
    k.rectangle([GRID_X0, NAME_RULE_Y, GRID_X1, NAME_RULE_Y + RULE - 1], fill=0)
    for c in range(1, 7):
        x = GRID_X0 + c * (COL_W + RULE) - RULE
        k.rectangle([x, BAR_Y1 + 4, x + RULE - 1, BOTTOM], fill=0)

    monday = day - dt.timedelta(days=day.weekday())
    for c in range(7):
        d = monday + dt.timedelta(days=c)
        cx0 = GRID_X0 + c * (COL_W + RULE)
        cx = cx0 + COL_W // 2
        holiday = is_red(d, kr)
        today = d == day
        target = red if holiday else black
        ink = Image.new("L", (W, H), 255)
        draw = ImageDraw.Draw(ink)
        _text(draw, (cx, NAME_Y), DAYS[c], BOLD if today else MEDIUM, 11)
        if today:
            draw.line([(cx - 9, NAME_Y + 7), (cx + 9, NAME_Y + 7)], fill=0)  # underline today's name
        if not today:
            _text(draw, (cx, NUM_Y), str(d.day), BOLD, 20)
        target.paste(0, mask=ImageChops.invert(ink))
        if today:
            r = ImageDraw.Draw(red)
            r.rectangle([cx0 + 1, TODAY_Y0, cx0 + COL_W - 2, TODAY_Y1], fill=0)
            num = Image.new("L", (W, H), 255)
            _text(ImageDraw.Draw(num), (cx, NUM_Y), str(d.day), BOLD, 20)
            red.paste(255, mask=ImageChops.invert(num))  # white number in the red block
            k.rectangle([cx0 + 1, TODAY_Y1 + 2, cx0 + COL_W - 2, TODAY_Y1 + 1 + TODAY_BAR], fill=0)
        if d in kr:
            # A small red dot under a public holiday, so it reads as more than a Sunday.
            # Top-left of the cell, clear of the icon and the red block.
            ImageDraw.Draw(red).ellipse([cx0 + 1, ICON_Y0 + 1, cx0 + 4, ICON_Y0 + 4], fill=0)
        w = weather.get(d)
        if w is not None:
            _stamp_icon(black, red, _icon(w.kind), cx)
            t = Image.new("L", (W, H), 255)
            draw_t = ImageDraw.Draw(t)
            _text(draw_t, (cx, TEMP_HI_Y), temp_text(w.high), BOLD, 10)
            _text(draw_t, (cx, TEMP_LO_Y), temp_text(w.low), MEDIUM, 10)
            black.paste(0, mask=ImageChops.invert(t))

    # Black always wins over red where both inked.
    red.paste(255, mask=ImageChops.invert(black))
    to1 = lambda im: im.convert("1", dither=Image.Dither.NONE)
    return to1(black), to1(red)


def preview(black: Image.Image, red: Image.Image) -> Image.Image:
    out = Image.new("RGB", (W, H), (255, 255, 255))
    out.paste((200, 30, 30), mask=ImageChops.invert(red.convert("L")))
    out.paste((0, 0, 0), mask=ImageChops.invert(black.convert("L")))
    return out


def build(out: Path, start: dt.date, days: int, weather: dict | None = None, place: str = "") -> int:
    """Write out/YYYY-MM-DD.bin (black layer then red layer) for each day."""
    out.mkdir(parents=True, exist_ok=True)
    kr = holidays.KR(years=range(start.year - 1, start.year + 3))
    for n in range(days):
        d = start + dt.timedelta(days=n)
        black, red = render(d, kr, weather, place)
        (out / f"{d.isoformat()}.bin").write_bytes(layout.pack(black) + layout.pack(red))
    return days


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("day", nargs="?", default=dt.date.today().isoformat())
    p.add_argument("--preview", type=Path, default=Path("calendar_preview.png"))
    p.add_argument("--scale", type=int, default=3)
    p.add_argument("--no-weather", action="store_true")
    a = p.parse_args()
    day = dt.date.fromisoformat(a.day)
    img = preview(*render(day, weather=None if a.no_weather else weather_mod.fetch_or_none(),
                          place=weather_mod.place_name()))
    img.resize((W * a.scale, H * a.scale), Image.Resampling.NEAREST).save(a.preview)
    print(f"wrote {a.preview}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

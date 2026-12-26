"""Daily calendar page for the 2.9" black/white/red panel, in the weekly
calendar's design (pipeline/weekcal.py), with a to-do list.

    uv run pipeline/daycal.py 2026-12-24 --preview day.png            # one day
    uv run pipeline/daycal.py 2026-12-24 --preview day.png --todo "케이크 찾기" --todo "Call mom"

Left: the weekly page's grid panel with the floral sprig. Right: the same
black month bar, with the weekday in the red tab; today's date as the red
block with a black bar under it, today's weather under that; and a TO DO
column of ruled rows. The to-dos are typed on the frame's setup page and live
on the frame, so the frame draws them into the rows itself (DAY_TODO_* in
firmware/quote_frame/daycal.h); --todo only previews that.

Each day is one frame of two layers (black, red), like the weekly pages.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

import holidays
from PIL import Image, ImageChops, ImageDraw

import layout
import weather as weather_mod
import weekcal
from weekcal import BOLD, MEDIUM, H, W

WEEKDAYS = weekcal.DAYS
WEEKDAYS_KO = ("월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일")

X0, X1 = weekcal.GRID_X0, weekcal.GRID_X1
TOP = weekcal.BAR_Y1 + 4  # under the month bar
BOTTOM = weekcal.BOTTOM

# Date block: today's red block with the day number in white, a black bar under it.
DATE_X0, DATE_X1 = X0, 140
BLOCK_Y0, BLOCK_Y1 = TOP + 2, 82
DATE_BAR = 3
WEATHER_Y = 100  # icon and temperatures, centre line
SPLIT_X = 143  # 2 px rule between the date and the to-dos

# To-do column: a header, then ruled rows the firmware writes into.
TODO_X0 = SPLIT_X + 5
TODO_HEAD_Y = TOP + 6
TODO_RULE_Y = TOP + 13  # 2 px, like the weekly page's day-name rule
TODO_ROWS = 5
TODO_Y0 = TODO_RULE_Y + 4  # top of the first row
TODO_ROW_H = 14
TODO_BOX = 7  # checkbox size, drawn by the frame for each to-do
TODO_TEXT_X = TODO_X0 + TODO_BOX + 5
TODO_SIZE = 11  # Pretendard Medium, as pipeline/gfxfont.py renders it


def holiday_names(year: int) -> holidays.HolidayBase:
    return holidays.KR(years=[year - 1, year, year + 1], language="ko")


def todo_baseline(row: int) -> int:
    """Baseline of row `row`'s text: the row's ink sits on its rule."""
    return TODO_Y0 + row * TODO_ROW_H + TODO_ROW_H - 4


def render(day: dt.date, kr: holidays.HolidayBase | None = None, weather: dict | None = None,
           place: str = "", todos: list[str] | None = None) -> tuple[Image.Image, Image.Image]:
    """(black, red) mode '1' images, 0 = ink, for `day`. `todos` only previews
    what the frame draws; the built pages leave the rows empty."""
    weather = weather or {}
    kr = kr if kr is not None else holiday_names(day.year)
    pb, pr = weekcal.panel()
    black, red = pb.copy(), pr.copy()
    k = ImageDraw.Draw(black)
    r = ImageDraw.Draw(red)

    k.rectangle([weekcal.PANEL_W + 1, 0, weekcal.PANEL_W + 3, H - 1], fill=0)  # rule after the panel
    w = weather.get(day)
    weekcal.month_bar(black, red, day, place if w else "", WEEKDAYS[day.weekday()])

    # Today: the red block, the white day number, the black bar.
    r.rectangle([DATE_X0 + 1, BLOCK_Y0, DATE_X1 - 1, BLOCK_Y1], fill=0)
    num = Image.new("L", (W, H), 255)
    weekcal._text(ImageDraw.Draw(num), ((DATE_X0 + DATE_X1) // 2, (BLOCK_Y0 + BLOCK_Y1) // 2 - 4), str(day.day),
                  BOLD, 34)
    weekcal._text(ImageDraw.Draw(num), ((DATE_X0 + DATE_X1) // 2, BLOCK_Y1 - 8), WEEKDAYS_KO[day.weekday()],
                  MEDIUM, 10)
    red.paste(255, mask=ImageChops.invert(num))
    k.rectangle([DATE_X0 + 1, BLOCK_Y1 + 2, DATE_X1 - 1, BLOCK_Y1 + 1 + DATE_BAR], fill=0)

    # Today's weather: the icon, then the high over the low.
    if w is not None:
        rows = weekcal._icon(w.kind)
        iw = len(rows[0])
        ix = DATE_X0 + 8
        weekcal._stamp_icon(black, red, rows, ix + iw // 2, WEATHER_Y)
        t = Image.new("L", (W, H), 255)
        dt_ = ImageDraw.Draw(t)
        tx = ix + iw + 18
        weekcal._text(dt_, (tx, WEATHER_Y - 6), weekcal.temp_text(w.high), BOLD, 11)
        weekcal._text(dt_, (tx, WEATHER_Y + 6), weekcal.temp_text(w.low), MEDIUM, 11)
        black.paste(0, mask=ImageChops.invert(t))
    else:  # no weather for the day: its ISO week, as on the weekly page's tab
        weekcal._text(k, ((DATE_X0 + DATE_X1) // 2, WEATHER_Y), f"{day.isocalendar().week}주차", MEDIUM, 10)

    # Rule between the date and the to-dos, like the weekly page's columns.
    k.rectangle([SPLIT_X, TOP, SPLIT_X + 1, BOTTOM], fill=0)

    # To-do header: TO DO, a holiday's name in red at the right with the weekly
    # page's red dot.
    weekcal._text(k, (TODO_X0, TODO_HEAD_Y), "TO DO", BOLD, 11, anchor="lm")
    name = kr.get(day)
    if name:
        name = name.split(";")[0].strip()
        font = layout._font(MEDIUM, 10)
        while font.getlength(name) > X1 - TODO_X0 - 52:
            name = name[:-1]
        weekcal._text(r, (X1 - 2, TODO_HEAD_Y), name, MEDIUM, 10, anchor="rm")
        dot_x = X1 - 2 - round(font.getlength(name)) - 7
        r.ellipse([dot_x, TODO_HEAD_Y - 2, dot_x + 3, TODO_HEAD_Y + 1], fill=0)
    k.rectangle([TODO_X0, TODO_RULE_Y, X1, TODO_RULE_Y + 1], fill=0)

    # Ruled rows: a dotted rule under each.
    for row in range(TODO_ROWS):
        y = TODO_Y0 + (row + 1) * TODO_ROW_H - 1
        for x in range(TODO_X0, X1 + 1, 2):
            black.putpixel((x, y), 0)

    for row, text in enumerate((todos or [])[:TODO_ROWS]):  # preview only
        _draw_todo(black, row, text)

    red.paste(255, mask=ImageChops.invert(black))  # black wins where both inked
    to1 = lambda im: im.convert("1", dither=Image.Dither.NONE)
    return to1(black), to1(red)


def _draw_todo(black: Image.Image, row: int, text: str) -> None:
    """What the frame draws for one to-do: a checkbox and the text, cut to fit."""
    k = ImageDraw.Draw(black)
    base = todo_baseline(row)
    k.rectangle([TODO_X0, base - TODO_BOX, TODO_X0 + TODO_BOX - 1, base - 1], outline=0)
    font = layout._font(MEDIUM, TODO_SIZE)
    limit = X1 - TODO_TEXT_X
    if font.getlength(text) > limit:
        while text and font.getlength(text + "..") > limit:
            text = text[:-1]
        text += ".."
    k.fontmode = "1"
    k.text((TODO_TEXT_X, base), text, font=font, fill=0, anchor="ls")


def header_defines() -> str:
    """The rows' geometry, for the frame that writes the to-dos."""
    return ("// Generated by: make setup-screen (pipeline/daycal.py). Do not edit.\n#pragma once\n\n"
            "// Daily page to-do rows: the frame draws a checkbox and the text in each.\n"
            f"#define DAY_TODO_ROWS {TODO_ROWS}\n"
            f"#define DAY_TODO_BOX_X {TODO_X0}\n"
            f"#define DAY_TODO_BOX {TODO_BOX}\n"
            f"#define DAY_TODO_TEXT_X {TODO_TEXT_X}\n"
            f"#define DAY_TODO_X1 {X1}\n"
            f"#define DAY_TODO_BASE0 {todo_baseline(0)}  // baseline of the first row\n"
            f"#define DAY_TODO_ROW_H {TODO_ROW_H}\n")


def build(out: Path, start: dt.date, days: int, weather: dict | None = None, place: str = "") -> int:
    """Write out/YYYY-MM-DD.bin (black layer then red layer) for each day."""
    out.mkdir(parents=True, exist_ok=True)
    kr = holidays.KR(years=range(start.year - 1, start.year + 3), language="ko")
    for n in range(days):
        d = start + dt.timedelta(days=n)
        black, red = render(d, kr, weather, place)
        (out / f"{d.isoformat()}.bin").write_bytes(layout.pack(black) + layout.pack(red))
    return days


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("day", nargs="?", default=dt.date.today().isoformat())
    p.add_argument("--preview", type=Path, default=Path("day_preview.png"))
    p.add_argument("--scale", type=int, default=3)
    p.add_argument("--no-weather", action="store_true")
    p.add_argument("--todo", action="append", default=[], help="a to-do to preview (repeat for more)")
    a = p.parse_args()
    day = dt.date.fromisoformat(a.day)
    img = weekcal.preview(*render(day, weather=None if a.no_weather else weather_mod.fetch_or_none(),
                                  place=weather_mod.place_name(), todos=a.todo))
    img.resize((W * a.scale, H * a.scale), Image.Resampling.NEAREST).save(a.preview)
    print(f"wrote {a.preview}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Render the site: index.json, frames/*.bin (quotes), calendar/ (weekly) and
day/ (daily), each + per city, and preview.png.

    uv run pipeline/build.py
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
from collections import defaultdict, deque
from pathlib import Path

from PIL import Image

import border
import daycal
import layout
import weather
import weekcal

ROOT = Path(__file__).resolve().parent.parent


def load_quotes(path: Path) -> list[dict]:
    quotes = json.loads(path.read_text(encoding="utf-8"))
    seen: set[str] = set()
    for n, q in enumerate(quotes):
        if not isinstance(q.get("text"), str) or not q["text"].strip():
            raise ValueError(f"quote #{n} has no text")
        key = "".join(q["text"].split())
        if key in seen:
            raise ValueError(f"quote #{n} is an exact duplicate: {q['text']!r}")
        seen.add(key)
    if not quotes:
        raise ValueError("no quotes")
    return quotes


def interleave(quotes: list[dict]) -> list[dict]:
    """Order quotes so neighbouring days differ in category where possible."""
    groups: dict[str, deque] = defaultdict(deque)
    for q in quotes:
        groups[q.get("category", "")].append(q)
    out, last = [], None
    while any(groups.values()):
        pool = [c for c, g in groups.items() if g and c != last] or [c for c, g in groups.items() if g]
        last = max(pool, key=lambda c: len(groups[c]))
        out.append(groups[last].popleft())
    return out


def render(text: str, author: str = "", dash: str = "— ", en: str = "") -> Image.Image:
    """A frame's text, kept clear of the border the firmware draws on top."""
    return layout.render(text, author, dash, avoid=border.keepout(), en=en)


def contact_sheet(frames: list[Image.Image], cols: int = 3) -> Image.Image:
    """Frames as the 3-colour panel shows them, border included."""
    gap = 10
    rows = -(-len(frames) // cols)
    size = (cols * (layout.WIDTH + gap) + gap, rows * (layout.HEIGHT + gap) + gap)
    sheet = Image.new("RGB", size, (170, 170, 170))
    for n, frame in enumerate(frames):
        pos = (gap + n % cols * (layout.WIDTH + gap), gap + n // cols * (layout.HEIGHT + gap))
        sheet.paste(border.preview(frame), pos)
    return sheet


# Weekly calendar frames, one per day from a week before the build. The Pages
# workflow rebuilds monthly, so the frame always finds today.
CALENDAR_DAYS = 400


def build(quotes_path: Path, out: Path, today: dt.date | None = None, weather_days: dict | None = None,
          city_weather: dict | None = None) -> int:
    """`weather_days` is the default place's weather, `city_weather` maps city
    slugs to theirs; both are left out (no weather) in tests."""
    # Render everything before touching the output, so a bad quote never
    # leaves a half-written site behind.
    quotes = interleave(load_quotes(quotes_path))
    packed = [layout.pack(render(q["text"], q.get("author", ""), en=q.get("en", ""))) for q in quotes]

    frames_dir = out / "frames"
    shutil.rmtree(frames_dir, ignore_errors=True)
    frames_dir.mkdir(parents=True)
    entries = []
    for n, (q, data) in enumerate(zip(quotes, packed)):
        name = f"frames/frame_{n:03d}.bin"
        (out / name).write_bytes(data)
        entries.append({"file": name, **{k: q[k] for k in ("text", "en", "author", "category") if q.get(k)}})
    index = {
        "version": 1,
        "width": layout.WIDTH,
        "height": layout.HEIGHT,
        "count": len(entries),
        "frames": entries,
    }
    today = today or dt.date.today()
    first = today - dt.timedelta(days=7)
    cal_dir, day_dir = out / "calendar", out / "day"
    shutil.rmtree(cal_dir, ignore_errors=True)
    shutil.rmtree(day_dir, ignore_errors=True)
    weekcal.build(cal_dir, first, CALENDAR_DAYS, weather_days, weather.place_name())
    daycal.build(day_dir, first, CALENDAR_DAYS, weather_days, weather.place_name())
    index["calendar"] = {
        "first": first.isoformat(),
        "last": (first + dt.timedelta(days=CALENDAR_DAYS - 1)).isoformat(),
        "file": "calendar/YYYY-MM-DD.bin",
        "layers": ["black", "red"],
        "weather_days": len(weather_days or {}),
        # Picked on the frame's setup page: calendar/<slug>/YYYY-MM-DD.bin, for
        # the days that have weather; other days fall back to calendar/.
        "cities": [],
    }
    cities = {c["slug"]: c for c in weather.load_cities()}
    for slug, days in (city_weather or {}).items():
        if not days or slug not in cities:
            continue
        lo, hi = min(days), max(days)
        n = (hi - lo).days + 1
        weekcal.build(cal_dir / slug, lo, n, days, cities[slug]["name"])
        daycal.build(day_dir / slug, lo, n, days, cities[slug]["name"])
        index["calendar"]["cities"].append({"slug": slug, "name": cities[slug]["name"],
                                            "first": lo.isoformat(), "last": hi.isoformat()})
    # The daily pages: the same days and cities, in day/ (to-dos are drawn by the frame).
    index["day"] = {**{k: index["calendar"][k] for k in ("first", "last", "layers", "weather_days", "cities")},
                    "file": "day/YYYY-MM-DD.bin"}
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    contact_sheet([layout.unpack(d) for d in packed]).save(out / "preview.png")
    return len(entries)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--quotes", type=Path, default=ROOT / "data/quotes.json")
    p.add_argument("--out", type=Path, default=ROOT / "site")
    a = p.parse_args()
    try:
        count = build(a.quotes, a.out, weather_days=weather.fetch_or_none(),
                      city_weather=weather.fetch_cities_or_none(weather.load_cities()))
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"wrote {count} frames to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

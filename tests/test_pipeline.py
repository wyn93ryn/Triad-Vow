import json
import re

import pytest

import border
import daycal
import build
import layout
import weekcal


def test_pack_polarity_and_bit_order():
    img = layout.Image.new("1", (layout.WIDTH, layout.HEIGHT), 1)
    img.putpixel((0, 0), 0)
    img.putpixel((9, 1), 0)
    data = layout.pack(img)
    assert len(data) == 4736
    assert data[0] == 0x80  # top-left pixel is the MSB, 1 = ink
    assert data[layout.WIDTH // 8 + 1] == 0x40
    assert sum(b.bit_count() for b in data) == 2


def test_pack_round_trip():
    img = layout.render("천 리 길도 한 걸음부터", "속담")
    assert layout.unpack(layout.pack(img)).tobytes() == img.tobytes()


def test_text_stays_off_the_edges_and_the_border():
    for q in build.load_quotes(build.ROOT / "data/quotes.json"):
        img = build.render(q["text"], q.get("author", ""), en=q.get("en", ""))
        left, top, right, bottom = img.point(lambda v: 255 - v).getbbox()
        assert left >= 8 and top >= 4 and right <= layout.WIDTH - 8 and bottom <= layout.HEIGHT - 4, q["text"]
        assert not layout.touches(img, border.keepout()), q["text"]


def test_text_steps_down_rather_than_touching_the_border():
    text = "가나다라마바사\n아자차카타파하"
    top = layout.render(text).point(lambda v: 255 - v).getbbox()[1]
    avoid = layout.Image.new("1", (layout.WIDTH, layout.HEIGHT), 0)
    avoid.paste(1, (0, 0, layout.WIDTH, top + 2))  # the big size inks here
    framed = layout.render(text, avoid=avoid)
    assert not layout.touches(framed, avoid)
    with pytest.raises(layout.LayoutError, match="border"):
        layout.render(text, avoid=layout.Image.new("1", (layout.WIDTH, layout.HEIGHT), 1))


def test_border_layers_do_not_overlap():
    black, red = border.layers()
    both = layout.Image.new("L", black.size, 0)
    both.paste(255, mask=layout.ImageChops.invert(black.convert("L")))
    overlap = layout.ImageChops.multiply(both, layout.ImageChops.invert(red.convert("L")))
    assert overlap.getbbox() is None
    assert black.getbbox() and red.getbbox()


def test_words_are_never_split():
    text = "우리는 만날 때에 떠날 것을 염려하는 것과 같이 떠날 때에 다시 만날 것을 믿습니다"
    lines = layout.fit(text, 268, 88).lines
    assert " ".join(lines) == text


def test_missing_glyph_is_an_error():
    with pytest.raises(layout.LayoutError, match="no glyph"):
        layout.render("좋은 하루 🎉")


def test_too_long_is_an_error():
    with pytest.raises(layout.LayoutError, match="does not fit"):
        layout.render("아주 긴 문장입니다 " * 40)


def test_interleave_separates_categories():
    quotes = [{"text": str(i), "category": c} for i, c in enumerate("aaabbc")]
    out = [q["category"] for q in build.interleave(quotes)]
    assert sorted(out) == list("aaabbc")
    assert all(x != y for x, y in zip(out, out[1:]))


def test_build_writes_consistent_site(tmp_path):
    src = tmp_path / "q.json"
    src.write_text(json.dumps([{"text": "하나"}, {"text": "둘", "author": "셋"}]), encoding="utf-8")
    site = tmp_path / "site"
    (site / "frames").mkdir(parents=True)
    (site / "frames/frame_099.bin").write_bytes(b"stale")
    assert build.build(src, site) == 2
    index = json.loads((site / "index.json").read_text(encoding="utf-8"))
    files = sorted(p.name for p in (site / "frames").iterdir())
    assert files == ["frame_000.bin", "frame_001.bin"]
    assert index["count"] == 2
    assert all((site / f["file"]).stat().st_size == 4736 for f in index["frames"])


def test_exact_duplicates_are_rejected(tmp_path):
    src = tmp_path / "q.json"
    src.write_text(json.dumps([{"text": "하나 둘"}, {"text": "하나둘"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        build.load_quotes(src)


def test_english_goes_under_the_korean_and_smaller():
    ko_only = layout.render("사랑은 오래 참고 사랑은 온유하며", "고린도전서 13:4")
    both = layout.render("사랑은 오래 참고 사랑은 온유하며", "고린도전서 13:4", en="Love is patient, love is kind.")
    assert both.tobytes() != ko_only.tobytes()
    rows = [y for y in range(layout.HEIGHT) if any(both.getpixel((x, y)) == 0 for x in range(layout.WIDTH))]
    assert rows[-1] - rows[0] > 40  # three blocks: Korean, English, author


def test_english_that_cannot_fit_is_an_error():
    with pytest.raises(layout.LayoutError, match="do not fit together"):
        layout.render("가나다라 마바사", en="far too long for the panel " * 30)


def test_english_is_published_in_the_index(tmp_path):
    src = tmp_path / "q.json"
    src.write_text(json.dumps([{"text": "하나", "en": "One"}]), encoding="utf-8")
    build.build(src, tmp_path / "site")
    index = json.loads((tmp_path / "site/index.json").read_text(encoding="utf-8"))
    assert index["frames"][0]["en"] == "One"


def _col_box(c: int, y0: int, y1: int) -> tuple[int, int, int, int]:
    x0 = weekcal.GRID_X0 + c * (weekcal.COL_W + weekcal.RULE)
    return (x0, y0, x0 + weekcal.COL_W, y1)


def _inked(layer, box) -> int:
    from PIL import ImageChops

    return sum(ImageChops.invert(layer.crop(box).convert("L")).histogram()[1:])


def test_calendar_layers_fit_and_never_overlap():
    import datetime as dt
    from PIL import ImageChops

    black, red = weekcal.render(dt.date(2026, 12, 23))
    assert black.size == red.size == (layout.WIDTH, layout.HEIGHT)
    both = ImageChops.logical_or(black, red)  # 0 only where both ink
    assert both.getbbox() is not None and ImageChops.invert(both.convert("L")).getbbox() is None


def test_calendar_holidays_red_and_today_accented():
    import datetime as dt

    black, red = weekcal.render(dt.date(2026, 12, 23))  # Wed; Fri 25 Christmas, Sun 27
    nums = lambda c: _col_box(c, weekcal.NUM_Y - 10, weekcal.NUM_Y + 10)
    assert _inked(red, nums(4)) and not _inked(black, nums(4))  # Christmas in red
    assert _inked(red, nums(6)) and not _inked(black, nums(6))  # Sunday in red
    assert _inked(black, nums(3)) and not _inked(red, nums(3))  # Thursday 24 in black
    assert not _inked(red, nums(5))  # Saturday stays black
    today = _col_box(2, weekcal.TODAY_Y0, weekcal.TODAY_Y1 + 1)
    assert _inked(red, today) > 0.6 * weekcal.COL_W * (weekcal.TODAY_Y1 - weekcal.TODAY_Y0)
    bar = _col_box(2, weekcal.TODAY_Y1 + 2, weekcal.TODAY_Y1 + 2 + weekcal.TODAY_BAR)
    assert _inked(black, bar) > 0


def test_calendar_lunar_holidays():
    import datetime as dt

    kr = weekcal.holiday_names(2027)
    assert dt.date(2027, 2, 7) in kr and dt.date(2027, 9, 15) in kr  # Seollal, Chuseok
    assert weekcal.is_red(dt.date(2027, 2, 9), kr)  # substitute holiday


def test_calendar_build_writes_two_layers_per_day(tmp_path):
    import datetime as dt

    assert weekcal.build(tmp_path, dt.date(2026, 12, 30), 3) == 3
    files = sorted(p.name for p in tmp_path.iterdir())
    assert files == ["2026-12-30.bin", "2026-12-31.bin", "2027-01-01.bin"]
    assert all((tmp_path / f).stat().st_size == 2 * layout.FRAME_BYTES for f in files)


def test_weather_codes_map_to_icons():
    import weather

    assert [weather.kind(c) for c in (0, 2, 3, 45, 61, 81, 73, 85, 95)] == [
        "sun", "partly", "cloud", "fog", "rain", "rain", "snow", "snow", "storm"]
    payload = {"daily": {"time": ["2026-12-23", "2026-12-24"], "weather_code": [3, None],
                         "temperature_2m_max": [8.6, 5.0], "temperature_2m_min": [1.1, -2.0]}}
    days = weather.parse(payload)
    assert list(days) == [__import__("datetime").date(2026, 12, 23)]  # incomplete days are dropped


def test_calendar_draws_weather_in_its_bands():
    import datetime as dt
    import weather

    day = dt.date(2026, 12, 23)
    week = {day + dt.timedelta(days=n - 2): weather.Day(c, 30, -24) for n, c in enumerate((0, 2, 3, 61, 73, 95, 45))}
    plain_b, plain_r = weekcal.render(day)
    wb, wr = weekcal.render(day, weather=week)
    for c in range(7):
        icon = _col_box(c, weekcal.ICON_Y0, weekcal.ICON_Y1 + 1)
        temps = _col_box(c, weekcal.TEMP_HI_Y - 6, weekcal.TEMP_LO_Y + 6)
        assert _inked(wb, icon) + _inked(wr, icon) > _inked(plain_b, icon) + _inked(plain_r, icon)
        assert _inked(wb, temps) > 0 and _inked(plain_b, temps) == 0
    assert _inked(wr, _col_box(0, weekcal.ICON_Y0, weekcal.ICON_Y1 + 1)) > 0  # the sun is red
    for kind in ("sun", "partly", "cloud", "rain", "snow", "storm", "fog"):
        rows = weekcal._icon(kind)
        assert len(rows) <= weekcal.ICON_Y1 - weekcal.ICON_Y0 + 1 and len(rows[0]) <= weekcal.COL_W - 8


def test_calendar_names_the_weather_place():
    import datetime as dt
    import weather

    day = dt.date(2026, 12, 23)
    week = {day: weather.Day(0, 5, -3)}
    bar = (weekcal.GRID_X0 + 110, weekcal.BAR_Y0, weekcal.GRID_X1 - 50, weekcal.BAR_Y1)
    plain, _ = weekcal.render(day, weather=week)
    named, _ = weekcal.render(day, weather=week, place="Incheon")
    unweathered, _ = weekcal.render(day, place="Incheon")  # no weather, no place name
    assert _inked(named, bar) < _inked(plain, bar)  # white letters knocked out of the black bar
    assert _inked(unweathered, bar) == _inked(plain, bar)


def test_build_writes_city_calendars_for_weather_days(tmp_path):
    import datetime as dt
    import weather

    src = tmp_path / "q.json"
    src.write_text(json.dumps([{"text": "사랑은 오래 참고"}]), encoding="utf-8")
    today = dt.date(2026, 12, 23)
    days = {today + dt.timedelta(days=n): weather.Day(0, 5, -3) for n in range(-1, 2)}
    site = tmp_path / "site"
    build.build(src, site, today=today, weather_days={}, city_weather={"busan": days, "nowhere": days})
    files = sorted(p.name for p in (site / "calendar/busan").iterdir())
    assert files == ["2026-12-22.bin", "2026-12-23.bin", "2026-12-24.bin"]
    assert not (site / "calendar/nowhere").exists()  # not in data/cities.json
    index = json.loads((site / "index.json").read_text())
    assert index["calendar"]["cities"] == [
        {"slug": "busan", "name": "Busan", "first": "2026-12-22", "last": "2026-12-24"}]


def test_quotes_keep_off_the_pause_badge(tmp_path):
    """The firmware draws the pause badge over the frame: no quote text under it."""
    build.build(build.ROOT / "data/quotes.json", tmp_path, weather_days={})
    x0, y0, x1, y1 = border.pause_box()
    assert border.keepout().crop((x0, y0, x1 + 1, y1 + 1)).getextrema() == (255, 255)
    for frame in sorted((tmp_path / "frames").glob("frame_*.bin")):
        im = layout.unpack(frame.read_bytes())
        assert im.crop((x0, y0, x1 + 1, y1 + 1)).getextrema() == (255, 255), frame.name


def test_day_page_layers_fit_never_overlap_and_accent_today():
    import datetime as dt
    from PIL import ImageChops

    black, red = daycal.render(dt.date(2026, 12, 24))
    assert black.size == red.size == (layout.WIDTH, layout.HEIGHT)
    both = ImageChops.logical_or(black, red)  # 0 only where both inked
    assert both.getextrema() == (255, 255)
    block = (daycal.DATE_X0 + 2, daycal.BLOCK_Y0 + 2, daycal.DATE_X1 - 2, daycal.BLOCK_Y1 - 2)
    assert _inked(red, block) > 0.5 * (block[2] - block[0]) * (block[3] - block[1])  # today's red block
    for row in range(daycal.TODO_ROWS):  # empty above each dotted rule: the frame writes there
        y0 = daycal.TODO_Y0 + row * daycal.TODO_ROW_H
        assert _inked(black, (daycal.TODO_X0, y0, daycal.X1 + 1, y0 + daycal.TODO_ROW_H - 1)) == 0, row


def test_day_page_names_a_holiday_in_red():
    import datetime as dt

    head = (daycal.TODO_X0 + 50, daycal.TOP, daycal.X1, daycal.TODO_RULE_Y - 1)
    _, red = daycal.render(dt.date(2026, 12, 25))  # Christmas
    assert _inked(red, head) > 0
    _, red = daycal.render(dt.date(2026, 12, 24))
    assert _inked(red, head) == 0


def test_day_page_build_and_index(tmp_path):
    import datetime as dt
    import json

    assert daycal.build(tmp_path / "d", dt.date(2026, 12, 30), 2) == 2
    assert (tmp_path / "d/2026-12-31.bin").stat().st_size == 2 * layout.WIDTH * layout.HEIGHT // 8
    build.build(build.ROOT / "data/quotes.json", tmp_path / "site", today=dt.date(2026, 12, 24), weather_days={})
    index = json.loads((tmp_path / "site/index.json").read_text())
    assert index["day"]["file"] == "day/YYYY-MM-DD.bin"
    assert (tmp_path / "site/day/2026-12-24.bin").exists()

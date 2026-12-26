"""Daily weather for the calendar, from Open-Meteo (free, no API key).

    uv run pipeline/weather.py          # print what the calendar would show
    uv run pipeline/weather.py --locate # set data/weather.json from this network's location

The place is set in data/weather.json. --locate finds it from the public IP
address of the network this runs on (ip-api.com, city-level, approximate), so
run it on the frame's home network. The GitHub Pages build then uses the saved
place, not the location of GitHub's servers. Past days of the week come from the
same request (past_days), so a whole Monday-to-Sunday week has weather.
If the request fails the calendar is simply drawn without weather.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "data/weather.json"
CITIES = ROOT / "data/cities.json"  # the choices on the frame's setup page
API = "https://api.open-meteo.com/v1/forecast"
LOCATE_API = "http://ip-api.com/json/?fields=status,message,city,regionName,country,lat,lon,timezone"


@dataclass(frozen=True)
class Day:
    code: int  # WMO weather code
    high: float
    low: float

    @property
    def kind(self) -> str:
        return kind(self.code)


def kind(code: int) -> str:
    """WMO code -> one of the calendar's icons."""
    if code == 0:
        return "sun"
    if code in (1, 2):
        return "partly"
    if code == 3:
        return "cloud"
    if code in (45, 48):
        return "fog"
    if 71 <= code <= 77 or code in (85, 86):
        return "snow"
    if code >= 95:
        return "storm"
    if 51 <= code <= 67 or 80 <= code <= 82:
        return "rain"
    return "cloud"


def load_config(path: Path = CONFIG) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def parse(payload: dict) -> dict[dt.date, Day]:
    d = payload["daily"]
    out = {}
    for day, code, hi, lo in zip(d["time"], d["weather_code"], d["temperature_2m_max"], d["temperature_2m_min"]):
        if code is None or hi is None or lo is None:
            continue
        out[dt.date.fromisoformat(day)] = Day(int(code), float(hi), float(lo))
    return out


def fetch(config: dict | None = None, timeout: float = 15) -> dict[dt.date, Day]:
    config = config or load_config()
    query = urllib.parse.urlencode({
        "latitude": config["latitude"],
        "longitude": config["longitude"],
        "timezone": config.get("timezone", "Asia/Seoul"),
        "daily": "weather_code,temperature_2m_max,temperature_2m_min",
        "past_days": 7,
        "forecast_days": 16,
    })
    req = urllib.request.Request(f"{API}?{query}", headers={"User-Agent": "quote-frame calendar"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return parse(json.load(r))


def load_cities(path: Path = CITIES) -> list[dict]:
    cities = json.loads(path.read_text(encoding="utf-8"))
    slugs = [c["slug"] for c in cities]
    for c in cities:
        if not c["slug"].isascii() or not c["slug"].isalnum() or not c["slug"].islower() or len(c["slug"]) > 15:
            raise ValueError(f"city slug must be short lowercase a-z0-9: {c['slug']!r}")
    if len(set(slugs)) != len(slugs):
        raise ValueError("duplicate city slug")
    return cities


def fetch_cities(cities: list[dict], timeout: float = 30) -> dict[str, dict[dt.date, Day]]:
    """Weather for every city in one request: slug -> date -> Day."""
    query = urllib.parse.urlencode({
        "latitude": ",".join(str(c["latitude"]) for c in cities),
        "longitude": ",".join(str(c["longitude"]) for c in cities),
        "timezone": "Asia/Seoul",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min",
        "past_days": 7,
        "forecast_days": 16,
    })
    req = urllib.request.Request(f"{API}?{query}", headers={"User-Agent": "quote-frame calendar"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        payload = json.load(r)
    payloads = payload if isinstance(payload, list) else [payload]
    return {c["slug"]: parse(p) for c, p in zip(cities, payloads)}


def fetch_cities_or_none(cities: list[dict]) -> dict[str, dict[dt.date, Day]]:
    try:
        return fetch_cities(cities)
    except Exception as e:
        print(f"city weather: skipped ({e})", file=sys.stderr)
        return {}


def fetch_or_none() -> dict[dt.date, Day]:
    try:
        return fetch()
    except Exception as e:  # offline builds still work, without weather
        print(f"weather: skipped ({e})", file=sys.stderr)
        return {}


def locate(timeout: float = 10) -> dict:
    """This network's approximate place, as a data/weather.json config."""
    req = urllib.request.Request(LOCATE_API, headers={"User-Agent": "quote-frame calendar"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.load(r)
    if d.get("status") != "success":
        raise RuntimeError(f"location lookup failed: {d.get('message')}")
    return {
        # The region (e.g. Incheon) names the place better than a district.
        "name": d.get("regionName") or d.get("city") or "",
        "district": d.get("city", ""),
        "country": d.get("country", ""),
        "latitude": round(d["lat"], 4),
        "longitude": round(d["lon"], 4),
        "timezone": d.get("timezone", "Asia/Seoul"),
        "source": "network location (ip-api.com)",
    }


def place_name(config: dict | None = None) -> str:
    try:
        return (config or load_config()).get("name", "")
    except (OSError, ValueError):
        return ""


def main() -> int:
    if "--locate" in sys.argv:
        config = locate()
        CONFIG.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {CONFIG.relative_to(ROOT)}: {config['name']} ({config['district']}), "
              f"{config['latitude']}, {config['longitude']}")
        return 0
    print(place_name())
    for day, w in sorted(fetch().items()):
        print(day, w.kind, f"{w.high:.0f}/{w.low:.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

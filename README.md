# Triad & Vow

Quotes and calendar pages for a small 2.9" black/white/red E-Ink frame.

A GitHub Actions workflow renders the pages every 3 hours, for fresh weather, and
publishes them on GitHub Pages. The frame downloads one page at a time over Wi-Fi.

- `data/quotes.json`: the quotes, in Korean with optional English
- `data/weather.json`: the default place for the weather
- `data/cities.json`: the cities to choose from on the frame

```sh
uv run pipeline/build.py   # render to site/
uv run pytest -q
```

Weather by [Open-Meteo](https://open-meteo.com/). Font licences are in `fonts/`.

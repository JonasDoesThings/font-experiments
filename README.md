# html.ttf

A font that renders HTML source as a page, using only OpenType tables. [Demo](https://jonasdoesthings.github.io/html-as-font/)

![Demo page](screenshot.png)

## Build

Needs Python 3 and the Liberation fonts 2.x (Debian: `fonts-liberation`; other locations: set `LIBERATION=/path/to/fonts/`).

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python src/build.py --woff2   # dist/html.ttf and site/html.woff2, about 30 s
```

## Demo

```sh
python3 -m http.server -d site
```

Pushing changes in `site/` to `main` deploys it to GitHub Pages.

The page also shows the CSS to use the font and lists its limits.

## Test

Compares the layout of random documents with Chromium.

```sh
npm --prefix test ci
npm --prefix test exec playwright-core install chromium
test/run.sh 100                         # [count] [first seed]
```

`cd src && ../.venv/bin/python dbg.py page.html --trace` prints the glyphs after every lookup.

## Layout

- `src/build.py`: the font, one section per stage
- `src/otl.py`: helpers that compile rules to OpenType lookups
- `site/`: demo page with the built font
- `test/`: comparison with Chromium

## License

Everything is CC0 1.0 (`LICENSE`), except the built font (`site/html.woff2`, `dist/html.ttf`). Its letter shapes come from the Liberation fonts, so it has to stay under the SIL Open Font License 1.1 (`OFL.txt`).

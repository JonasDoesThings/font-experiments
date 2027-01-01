# html.ttf

A font that renders HTML source as a page, using only OpenType tables. [Demo](https://jonasdoesthings.github.io/html-as-font/)

![Demo page](screenshot.png)

## Build

Needs Python 3 and the Liberation fonts 2.x (Debian: `fonts-liberation`; other locations: set `LIBERATION=/path/to/fonts/`).

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python src/build.py --woff2   # dist/html.ttf and dist/html.woff2, about 30 s
```

## Demo

```sh
git fetch origin
git worktree add ../html-as-font-pages gh-pages
python3 -m http.server -d ../html-as-font-pages
```

GitHub Pages publishes the root of `gh-pages`. To update the demo font, copy `dist/html.woff2` into the demo checkout, then commit and push to `gh-pages`.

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
- `test/`: comparison with Chromium

## License

Everything is CC0 1.0 (`LICENSE`), except the built font (`dist/html.ttf`, `dist/html.woff2`). Its letter shapes come from the Liberation fonts, so it has to stay under the SIL Open Font License 1.1 (`OFL.txt`).

# html.ttf

A font that renders HTML source as a page, using only OpenType tables. [Demo](https://htmlfont.jonasdoesthings.com/html/)

![Demo page](screenshot.png)

The demo page shows the CSS to use the font and lists its limits. To build the font, see the [main README](../../README.md#build).

## Test

Compares the layout of random documents with Chromium. Run from this folder:

```sh
npm --prefix test ci
npm --prefix test exec playwright-core install chromium
test/run.sh 100                         # [count] [first seed]
```

`cd src && ../../../.venv/bin/python dbg.py page.html --trace` prints the glyphs after every lookup.

## Layout

- `src/build.py`: the font, one section per stage
- `src/dbg.py`, `src/prof.py`: trace and time the lookups
- `test/`: comparison with Chromium

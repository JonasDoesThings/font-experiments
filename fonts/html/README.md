# html.ttf

A font that renders HTML source as a page, using only OpenType tables. [Demo](https://fonts.jonasdoesthings.com/html/)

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

## Worth knowing

With GPU rendering, Chromium paints the glyphs of a text that are up to 256 pixels first and the larger ones after them, whatever their order. A background as wide as the page would then hide its own text, so it is a row of tiles, 2 em each. From a font size of about 108 pixels on the screen, the tiles are too large as well. Headless Chromium renders in software by default and does not show this, so check changes in a normal browser window too.

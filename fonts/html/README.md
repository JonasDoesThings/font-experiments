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

Safari needs three things, which the demo page has:

- U+202F instead of spaces and line breaks. The font reads it as a space. After shaping, Safari gives every glyph that comes from a real space the width of a space again, even those the font has deleted, so the words drift apart. It also measures the text word by word, and every word is as high as a page. It takes U+202F for part of a word and does neither.
- `word-break: keep-all`, or it also splits the text after characters such as `/`.
- `text-shadow: 0 0 50em transparent`. Safari skips the text in tiles of the page that its first line does not reach, unless the text has a shadow.

None of this can move into the font:

- A space that is 0 wide would keep the words in place. But Safari also cuts the text in two wherever it collapses several spaces or line breaks, as in indented HTML, and the font then sees two pages.
- The height is the sum of what every word reports when the font sees it alone. Shares of a line or a row per word were off by 11 % in the median of 260 random pages and by a factor of 5 at worst, because wrapping and margins depend on the rest of the page.
- The trick of [gcode.ttf](../gcode), which keeps the spaces and takes their width back, fails too. Every letter is attached to the one before it, and neither HarfBuzz nor Apple's shaper attaches marks across a glyph with a width.

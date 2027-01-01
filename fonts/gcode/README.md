# gcode.ttf

A font that draws the toolpath of G-code, using only OpenType tables. Write `G1 X12 Y8 Z3` and it draws the move, as an isometric view or from above. [Demo](https://fonts.jonasdoesthings.com/gcode/)

![Demo page](screenshot.png)

## Run

From the root of the repository, after the setup in the [main README](../../README.md#build):

```sh
.venv/bin/python fonts/gcode/src/build.py --woff2   # fonts/gcode/dist/, about 30 s, without --woff2 10 s
```

Then open `fonts/gcode/demo/index.html` in a browser. It needs no server. The page explains how the font works, shows the CSS to use it and lists its limits.

## G-code it reads

| | |
|---|---|
| `G0`, `G1` | travel and print, absolute coordinates. Stays active on the next lines |
| `X`, `Y` | 0 to 20, whole numbers |
| `Z` | 0 to 12, whole numbers |
| `; comment`, `(comment)` | skipped |
| other words and commands | skipped, such as `E`, `F`, `M104`, `G28`, `G92` |

Fractions are cut off, and values outside the range are drawn at its edge. The program has to be one line of text. Put `↵` where the line breaks were, or only a space if every line starts with `G0` or `G1`. `▼` at the end of a line highlights its move and shows its coordinates.

| Feature | |
|---|---|
| `TOPV` | view from above |
| `TRAV` | also draw the travel moves |
| `SYNX` | syntax colours for the source, with `font-variant-ligatures: none` and the metrics of the letters, see below |

## Test

Compares the strokes of random programs with a G-code interpreter, in both views. Run from this folder:

```sh
../../.venv/bin/python test/run.py 1000                  # [count] [first seed]
../../.venv/bin/python src/dbg.py 'G0 X3 Y4|G1 X8^' TOPV # glyphs after every pass, | is a new line, ^ the cursor
```

## Limits that shaped the design

- A font has at most 65,535 glyphs, and `COLR` at most 65,535 layers. The font has 60,816 and 64,640. A larger build volume or more colours need fewer of something else.
- That is why the projection is truly isometric: moves that look the same share a shape. It is also why slopes have one colour per two layers.
- With GPU rendering, Chromium paints the glyphs of a text that are up to 256 pixels first and the larger ones after them, whatever their order. The bed then hides most strokes. Invisible points give all glyphs of the drawing the same width, so they stay in order. Headless Chromium renders in software by default and does not show this, so check changes in a normal browser window too.
- Firefox clips the drawing to the outlines of its glyphs, and the frame has none of its own. Invisible points in two corners fix that.
- Safari gives every space its width back after shaping, even if the font has deleted it, which moved each stroke further to the right. So the font keeps the spaces, and an invisible glyph after them takes their width back. Only one space or line break in a row works: where Safari collapses several, it cuts the text in two, and the font sees two programs. With `white-space: pre` up to four spaces work.
- Safari also measures every word on its own, as wide as a whole drawing. The element needs `overflow: hidden`, or the page scrolls sideways.
- Safari paints a page in tiles, and skips a text in those that its line does not touch. It goes by the ascent and descent of the font and ignores the bounds of the glyphs, so with the metrics of the letters, the drawing was cut off in a straight line. That is why a line in this font is 19 em high. To show source text in it, as the demo does, add `ascent-override: 83.3%; descent-override: 30%` to a second `@font-face`, or the cursor is as high as a drawing. A screenshot of the whole page does not show the problem, one of a part does.

To publish the font, copy `dist/gcode.woff2` and `dist/gcode.ttf` into `gcode/` of the [website checkout](../../README.md#website). If you changed `demo/index.html`, apply the same changes to `gcode/index.html` there. The website uses `../style.css` and loads both font files from the same directory as the page.

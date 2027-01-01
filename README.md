# Font experiments

Fonts that do more than draw letters. They use only OpenType tables and run in an ordinary browser. [Demos](https://fonts.jonasdoesthings.com/)

| Font | What it does | |
|---|---|---|
| [html.ttf](fonts/html) | Renders HTML source as a page | [Demo](https://fonts.jonasdoesthings.com/html/) |
| [math.ttf](fonts/math) | Works out calculations and draws the answer | [Demo](https://fonts.jonasdoesthings.com/math/) |
| [gcode.ttf](fonts/gcode) | Draws the toolpath of G-code | [Demo](https://fonts.jonasdoesthings.com/gcode/) |

[![html.ttf](fonts/html/screenshot.png)](fonts/html)

[![math.ttf](fonts/math/screenshot.png)](fonts/math)

[![gcode.ttf](fonts/gcode/screenshot.png)](fonts/gcode)

## Browser support

The demos work in Chromium, Firefox and Safari on macOS. In WPE WebKit 27.2 on Linux, a [glyph positioning bug](https://bugs.webkit.org/show_bug.cgi?id=255972#c11) causes `html.ttf` to draw lines on top of each other and `gcode.ttf` to flatten the toolpath. If you see this, try Chromium or Firefox. `math.ttf` is unaffected.

## Build

Needs Python 3 and the Liberation fonts 2.x (Debian: `fonts-liberation`; other locations: set `LIBERATION=/path/to/fonts/`).

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python fonts/html/src/build.py --woff2   # fonts/html/dist/, about 30 s
.venv/bin/python fonts/math/src/build.py           # fonts/math/dist/, about 3 s
.venv/bin/python fonts/gcode/src/build.py --woff2  # fonts/gcode/dist/, about 30 s
```

## Layout

- `fonts/<name>/`: one font each, with its source, tests and README
- `shared/otl.py`: helpers that compile rules to OpenType lookups
- `gh-pages` branch: the website

## Website

GitHub Pages publishes the root of `gh-pages`: a landing page, and a page per font in `html/`, `math/` and `gcode/`.

```sh
git fetch origin
git worktree add ../font-experiments-pages gh-pages
python3 -m http.server -d ../font-experiments-pages
```

After rebuilding a font, copy both files to the website checkout. The demos load the WOFF2 file and offer both formats for download.

```sh
name=gcode  # or html or math
cp "fonts/$name/dist/$name.woff2" "fonts/$name/dist/$name.ttf" "../font-experiments-pages/$name/"
```

Check the demo and both download links, then commit and push the changes to `gh-pages`.

## License

Everything is CC0 1.0 (`LICENSE`), except the built fonts (`.ttf` and `.woff2`). Their letter shapes come from the Liberation fonts, so they have to stay under the SIL Open Font License 1.1 (`OFL.txt`).

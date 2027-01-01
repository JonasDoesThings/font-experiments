# math.ttf

A font that works out calculations and draws the answer, using only OpenType substitution rules. Type `12*(3+4)=` and it shows `12*(3+4)= 84`. [Demo](https://fonts.jonasdoesthings.com/math/)

![Demo page](screenshot.png)

The demo page explains how it works, shows the CSS to use the font and lists its limits. To build the font, see the [main README](../../README.md#build).

## Result-only mode

Add or remove the `result-only` class to switch views on the same text. With `RSLT` enabled, `12*(3+4)=` displays as `84`. Labels, incomplete expressions, and the underlying text stay intact. The calculation still uses `calt`.

```css
.math.result-only {
  font-feature-settings: "RSLT" 1;
}
```

In WebKit, spaces and some combinations of operators and parentheses can split a calculation into separate shaping runs. Each run can only use the text it receives, so some expressions may stay visible or give a partial result in either mode.

## Test

Compares random calculations with exact integer arithmetic and checks both display modes. Run from this folder:

```sh
../../.venv/bin/python test/run.py 2000             # [count] [first seed]
../../.venv/bin/python src/dbg.py '47+85=' zip_,add # registers after every pass of these units
```

## HarfBuzz limits

These shaped the design. Keep them in mind when changing `src/build.py`:

- A GSUB table may have at most 16,383 subtable visits. Every pass counts, also if it repeats an earlier one. The build stops if there are more.
- Shaping a line may cost a limited number of operations. Chromium 161 allows 4,096 per character and at least 65,536. Above that the line stays blank. Skipped glyphs count once per rule tried, so registers that interact sit next to each other.
- HarfBuzz skips a pass for free if no glyph on the line resembles one it needs, judged by glyph ID. That is why every unit has its own ID range.

The test uses the HarfBuzz from `uharfbuzz`, which is less strict than Chromium 161. Check long calculations in a browser too.

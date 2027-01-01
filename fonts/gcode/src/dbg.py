"""dbg.py "G1 X5 Y3" [FEATURE,...]: print the glyphs after every pass that changes them.
Use | for a new line and ^ for the cursor."""
import bisect
import json
import os
import sys

import uharfbuzz as hb

H = os.path.dirname(os.path.abspath(__file__))
M = json.load(open(os.path.join(H, "meta.json")))
font = hb.Font(hb.Face(hb.Blob.from_file_path(os.path.join(H, "..", "dist", "gcode.ttf"))))
start = [v for v, _ in M["registers"]]


def label(g):
    """Register name plus offset, such as CURX+7."""
    i = bisect.bisect_right(start, g) - 1
    if i < 0:
        return str(g)
    base, reg = M["registers"][i]
    return "'%s'" % M["chars"][g - base] if reg == "SRC" else reg + ("+%d" % (g - base) if g > base else "")


if __name__ == "__main__":
    b = hb.Buffer()
    b.add_str(sys.argv[1].replace("|", "\u21b5").replace("^", "\u25bc"))
    b.guess_segment_properties()
    last = [None]

    def message(m):
        if m.startswith("end lookup"):
            i, now = int(m.split()[2]), [g.codepoint for g in b.glyph_infos]
            if now != last[0]:
                last[0] = now
                print("%d (line %s)" % (i, M["passes"][i] if i < len(M["passes"]) else "?"), " ".join(map(label, now)))
        return True

    b.set_message_func(message)
    hb.shape(font, b, {f: True for f in (sys.argv[2].split(",") if len(sys.argv) > 2 else [])})
    for i, p in zip(b.glyph_infos, b.glyph_positions):
        print("%-16s %6d %6d" % (label(i.codepoint), p.x_offset, p.y_offset))

"""dbg.py "1+2=" [unit,...]: print the registers after every pass that changes them.
Units are the functions in build.py, such as zip_, add or mul_right. Default: all."""
import bisect
import json
import os
import sys

import uharfbuzz as hb

H = os.path.dirname(os.path.abspath(__file__))
M = json.load(open(os.path.join(H, "meta.json")))
font = hb.Font(hb.Face(hb.Blob.from_file_path(os.path.join(H, "..", "dist", "math.ttf"))))
shown = {int(k): v for k, v in {**M["text"], **M["answer"]}.items()}
start = [v for v, _ in M["registers"]]


def label(g):
    """Register name plus offset, such as N+7 for the digit 7. None for the visible copy of the text."""
    if g in shown:
        return "'%s'" % shown[g]
    i = bisect.bisect_right(start, g) - 1
    if i >= 0:
        base, reg = M["registers"][i]
        return reg + ("+%d" % (g - base) if g > base else "")


if __name__ == "__main__":
    only = sys.argv[2].split(",") if len(sys.argv) > 2 else None
    b = hb.Buffer()
    b.add_str(sys.argv[1])
    b.guess_segment_properties()
    last = [None]

    def message(m):
        if m.startswith("end lookup"):
            i = int(m.split()[2]) - M["nested"]
            now = [g.codepoint for g in b.glyph_infos]
            if i >= 0 and now != last[0]:
                last[0] = now
                if not only or M["passes"][i] in only:
                    print(i, M["passes"][i], " ".join(filter(None, map(label, now))))
        return True

    b.set_message_func(message)
    hb.shape(font, b, {})

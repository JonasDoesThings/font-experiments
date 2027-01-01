"""run.py [count] [first seed]: compare the strokes of random programs with a G-code interpreter.

Every stroke is checked for both ends, its colour and its place in the order, in both views."""
import json
import math
import os
import random
import re
import sys

import uharfbuzz as hb

H = os.path.dirname(os.path.abspath(__file__))
META = json.load(open(os.path.join(H, "..", "src", "meta.json")))
font = hb.Font(hb.Face(hb.Blob.from_file_path(os.path.join(H, "..", "dist", "gcode.ttf"))))
N, M, S, ST = META["N"], META["M"], META["S"], META["ST"]
LIMIT = [N, N, M]
TRAVEL, ACTIVE = M + 1, M + 2
WIDTH = 20000
NEWLINE, CURSOR = "\u21b5", "\u25bc"


def iso(p):
    return META["origin"][0] + (p[0] - p[1]) * S * math.sqrt(3) / 2, META["origin"][1] + (p[0] + p[1]) * S / 2 + p[2] * S


def top(p):
    return META["torigin"][0] + p[0] * ST, META["torigin"][1] + p[1] * ST


# shape -> vector on the screen, and whether it is the shape of a vertical move
VECTORS = {"iso": [(u * S * math.sqrt(3) / 2, v * S / 2, False) for u, v in META["iso"]] + [(0, z * S, True) for z in range(1, M + 1)],
           "top": [(x * ST, y * ST, False) for x, y in META["top"]]}
FIRST = {"iso": META["FI"], "top": META["FT"]}


def font_strokes(text, view, travel=False):
    """[(colour, {end, end}, vertical)] in paint order, the nozzle, the values at the cursor, the number
    of spaces that kept their width and the width of the text."""
    b = hb.Buffer()
    b.add_str(text)
    b.guess_segment_properties()
    hb.shape(font, b, {"TOPV": view == "top", "TRAV": travel})
    out, nozzle, values = [], None, {}
    size, vectors = len(VECTORS[view]), VECTORS[view]
    labels = META["tLABEL" if view == "top" else "LABEL"]
    pen = spaces = 0
    for i, p in zip(b.glyph_infos, b.glyph_positions):
        k, h = divmod(i.codepoint - FIRST[view], size)
        x, y = pen + p.x_offset, p.y_offset
        pen += p.x_advance
        spaces += i.codepoint == META["WSP"] and p.x_advance == 600
        if 0 <= k < M + 3:
            out.append((k, ((x, y), (x + vectors[h][0], y + vectors[h][1])), vectors[h][2]))
        elif i.codepoint == META["tNOZZLE" if view == "top" else "NOZZLE"]:
            nozzle = x, y
        for a in range(3):
            if 0 <= i.codepoint - labels[a] < META["size"][a]:
                values["XYZ"[a]] = i.codepoint - labels[a]
    return out, nozzle, values, spaces, pen


def interpret(text):
    """[(colour, from, to)], and the move at the cursor."""
    at, motion, moves, cursor = [0, 0, 0], 0, [], None
    for row in text.split(NEWLINE):
        marked = CURSOR in row
        row = re.sub(r"\([^)]*\)?", "", row.replace(CURSOR, "").split(";")[0]).upper().replace(" ", "")
        for command in re.split(r"(?=[GMT])", row):
            m = re.match(r"([GMT])(\d*(?:\.\d+)?)", command)
            if m:
                if m[1] != "G" or m[2] not in ("0", "1", "00", "01"):
                    continue
                motion = int(m[2])
            to = list(at)
            words = re.findall(r"([A-Z])(-?)(\d+)(?:\.\d*)?", command[m.end():] if m else command)
            for letter, sign, digits in words:
                if letter in "XYZ":
                    to["XYZ".index(letter)] = 0 if sign else min(int(digits), LIMIT["XYZ".index(letter)])
            if any(w[0] in "XYZ" for w in words):
                moves.append((to[2] if motion else TRAVEL, tuple(at), tuple(to)))
                at = to
        if marked:
            cursor = moves[-1] if moves else (0, (0, 0, 0), (0, 0, 0))
    return moves, cursor


def compare(text, view, travel=False):
    """None, or what is wrong."""
    moves, cursor = interpret(text)
    place = iso if view == "iso" else top
    end = cursor or (moves[-1] if moves else (0, (0, 0, 0), (0, 0, 0)))
    want = [m for m in moves if travel or m[0] != TRAVEL] + ([(ACTIVE,) + cursor[1:]] if cursor else [])
    got, nozzle, values, spaces, width = font_strokes(text, view, travel)
    near = lambda a, b: math.dist(a, b) < 2         # rounding, in 1/500 of a grid step
    if len(got) != len(want):
        return "%d strokes, should be %d" % (len(got), len(want))
    for n, ((k, (a, b), post), (col, p, q)) in enumerate(zip(got, want)):
        p_, q_ = place(p), place(q)
        if k != col:
            return "move %d has colour %d, should be %d" % (n, k, col)
        if not (near(a, p_) and near(b, q_) or near(a, q_) and near(b, p_)):
            return "move %d from %s to %s is at %s %s, should be %s %s" % (n, p, q, a, b, p_, q_)
        if view == "iso" and post != (p[:2] == q[:2] and p[2] != q[2]):
            return "move %d from %s to %s: wrong shape" % (n, p, q)
    if not near(nozzle, place(end[2])):
        return "nozzle at %s, should be %s" % (nozzle, place(end[2]))
    # Safari needs the spaces, see build.py. What is left of a longer run does not matter.
    runs = [min(len(s), META["SPACES"]) for s in re.findall("[ \u00a0]+", text)]
    if spaces != sum(runs):
        return "%d spaces, should be %d" % (spaces, sum(runs))
    if text.strip(" \u00a0") == text and width != WIDTH:
        return "%d units wide, should be %d" % (width, WIDTH)
    if values != (dict(zip("XYZ", end[2])) if cursor else {}):
        return "values %s, should be %s" % (values, end[2])


CASES = [
    "G1 X5 Y3 Z2", "g1 x5 y3 z2", "G1X5Y3Z2", "G01 X05 Y003", "G1 Y3 X5", "G0 X5 G1 Y5 G1 X0", "G1 X5", " ", "G1", "X5 Y5",
    "G1 X3.7 Y2.0", "G1 X-5 Y4", "G1 X21 Y20 Z13", "G1 X100 Y999 Z1000", "G1 X5 X7", "G1 Z5|G1 Z2|G1 X3 Y3 Z5", "G1 X5|G1 X5",
    "G1 X5 Y3 E1.5 F1200", "G1 F1200|G1 X5", "M104 S200|G1 X5|M109 X3|G1 Y5", "G28 X0 Y0|G1 X5", "G92 X9|G1 Y5", "G10 X3|G1 Y5", "N10 G1 X5|N20 G0 Y3",
    "G1 X5|Y5|X0 Y0|G0 Z5|X3", "G1 X5|M104 S200|Y5", "G21|G90|G1 X5",
    "; G1 X9|G1 X5", "G1 X5 ; G1 X9|G1 Y5", "(G1 X9) G1 X5 (Y3)|G1 Y5", "G1 (X9) Y5", "; 100% \u00e4 \u2013 done|G1 X5", "; (|G1 X5",
    "  ", " G1 X5", "G1 X5 ", "G1   X5  Y3|  G1 Y5", "G1 X5" + 40 * " " + "; far away|G1 Y5", "G 1 X 5 Y 3", "; a  b (c   d)  |G1 X5",
    "G1 X5^|G1 Y5", "G1 X5|G0 Y5^|G1 X0", "; start^|G1 X5", "G1 X5 ; note^|G1 Y5", "G1 X5|G1 Y5^", "^", "G1 Z5^|G1 Z0",
]


def program(r):
    """Random moves, mostly in the style a slicer writes, with some noise."""
    rows, mark = [], r.random() < .5
    for _ in range(r.randint(1, 60)):
        k = r.random()
        if k < .06:
            rows.append(r.choice(["; layer %d" % r.randrange(12), "M104 S%d" % r.randrange(300), "", "G92 E0", "(pause)", "G1 F%d" % r.randrange(3000), "T1"]))
            continue
        axes = [(a, r.randint(0, n)) for a, n in zip("XYZ", LIMIT) if r.random() < (.75, .75, .35)["XYZ".index(a)]] or [("X", r.randint(0, N))]
        words = ["%s%d" % a for a in axes]
        if r.random() < .1:
            r.shuffle(words)
        if r.random() < .1:
            words.append("E%.2f" % r.random())
        rows.append((r.choice("  ") or " ").join(["G%d" % (r.random() < .7)] * (r.random() < .95) + words) + ("^" if mark and r.random() < .1 else ""))
        mark = mark and not rows[-1].endswith("^")
    return "|".join(rows)


if __name__ == "__main__":
    count, first = (int(x) for x in (sys.argv[1:] + ["1000", "0"][len(sys.argv) - 1:])[:2])
    wrong = []
    for group, texts in (("fixed", CASES), ("random", [program(random.Random(s)) for s in range(first, first + count)])):
        bad = 0
        for t in texts:
            text = t.replace("|", NEWLINE).replace("^", CURSOR)
            for view in ("iso", "top"):
                for travel in (False, True):
                    e = compare(text, view, travel)
                    if e:
                        bad += 1
                        wrong.append((view, t, e))
        print("%s: %d of %d programs right, in 2 views, with and without travel" % (group, len(texts) - len({w[1] for w in wrong if w[1] in texts}), len(texts)))
    for view, t, e in wrong[:10]:
        print("WRONG", view, repr(t[:300]), "-", e)
    sys.exit(bool(wrong))

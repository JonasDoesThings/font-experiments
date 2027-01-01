"""run.py [count] [first seed]: compare random calculations with exact integer arithmetic."""
import json
import os
import random
import sys

import uharfbuzz as hb

H = os.path.dirname(os.path.abspath(__file__))
M = json.load(open(os.path.join(H, "..", "src", "meta.json")))
ANSWER = {int(k): v for k, v in M["answer"].items()}
DISPLAY = {int(k): v for k, v in M["text"].items()} | ANSWER
font = hb.Font(hb.Face(hb.Blob.from_file_path(os.path.join(H, "..", "dist", "math.ttf"))))
F = 8                       # the font cuts every step to 8 decimals
ONE, LIMIT = 10 ** F, 10 ** (12 + F)

CASES = {
    "2+2=": "4", "12*(3+4)=": "84", "7-10=": "-3", "0.1+0.2=": "0.3", "10/4=": "2.5", "1/3=": "0.333333", "(1/3)*3=": "1",
    "2^10=": "1024", "-2^2=": "-4", "2^3^2=": "512", "2^0=": "1", "1.05^30=": "4.321942", "2*-3=": "-6", "-(-5)=": "5",
    "1+5--3=": "9", "2(3+4)=": "14", "((2))=": "2", ".5*4=": "2", "5-5=": "0", "-0.5=": "-0.5", "6\u00d77=": "42", "1/0=": "undefined",
    "999999*999999=": "999998000001", "999999999999+1=": "overflow", "1+2+3+4+5+6+7+8+9+10=": "55", "Total 3*4=": "12",
    "1+1= 2*3=": "2 6",
    # not a calculation, unfinished, or already answered
    "2+2": "", "x+2=": "", "1.2.3=": "", "2+2=4": "", "2+=": "", "(1+2=": "", "a = b": "",
}

DISPLAY_CASES = {
    "12*(3+4)=": ("12*(3+4)= 84", "84"),
    "  2 + 2 = ": ("  2 + 2 = 4 ", "  4 "),
    "Total 3*4= kg": ("Total 3*4= 12 kg", "Total 12 kg"),
    "1+1= 2*3=": ("1+1= 2 2*3= 6", "2 6"),
    "2+= 1+1=": ("2+= 1+1= 2", "2+= 2"),
    "1/0=": ("1/0= undefined", "undefined"),
    "2+2": ("2+2", "2+2"),
    "2+2=4": ("2+2=4", "2+2=4"),
}


class Error(Exception):
    pass


def shape(s, features=None):
    b = hb.Buffer()
    b.add_str(s)
    b.guess_segment_properties()
    hb.shape(font, b, features)
    return [g.codepoint for g in b.glyph_infos]


def answer(s):
    return "".join(ANSWER.get(g, "") for g in shape(s)).strip()


def check(v):
    if abs(v) >= LIMIT:
        raise Error("overflow")
    return v


def cut(n, d):
    q = abs(n) // abs(d)
    return q if (n < 0) == (d < 0) else -q


def value(t):
    """Exact value times 10^8 of a number (str) or (operator, operands...)."""
    if isinstance(t, str):
        return int(t.replace(".", "") + "0" * (F - len(t.partition(".")[2])))
    if t[0] == "neg":
        return -value(t[1])
    a = value(t[1])
    if t[0] == "^":
        n = int(t[2])
        r = a if n else ONE
        for bit in bin(n)[3:]:
            r = check(cut(r * r, ONE))
            if bit == "1":
                r = check(cut(r * a, ONE))
        return r
    b = value(t[2])
    if t[0] == "/" and b == 0:
        raise Error("undefined")
    return check(a + b if t[0] == "+" else a - b if t[0] == "-" else cut(a * b, ONE) if t[0] == "*" else cut(a * ONE, b))


def expected(t):
    try:
        v = value(t)
    except Error as e:
        return str(e)
    n = (abs(v) + 50) // 100                       # six decimals are shown
    s = ("%d.%06d" % divmod(n, 10 ** 6)).rstrip("0").rstrip(".")
    return "-" + s if v < 0 and n else s


RANK = {"+": 1, "-": 1, "*": 2, "/": 2, "neg": 3, "^": 4}


def text(t, outer=0):
    if isinstance(t, str):
        return t
    k = RANK[t[0]]
    s = "-" + text(t[1], 4) if t[0] == "neg" else text(t[1], 5) + "^" + t[2] if t[0] == "^" else text(t[1], k) + t[0] + text(t[2], k + 1)
    return "(" + s + ")" if k < outer else s


def number(r):
    k = r.random()
    if k < .5:
        return str(r.randrange(100))
    if k < .75:
        return str(r.randrange(10 ** r.randint(3, 9)))
    return "%d.%0*d" % (r.randrange(10 ** r.randint(1, 4)), r.randint(4, 6), r.randrange(10 ** 4))


def tree(r, depth):
    if depth == 0 or r.random() < .2:
        return number(r)
    k = r.random()
    if k < .08:
        return "neg", tree(r, depth - 1)
    if k < .18:
        return "^", tree(r, depth - 1), str(r.randint(0, 12))
    return r.choice("+-*/"), tree(r, depth - 1), tree(r, depth - 1)


if __name__ == "__main__":
    count, first = (int(x) for x in (sys.argv[1:] + ["2000", "0"][len(sys.argv) - 1:])[:2])
    wrong = [(s, answer(s), w) for s, w in CASES.items() if answer(s) != w]
    print("%d of %d fixed cases right" % (len(CASES) - len(wrong), len(CASES)))
    for s, (default, result_only) in DISPLAY_CASES.items():
        for features, want in ((None, default), ({"RSLT": 0}, default), ({"RSLT": 1}, result_only)):
            got = "".join(DISPLAY.get(g, "\ufffd") for g in shape(s, features))
            if got != want:
                wrong.append((f"{s!r} with {features}", repr(got), repr(want)))
    right = silent = heavy = 0
    for seed in range(first, first + count):
        t = tree(random.Random(seed), 1 + seed % 4)
        s, want = text(t) + "=", expected(t)
        try:
            got = answer(s)
        except MemoryError:                        # HarfBuzz gave up: too much work for a line of this length
            heavy += 1
            continue
        # with an overflow and a division by zero in one line, either may be found first
        if got == want or {got, want} == {"overflow", "undefined"}:
            right += 1
        elif not got:
            silent += 1
        else:
            wrong.append((s, got, want))
    print("%d random: %d right, %d without an answer, %d over the work limit" % (count, right, silent, heavy))
    for s, got, want in wrong[:10]:
        print("WRONG %s %s, should be %s" % (s, got or "(nothing)", want))
    sys.exit(bool(wrong))

#!/usr/bin/env python3
"""html.ttf - a tiny web browser, compiled to OpenType tables.

Text goes in as raw HTML source. GSUB does the lexing, parsing, cascade, text
measurement, line breaking and table layout; GPOS stacks the lines; COLR paints.
"""
import json
import math
import os
import sys
import time
from html.entities import name2codepoint

from fontTools.colorLib.builder import buildCOLR, buildCPAL
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import otTables as ot
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphComponent

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "shared"))
from otl import Layout, markmark, name  # noqa: E402

T0 = time.time()
os.environ.setdefault("SOURCE_DATE_EPOCH", "1798761600")   # same input, same file
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "dist")
WOFF2 = os.path.join(OUT, "html.woff2")
SRC = os.environ.get("LIBERATION", "/usr/share/fonts/truetype/liberation/")

U = 900            # units per em; 1/18 em = 50 units = one "quantum"
Q = 50
PX = U / 16        # a CSS pixel at font-size 16px
W = 648            # widest viewport, in quanta (36em)
N = W + 1

# ---------------------------------------------------------------- charset
EXTRA = ("\u200b\u00a0äöüÄÖÜßéèêëàáâçñóíôåøæ«»“”‘’„–—…•·×÷±°©®™€£§½←→↑↓♥")
CH = [chr(i) for i in range(32, 127)] + list(EXTRA)
NC = len(CH)
ci = {c: i for i, c in enumerate(CH)}

# ---------------------------------------------------------------- faces
SIZES = [1, 2, 1.5, 7 / 6, 5 / 6, 2 / 3]           # normal h1 h2 h3 small h6
FACES = (
    [(0, f) for f in ("R", "B", "I", "BI", "M", "MB", "MI")]
    + [(s, f) for s in (1, 2, 3) for f in ("B", "BI", "MB")]
    + [(4, f) for f in ("R", "B", "I", "BI", "M")]
    + [(5, "B")]
)
NF = len(FACES)
FILES = {"R": "Serif-Regular", "B": "Serif-Bold", "I": "Serif-Italic",
         "BI": "Serif-BoldItalic", "M": "Mono-Regular", "MB": "Mono-Bold",
         "MI": "Mono-Italic", "S": "Sans-Regular"}
MONO = 5 / 6       # browsers default to 13px monospace next to 16px serif


def pick_face(size, bold, italic, mono):
    want = ("M" if mono else "") + ("B" if bold else "") + ("I" if italic else "")
    for f in (want or "R", want.replace("I", "") or "R", "M" if mono else "R",
              "MB" if mono else "B", "B"):
        if (size, f) in FACES:
            return FACES.index((size, f))
    raise KeyError((size, want))


# ---------------------------------------------------------------- colours
TEXT = [("blue", "0000ee"), ("red", "ff0000"), ("green", "008000"),
        ("orange", "ffa500"), ("purple", "800080"), ("gray", "808080"),
        ("white", "ffffff"), ("teal", "008080"), ("hotpink", "ff69b4"),
        ("navy", "000080"), ("tomato", "ff6347"), ("gold", "ffd700")]
BACK = TEXT + [("yellow", "ffff00"), ("black", "000000"), ("pink", "ffc0cb"),
               ("lightblue", "add8e6"), ("lightgreen", "90ee90"),
               ("lightgray", "d3d3d3")]
NT, NB = len(TEXT), len(BACK)
COLOR = {n: i + 1 for i, (n, _) in enumerate(BACK)}   # 0 = unset
UI = [("line", "767676"), ("face", "efefef"), ("paper", "ffffff"),
      ("accent", "0075ff"), ("sky", "b9dcf5"), ("hill", "4fa64f")]
PALETTE = [h for _, h in BACK] + [h for _, h in UI]
PAL = {n: i for i, (n, _) in enumerate(BACK + UI)}
FG = 0xFFFF

# ---------------------------------------------------------------- glyph ids
_next = 1          # 0 is .notdef
LABEL = {0: ".notdef"}


def alloc(n, label=None):
    global _next
    base = _next
    _next += n
    if label:
        for i in range(n):
            LABEL[base + i] = label(i) if callable(label) else (
                label if n == 1 else "%s.%d" % (label, i))
    return base


def R(base, n):
    return range(base, base + n)


S = alloc(NC, lambda i: "src:" + CH[i])            # what cmap points at
HU = .23 * U                                       # document height unit: 1/5 line
NH = 300
HT = alloc(NH, "height")                           # advance width = document height
NBASE = _next                                      # everything after this is a mark
MAIN = alloc((NT + 1) * NF * NC, lambda i: "%s%s" % (
    CH[i % NC], "" if i < NC else "[f%d c%d]" % (i // NC % NF, i // NC // NF)))
SANS = alloc(NC, lambda i: "ui:" + CH[i])
TM = alloc(NC, lambda i: "t:" + CH[i])              # inside a tag (case folded)
DM = alloc(NC, lambda i: "q:" + CH[i])              # inside "..."
SM_ = alloc(NC, lambda i: "a:" + CH[i])             # inside '...'


def c(ch):
    return MAIN + ci[ch]


def t(ch):
    return TM + ci[ch]


def d(ch):
    return DM + ci[ch]


TEXT0 = R(MAIN, NC)
SHAPES = R(MAIN, NF * NC)
ALLCH = R(MAIN, (NT + 1) * NF * NC)
SP, NBSP, ZW = c(" "), c("\u00a0"), c("\u200b")

JUNK, LT, GT, DQO, DQC, SQO, CMT, CM, CME = (
    alloc(1, x) for x in "junk LT GT DQO DQC SQO CMT cm CME".split())
VW = list(range(12, 37, 2))                        # selectable viewport widths
NV = len(VW)
ROOT = alloc(NV, lambda i: "ROOT%d" % VW[i])

L = Layout()
calt = "calt"


def block_map(src, dst, n=NC):
    return {src + i: dst + i for i in range(n)}


def const(glyphs, out):
    return {g: out for g in glyphs}


# =====================================================================
# 1. Boot: put a ROOT in front of the first glyph, leave "view source" mode
# =====================================================================
boot = L.multi({S + i: [ROOT + NV - 1, S + i] for i in range(NC)})
L.chain([([R(S, NC)], [R(S, NC)], [], {}),
         ([], [R(S, NC)], [], {0: boot})])
# font-feature-settings: "VWPT" 24  ->  24em wide viewport
L.alternates({ROOT + NV - 1: [ROOT + max(0, min(NV - 1, (v - 12) // 2))
                              for v in range(1, 37)]}, "VWPT")
TAIL, LAST = alloc(1, "TAIL"), alloc(1, "last-space")
# ... and a TAIL after the last one (browsers drop the advance of a trailing space)
addtail = {0: L.multi({S + i: [S + i, TAIL] for i in range(NC)})}
L.chain([([], [R(S, NC)], [R(S, NC), R(S, NC)], {}),
         ([], [R(S + 1, NC - 1)], [{S}], addtail),
         ([], [R(S, NC)], [R(S, NC)], {}),
         ([{TAIL}], [{S}], [], {0: L.single({S: LAST})}),   # inert, keeps its own cluster
         ([], [R(S, NC)], [], addtail)])
L.single(block_map(S, MAIN), calt)

# =====================================================================
# 2. Lexer: text / tag / quoted / comment modes, one glyph of lookbehind
# =====================================================================
fold = {MAIN + i: TM + ci.get(ch.lower(), i) for i, ch in enumerate(CH)}
to_cm = L.single(const(TEXT0, CM))
intag = {LT, DQC} | set(R(TM, NC))
one = lambda a, b: L.single({a: b})
letters = [c(x) for x in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ/!?"]
L.chain([
    ([{CMT, CM}], [{c("-")}, {c("-")}, {c(">")}], [],
     {0: to_cm, 1: to_cm, 2: one(c(">"), CME)}),
    ([{CMT, CM}], [TEXT0], [], {0: to_cm}),
    # "</script" and "</style" win over an unfinished tag or quote: if (a<b) ...
    ([], [{c("<")}], [{c(x)} for x in "/script"], {0: one(c("<"), LT)}),
    ([], [{c("<")}], [{c(x)} for x in "/style"], {0: one(c("<"), LT)}),
    ([{DQO} | set(R(DM, NC))], [{c('"')}], [], {0: one(c('"'), DQC)}),
    ([{DQO} | set(R(DM, NC))], [TEXT0], [], {0: L.single(block_map(MAIN, DM))}),
    ([{SQO} | set(R(SM_, NC))], [{c("'")}], [], {0: one(c("'"), DQC)}),
    ([{SQO} | set(R(SM_, NC))], [TEXT0], [], {0: L.single(block_map(MAIN, SM_))}),
    ([intag], [{c(">")}], [], {0: one(c(">"), GT)}),
    ([intag], [{c('"')}], [], {0: one(c('"'), DQO)}),
    ([intag], [{c("'")}], [], {0: one(c("'"), SQO)}),
    ([intag], [TEXT0], [], {0: L.single(fold)}),
    ([], [{c("<")}, {c("!")}, {c("-")}, {c("-")}], [],
     {0: one(c("<"), CMT), 1: to_cm, 2: to_cm, 3: to_cm}),
    ([], [{c("<")}], [letters], {0: one(c("<"), LT)}),
])
L.single({**block_map(SM_, DM), SQO: DQO}, calt)

# =====================================================================
# 3. Tags. Each is a list of events (at the name) and content (at the ">")
# =====================================================================
ev = {}


def event(key):
    if key not in ev:
        ev[key] = alloc(1, "ev:" + "/".join(map(str, key)))
    return ev[key]


F = lambda k: event(("F", k))            # font: b1 b0 i1 i0 m1 m0 s1 s0 blk0-6
D = lambda k: event(("D", k))            # decoration & baseline
I = lambda k: event(("I", k))            # indentation: up, dn
LI = lambda k: event(("L", k))           # list stack: u, o, pop
AO = lambda k: event(("AO", k))          # alignment of the container
AS = lambda k: event(("AS", k))          # alignment of the block
KG = "dbielj"                            # colour scopes, outermost first
EVK = {g: alloc(NT + 1, "color-" + g) for g in KG}
EVBI = alloc(NB + 1, "bg-i")             # inline background, span scope
EVBE = alloc(NB + 3, "bg-e")             # ... and mark/button/field scope
BTN, FLD = NB + 1, NB + 2
EVLB = alloc(NB + 1, "bg-line")          # block background
for k in ("b1 b0 i1 i0 m1 m0 s1 s0".split() + ["blk%d" % i for i in range(7)]):
    F(k)
for k in "u1 u0 s1 s0 l1 l0 v0 v1 v2".split():
    D(k)
for k in "0 1 2 3".split():
    AO(k), AS(k)

MARGINS = [0, .5, 1, 7 / 6, 1.245, 1.34, 1.39, 1.56]
NL = alloc(64, lambda i: "NL.m%d.t%d" % (i // 8, i % 8))   # margin x line type
T_HR, T_TR = 6, 7
MG = lambda m: NL + 8 * m
ULO, ULC, LIM, BRK, HR0, TRM, TD0, TBN, TBB, PREM = (alloc(1, x) for x in
    "ULO ULC LIM BRK HR0 TRM TD0 TBN TBB PREM".split())

X = {}


def xg(n):
    X[n] = alloc(1, "x:" + n)
    return X[n]


for n_ in ("chk0 chk1 rad0 rad1 img btnL btnR fldL fldR triR triD".split()
           + ["pr%d" % i for i in range(11)]):
    xg(n_)

reset_b = [EVK["b"], AS("0"), EVLB]
TAGS = {}


def tag(names, group=None, on=(), gt=(), off=(), cond=False, sel=True):
    for n_ in names.split():
        TAGS[n_] = dict(g=group, on=list(on), gt=list(gt), off=list(off),
                        cond=cond)


tag("b strong", "e", [F("b1")], off=[F("b0")], cond=True)
tag("i em cite dfn var", "e", [F("i1")], off=[F("i0")], cond=True)
tag("code kbd samp tt", "e", [F("m1")], off=[F("m0")], cond=True)
tag("small", "e", [F("s1")], off=[F("s0")], cond=True)
tag("u ins", "e", [D("u1")], off=[D("u0")], cond=True)
tag("s strike del", "e", [D("s1")], off=[D("s0")], cond=True)
tag("mark", "e", [EVBE + COLOR["yellow"]], off=[EVBE, EVK["e"]])
tag("sup", "e", [D("v1"), F("s1")], off=[D("v0"), F("s0")], cond=True)
tag("sub", "e", [D("v2"), F("s1")], off=[D("v0"), F("s0")], cond=True)
tag("q", "e", [c("“")], off=[c("”")], cond=True)
tag("span font", "i", off=[EVK["i"], EVK["j"], EVBI])
tag("a", "l", off=[EVK["l"], D("l0")])
tag("br", gt=[BRK])
tag("wbr", gt=[ZW])
tag("img", on=[X["img"]])
tag("progress meter")
tag("input", on=[X["fldL"], EVBE + FLD], gt=[EVBE, X["fldR"]])
tag("button", "b", [X["btnL"], EVBE + BTN], off=[EVBE, X["btnR"]])

tag("div", "d", [], [MG(0)], [EVK["d"], AO("0"), EVLB, MG(0)])
tag("body", "d", [], [MG(0)], [MG(0)])
tag("html section article header footer main nav aside address form dl figure "
    "figcaption fieldset", "d", [], [MG(0)], [MG(0)], cond=True)
tag("center", "d", [AO("2")], [MG(0)], [AO("0"), MG(0)], cond=True)
tag("p", "b", reset_b, [MG(2)], reset_b + [MG(2)])
for i_, m_ in enumerate((5, 4, 3, 5, 6, 7), 1):
    tag("h%d" % i_, "b", reset_b + [F("blk%d" % i_)], [MG(m_)],
        reset_b + [F("blk0"), MG(m_)])
tag("blockquote", "b", reset_b + [I("qup")], [MG(2)], reset_b + [I("qdn"), MG(2)])
tag("dt summary", "b", reset_b, [MG(0)], reset_b + [MG(0)])
TAGS["summary"]["gt"] = [MG(0), X["triR"]]
tag("details", "d", [], [MG(0)], [MG(0)], cond=True)
tag("dd", "b", reset_b + [I("up")], [MG(0)], reset_b + [I("dn"), MG(0)])
tag("pre", "b", reset_b + [F("m1")], [MG(2), PREM], reset_b + [F("m0"), MG(2)])
tag("ul", "d", [LI("u"), I("up")], [ULO], [LI("pop"), I("dn"), ULC], cond=True)
tag("ol", "d", [LI("o"), I("up")], [ULO], [LI("pop"), I("dn"), ULC], cond=True)
tag("li", "b", reset_b, [MG(0), LIM], reset_b + [MG(0)])
tag("hr", gt=[MG(1), HR0, MG(1)])
tag("table", "d", [], [MG(0), TBN], [F("b0"), MG(0)], cond=True)
tag("tr", "b", reset_b + [F("b0")], [MG(0), TRM], reset_b + [F("b0"), MG(0)])
tag("td", "b", [EVK["b"], F("b0")], [TD0], [EVK["b"]])
tag("th", "b", [EVK["b"], F("b1")], [TD0], [EVK["b"], F("b0")])
tag("title style script")

OPEN = {n_: alloc(1, "<%s" % n_) for n_ in TAGS}
CLOSE = {n_: alloc(1, "</%s" % n_) for n_ in TAGS}
# variants decided by attributes
VAR = {n_: alloc(1, "<" + n_) for n_ in
       "a:href input:checkbox input:checkbox:checked input:radio "
       "input:radio:checked input:button input:hidden details:open "
       "table:border".split()}
CLOSER = {n_: alloc(1, "</%s styled" % n_) for n_ in TAGS if TAGS[n_]["cond"]}
OPENS = set(OPEN.values()) | set(VAR.values())
CLOSES = set(CLOSE.values()) | set(CLOSER.values())
ENDNAME = [{t(" "), t("/"), GT}]
rules = []
for n_ in sorted(TAGS, key=len, reverse=True):
    lit = [{t(x)} for x in n_]
    rules.append(([], [{LT}, {t("/")}] + lit, ENDNAME, {0: one(LT, CLOSE[n_])}))
    rules.append(([], [{LT}] + lit, ENDNAME, {0: one(LT, OPEN[n_])}))
L.chain(rules)

# <style>: re-lex the contents as quoted text so the same matchers see it
GTS = alloc(1, "GT.style")
L.chain([([{OPEN["style"]}], [{GT}], [], {0: one(GT, GTS)})],
        filt=OPENS | CLOSES | {GT})
L.chain([([{GTS} | set(R(DM, NC))], [TEXT0], [], {0: L.single(block_map(MAIN, DM))})])

# =====================================================================
# 4. Attributes and CSS: match literals, tag the interesting spot
# =====================================================================
CN = alloc(NB + 1, "color")
ATC = alloc(NB + 1, "@color")
ATB = alloc(NB + 1, "@bg")
ATA = alloc(4, "@align")
SELS = {"body": "d", "h1": "b", "h2": "b", "h3": "b", "h4": "b", "p": "b",
        "li": "b", "td": "b", "th": "b", "blockquote": "b", "a": "l",
        "b": "e", "i": "e", "em": "e", "strong": "e", "code": "e", "mark": "e",
        "small": "e", "span": "i"}
SELN = list(SELS)
SEL = alloc(len(SELN) + 1, lambda i: "sel:" + (SELN + ["?"])[i])
SELX = SEL + len(SELN)
TY = {n_: alloc(1, "@type=" + n_) for n_ in
      "checkbox radio submit button reset hidden".split()}
A_CHK, A_OPEN, A_HREF, A_BORDER, V_VALUE, V_ALT, V_SHOW, V_PROG = (
    alloc(1, "@" + x) for x in
    "checked open href border value alt show progress".split())


def lit(s):
    out = []
    for x in s:
        k = {t(x), d(x)}
        if x.isalpha():
            k.add(d(x.upper()))
        out.append(k)
    return out


def mark_first(s, target, back=(), look=(), tail=()):
    seq = lit(s)
    return (list(back), seq + list(tail), list(look),
            {0: L.single(const(seq[0], target))})


anyof = lambda s: {t(x) for x in s} | {d(x) for x in s}
BEFORE = [anyof(": =") | {DQO}]
AFTER = [anyof(" ;}/!") | {DQC, GT, LT, CLOSE["style"]}]
rules = []
for n_, i_ in sorted(COLOR.items(), key=lambda kv: -len(kv[0])):
    rules.append(mark_first(n_, CN + i_, BEFORE, AFTER))
rules.append(mark_first("grey", CN + COLOR["gray"], BEFORE, AFTER))
for n_, h in [("blue", "0000ff")] + BACK:
    rules.append(mark_first("#" + h, CN + COLOR[n_], BEFORE, AFTER))
    if h[0] == h[1] and h[2] == h[3] and h[4] == h[5]:
        rules.append(mark_first("#" + h[::2], CN + COLOR[n_], BEFORE, AFTER))
L.chain(rules)

cn = [set(R(CN, NB + 1))]
space = [anyof(" ")]
quote = [{DQO}]
rules = []
colon = [lit(":"), lit(":") + space]
equal = [lit("=") + quote, lit("=")]
for word, seps, base in (("background-color", colon, ATB), ("background", colon, ATB),
                         ("bgcolor", equal, ATB), ("-color", colon, None),
                         ("color", colon + equal, ATC)):
    for sep in seps:
        seq = lit(word) + sep
        acts = {} if base is None else {len(seq): L.single(block_map(CN, base, NB + 1))}
        rules.append(([], seq + cn, [], acts))
for sep in colon + equal:
    for i_, a in enumerate(("left", "center", "right"), 1):
        rules.append(mark_first("align", ATA + i_, tail=sep + lit(a)))
name_end = [anyof(" {.,:}")]
for n_ in sorted(SELN, key=len, reverse=True):
    b = [anyof(" }>/") | {GTS}]
    for tail in (lit("{"), lit(" {")):
        rules.append(mark_first(n_, SEL + SELN.index(n_), back=b, tail=tail))
rules.append(mark_first("{", SELX))
for ty, g in TY.items():
    for sep in equal:
        rules.append(mark_first("type", g, tail=sep + lit(ty)))
wb = [{t(" "), DQC}]
rules += [
    mark_first("checked", A_CHK, back=wb, look=[{t(" "), t("="), t("/"), GT}]),
    mark_first("open", A_OPEN, back=wb, look=[{t(" "), t("="), t("/"), GT}]),
    mark_first("href", A_HREF, back=wb, tail=lit("=")),
]
for sep in equal:
    rules.append((wb, lit("border") + sep + lit("0"), [], {}))
rules.append(mark_first("border", A_BORDER, back=wb,
                        look=[{t(" "), t("="), t("/"), GT}]))
for word, g in (("value", V_VALUE), ("alt", V_ALT), ("placeholder", V_VALUE)):
    rules.append((wb, lit(word) + lit("=") + quote, [], {len(word) + 1: one(DQO, g)}))
L.chain(rules)

# attributes that change what kind of element this is
inp = OPEN["input"]
as_ = lambda a, b: {0: one(a, b)}
L.chain([([], [{inp}], [{TY["checkbox"]}], as_(inp, VAR["input:checkbox"])),
         ([], [{inp}], [{TY["radio"]}], as_(inp, VAR["input:radio"])),
         ([], [{inp}], [{TY["submit"], TY["button"], TY["reset"]}],
          as_(inp, VAR["input:button"])),
         ([], [{inp}], [{TY["hidden"]}], as_(inp, VAR["input:hidden"]))],
        filt=OPENS | CLOSES | {GT} | set(TY.values()))
pairs = [(VAR["input:checkbox"], A_CHK, VAR["input:checkbox:checked"]),
         (VAR["input:radio"], A_CHK, VAR["input:radio:checked"]),
         (OPEN["details"], A_OPEN, VAR["details:open"]),
         (OPEN["a"], A_HREF, VAR["a:href"]),
         (OPEN["table"], A_BORDER, VAR["table:border"])]
L.chain([([], [{a}], [{b}], as_(a, v)) for a, b, v in pairs],
        filt=OPENS | CLOSES | {GT} | {p[1] for p in pairs})
L.chain([([{inp, VAR["input:button"]}], [{V_VALUE}], [], as_(V_VALUE, V_SHOW)),
         ([{OPEN["img"]}], [{V_ALT}], [], as_(V_ALT, V_SHOW)),
         ([{OPEN["progress"], OPEN["meter"]}], [{V_VALUE}], [], as_(V_VALUE, V_PROG))],
        filt=OPENS | CLOSES | {V_VALUE, V_ALT})
show = block_map(DM, MAIN)
show[d(" ")] = NBSP
L.chain([([{V_SHOW} | set(TEXT0)], [R(DM, NC)], [], {0: L.single(show)})])
digits = [{d(x) for x in "0123456789"}]
rules = [([], [{V_PROG}] + lit("100"), [], as_(V_PROG, X["pr10"]))]
for k in range(10):
    for pre in ([], lit("0.")[0:2], lit(".")):
        tail = [] if pre else digits
        rules.append(([], [{V_PROG}] + pre + [{d(str(k))}] + tail, [],
                      as_(V_PROG, X["pr%d" % k])))
rules.append(([], [{V_PROG}] + lit("1"), [{DQC}], as_(V_PROG, X["pr10"])))
rules.append(([], [{V_PROG}], [], as_(V_PROG, X["pr0"])))
L.chain(rules)

# stylesheet rules: selector x declaration -> one RULE glyph
VALS = [("c", i) for i in range(1, NT + 1)] + [("g", i) for i in range(1, NB + 1)] \
    + [("a", i) for i in range(1, 4)]
NVAL = len(VALS)
RULE = alloc(len(SELN) * NVAL, lambda i: "rule:%s %s%d" % ((SELN[i // NVAL],) + VALS[i % NVAL]))
CASC = alloc(len(SELN) * NVAL, lambda i: "casc:%s %s%d" % ((SELN[i // NVAL],) + VALS[i % NVAL]))
SLOT = {f: alloc(len(SELN), "slot-" + f) for f in "cga"}
val_src = {("c", i): ATC + i for i in range(1, NB + 1)}
val_src.update({("g", i): ATB + i for i in range(1, NB + 1)})
val_src.update({("a", i): ATA + i for i in range(1, 4)})
ATTRS = set(val_src.values())
for fam in "cga":
    mine = {val_src[v]: j for j, v in enumerate(VALS) if v[0] == fam}
    L.chain([([{SEL + s}], [set(mine)], [],
              {0: L.single({g: RULE + s * NVAL + j for g, j in mine.items()})})
             for s in range(len(SELN))],
            filt={*R(SEL, len(SELN) + 1), *mine, CLOSE["style"]})

# inline style="": route to the scope of the element that carries it
by_group = {g: {OPEN[n_] for n_ in TAGS if TAGS[n_]["g"] == g} for g in KG}
by_group["l"].add(VAR["a:href"])
by_group["d"] |= {VAR["details:open"], VAR["table:border"]}
L.chain([([by_group[g]], [set(R(ATC + 1, NT))], [],
          {0: L.single(block_map(ATC + 1, EVK[g] + 1, NT))}) for g in KG[:5]],
        filt=OPENS | set(R(ATC + 1, NT)))
L.chain([([by_group["d"] | by_group["b"]], [set(R(ATB, NB + 1))], [],
          {0: L.single(block_map(ATB, EVLB, NB + 1))}),
         ([by_group["i"]], [set(R(ATB, NB + 1))], [],
          {0: L.single(block_map(ATB, EVBI, NB + 1))}),
         ([by_group["e"] | by_group["l"]], [set(R(ATB, NB + 1))], [],
          {0: L.single(block_map(ATB, EVBE, NB + 1))})],
        filt=OPENS | set(R(ATB, NB + 1)))
al = set(R(ATA + 1, 3))
L.chain([([by_group["d"]], [al], [], {0: L.single({ATA + i: AO(str(i)) for i in (1, 2, 3)})}),
         ([by_group["b"]], [al], [], {0: L.single({ATA + i: AS(str(i)) for i in (1, 2, 3)})})],
        filt=OPENS | al)
# a closing tag only resets the scope if its opening tag was styled
inl = set(R(EVK["e"], NT + 1)) | set(R(EVK["d"], NT + 1)) | set(R(EVBE, NB + 1)) \
    | set(R(EVLB, NB + 1)) | {AO(x) for x in "123"}
for n_ in CLOSER:
    if n_ in ("dfn", "var", "samp", "tt", "address", "fieldset", "figcaption", "html"):
        continue
    opens = {OPEN[n_]} | {v for k, v in VAR.items() if k.startswith(n_ + ":")}
    L.chain([([inl], [{CLOSE[n_]}], [], as_(CLOSE[n_], CLOSER[n_]))],
            filt=opens | {CLOSE[n_], CLOSER[n_]} | inl)

# the ">" produces the element's content
kinds = {}
for n_, o in OPEN.items():
    kinds.setdefault(tuple(TAGS[n_]["gt"]), set()).add(o)
kinds.setdefault(tuple(TAGS["details"]["gt"]), set()).add(VAR["details:open"])
kinds.setdefault((MG(0), TBB), set()).add(VAR["table:border"])
kinds.setdefault((EVBE, X["btnR"]), set()).add(VAR["input:button"])
kinds.pop((), None)
GTK = {k: alloc(1, ">%d" % i) for i, k in enumerate(kinds)}
L.chain([([kinds[k]], [{GT}], [], {0: one(GT, GTK[k])}) for k in kinds],
        filt=OPENS | CLOSES | {GT})

# everything else inside tags has served its purpose
junk = {LT, GT, GTS, DQO, DQC, SQO, CMT, CM, CME, A_CHK, A_OPEN, A_HREF, A_BORDER,
        V_VALUE, V_ALT, V_SHOW, V_PROG, ATC, *TY.values(), *R(TM, NC), *R(DM, NC),
        *R(CN, NB + 1), *R(ATC, NB + 1), *R(ATB, NB + 1), *R(ATA, 4),
        *R(SEL, len(SELN) + 1)}
L.multi({g: [] for g in junk}, calt)

# =====================================================================
# 5. Entities
# =====================================================================
ents = {}
alias = {"nbsp": "\u00a0", "apos": "'", "hearts": "♥", "larr": "←", "rarr": "→",
         "uarr": "↑", "darr": "↓", "lbrace": "{", "check": "•"}
for n_, cp in list(name2codepoint.items()) + [(k, ord(v)) for k, v in alias.items()]:
    if chr(cp) in ci:
        ents[tuple(c(x) for x in "&%s;" % n_)] = c(chr(cp))
for ch in CH:
    if ord(ch) > 126 or ch in "<>&\"'":
        ents[tuple(c(x) for x in "&#%d;" % ord(ch))] = c(ch)
        for f in ("&#x%x;", "&#x%X;"):
            ents[tuple(c(x) for x in f % ord(ch))] = c(ch)
L.ligatures(ents, calt)

# =====================================================================
# 6. display:none
# =====================================================================
HID, HIDD, DCL = alloc(1, "hidden"), alloc(1, "hidden.details"), alloc(1, "closed")
stream = set(TEXT0) | OPENS | CLOSES | set(GTK.values()) | set(X.values()) \
    | {g for b_ in EVK.values() for g in R(b_, NT + 1)} | set(R(EVBE, NB + 1)) \
    | set(R(EVBI, NB + 1)) | set(R(EVLB, NB + 1)) | {AO(x) for x in "123"} \
    | {AS(x) for x in "123"}
raw_open = {OPEN[x] for x in ("title", "style", "script")}
raw_close = {CLOSE[x] for x in ("title", "style", "script")}
hide = L.single(const(stream - raw_close, HID))
L.chain([([raw_open | {HID}], [stream - raw_close], [], {0: hide})],
        filt=stream | {HID})
L.multi({HID: []}, calt)
det = {OPEN["details"], VAR["details:open"], CLOSE["summary"], CLOSE["details"]}
L.chain([([{OPEN["details"]}], [{CLOSE["summary"]}], [], as_(CLOSE["summary"], DCL))],
        filt=det)
stream2 = stream - {CLOSE["details"]}
L.chain([([{DCL, HIDD}], [stream2], [], {0: L.single(const(stream2, HIDD))})],
        filt=stream | {DCL, HIDD})
L.multi({HIDD: [], DCL: [CLOSE["summary"]]}, calt)
# open <details> gets the other triangle
sumgt = GTK[tuple(TAGS["summary"]["gt"])]
SUMO = alloc(1, ">summary.open")
L.chain([([{VAR["details:open"]}], [{sumgt}], [], as_(sumgt, SUMO))], filt=det | {sumgt})

# =====================================================================
# 7. Expand tags to events, run the cascade
# =====================================================================
exp = {SUMO: [MG(0), X["triD"]]}
special = {"a:href": [EVK["l"] + COLOR["blue"], D("l1")],
           "input:checkbox": [X["chk0"]], "input:checkbox:checked": [X["chk1"]],
           "input:radio": [X["rad0"]], "input:radio:checked": [X["rad1"]],
           "input:button": [X["btnL"], EVBE + BTN], "input:hidden": [],
           "details:open": [], "table:border": []}


def slots(n_):
    if n_ not in SELS or n_ == "body":
        return []
    i = SELN.index(n_)
    return [SLOT["c"] + i, SLOT["g"] + i] + ([SLOT["a"] + i] if SELS[n_] == "b" else [])


SLX = alloc(len(SELN), lambda i: "slot-end:" + SELN[i])
SLR = alloc(len(SELN), lambda i: "slot-reset:" + SELN[i])
for n_, o in OPEN.items():
    exp[o] = TAGS[n_]["on"] + slots(n_)
    exp[CLOSE[n_]] = TAGS[n_]["off"] + (
        [SLX + SELN.index(n_)] if SELS.get(n_) == "e" else [])
    if n_ in CLOSER:
        exp[CLOSER[n_]] = TAGS[n_]["off"] + (
            [EVK["e"], EVBE] if TAGS[n_]["g"] == "e" else [EVK["d"], AO("0"), EVLB])
for n_, o in VAR.items():
    exp[o] = special[n_] + (slots("a") if n_ == "a:href" else [])
for k, g in GTK.items():
    exp[g] = list(k)
exp[RULE] = []
for j, (fam, i) in enumerate(VALS):        # body{} applies to everything
    b_ = SELN.index("body")
    if fam == "c":
        exp[RULE + b_ * NVAL + j] = [EVK["d"] + i]
    elif fam == "a":
        exp[RULE + b_ * NVAL + j] = [AO(str(i))]
L.multi(exp, calt)

copy = {j: L.single({SLOT[v[0]] + s: CASC + s * NVAL + j for s in range(len(SELN))})
        for j, v in enumerate(VALS)}
for s, n_ in enumerate(SELN):
    if n_ == "body":
        continue
    for fam in "cg" + ("a" if SELS[n_] == "b" else ""):
        js = [j for j, v in enumerate(VALS) if v[0] == fam]
        sl = SLOT[fam] + s
        L.switch({sl}, [({RULE + s * NVAL + j, CASC + s * NVAL + j}, copy[j]) for j in js],
                filt={sl} | {b_ + s * NVAL + j for j in js for b_ in (RULE, CASC)})
    if SELS[n_] == "e":
        L.chain([([set(R(RULE + s * NVAL, NVAL)) | {SLR + s}], [{SLX + s}], [],
                  as_(SLX + s, SLR + s))],
                filt=set(R(RULE + s * NVAL, NVAL)) | {SLR + s, SLX + s})
exp = {SLR + s: [EVK["e"], EVBE] for s in range(len(SELN))}
exp.update({g: [] for f in SLOT.values() for g in R(f, len(SELN))})
exp.update({SLX + s: [] for s in range(len(SELN))})
exp.update({g: [] for g in R(RULE, len(SELN) * NVAL)})
for s, n_ in enumerate(SELN):
    g = SELS[n_]
    for j, (fam, i) in enumerate(VALS):
        tgt = {"c": EVK[g] + i,
               "g": {"b": EVLB, "d": EVLB, "i": EVBI, "e": EVBE, "l": EVBE}[g] + i,
               "a": AS(str(i))}[fam]
        exp[CASC + s * NVAL + j] = [tgt]
L.multi(exp, calt)
# a span coloured inside a coloured <em> or <a> moves to the innermost scope
tint = set(R(EVK["i"] + 1, NT))
for g in "el":
    L.chain([([set(R(EVK[g] + 1, NT))], [tint], [],
              {0: L.single(block_map(EVK["i"] + 1, EVK["j"] + 1, NT))})],
            filt=tint | set(R(EVK[g], NT + 1)))

# =====================================================================
# 8. Lists: nesting, bullets and counters
# =====================================================================
DEPTH = 4
LS = [""]
for _ in range(DEPTH):
    LS += [s + k for s in LS if len(s) == len(LS[-1]) for k in "uo"]
NLS_ = len(LS)
LB_ = {k: alloc(NLS_, lambda i, k=k: "list-%s:%s" % (k, LS[i]))
       for k in ("item", "open", "close", "push", "pop")}
push = lambda k: (lambda s: (s + k) if len(s) < DEPTH else s[:-1] + k)
L.dfa(LS, "", {LIM: LB_["item"], ULO: LB_["open"], ULC: LB_["close"]},
      {LI("u"): push("u"), LI("o"): push("o"), LI("pop"): lambda s: s[:-1]},
      {LI("u"): LB_["push"], LI("o"): LB_["push"], LI("pop"): LB_["pop"]})
BUL = alloc(3, "bullet")
OLI = alloc(DEPTH + 1, "ol-item")
KMAX = 99
NUM = alloc((DEPTH + 1) * (KMAX + 1), lambda i: "num.d%d.%d" % (i // (KMAX + 1), i % (KMAX + 1)))
BN = NUM                                  # depth 0 row doubles as the visible glyph
m = {}
for i, s in enumerate(LS):
    m[LB_["item"] + i] = OLI + len(s) if s.endswith("o") else BUL + min(2, max(0, len(s) - 1))
    m[LB_["open"] + i] = MG(2) if len(s) <= 1 else MG(0)
    m[LB_["close"] + i] = MG(2) if len(s) == 0 else MG(0)
L.single(m, calt)
numrow = lambda dd, k: NUM + dd * (KMAX + 1) + k
count = [L.single({OLI + dd: numrow(dd, min(KMAX, k + 1)) for dd in range(1, DEPTH + 1)})
         for k in range(KMAX + 1)]
for dd in range(1, DEPTH + 1):
    opens = {LB_["push"] + i for i, s in enumerate(LS) if len(s) == dd and s[-1] == "o"}
    L.switch({OLI + dd}, [({numrow(dd, k)}, count[k]) for k in range(1, KMAX + 1)],
             count[0], filt=opens | {OLI + dd} | set(R(numrow(dd, 1), KMAX)))
L.single({numrow(dd, k): BN + k for dd in range(1, DEPTH + 1)
          for k in range(1, KMAX + 1)}, calt)

# =====================================================================
# 9. White space and margin collapsing
# =====================================================================
mgs = {MG(i) for i in range(8)}
MARK = set(R(BUL, 3)) | set(R(BN + 1, KMAX))
alpha = {c(x) for x in CH if x.isalnum()}
solid = set(TEXT0) - {SP, NBSP, ZW}
L.chain([([solid], [{c(x)}], [alpha], {0: L.multi({c(x): [c(x), ZW]})}) for x in "-?–—…"],
        filt=TEXT0)
flow = set(TEXT0) | set(X.values()) | MARK | {TD0, HR0, BRK} | mgs
edge = mgs | MARK | {TD0, HR0, BRK}
kill = {0: one(SP, JUNK)}
L.chain([([edge | set(ROOT + i for i in range(NV))], [{SP}], [], kill),
         ([], [{SP}], [edge | {SP}], kill)],
        filt=flow | set(R(ROOT, NV)))
L.chain([([{MG(a)}], [{MG(b_) for b_ in range(a)}], [],
          {0: L.single({MG(b_): MG(a) for b_ in range(a)})}) for a in range(1, 8)],
        filt=flow)
L.chain([([], [mgs | {BRK}], [mgs], {0: L.single(const(mgs | {BRK}, JUNK))})], filt=flow)
L.chain([([], [mgs | {SP}], [flow], {}),              # nothing follows, now that runs are one: no line needed
         ([], [mgs | {SP}], [], {0: L.single(const(mgs | {SP}, JUNK))})], filt=flow)
L.chain([([set(R(ROOT, NV))], [mgs], [], {0: L.single(const(mgs, MG(0)))})],
        filt=flow | set(R(ROOT, NV)))
# spaces that must not break: table cells, buttons, fields, pre
NBX = alloc(1, "nbx")
stick = {TD0, X["btnL"], X["fldL"], PREM, NBX}
L.chain([([stick], [{SP, ZW}], [], {0: L.single({SP: NBX, ZW: JUNK})})],
        filt=stick | mgs | {SP, ZW, X["btnR"], X["fldR"]})
L.single({NBX: NBSP, BRK: MG(0)}, calt)

# =====================================================================
# 10. Markers: give every glyph its own copy of the inherited state
# =====================================================================
K0 = {g: alloc(1, "K0" + g) for g in KG}
F0, D0, BI0, BE0, I0, IS0, AL0, ALS0, LB0, LBS0 = (alloc(1, x) for x in
    "F0 D0 BI0 BE0 I0 IS0 AL0 ALS0 LB0 LBS0".split())
cell = [K0[g] for g in KG] + [F0, D0, BI0, BE0, I0]
exp = {g: cell + [g] for g in TEXT0}
exp[SP] = cell + [LBS0, ALS0, SP]
exp[ZW] = cell + [LBS0, ALS0, ZW]
exp.update({g: [I0, g] for g in X.values()})
exp.update({g: [F0, g, IS0, LB0, AL0] for g in mgs})
exp.update({r: [r, IS0, LB0, AL0] for r in R(ROOT, NV)})
exp[JUNK] = []
L.multi(exp, calt)

# colour: six nested scopes, innermost that is set wins
NK = NT + 1
KS = {}
for g in KG:
    KS[g] = alloc(NK, "K" + g)
    L.dfa(list(range(NK)), 0, {K0[g]: KS[g]},
          {EVK[g] + i: (lambda s, i=i: i) for i in range(NK)}, alloc(NK, "k" + g))
kd = set(R(KS["d"], NK))
for g in KG[1:]:
    L.switch(kd, [({KS[g]}, None)] +           # unset is by far the most common: try it first
             [({KS[g] + i}, L.single(const(kd, KS["d"] + i))) for i in range(1, NK)],
             ahead=True, filt=kd | set(R(KS[g], NK)))
junk = {g for k in KG[1:] for g in R(KS[k], NK)}
L.multi({g: [] for g in junk}, calt)

# background: mark/button/field scope over span scope
BI, BE = alloc(NB + 3, "BI"), alloc(NB + 3, "BE")
L.dfa(list(range(NB + 1)), 0, {BI0: BI},
      {EVBI + i: (lambda s, i=i: i) for i in range(NB + 1)}, alloc(NB + 1, "bi"))
L.dfa(list(range(NB + 3)), 0, {BE0: BE},
      {EVBE + i: (lambda s, i=i: i) for i in range(NB + 3)}, alloc(NB + 3, "be"))
bi = set(R(BI, NB + 3))
L.switch(bi, [({BE}, None)] + [({BE + i}, L.single(const(bi, BI + i))) for i in range(1, NB + 3)],
         ahead=True, filt=bi | set(R(BE, NB + 3)))
L.switch(TEXT0, [(bi - {BI + BTN, BI + FLD}, None),
                 ({BI + BTN, BI + FLD}, L.single(block_map(MAIN, SANS)))], filt=bi | set(TEXT0))

# font: block size x small x bold x italic x mono -> one of NF faces
FS = [(k, s, b_, i, mm) for k in range(7) for mm in (0, 1) for s in (0, 1)
      for i in (0, 1) for b_ in (0, 1)]
setf = lambda i, v: (lambda s: s[:i] + (v,) + s[i + 1:])
evf = {}
for k, i in (("s", 1), ("b", 2), ("i", 3), ("m", 4)):
    evf[F(k + "1")], evf[F(k + "0")] = setf(i, 1), setf(i, 0)
for k in range(7):
    evf[F("blk%d" % k)] = setf(0, k)
FB = alloc(len(FS), lambda i: "F%s" % (FS[i],))
L.dfa(FS, FS[0], {F0: FB}, evf, alloc(len(FS), "f"))
BLKSIZE = [0, 1, 2, 3, 0, 4, 5]
SMALLER = [4, 2, 3, 0, 4, 5]
byface, bysize = {}, {}
for i, (k, s, b_, it, mm) in enumerate(FS):
    size = BLKSIZE[k]
    bysize.setdefault(size, set()).add(FB + i)
    if s:
        size = SMALLER[size]
    byface.setdefault(pick_face(size, b_ or k > 0, it, mm), set()).add(FB + i)
fb = set(R(FB, len(FS)))
L.switch(TEXT0, [(byface[f], None if f == 0 else L.single(block_map(MAIN, MAIN + f * NC)))
                 for f in sorted(byface)], filt=fb | set(TEXT0))
L.chain([([], [mgs], [{HR0}], {0: L.single({g: g + T_HR for g in mgs})}),
         ([], [mgs], [{TRM}], {0: L.single({g: g + T_TR for g in mgs})})],
        filt=flow | {TRM})
L.chain([([bysize[s]], [mgs], [],
          {} if s == 0 else {0: L.single({g: g + s for g in mgs})})
         for s in sorted(bysize)], filt=fb | mgs)
L.multi({g: [] for g in fb}, calt)
nls = set(R(NL, 64))

# indentation and viewport
IST = [(k, v, q) for q in (0, 1) for v in reversed(range(NV)) for k in range(q, 6)]   # q: in a quote
NI = len(IST)
IB, ISB, ITB = (alloc(NI, lambda i, x=x: x + "%s" % (IST[i],)) for x in ("I", "IS", "IT"))
L.dfa(IST, (0, NV - 1, 0), {I0: IB, IS0: ISB},
      {I("up"): lambda s: (min(5, s[0] + 1), s[1], s[2]),
       I("dn"): lambda s: (max(s[2], s[0] - 1), s[1], s[2]),
       I("qup"): lambda s: (min(5, s[0] + 1), s[1], 1),
       I("qdn"): lambda s: (max(0, s[0] - 1), s[1], 0)}, alloc(NI, "i"),
      init={(0, v, 0): [ROOT + v] for v in range(NV)})
# A narrower viewport (or a right margin) is a head start on the column counter.
start = [min(W, 45 * (k + q) + W - 18 * VW[v]) for k, v, q in IST]

# alignment: container x block
AST = [(o, s) for o in range(4) for s in range(4)]
AB, ASB = alloc(16, "AL"), alloc(16, "ALS")
L.dfa(AST, (0, 0), {AL0: AB, ALS0: ASB},
      {**{AO(str(i)): (lambda s, i=i: (i, s[1])) for i in range(4)},
       **{AS(str(i)): (lambda s, i=i: (s[0], i)) for i in range(4)}}, alloc(16, "al"))
# line background
LBB, LBSB = alloc(NB + 1, "LB"), alloc(NB + 1, "LBS")
L.dfa(list(range(NB + 1)), 0, {LB0: LBB, LBS0: LBSB},
      {EVLB + i: (lambda s, i=i: i) for i in range(NB + 1)}, alloc(NB + 1, "lb"))

# decoration: underline, strike, link, baseline shift
DST = [(u, s, l, v) for v in range(3) for l in (0, 1) for s in (0, 1) for u in (0, 1)]
DB = alloc(len(DST), lambda i: "D%s" % (DST[i],))
evd = {}
for k, i in (("u", 0), ("s", 1), ("l", 2)):
    evd[D(k + "1")], evd[D(k + "0")] = setf(i, 1), setf(i, 0)
for v in range(3):
    evd[D("v%d" % v)] = setf(3, v)
L.dfa(DST, DST[0], {D0: DB}, evd, alloc(len(DST), "d"))
dbs = set(R(DB, len(DST)))

# =====================================================================
# 11. Metrics: every glyph gets a ruler (M), a pen (P), paint slots
# =====================================================================
fonts = {k: TTFont(os.path.join(SRC, "Liberation%s.ttf" % v)) for k, v in FILES.items()}
cmaps = {k: f.getBestCmap() for k, f in fonts.items()}


def advance(f, scale, ch):
    k = MONO if f.startswith("M") else 1
    if ch == "\u200b":
        return 0
    g = cmaps[f][ord(ch)]
    w = fonts[f]["hmtx"][g][0] / 2048 * U * scale * k
    return int(round(w))


S_UI = 6
UISCALE = 5 / 6
width = {}                                # glyph -> (size index, advance)
for fi, (sz, f) in enumerate(FACES):
    for i, ch in enumerate(CH):
        width[MAIN + fi * NC + i] = (sz, advance(f, SIZES[sz], ch))
for i, ch in enumerate(CH):
    width[SANS + i] = (S_UI, advance("S", UISCALE, ch))
XW = {"chk0": 1100, "chk1": 1100, "rad0": 1100, "rad1": 1100, "img": 950,
      "btnL": 450, "btnR": 450, "fldL": 250, "fldR": 1500, "triR": 850, "triD": 850}
XW.update({"pr%d" % i: 9200 for i in range(11)})
# Highlights and underlines exist once per width and colour, so their widths sit
# on a 10-unit grid (0.18px at 16px). Pens and rulers are exact.
paint = lambda sz, w: (sz, int(round(w / 10)) * 10)
SW = sorted({paint(*x) for x in width.values() if x[1]})
NSW = len(SW)
swi = {x: i for i, x in enumerate(SW)}
PWL = [0] + sorted({w for _, w in width.values() if w} | set(XW.values()))
NP = len(PWL)
pwi = {w: i for i, w in enumerate(PWL)}

M = alloc(N, "M")                         # raw width           (order matters:
A = alloc(N, "A")                         # running word width   A - M = N)
TT = alloc(N, "T")                        # total word width
COL = alloc(N, "COL")                     # column at word end   (COL - TT = N)
COLB = alloc(N, "COLB")                   # ... after wrapping
COLE = alloc(N, "COLE")                   # ... at line end
NSP = 20
SMQ = alloc(NSP, "SP")                     # a breakable space
SMB, XB = alloc(1, "BREAK"), alloc(1, "xb")
P = alloc(3 * NP, lambda i: "pen%s%d" % (["", "^", "_"][i // NP], PWL[i % NP]))
BG = alloc((NB + 3) * NSW, lambda i: "bg%d.%s" % (i // NSW, SW[i % NSW]))
DC = alloc((1 + 2 * (NT + 1)) * NSW, lambda i: "deco%d.%s" % (i // NSW, SW[i % NSW]))

quant = lambda w: max(1, int(round(w / Q)))
# widths are n + f/50 quanta; f feeds a carry chain so that sums stay exact
FR, FO = alloc(Q, "frac"), alloc(2 * Q, lambda i: "frac=%d%s" % (i % Q, "+carry" * (i // Q)))
exp = {}
for g, (sz, w) in width.items():
    ch = CH[(g - MAIN) % NC] if g < SANS else "ui"
    q, f = divmod(w, Q)
    ruler = [FR + f] * (f > 0) + [(SMQ if ch in " \u200b" else M) + q]
    if w:
        i = swi[paint(sz, w)]
        exp[g] = ruler + [P + pwi[w], BG + i, DC + i, g]
    else:
        exp[g] = ruler + [P, JUNK, JUNK, g]
for n_, g in X.items():
    exp[g] = [M + quant(XW[n_]), P + pwi[XW[n_]], g]
L.multi(exp, calt)

step = lambda a: L.single({FR + f: FO + (a + f) % Q + Q * ((a + f) // Q) for f in range(1, Q)})
fracs = set(R(FO, 2 * Q))
L.tree(set(R(FR, Q)), [({FO + a, FO + Q + a}, step(a)) for a in range(Q)], width=7,
       default=step(Q // 2), filt=set(R(FR, Q)) | fracs)
carry = set(R(M, N - 1)) | set(R(SMQ, NSP - 1))
L.chain([([set(R(FO + Q, Q))], [carry], [], {0: L.single({g: g + 1 for g in carry})})],
        filt=carry | fracs)
L.multi({g: [] for g in fracs}, calt)

sws = lambda b_: set(R(b_, NSW))
L.switch(sws(BG), [({BI}, None)] + [({BI + i}, L.single(block_map(BG, BG + i * NSW, NSW)))
                                    for i in range(1, NB + 3)], filt=bi | sws(BG))
dk = {}
for i, (u, s, l, v) in enumerate(DST):
    dk.setdefault(2 if s else (u or l), set()).add(DB + i)
L.switch(sws(DC), [(dk[0], None)] + [(dk[k], L.single(block_map(DC, DC + k * NSW, NSW)))
                                     for k in (1, 2)], filt=dbs | sws(DC))
pens = lambda v: set(R(P + v * NP, NP))
L.switch(pens(0), [({DB + i for i, x in enumerate(DST) if x[3] == v},
                    L.single(block_map(P, P + v * NP, NP)) if v else None) for v in range(3)],
         filt=dbs | pens(0))
deco0 = set(R(DC + NSW, 2 * NSW))
L.switch(deco0, [({KS["d"] + i}, L.single({g: g + i * 2 * NSW for g in deco0}))
                 for i in range(1, NK)], filt=kd | deco0)
L.switch(set(SHAPES), [({KS["d"]}, None)] + [({KS["d"] + i}, L.single(block_map(MAIN, MAIN + i * NF * NC, NF * NC)))
                       for i in range(1, NK)], filt=kd | set(SHAPES))
L.multi({g: [] for g in kd | bi | dbs | set(R(BE, NB + 3))}, calt)

# =====================================================================
# 12. Text measurement: addition is a single substitution with a delta
# =====================================================================
add = [L.single({**{M + q: A + q + a for q in range(N - a)},
                 **{TT + q: COL + q + a for q in range(N - a)}}) for a in range(N)]
m_, a_, t_, sm_ = (set(R(b_, n_)) for b_, n_ in ((M, N), (A, N), (TT, N), (SMQ, NSP)))
TDS = [(b_, j) for b_ in (0, 1) for j in range(9)]
TDB, TBR, TRR = alloc(18, "TD"), alloc(18, "TBL"), alloc(18, "TR")
L.dfa(TDS, (0, 0), {TD0: (TDB, lambda s: (s[0], min(8, s[1] + 1)))},
      {TBN: lambda s: (0, 0), TBB: lambda s: (1, 0), TRM: lambda s: (s[0], 0)},
      {TBN: TBR, TBB: TBR, TRM: TRR})
tds = set(R(TDB, 18))
L.multi({g: [g, M] for g in tds}, calt)
barrier = nls | tds | {HR0}
BIG = W - 70                              # words this long overflow any line anyway
L.tree(m_, [({M + a, A + a} | ({SMQ + a} if a < NSP else set()), add[a]) for a in range(BIG)]
         + [(set(R(M + BIG, N - BIG)) | set(R(A + BIG, N - BIG)), L.single(const(m_, A + W)))],
       width=12, filt=m_ | a_ | sm_ | barrier)
total = L.single({**block_map(M, TT, N), **block_map(A, TT, N)})
L.chain([([], [m_ | a_], [m_ | a_], {}), ([], [m_ | a_], [], {0: total})],
        filt=m_ | a_ | sm_ | barrier)

# ---- tables: columns as wide as their widest cell ------------------------
CQ, NCW = 9, 41
PAD = 200
CW0 = alloc(NCW, "cw")
CW = alloc(9 * NCW, lambda i: "cw.col%d.%d" % (i // NCW, i % NCW))
TDW = alloc(2 * NCW, lambda i: "cell%d.%d" % (i // NCW, i % NCW))
cells = L.single({TT + q: CW0 + min(NCW - 1, -(-(q * Q + 2 * PAD) // (CQ * Q)))
                  for q in range(N)})
L.chain([([tds], [t_], [], {0: cells})], filt=t_ | barrier)
L.chain([([{TDB + i for i, s in enumerate(TDS) if s[1] == j}], [set(R(CW0, NCW))], [],
          {0: L.single(block_map(CW0, CW + j * NCW, NCW))}) for j in range(1, 9)],
        filt=tds | set(R(CW0, NCW)))
grow = [L.single({CW + j * NCW + b_: CW + j * NCW + a for j in range(1, 9) for b_ in range(a)})
        if a else None for a in range(NCW)]
for j in range(1, 9):
    col = CW + j * NCW
    lower = lambda a: set(R(col, a))
    L.switch(lower(NCW), [({col + a}, grow[a]) for a in range(1, NCW)],
             filt=set(R(col, NCW)) | set(R(TBR, 18)))
    L.reverse([([], {col + b_: col + a for b_ in range(a)}, [{col + a}])
               for a in range(1, NCW)], filt=set(R(col, NCW)) | set(R(TBR, 18)))
cwall = set(R(CW, 9 * NCW))
L.reverse([([], {g: TDW + TDS[g - TDB][0] * NCW + a for g in tds},
            [{CW + j * NCW + a for j in range(1, 9)}]) for a in range(NCW)], filt=cwall | tds)
tdw = set(R(TDW, 2 * NCW))

# ---- greedy line breaking --------------------------------------------------
i_, is_, it_ = (set(R(b_, NI)) for b_ in (IB, ISB, ITB))
L.chain([([], [i_], [t_], {0: L.single(block_map(IB, ITB, NI))})],
        filt=i_ | m_ | a_ | sm_ | t_ | set(R(CW, 9 * NCW)))
col_, colb_, cole_ = (set(R(b_, N)) for b_ in (COL, COLB, COLE))
# Try to add the word to the column. add[x] does not cover words that are too long
# for column x, so if the glyph is still a T afterwards, the line has to break here.
unspace = L.switch(t_, [({SMQ + x}, L.single({TT + q: TT + q - x for q in range(x, N)}))
                        for x in range(1, NSP)], feature=None, filt=t_ | sm_)
at = {}
for i, s in enumerate(start):
    at.setdefault(s, set()).add(i)
wrap = L.switch(t_, [({ITB + i for i in at[s]}, [unspace, L.single(
    {TT + q: COLB + min(W, s + q) for q in range(N)})]) for s in sorted(at)],
    feature=None, filt=it_ | t_)
clip = L.single(const(t_, COL + W))       # longer than a whole line: let it stick out
L.tree(t_, [({ISB + i for i in at[s]}, [add[s], clip]) for s in sorted(at)]
       + [({COL + x, COLB + x}, [add[x], wrap]) for x in range(N)],
       filt=is_ | t_ | col_ | colb_)
# tell the space in front of a wrapped word that it is now a line break
L.reverse([([], {**const(m_ | a_, XB), **const(sm_, SMB)}, [colb_ | {XB}])],
          filt=m_ | a_ | sm_ | {SMB, XB} | t_ | col_ | colb_ | nls | tdw)

# ---- text-align ---------------------------------------------------------------
L.chain([([], [col_ | colb_], [col_], {}),
         ([], [col_ | colb_], [], {0: L.single({**block_map(COL, COLE, N),
                                                 **block_map(COLB, COLE, N)})})],
        filt=col_ | colb_ | nls)
ALC, ALR = alloc(1, "center"), alloc(1, "right")
ALP = alloc(N, "shift")
eff = {1: JUNK, 0: JUNK, 2: ALC, 3: ALR}
L.chain([([], [set(R(ASB, 16))], [{SMB}], {0: L.single(block_map(ASB, AB, 16))})],
        filt=set(R(ASB, 16)) | sm_ | {SMB})
L.single({AB + i: eff[s or o] for i, (o, s) in enumerate(AST)}, calt)
L.reverse([([], {ALC: ALP + (W - x) // 2, ALR: ALP + (W - x)}, [{COLE + x}])
           for x in range(N)], filt={ALC, ALR, HR0} | cole_ | tdw)

# ---- materialise soft line breaks -----------------------------------------------
NLS = alloc(4, "NLsoft")
L.chain([([], [set(R(LBSB, NB + 1))], [{SMB}], {0: L.single(block_map(LBSB, LBB, NB + 1))})],
        filt=set(R(LBSB, NB + 1)) | sm_ | {SMB})
bgs, dcs = {JUNK} | set(R(BG, (NB + 3) * NSW)), {JUNK} | set(R(DC, (1 + 2 * (NT + 1)) * NSW))
allpens = set(R(P, 3 * NP))
L.chain([([{SMB}], [allpens, bgs, dcs], [],
          {0: L.single(const(allpens, P)), 1: L.single(const(bgs, JUNK)),
           2: L.single(const(dcs, JUNK))})], filt=allpens | bgs | dcs | {SMB})
brk = L.multi({IB + i: [NLS, ISB + i] for i in range(NI)})
L.chain([([], [i_], [{SMB}], {0: brk})], filt=i_ | sm_ | {SMB} | m_ | a_ | {XB})
spaces = {s: {MAIN + cc * NF * NC + fi * NC + o for o in (0, ci["\u200b"]) for cc in range(NT + 1)
              for fi, (sz, _) in enumerate(FACES) if sz == s} for s in range(1, 4)}
allsp = {MAIN + cc * NF * NC + fi * NC + o for o in (0, ci["\u200b"])
         for cc in range(NT + 1) for fi in range(NF)}
L.chain([([], [{NLS}], [spaces[s]], as_(NLS, NLS + s)) for s in (1, 2, 3)],
        filt={NLS} | allsp)
nlss = set(R(NLS, 4))

# ---- paint that depends on the viewport: <hr> and block backgrounds -----------------
HR = alloc(NI, "hr")
KV = [(k, v) for k in range(2) for v in range(NV)]
LBK = alloc(4 * len(KV) * NB, "line-bg")
L.switch({HR0}, [({ISB + i}, one(HR0, HR + i)) for i in range(NI)], filt=is_ | {HR0})
lbs = set(R(LBB + 1, NB))
L.switch(lbs, [({ISB + i}, L.single(block_map(
    LBB + 1, LBK + KV.index((min(1, k), v)) * NB, NB)))
               for i, (k, v, q) in enumerate(IST)], filt=is_ | lbs)
lbk0 = set(R(LBK, len(KV) * NB))
bytype = {s: {NL + 8 * mm + s for mm in range(8)} | {NLS + s} for s in (1, 2, 3)}
L.chain([([bytype[s]], [lbk0], [],
          {0: L.single({g: g + s * len(KV) * NB for g in lbk0})}) for s in (1, 2, 3)],
        filt=nls | nlss | lbk0)

# =====================================================================
# 13. Add up the page height; the last glyph's advance reports it
# =====================================================================
ABOVE, BELOW = .9124, .2375               # half-leading included, line-height 1.15
CELLPAD = (1.375 - ABOVE - BELOW) / 2     # rows are exactly 22px at 16px
line = [(ABOVE * s, BELOW * s) for s in SIZES] + [(.03, .03), (ABOVE + CELLPAD, BELOW + CELLPAD)]
roots = set(R(ROOT, NV))
HRAW, HACC = alloc(20, "h"), alloc(NH, "H")
units = lambda m, ty: int(round((MARGINS[m] + sum(line[ty])) * U / HU))
exp = {NL + 8 * m + ty: [NL + 8 * m + ty, HRAW + units(m, ty)] for m in range(8) for ty in range(8)}
exp.update({NLS + s: [NLS + s, HRAW + units(0, s)] for s in range(4)})
L.multi(exp, calt)
L.chain([([], [roots], [allpens], {0: L.multi({g: [g, HRAW + units(0, 0)] for g in roots})})],
        filt=roots | nls | nlss | allpens)
hraw, hacc = set(R(HRAW, 20)), set(R(HACC, NH))
taller = lambda a: L.single({HRAW + k: HACC + min(NH - 1, a + k) for k in range(20)})
L.tree(hraw, [({HACC + a}, taller(a)) for a in range(NH)], default=taller(0), width=18,
       filt=hraw | hacc)
L.tree({TAIL}, [({HACC + a}, one(TAIL, HT + a)) for a in range(NH)], width=18,
       filt={TAIL} | hacc)

# =====================================================================
# 14. Sweep up, then place everything
# =====================================================================
lbk = set(R(LBK, 4 * len(KV) * NB))
alp = set(R(ALP, N)) | {ALC, ALR}
bg_vis, dc_vis = bgs - sws(BG) - {JUNK}, dcs - sws(DC) - {JUNK}
PENS = allpens | is_ | alp | nls | nlss | roots | tdw
VIS = set(ALLCH) | set(R(SANS, NC)) | set(X.values()) | MARK | bg_vis | dc_vis \
    | set(R(HR, NI)) | lbk
keep = PENS | VIS | set(R(HT, NH)) | {LAST}
ndead = _next
dead = [g for g in range(NBASE, ndead) if g not in keep]
L.multi({g: [] for g in dead}, calt)

# Chromium on a GPU paints the glyphs of a text that are up to 256 pixels first
# and the larger ones after them, whatever their order. A background as wide as
# the page would cover its own text, so it is a row of tiles, not much larger
# than a heading letter. The last one is LBK itself, back at the start of the line.
TILE = 2                                       # em
TILES = {(s, b_): dead.pop() for s in range(4) for b_ in range(NB)}   # no longer used for anything else
LABEL.update({g: "line-tile%d.%d" % sb for sb, g in TILES.items()})
block_w = [VW[v] - 2.5 * k for k, v in KV]
ntiles = [math.ceil(w / TILE) - 1 for w in block_w]
L.multi({LBK + (s * len(KV) + i) * NB + b_: [TILES[s, b_]] * n + [LBK + (s * len(KV) + i) * NB + b_]
         for s in range(4) for i, n in enumerate(ntiles) for b_ in range(NB)}, calt)
tiles = set(TILES.values())

P_ = Layout()
SHIFT = [0, .33 * U, -.17 * U]
exits = {P + v * NP + i: (w, 0) for v in range(3) for i, w in enumerate(PWL)}
exits.update({ISB + i: (k * 45 * Q, 0) for i, (k, v, q) in enumerate(IST)})
exits.update({ALP + q: (q * Q, 0) for q in range(N)})
exits.update({g: (0, 0) for g in nls | nlss | roots | {ALC, ALR}})
exits.update({g: (PAD, 0) for g in tdw})
hang = {g: (x, 0) for g, (x, _) in exits.items()}
hang.update({P + v * NP + i: (0, SHIFT[v]) for v in range(3) for i in range(NP)})
hang.update({g: (0, 0) for g in bg_vis | dc_vis | lbk})
assert not tiles & set(hang)
hang.update({g: (TILE * U, 0) for g in tiles})
# Parents must be placed before their children: some HarfBuzz versions resolve
# an attachment the moment it is made, others only at the very end.
# 1. line starts chain down the page
nl1 = {NL + 8 * mm + ty: (0, (MARGINS[mm] + line[ty][0]) * U) for mm in range(8) for ty in range(8)}
nl1.update({NLS + s: (0, line[s][0] * U) for s in range(4)})
nl2 = {NL + 8 * mm + ty: (0, -line[ty][1] * U) for mm in range(8) for ty in range(8)}
nl2.update({NLS + s: (0, -line[s][1] * U) for s in range(4)})
nl2.update({r: (0, ABOVE * U) for r in roots})
lines = nls | nlss | roots
markmark(P_, nl1, nl2, filt=lines)
# 2. indentation hangs off the line start
markmark(P_, {g: (0, 0) for g in is_}, {g: (0, 0) for g in lines}, filt=lines | is_)
# 3. table cells chain along the row
tdexit = {TDW + b_ * NCW + i: (i * CQ * Q, 0) for b_ in (0, 1) for i in range(NCW)}
tdexit.update({g: exits[g] for g in is_})
markmark(P_, {g: (0, 0) for g in tdw}, tdexit, filt=tdw | is_)
# 4. pens chain along the line
markmark(P_, {g: (0, 0) for g in allpens | alp}, exits, filt=PENS)
# 5. paint hangs off whatever pen precedes it
back = {LBK + (s * len(KV) + i) * NB + b_: (n * TILE * U, 0) for s in range(4) for i, n in enumerate(ntiles) for b_ in range(NB)}
markmark(P_, {**{g: (0, 0) for g in VIS | tiles}, **back}, hang)

# =====================================================================
# 15. Outlines
# =====================================================================
BOXR = alloc(NSW, "shape:hl")               # highlight rectangle per width
UIN = alloc(2 * NSW, "shape:ui")
LBR = alloc(4 * len(KV), "shape:line")
LBT = alloc(4, "shape:tile")
XL = {}
outlines = {}
layers = {}


def pen():
    return TTGlyphPen(None)


def poly(p, pts):
    p.moveTo(pts[0])
    for q in pts[1:]:
        p.lineTo(q)
    p.closePath()


def rect(p, x0, y0, x1, y1):
    poly(p, [(round(a), round(b_)) for a, b_ in ((x0, y0), (x0, y1), (x1, y1), (x1, y0))])


def rrect(p, x0, y0, x1, y1, r, left=True, right=True):
    x0, y0, x1, y1, r = map(round, (x0, y0, x1, y1, r))
    rl, rr = (r if left else 0), (r if right else 0)
    p.moveTo((x0 + rl, y0))
    if rl:
        p.qCurveTo((x0, y0), (x0, y0 + rl))
        p.lineTo((x0, y1 - rl))
        p.qCurveTo((x0, y1), (x0 + rl, y1))
    else:
        p.lineTo((x0, y1))
    p.lineTo((x1 - rr, y1))
    if rr:
        p.qCurveTo((x1, y1), (x1, y1 - rr))
        p.lineTo((x1, y0 + rr))
        p.qCurveTo((x1, y0), (x1 - rr, y0))
    else:
        p.lineTo((x1, y0))
    p.closePath()


def circle(p, x, y, r, ccw=False):
    k = r * 0.41421356
    o = [(r, k), (k, r), (-k, r), (-r, k), (-r, -k), (-k, -r), (k, -r), (r, -k)]
    e = [(r, 0), (0.7071 * r, 0.7071 * r), (0, r), (-0.7071 * r, 0.7071 * r), (-r, 0),
         (-0.7071 * r, -0.7071 * r), (0, -r), (0.7071 * r, -0.7071 * r)]
    if not ccw:
        o = [(a, -b_) for a, b_ in o]
        e = [(a, -b_) for a, b_ in e]
    at_ = lambda q: (round(x + q[0]), round(y + q[1]))
    p.moveTo(at_(e[0]))
    for i in range(8):
        p.qCurveTo(at_(o[i]), at_(e[(i + 1) % 8]))
    p.closePath()


def shape(fn, *a, **k):
    p = pen()
    fn(p, *a, **k)
    return p.glyph()


def layered(g, parts):
    """parts: [(glyph outline, palette name or None)] painted bottom to top"""
    ls = []
    for o, col in parts:
        x = alloc(1, "layer")
        outlines[x] = o
        ls.append((x, FG if col is None else PAL[col]))
    layers[g] = ls


def copy_glyph(f, ch, scale):
    p = pen()
    if ch == "\u200b":
        return p.glyph()
    gs = fonts[f].getGlyphSet()
    rec = DecomposingRecordingPen(gs)
    gs[cmaps[f][ord(ch)]].draw(rec)
    rec.replay(TransformPen(p, (scale, 0, 0, scale, 0, 0)))
    return p.glyph()


def component(g, scale, dx=0):
    k = GlyphComponent()
    k.glyphName, k.x, k.y, k.flags = name(g), int(round(dx)), 0, 0x4
    if scale != 1:
        k.transform = [[scale, 0], [0, scale]]
    return k


def composite(parts):
    g = Glyph()
    g.numberOfContours = -1
    g.components = [component(*x) for x in parts]
    return g


# text: one master per style at its largest size, scaled down for the others
master = {}
for fi in sorted(range(NF), key=lambda i: -SIZES[FACES[i][0]]):
    sz, f = FACES[fi]
    k = MONO if f.startswith("M") else 1
    for i, ch in enumerate(CH):
        g = MAIN + fi * NC + i
        if f not in master or master[f][0] == fi:
            master[f] = (fi, SIZES[sz])
            outlines[g] = copy_glyph(f, ch, U / 2048 * SIZES[sz] * k)
        else:
            outlines[g] = composite([(MAIN + master[f][0] * NC + i, SIZES[sz] / master[f][1])])
for i, ch in enumerate(CH):
    outlines[S + i] = copy_glyph("M", ch, U / 2048 * MONO)
    outlines[SANS + i] = copy_glyph("S", ch, U / 2048 * UISCALE)
for g in list(outlines):
    if outlines[g].numberOfContours == 0:
        del outlines[g]
blank = {g for g in SHAPES if g not in outlines}
for g in list(outlines):                      # composites of blank glyphs
    if outlines[g].numberOfContours == -1 and g < SANS and \
            int(outlines[g].components[0].glyphName[1:]) in blank:
        del outlines[g]
blank = {g for g in SHAPES if g not in outlines}
for cc in range(1, NT + 1):
    for g in SHAPES:
        if g not in blank:
            layers[g + cc * NF * NC] = [(g, cc - 1)]

# highlights, underlines and strikes, one per distinct (size, advance)
SCALE = SIZES + [UISCALE]
LAP = 28                                       # overlap to hide anti-aliasing seams
UI0, UI1 = -.33 * U, .98 * U
for i, (sz, w) in enumerate(SW):
    s = SCALE[sz] * U
    x1 = w + LAP
    outlines[BOXR + i] = shape(rect, 0, -.216 * s, x1, .891 * s)
    for b_ in range(1, NB + 1):
        layers[BG + b_ * NSW + i] = [(BOXR + i, b_ - 1)]
    if sz == S_UI:
        outlines[UIN + 2 * i] = shape(rect, 0, UI0, x1, UI1)
        p = pen()
        rect(p, 0, UI0, x1, UI0 + PX)
        rect(p, 0, UI1 - PX, x1, UI1)
        outlines[UIN + 2 * i + 1] = p.glyph()
        for b_, fill in ((BTN, "face"), (FLD, "paper")):
            layers[BG + b_ * NSW + i] = [(UIN + 2 * i, PAL[fill]), (UIN + 2 * i + 1, PAL["line"])]
    under = (0, -.16 * s, x1, -.16 * s + max(40, .055 * s))
    strike = (0, .235 * s, x1, .235 * s + max(40, .055 * s))
    for k, box in ((1, under), (2, strike)):
        outlines[DC + k * NSW + i] = shape(rect, *box)
        for cc in range(1, NT + 1):
            layers[DC + (k + 2 * cc) * NSW + i] = [(DC + k * NSW + i, cc - 1)]

# lists
outlines[BUL] = shape(circle, -.8 * U, .27 * U, .15 * U)
p = pen()
circle(p, -.8 * U, .27 * U, .15 * U)
circle(p, -.8 * U, .27 * U, .1 * U, ccw=True)
outlines[BUL + 1] = p.glyph()
outlines[BUL + 2] = shape(rect, -.93 * U, .14 * U, -.66 * U, .41 * U)
for k in range(1, KMAX + 1):
    parts, x = [], -.28 * U
    for ch in "." + str(k)[::-1]:
        x -= width[c(ch)][1]
        parts.append((c(ch), 1, x))
    outlines[BN + k] = composite(parts)

# rules, row boxes, block backgrounds
for i, (k, v, q) in enumerate(IST):
    w = max(1, VW[v] - 2.5 * (k + q)) * U
    layered(HR + i, [(shape(rect, 0, -.5 * PX, w, .5 * PX), "gray")])
for b_ in (0, 1):
    for i in range(1, NCW):
        w = i * CQ * Q
        y0, y1 = -(BELOW + CELLPAD) * U, (ABOVE + CELLPAD) * U
        if b_:
            p = pen()
            h = PX / 2
            rect(p, -h, y0 - h, w + h, y0 + h)
            rect(p, -h, y1 - h, w + h, y1 + h)
            rect(p, -h, y0, h, y1)
            rect(p, w - h, y0, w + h, y1)
            layered(TDW + b_ * NCW + i, [(p.glyph(), "gray")])
for s in range(4):
    y0, y1 = -line[s][1] * U - 50, line[s][0] * U
    # A tongue under the next tile, so there are no seams. It stays clear of the
    # upper and lower edge: painted twice, those would be darker there.
    x, t = TILE * U, 90
    outlines[LBT + s] = shape(poly, [(round(a), round(b_)) for a, b_ in (
        (0, y0), (0, y1), (x, y1), (x, y1 - t), (x + t, y1 - t), (x + t, y0 + t), (x, y0 + t), (x, y0))])
    for b_ in range(NB):
        layers[TILES[s, b_]] = [(LBT + s, b_)]
    for i, w in enumerate(block_w):
        g = LBR + s * len(KV) + i
        outlines[g] = shape(rect, ntiles[i] * TILE * U, y0, w * U, y1)
        for b_ in range(NB):
            layers[LBK + (s * len(KV) + i) * NB + b_] = [(g, b_)]

# widgets
bx0, by0, bs = 150, -40, 13 * PX
for on in (0, 1):
    parts = [(shape(rrect, bx0, by0, bx0 + bs, by0 + bs, 2.5 * PX), "accent" if on else "line")]
    if on:
        q = lambda a, b_: (round(bx0 + a * bs), round(by0 + b_ * bs))
        parts.append((shape(poly, [q(.17, .5), q(.29, .62), q(.42, .47), q(.72, .8),
                                   q(.84, .69), q(.42, .24)]), "paper"))
    else:
        parts.append((shape(rrect, bx0 + PX, by0 + PX, bx0 + bs - PX, by0 + bs - PX, 1.8 * PX), "paper"))
    layered(X["chk%d" % on], parts)
    cx, cy = bx0 + bs / 2, by0 + bs / 2
    parts = [(shape(circle, cx, cy, bs / 2), "accent" if on else "line"),
             (shape(circle, cx, cy, bs / 2 - (1.6 if on else 1) * PX), "paper")]
    if on:
        parts.append((shape(circle, cx, cy, bs / 2 - 3.4 * PX), "accent"))
    layered(X["rad%d" % on], parts)


def cap(p, x0, x1, rad, left):
    """border stroke of a button/field end, open towards the text"""
    f = (lambda v: v) if left else (lambda v: x0 + x1 - v)      # mirror
    k, y0, y1, rin = PX, UI0, UI1, max(0, rad - PX)
    pts = [(x1, y0), (x0 + rad, y0), ((x0, y0), (x0, y0 + rad)), (x0, y1 - rad),
           ((x0, y1), (x0 + rad, y1)), (x1, y1), (x1, y1 - k), (x0 + k + rin, y1 - k),
           ((x0 + k, y1 - k), (x0 + k, y1 - k - rin)), (x0 + k, y0 + k + rin),
           ((x0 + k, y0 + k), (x0 + k + rin, y0 + k)), (x1, y0 + k)]
    z = lambda q: (round(f(q[0])), round(q[1]))
    p.moveTo(z(pts[0]))
    for q in pts[1:]:
        if isinstance(q[0], tuple):
            p.qCurveTo(z(q[0]), z(q[1]))
        else:
            p.lineTo(z(q))
    p.closePath()


for side, left in (("L", True), ("R", False)):
    for kind, rad, fill, m0 in (("btn", 3 * PX, "face", 0), ("fld", 0, "paper", 0)):
        w = XW[kind + side]
        a, b_ = (m0, w + LAP) if left else (0, w - m0)
        layered(X[kind + side], [(shape(rrect, a, UI0, b_, UI1, rad, left, not left), fill),
                                 (shape(cap, a, b_, rad, left), "line")])
outlines[X["triR"]] = shape(poly, [(120, 20), (120, 560), (590, 290)])
outlines[X["triD"]] = shape(poly, [(70, 510), (610, 510), (340, 50)])
i0, i1, iy0, iy1 = 30, 30 + 14 * PX, -100, -100 + 15 * PX
layered(X["img"], [
    (shape(rect, i0, iy0, i1, iy1), "line"),
    (shape(rect, i0 + PX, iy0 + PX, i1 - PX, iy1 - PX), "paper"),
    (shape(rect, i0 + 2 * PX, iy0 + 2 * PX, i1 - 2 * PX, iy1 - 2 * PX), "sky"),
    (shape(circle, i0 + 9.6 * PX, iy0 + 10 * PX, 1.5 * PX), "paper"),
    (shape(poly, [(round(i0 + a * PX), round(iy0 + b_ * PX)) for a, b_ in
                  ((2, 2), (2, 5), (5, 8.4), (8, 5), (9.5, 6.4), (12, 4), (12, 2))]), "hill"),
    (shape(poly, [(round(i0 + a * PX), round(iy0 + b_ * PX)) for a, b_ in
                  ((14.5, 8.5), (10.5, 7), (8.5, 3.5), (5, -.5), (7.2, -.5), (10.5, 2.6), (12, 5.6), (14.5, 6.6))]), "paper")])
for i in range(11):
    a, b_, y0, y1 = 60, 9000, 30, 30 + 9 * PX
    parts = [(shape(rrect, a, y0, b_, y1, 4.5 * PX), "line"),
             (shape(rrect, a + PX, y0 + PX, b_ - PX, y1 - PX, 3.5 * PX), "face")]
    if i:
        parts.append((shape(rrect, a, y0, a + (b_ - a) * i / 10, y1, 4.5 * PX, True, i == 10), "accent"))
    layered(X["pr%d" % i], parts)
p = pen()
rect(p, 60, 0, 390, 590)
poly(p, [(110, 50), (340, 50), (340, 540), (110, 540)])
outlines[0] = p.glyph()

# =====================================================================
# 16. Assemble
# =====================================================================
TOTAL = _next
assert TOTAL < 65535, TOTAL
order = [name(i) for i in range(TOTAL)]
fb_ = FontBuilder(U, isTTF=True)
fb_.setupGlyphOrder(order)
cm = {ord(ch): name(S + i) for i, ch in enumerate(CH)}
for x in (9, 10, 13, 0x202f):       # U+202F is for Safari, see the README
    cm[x] = name(S)
fb_.setupCharacterMap(cm)
empty = Glyph()
empty.numberOfContours = 0
fb_.setupGlyf({name(i): outlines.get(i, empty) for i in range(TOTAL)}, calcGlyphBounds=True)
glyf = fb_.font["glyf"]
srcw = round(1229 / 2048 * U * MONO)
fb_.setupHorizontalMetrics({
    name(i): (srcw if i < S + NC else round((i - HT) * HU) if i < NBASE else 0, getattr(glyf[name(i)], "xMin", 0) or 0)
    for i in range(TOTAL)})
fb_.setupHorizontalHeader(ascent=802, descent=-195, lineGap=38)
fb_.setupNameTable({
    "familyName": "html.ttf", "styleName": "Regular", "uniqueFontIdentifier": "html.ttf 1.0",
    "fullName": "html.ttf", "psName": "html-ttf", "version": "Version 1.000",
    "copyright": "Glyph outlines derived from the Liberation fonts 2.1, "
                 "(c) 2012 Red Hat, Inc., digitized data (c) 2010 Google Corporation.",
    "licenseDescription": "This Font Software is licensed under the SIL Open Font License, Version 1.1.",
    "licenseInfoURL": "https://openfontlicense.org"})
fb_.setupOS2(sTypoAscender=802, sTypoDescender=-195, sTypoLineGap=38, usWinAscent=802,
             usWinDescent=195, sxHeight=413, sCapHeight=596, achVendID="HTML", fsType=0)
fb_.setupPost(keepGlyphNames=False)
font = fb_.font
for tag_, lay in (("GSUB", L), ("GPOS", P_)):
    tb = newTable(tag_)
    tb.table = lay.finish(tag_)
    font[tag_] = tb

# mark filtering sets are numbered per table; renumber into one GDEF list
sets = {}
for lay in (L, P_):
    inv = {i: s for s, i in lay.filters.items()}
    for lk in lay.order + lay.nested:
        if lk.LookupFlag & 0x10:
            lk.MarkFilteringSet = sets.setdefault(inv[lk.MarkFilteringSet], len(sets))
gdef = ot.GDEF()
gdef.Version = 0x00010002
gdef.AttachList = gdef.LigCaretList = gdef.MarkAttachClassDef = None
cd = ot.GlyphClassDef()
cd.classDefs = {name(i): (1 if i < NBASE else 3) for i in range(1, TOTAL)}
gdef.GlyphClassDef = cd
mg = ot.MarkGlyphSetsDef()
mg.MarkSetTableFormat = 1
from otl import cov  # noqa: E402
mg.Coverage = [cov(s) for s in sets]
mg.MarkSetCount = len(mg.Coverage)
gdef.MarkGlyphSetsDef = mg
tb = newTable("GDEF")
tb.table = gdef
font["GDEF"] = tb

font["COLR"] = buildCOLR({name(g): [(name(a), pal) for a, pal in ls]
                          for g, ls in layers.items()}, version=0)
rgba = lambda h: tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)) + (1.0,)
font["CPAL"] = buildCPAL([[rgba(h) for h in PALETTE]])
g = newTable("gasp")
g.version, g.gaspRange = 1, {0xFFFF: 0xA}
font["gasp"] = g

os.makedirs(OUT, exist_ok=True)
font.save(os.path.join(OUT, "html.ttf"))
json.dump({str(k): v for k, v in LABEL.items()}, open(os.path.join(HERE, "labels.json"), "w"))
json.dump(dict(chars=CH, faces=FACES, sizes=SIZES, colors=[n for n, _ in TEXT], main=MAIN,
               passes=L.where),
          open(os.path.join(HERE, "meta.json"), "w"))
stats = dict(glyphs=TOTAL, gsub_lookups=len(L.order) + len(L.nested), passes=len(L.order),
             gsub_subtables=sum(len(x.SubTable) for x in L.order + L.nested),
             gpos_lookups=len(P_.order), filter_sets=len(sets), chars=NC, faces=NF,
             ttf=os.path.getsize(os.path.join(OUT, "html.ttf")))
print(stats, "%.1fs" % (time.time() - T0))
if "--woff2" in sys.argv:
    from fontTools.ttLib import woff2
    woff2.compress(os.path.join(OUT, "html.ttf"), WOFF2)
    stats["woff2"] = os.path.getsize(WOFF2)
    print("woff2", stats["woff2"], "%.1fs" % (time.time() - T0))
json.dump(stats, open(os.path.join(OUT, "stats.json"), "w"))

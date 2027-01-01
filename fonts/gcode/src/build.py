#!/usr/bin/env python3
"""gcode.ttf - set G-code in this font and it draws the toolpath.

GSUB reads the text, tracks the nozzle and picks a stroke for every move. GPOS puts
the stroke where the move starts. COLR paints it.

The view is a true isometric projection, where one step up looks the same as one step
along X plus one along Y. So a move (dx, dy, dz) looks like (dx - dy, dy + dz), and the
42,025 possible moves need only 1813 shapes, each in one colour per layer.
Text order is paint order. G-code prints upwards, so higher layers hide lower ones.
Chromium only keeps that order among glyphs of the same size class, see same_size().
"""
import json
import math
import os
import sys
import time

from fontTools.colorLib.builder import buildCPAL
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable, woff2
from fontTools.ttLib.tables import otTables as ot
from fontTools.ttLib.tables._g_l_y_f import Glyph

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "shared"))
from otl import Layout, advance, cov, markmark, name  # noqa: E402

T0 = time.time()
os.environ.setdefault("SOURCE_DATE_EPOCH", "1798761600")    # same input, same file
OUT = os.path.join(HERE, "..", "dist")
FONTS = os.path.join(os.environ.get("LIBERATION", "/usr/share/fonts/truetype/liberation/"), "Liberation%s.ttf")

N, M = 20, 12               # the build volume: X and Y from 0 to N, Z from 0 to M
EM = 1000
BOX = 20000, 19000          # the drawing is 20 em wide and 19 em high
BOTTOM = (833 - 300) // 2 - BOX[1] // 2     # the letters reach from -300 to 833 and are level with its middle
# The line is as high as the drawing. Safari only paints the parts of the page that the line of a text
# reaches, whatever the size of its glyphs. Source text has to undo this with ascent-override: 83.3% and
# descent-override: 30%.
ASC, DESC = BOTTOM + BOX[1], -BOTTOM

_n, _starts = 1, set()
def alloc(k=1):
    global _n
    _starts.add(_n)
    _n += k
    return _n - k
def R(a, k): return set(range(a, a + k))
def U(*xs):
    s = set()
    for x in xs:
        s |= {x} if isinstance(x, int) else set(x)
    return s

L = Layout()
single, multi, chain, switch, dfa = L.single, L.multi, L.chain, L.switch, L.dfa
c = "calt"
def kill(gs, feature=c): multi({g: [] for g in gs}, feature)

# =====================================================================
# 1. Characters
# =====================================================================
mono, sans, bold = (TTFont(FONTS % f) for f in ("Mono-Regular", "Sans-Regular", "Sans-Bold"))
NEWLINE, CURSOR = "\u21b5", "\u25bc"        # stand for the end of a line and for the line being edited
CH = [ch for ch in map(chr, [*range(32, 127), *range(160, 256), 0x2013, 0x2014, 0x2018, 0x2019, 0x201c, 0x201d,
                             0x2022, 0x2026, 0x20ac, 0x2192]) if ord(ch) in mono.getBestCmap()] + [NEWLINE, CURSOR]
NC = len(CH)
SRC = alloc(NC)
src = {ch: SRC + i for i, ch in enumerate(CH)}
ALL = R(SRC, NC)
DIGITS = "0123456789"

# =====================================================================
# 2. "SYNX": colours for the source text. Grey is what the drawing ignores.
# =====================================================================
COMMENT, PAREN, WORD = alloc(NC), alloc(NC), alloc(NC)
NUMERIC = DIGITS + ".-"
AXIS = [alloc(len(NUMERIC) + 2) for _ in "XYZ"]
def grey(block, chars=CH): return single({src[ch]: block + CH.index(ch) for ch in chars})
def syntax():
    f = "SYNX"
    dg, more = {src[d] for d in DIGITS}, {src[d] for d in DIGITS + "."}
    zero, motion = {src["0"]}, {src["0"], src["1"]}
    single({src["("]: PAREN + CH.index("(")}, f)
    switch(ALL - {src[")"]}, [(R(PAREN, NC), grey(PAREN, [x for x in CH if x != ")"]))], feature=f)
    switch({src[")"]}, [(R(PAREN, NC), grey(WORD, ")"))], feature=f)
    g, off = {src["G"], src["g"]}, grey(COMMENT, "Gg")
    chain([([], [g], [zero, motion, more], {0: off}), ([], [g], [zero, motion], {}), ([], [g], [motion, more], {0: off}),
           ([], [g], [motion], {}), ([], [g], [], {0: off})], f)
    single({src[x]: COMMENT + CH.index(x) for x in ";MTmt"}, f)
    switch(ALL, [(R(COMMENT, NC), grey(COMMENT))], feature=f)
    single({src[x]: WORD + CH.index(x) for x in CH if x not in "GXYZgxyz " + NUMERIC}, f)
    nums = {src[x] for x in NUMERIC}
    switch(nums, [(R(WORD, NC), grey(WORD, NUMERIC))], feature=f)
    single({src[x]: AXIS[i] + len(NUMERIC) + k for i, xx in enumerate(("Xx", "Yy", "Zz")) for k, x in enumerate(xx)}, f)
    switch(nums, [(R(a, len(NUMERIC) + 2), single({src[x]: a + k for k, x in enumerate(NUMERIC)})) for a in AXIS], feature=f)
syntax()

# =====================================================================
# 3. Registers. A value is a glyph: PX+7 is "the previous X was 7".
# =====================================================================
SIZE = [N + 1, N + 1, M + 1]
W = 2 * N + 1
FRAME, TAIL, NOZZLE, PAD, BLANK = (alloc() for _ in range(5))
DIG = alloc(10)
SPACES = 4
BACK = alloc(SPACES)                        # BACK+k takes back the width of k + 1 spaces
WG, WM, WLET, WDOT, WMINUS, WSP, WNL, WSEMI, WLP, WRP, WCUR, DEAD, FRAC, NEG = (alloc() for _ in range(14))
WA = [alloc() for _ in "XYZ"]               # the letters X, Y and Z
G0, G1, GX = (alloc() for _ in range(3))    # rapid, straight, any other command
V = [alloc(k) for k in SIZE]                # a word: letter and number
CUR = [alloc(k) for k in SIZE]              # position after the move
PREV = [alloc(k) for k in SIZE]             # position before it; later the place to attach the stroke
A = [alloc(k) for k in SIZE]                # copy of PREV, to subtract from
D = [alloc(2 * k - 1) for k in SIZE]        # difference
MC, MP = [alloc(k) for k in SIZE], [alloc(k) for k in SIZE]     # CUR and PREV at the cursor
DXY = alloc(W * W)
K0, K1, KH, KN = (alloc() for _ in range(4))
COL = alloc(M + 1 + 3)                      # one colour per layer, then:
TRAVEL, ACTIVE, HIDDEN = (COL + M + 1 + i for i in range(3))
LABEL = [alloc(k) for k in SIZE]            # the value, shown on its axis
GUIDE = [alloc(k) for k in SIZE]            # line of that length, in the direction of the axis
# empty slots: of a move (t), of the cursor (m) and of the tail (u, e)
tK, uK = alloc(), alloc()
tC, tP, tA, mC, mP, uC, uP, uA, eL, eG, eP = ([alloc() for _ in "XYZ"] for _ in range(11))
MOVE = [tK, *tP, tA[2], tA[0], tA[1], *tC]
ENDING = [uK, *uC, *eL, eP[0], eG[1], eP[1], eG[0], eG[2], *uP, uA[2], uA[0], uA[1], *uC, *eP, NOZZLE, PAD]
REGS = U(*(R(a[i], SIZE[i]) for a in (V, CUR, A, MC, MP) for i in range(3)), *(R(D[i], 2 * SIZE[i] - 1) for i in range(3)))

# =====================================================================
# 4. Read the text
# =====================================================================
work = {"G": WG, "M": WM, "T": WM, "X": WA[0], "Y": WA[1], "Z": WA[2], ".": WDOT, "-": WMINUS, " ": WSP, "\u00a0": WSP,
        NEWLINE: WNL, CURSOR: WCUR, ";": WSEMI, "(": WLP, ")": WRP}
single({src[ch]: DIG + int(ch) if ch in DIGITS else work.get(ch.upper(), WLET) for ch in CH}, c)
dg = R(DIG, 10)
text = U(dg, WG, WM, WLET, WDOT, WMINUS, WSEMI, WLP, WRP, WA)
# Safari gives every space its width back after shaping, even if the font has deleted it, and all that
# follows moves to the right. So spaces stay, with their width, and the glyph after them takes it back.
visible = U(text, WNL, WCUR)
chain([([{WSP}] * SPACES, [{WSP}], [], {0: multi({WSP: []})})], c)
chain([([visible] + [{WSP}] * k, [{WSP}], [], {}) for k in range(SPACES)]   # nothing but spaces: an empty line
      + [([], [{WSP}], [U(visible, WSP)], {}), ([], [{WSP}], [], {0: multi({WSP: [WSP, WNL]})})], c)
chain([([{WSP}] * k, [visible], [], {0: multi({g: [BACK + k - 1, g] for g in visible})}) for k in range(SPACES, 0, -1)], c)
L.flag = 2                                  # from here on, no rule sees them: they are the only base glyphs
chain([([visible], [visible], [], {}), ([], [visible], [], {0: multi({g: [FRAME, g] for g in visible})})], c)
chain([([], [visible], [visible], {}), ([], [visible], [], {0: multi({g: [g, TAIL] for g in visible})})], c)
switch(text, [({WSEMI, DEAD}, single({g: DEAD for g in text}))], filt=U(text, WNL, DEAD))           # ; comment
kill([WSEMI, DEAD])
text -= {WSEMI, WRP}
switch(text, [({WLP, DEAD}, single({g: DEAD for g in text}))], filt=U(text, WNL, WRP, DEAD))        # (comment)
kill([WLP, WRP, DEAD])
L.ligatures({(WG, DIG): G0, (WG, DIG + 1): G1, (WG, DIG, DIG): G0, (WG, DIG, DIG + 1): G1}, c)
chain([([], [{G0, G1}], [U(dg, WDOT)], {0: single({G0: GX, G1: GX})})], c)
single({WG: GX, WM: GX}, c)
# numbers: cut the fraction, negative is 0, too large is the maximum
switch(dg, [({WDOT, FRAC}, single({g: FRAC for g in dg})), ({WMINUS, NEG}, single({g: NEG for g in dg}))])
single({NEG: DIG}, c)
kill([FRAC, WDOT, WMINUS])
chain([([U(WA)], [{DIG}], [dg], {0: multi({DIG: []})})], c)
chain([([], [{WA[i]}], [dg] * 3, {0: single({WA[i]: V[i] + SIZE[i] - 1})}) for i in range(3)], c)
L.ligatures({**{(WA[i], DIG + a): V[i] + min(a, SIZE[i] - 1) for i in range(3) for a in range(10)},
             **{(WA[i], DIG + a, DIG + b): V[i] + min(10 * a + b, SIZE[i] - 1) for i in range(3) for a in range(10) for b in range(10)}}, c)
kill(U(dg, WA, WLET))
words = U(*(R(V[i], SIZE[i]) for i in range(3)))
switch(words, [({GX, DEAD}, single({g: DEAD for g in words}))], filt=U(words, GX, G0, G1, WNL, DEAD))  # words of other commands
kill([GX, DEAD])

# =====================================================================
# 5. Track the position
# =====================================================================
edge = U(words, G0, G1, WNL)
chain([([], [words], [words], {}), ([], [words], [], {0: multi({g: [g, *MOVE] for g in words})})], c, edge)
multi({WCUR: [*mP, *mC], TAIL: ENDING, WNL: []}, c)
switch({tK}, [({G1}, single({tK: K1}))], single({tK: K0}), filt={tK, G0, G1})
kill([G0, G1])
for i, k in enumerate(SIZE):
    values = range(k)
    at = lambda reg: {v: {reg[i] + v} for v in values}
    dfa(values, 0, {tC[i]: CUR[i]}, {}, {}, at(V))                              # the last word, or else the last position
    dfa(values, 0, {tP[i]: PREV[i], tA[i]: A[i]}, {}, {}, at(CUR))
    dfa(values, 0, {mC[i]: MC[i]}, {}, {}, at(CUR))                             # copy the move at the cursor ...
    dfa(values, 0, {mP[i]: MP[i]}, {}, {}, at(PREV))
    switch({uC[i]}, [({MC[i] + v}, single({uC[i]: CUR[i] + v})) for v in values], filt=U(uC[i], R(MC[i], k)))    # ... to the end
    switch({uP[i], uA[i]}, [({MP[i] + v}, single({uP[i]: PREV[i] + v, uA[i]: A[i] + v})) for v in values],
           filt=U(uP[i], uA[i], R(MP[i], k)))
    dfa(values, 0, {uC[i]: CUR[i]}, {}, {})                                     # no cursor: the end of the program
switch({uK}, [(R(MC[0], N + 1), single({uK: KH}))], single({uK: KN}), filt=U(uK, R(MC[0], N + 1)))
unused = U(uP, uA, eL, eG)                                                      # and no guides then
chain([([{KN}], [unused], [], {0: multi({g: [] for g in unused})})], c, U(KN, unused))
for i, k in enumerate(SIZE):
    dfa(range(k), 0, {eL[i]: LABEL[i], eP[i]: PREV[i], eG[i]: GUIDE[i]}, {}, {}, {v: {CUR[i] + v} for v in range(k)})
    switch(R(A[i], k), [({CUR[i] + v}, single({A[i] + p: D[i] + k - 1 + v - p for p in range(k)})) for v in range(k)],
           ahead=True, filt=U(R(A[i], k), R(CUR[i], k)))
switch(R(D[1], W), [({D[0] + x}, single({D[1] + y: DXY + x * W + y for y in range(W)})) for x in range(W)], filt=U(R(D[0], W), R(D[1], W)))
# a move has the colour of the layer where it ends
switch({K1}, [({CUR[2] + z}, single({K1: COL + z})) for z in range(M + 1)], ahead=True, filt=U(K1, R(CUR[2], M + 1)))
single({K0: TRAVEL}, "TRAV")                # travel moves are only drawn with this feature
single({K0: HIDDEN, KH: ACTIVE, KN: HIDDEN}, c)

# =====================================================================
# 6. Pick the stroke. A shape serves both directions: a move that goes down
#    the screen is drawn from its end, so its PREV becomes CUR.
# =====================================================================
DX = [(x, y) for x in range(-N, N + 1) for y in range(-N, N + 1)]
dxy = lambda x, y: DXY + (x + N) * W + y + N
half = lambda vs: sorted(v for v in vs if v[1] > 0 or v[1] == 0 and v[0] >= 0)
# isometric: u = dx - dy to the right, w = dy + dz; on screen that is u/2*sqrt(3), (u + 2w)/2
WW = 2 * (N + M) + 1
UW = alloc((4 * N + 1) * WW)
uw = lambda u, w: UW + (u + 2 * N) * WW + w + N + M
up = lambda u, v: uw(u, (v - u) // 2)
ISO = half({(x - y, x + y + 2 * z) for x, y in DX for z in range(-M, M + 1)})
TOP = half(DX)
NI, NT = len(ISO), len(TOP)
# a vertical move would look like a flat diagonal, so it has a shape of its own
POST = alloc(2 * M + 1)
NP = NI + M
HI, HT = alloc(NP), alloc(NT)
INK = M + 1 + 2                             # layers, travel, active
FI, FT = alloc(INK * NP), alloc(INK * NT)
tPREV, tLABEL, tGUIDE = ([alloc(k) for k in SIZE] for _ in range(3))
tFRAME, tNOZZLE = alloc(), alloc()

def from_end(back, axes, feature):
    for i in axes:
        k = SIZE[i]
        chain([([], [R(PREV[i], k)], [back, {CUR[i] + v}], {0: single({PREV[i] + p: PREV[i] + v for p in range(k)})}) for v in range(k)],
              feature, U(R(PREV[i], k), back, R(CUR[i], k)))

f = "TOPV"
from_end({dxy(-x, -y) for x, y in TOP if x or y}, (0, 1), f)
single({**{dxy(s * x, s * y): HT + i for i, (x, y) in enumerate(TOP) for s in (1, -1)}, FRAME: tFRAME, NOZZLE: tNOZZLE,
        **{a[i] + v: b[i] + v for a, b in ((PREV, tPREV), (LABEL, tLABEL), (GUIDE, tGUIDE)) for i in range(3) for v in range(SIZE[i])}}, f)
kill(U(R(tPREV[2], M + 1), R(tGUIDE[2], M + 1)), f)

switch({dxy(0, 0)}, [({D[2] + M + z}, single({dxy(0, 0): POST + M + z})) for z in range(-M, M + 1) if z], filt=U(dxy(0, 0), R(D[2], 2 * M + 1)))
flat = {dxy(x, y): uw(x - y, y) for x, y in DX}
single(flat, c)
switch(set(flat.values()), [({D[2] + M + z}, single({g: g + z for g in flat.values()})) for z in range(-M, M + 1) if z],
       filt=U(R(D[2], 2 * M + 1), flat.values(), *({g + z for g in flat.values()} for z in range(-M, M + 1))))
from_end(U({up(-u, -v) for u, v in ISO if u or v}, R(POST, M)), (0, 1, 2), c)
single({**{up(s * u, s * v): HI + i for i, (u, v) in enumerate(ISO) for s in (1, -1)},
        **{POST + M + s * z: HI + NI + z - 1 for z in range(1, M + 1) for s in (1, -1)}}, c)
shapes = U(R(HI, NP), R(HT, NT))
switch(shapes, [({COL + k}, single({**{HI + i: FI + k * NP + i for i in range(NP)}, **{HT + i: FT + k * NT + i for i in range(NT)}}))
                for k in range(INK)], single({g: BLANK for g in shapes}), filt=U(shapes, R(COL, INK + 1)))
kill(U(REGS, R(COL, INK + 1)))

# names for dbg.py
CONSTANTS = "N M EM ASC DESC BOTTOM NC W WW NI NT NP INK SPACES".split()
REGISTERS = sorted([(v, k) for k, v in globals().items() if type(v) is int and v in _starts and len(k) > 1 and k not in CONSTANTS]
                   + [(v, k + "XYZ"[i]) for k, vs in globals().items() if type(vs) is list and len(vs) == 3 and _starts.issuperset(vs) for i, v in enumerate(vs)])

# =====================================================================
# 7. Place it: X on the origin, Y on X, Z on Y, the stroke on Z
# =====================================================================
S = 500                                     # font units per grid unit
OX, OY = BOX[0] // 2, BOTTOM + 1250         # the front corner of the bed
ex, ey, ez = (S * math.sqrt(3) / 2, S / 2), (-S * math.sqrt(3) / 2, S / 2), (0, S)
iso = lambda x, y, z=0: (OX + x * ex[0] + y * ey[0], OY + x * ex[1] + y * ey[1] + z * S)
ST = 800                                    # the same for the view from above
TX, TY = 1500, BOTTOM + 1350
top = lambda x, y: (TX + x * ST, TY + y * ST)

P = Layout()
strokes = U(R(FI, INK * NP), R(FT, INK * NT), BLANK)
still = {g: (0, 0) for g in U(*(R(a[i], SIZE[i]) for a in (GUIDE, tGUIDE) for i in range(3)))}
steps = {**{PREV[0] + v: iso(v, 0) for v in range(N + 1)}, **{PREV[1] + v: (v * ey[0], v * ey[1]) for v in range(N + 1)},
         **{PREV[2] + v: (0, v * S) for v in range(M + 1)},
         **{tPREV[0] + v: top(v, 0) for v in range(N + 1)}, **{tPREV[1] + v: (0, v * ST) for v in range(N + 1)}}
first = U(R(PREV[0], N + 1), R(tPREV[0], N + 1))
markmark(P, {**{g: (0, 0) for g in U(strokes, NOZZLE, tNOZZLE, set(steps) - first)}, **still}, {**steps, **still}, "mkmk")
# the width of a space is added here, because some browsers round the widths of the glyphs themselves
advance(P, {WSP: 600, **{BACK + k: -600 * (k + 1) for k in range(SPACES)}})

# =====================================================================
# 8. Shapes
# =====================================================================
outlines, layers, PALETTE = {}, {}, []
rgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
def hue(h):
    k = rgb(h) if isinstance(h, str) else tuple(int(round(x)) for x in h)
    if k not in PALETTE:
        PALETTE.append(k)
    return PALETTE.index(k)
mix = lambda a, b, t: tuple(x + (y - x) * t for x, y in zip(a, b))
STOPS = [rgb(h) for h in ("#352b80", "#7a2f9a", "#c23f86", "#ee655c", "#fb9f3a")]
def ramp(t):
    i = min(int(t * (len(STOPS) - 1)), len(STOPS) - 2)
    return mix(STOPS[i], STOPS[i + 1], t * (len(STOPS) - 1) - i)
LAYER = [ramp(z / M) for z in range(M + 1)]
SHADOW, WHITE = (20, 10, 50), (255, 255, 255)
RED, GREEN, BLUE = "#d3281c", "#13803a", "#1f55d6"
INKS = [RED, GREEN, BLUE]

def same_size(ps, centre=0):
    """Chromium on a GPU paints the glyphs of a text in two rounds: first those of up to 256 pixels, by
    their longer side, then the larger ones. The bed would cover every short stroke. So all glyphs get
    the same width, twice that of the drawing, from points that have no area and are never in the picture.
    They are level with the shape, because the GPU has to go over the whole box. The points in the middle
    are there because a point can be at most 32767 units away from the one before."""
    y = ps[0][0][1]
    left, middle, right = ([(centre + x + i, y) for i in range(3)] for x in (-BOX[0], 0, BOX[0] - 2))
    return [left, middle, *ps, middle, right]

def polygons(ps):
    p = TTGlyphPen(None)
    for poly in ps:
        q = [(round(x), round(y)) for x, y in poly]
        q = [a for i, a in enumerate(q) if a != q[i - 1]]
        if len(q) < 3:
            continue
        if sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(q, q[1:] + q[:1])) > 0:
            q.reverse()
        p.moveTo(q[0])
        for a in q[1:]:
            p.lineTo(a)
        p.closePath()
    return p.glyph()

def convex(pts):
    pts = sorted(set(pts))
    def side(ps):
        h = []
        for p in ps:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) <= (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]):
                h.pop()
            h.append(p)
        return h[:-1]
    return side(pts) + side(pts[::-1])

def line(a, b, width):
    k = math.hypot(b[0] - a[0], b[1] - a[1])
    if not k:
        return []
    nx, ny = (a[1] - b[1]) / k * width / 2, (b[0] - a[0]) / k * width / 2
    return [[(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)]]

def dashes(a, b, width, on, off):
    k = math.hypot(b[0] - a[0], b[1] - a[1])
    m = max(1, round((k + off) / (on + off)))           # whole dashes, one at each end
    on = (k - (m - 1) * off) / m
    at = lambda t: (a[0] + (b[0] - a[0]) * t / k, a[1] + (b[1] - a[1]) * t / k)
    return [q for i in range(m if k else 0) for q in line(at(i * (on + off)), at(i * (on + off) + on), width)]

def write(s, x, y, size, face=sans, align=.5):
    """Text as polygons and curves, for draw(). `y` is the middle of the digits."""
    gs, cm, k = face.getGlyphSet(), face.getBestCmap(), size / face["head"].unitsPerEm
    x -= align * k * sum(gs[cm[ord(ch)]].width for ch in s)
    out = []
    for ch in s:
        out.append((face, cm[ord(ch)], k, x, y - .344 * size))
        x += gs[cm[ord(ch)]].width * k
    return out

def draw(parts):
    p = TTGlyphPen(None)
    polys = polygons([q for q in parts if isinstance(q, list)])
    for q in parts:
        if isinstance(q, tuple):
            face, g, k, x, y = q
            gs = face.getGlyphSet()
            r = DecomposingRecordingPen(gs)
            gs[g].draw(r)
            r.replay(TransformPen(p, (k, 0, 0, k, x, y)))
    g = p.glyph()
    if not polys.numberOfContours or polys.numberOfContours < 0:
        return g
    if g.numberOfContours <= 0:
        return polys
    for a in ("coordinates", "flags"):
        getattr(polys, a).extend(getattr(g, a))
    n = polys.endPtsOfContours[-1] + 1
    polys.endPtsOfContours += [n + e for e in g.endPtsOfContours]
    polys.numberOfContours += g.numberOfContours
    return polys

def layered(g, parts, centre=0):
    """parts: [(palette index, [polygons and text])], bottom first."""
    for i, (col, ps) in enumerate(parts):
        o = alloc()
        outlines[o] = draw(ps if i else same_size(ps, centre))
        layers.setdefault(g, []).append((o, col))

# -- strokes -----------------------------------------------------------------
octagon = lambda r, sx=1.0, sy=1.0: [(r * sx * math.cos(math.pi * (k + .5) / 4) / math.cos(math.pi / 8),
                                      r * sy * math.sin(math.pi * (k + .5) / 4) / math.cos(math.pi / 8)) for k in range(8)]
sweep = lambda a, b, pen: convex([(round(p[0] + x), round(p[1] + y)) for p in (a, b) for x, y in pen])
BEAD, TALL = .5, .9                         # width and height of a bead; the rest of the layer shows the bead below
pen = octagon(BEAD / 2 * S, math.sqrt(1.5), math.sqrt(.5))
body, face, flat_, edge_ = (alloc(NI) for _ in range(4))
SHADES = 5
for i, (u, v) in enumerate(ISO):
    end = (u * ex[0], v * ex[1])
    outlines[body + i] = polygons(same_size([sweep((0, 0), end, pen + [(x, y - TALL * S) for x, y in pen])]))
    outlines[face + i] = polygons([sweep((0, 0), end, pen)])
    outlines[flat_ + i] = polygons(same_size([sweep((0, 0), end, pen)]))
    # light from the front: the X side is bright, the Y side is dark
    a = math.atan2((v - u) / 2, (u + v) / 2)
    lit = max(-math.cos(a) * s for s in (1, -1) if (math.sin(a) - math.cos(a)) * s <= 0)
    lit = round(min(1, max(0, .5 + .5 * abs(lit))) * (SHADES - 1)) / (SHADES - 1)
    # COLR can address 65,535 layers, so shapes that only a slope can have share a colour between two layers
    slope = not ((u + v) / 2 == (u + v) // 2 and abs((u + v) // 2) <= N and abs((v - u) // 2) <= N)
    for z in range(M + 1):
        col = mix(LAYER[z], LAYER[z + z % 2 * 2 - 1], .5) if slope and z else LAYER[z]
        light = hue(mix(col, WHITE, .4))
        layers[FI + z * NP + i] = [(body + i, hue(mix(col, SHADOW, .1 + .62 * (1 - lit)))), (face + i, light)] if z else [(flat_ + i, light)]
    outlines[edge_ + i] = polygons(same_size([sweep((0, 0), end, [(x * 1.55, y * 1.75) for x, y in pen])]))
    layers[FI + (M + 2) * NP + i] = [(edge_ + i, hue("#10131c")), (face + i, hue("#35e6ff"))]
posts, sides, halves = alloc(M), alloc(M), alloc(M)
for i in range(M):                          # drawn upwards from the lower end
    end = (0, (i + 1) * S)
    outlines[posts + i] = polygons(same_size([sweep((0, 0), end, pen)]))
    outlines[sides + i] = polygons(same_size([sweep((0, 0), end, [(x * 1.55, y * 1.75) for x, y in pen])]))
    outlines[halves + i] = polygons([[(min(x, 0), y) for x, y in sweep((0, 0), end, pen)]])
    for z, col in enumerate(LAYER):
        layers[FI + z * NP + NI + i] = [(posts + i, hue(mix(col, SHADOW, .1))), (halves + i, hue(mix(col, SHADOW, .41)))]
    layers[FI + (M + 2) * NP + NI + i] = [(sides + i, hue("#10131c")), (posts + i, hue("#35e6ff"))]
casing, core = alloc(NT), alloc(NT)
for i, (x, y) in enumerate(TOP):
    end = (x * ST, y * ST)
    outlines[casing + i] = polygons(same_size([sweep((0, 0), end, octagon(.31 * ST))]))
    outlines[core + i] = polygons([sweep((0, 0), end, octagon(.235 * ST))])
    for z, col in enumerate(LAYER):
        layers[FT + z * NT + i] = [(casing + i, hue(mix(col, SHADOW, .4))), (core + i, hue(mix(col, WHITE, .12)))]
    layers[FT + (M + 2) * NT + i] = [(casing + i, hue("#10131c")), (core + i, hue("#35e6ff"))]
for base, vs, to in ((FI + (M + 1) * NP, ISO + [(0, 2 * z) for z in range(1, M + 1)], ex), (FT + (M + 1) * NT, TOP, (ST, ST))):
    for i, (x, y) in enumerate(vs):
        if x or y:
            outlines[base + i] = polygons(same_size(dashes((0, 0), (x * to[0], y * to[1]), 45, 300, 260)))
            layers[base + i] = [(base + i, hue("#66758c"))]

# -- the frame ---------------------------------------------------------------
TEXT = 480
add = lambda p, x, y: (p[0] + x, p[1] + y)
def arrow(a, b, width=50, head=330):
    k = math.hypot(b[0] - a[0], b[1] - a[1])
    dx, dy = (b[0] - a[0]) / k, (b[1] - a[1]) / k
    return line(a, b, width) + [[add(b, dx * head, dy * head), add(b, -dy * head * .38, dx * head * .38), add(b, dy * head * .38, -dx * head * .38)]]
def ticks(at, k, step, align=.5, first=0): return [t for v in range(first, k + 1, step) for t in write(str(v), *at(v), TEXT, sans, align)]
MINOR, MAJOR, WALL = hue("#e6e9ef"), hue("#c3c9d4"), hue("#eef0f5")
ztop = iso(0, N, M)
xnum, ynum = lambda v: add(iso(v, 0), 330, -400), lambda v: add(iso(0, v), -330, -400)
znum = lambda v: add(iso(0, N, v), -330, 0)
bar = lambda v: [add(iso(0, N, v - 1), -90, 0), add(iso(0, N, v - 1), 90, 0), add(iso(0, N, v), 90, 0), add(iso(0, N, v), -90, 0)]
grid = lambda at, step, w: [q for v in range(0, N + 1) if (v % 5 == 0) == (step == 5) for q in line(at(v, 0), at(v, N), w) + line(at(0, v), at(N, v), w)]
layered(FRAME, [
    (WALL, [[iso(0, N), iso(N, N), iso(N, N, M), ztop], [iso(N, N), iso(N, 0), iso(N, 0, M), iso(N, N, M)]]),
    (hue("#ffffff"), [q for z in range(0, M + 1, 4) for q in line(iso(0, N, z), iso(N, N, z), 34) + line(iso(N, N, z), iso(N, 0, z), 34)]
     + [q for v in range(0, N + 1, 5) for q in line(iso(v, N), iso(v, N, M), 34) + line(iso(N, v), iso(N, v, M), 34)]),
    (hue("#ffffff"), [[iso(0, 0), iso(N, 0), iso(N, N), iso(0, N)]]),
    (MINOR, grid(iso, 1, 16)), (MAJOR, grid(iso, 5, 24)),
    (hue(RED), arrow(iso(0, 0), iso(N + .9, 0)) + ticks(xnum, N, 5) + write("X", *iso(N + 2.1, 0), 700, bold)),
    (hue(GREEN), arrow(iso(0, 0), iso(0, N + .9)) + ticks(ynum, N, 5) + write("Y", *iso(0, N + 2.1), 700, bold)),
    (hue(BLUE), ticks(znum, M, 4, align=1, first=4) + write("Z", *add(ztop, 0, 480), 700, bold)),
    *((hue(LAYER[v]), [bar(v)]) for v in range(1, M + 1))], BOX[0] // 2)
xtop, ytop = lambda v: add(top(v, 0), 0, -480), lambda v: add(top(0, v), -330, 0)
BX = TX + N * ST + 1500
tbar = lambda v, w=130: [(BX - w, TY + (v - 1) * ST), (BX + w, TY + (v - 1) * ST), (BX + w, TY + v * ST), (BX - w, TY + v * ST)]
ztopnum = lambda v: (BX + 260, TY + v * ST)
layered(tFRAME, [
    (hue("#ffffff"), [[top(0, 0), top(N, 0), top(N, N), top(0, N)]]),
    (MINOR, grid(top, 1, 16)), (MAJOR, grid(top, 5, 24)),
    (hue(RED), arrow(top(0, 0), add(top(N, 0), 350, 0)) + ticks(xtop, N, 5) + write("X", *add(top(N, 0), 1000, 0), 700, bold)),
    (hue(GREEN), arrow(top(0, 0), add(top(0, N), 0, 350)) + ticks(ytop, N, 5, align=1) + write("Y", *add(top(0, N), 0, 1000), 700, bold)),
    (hue(BLUE), ticks(ztopnum, M, 4, align=0) + write("Z", BX, TY + M * ST + 560, 700, bold)),
    *((hue(LAYER[v]), [tbar(v)]) for v in range(1, M + 1))], BOX[0] // 2)

# Firefox clips the drawing to the glyphs' own outlines, which it does not paint
for g in (FRAME, tFRAME):
    outlines[g] = polygons([[(x, y), (x + 1, y), (x + 2, y)] for x, y in ((0, BOTTOM), (BOX[0] - 2, BOTTOM + BOX[1]))])

# -- the nozzle, the guides and the values at the cursor -------------------------
def nozzle(k):
    tip = lambda *ps: [(x * k, y * k) for x, y in ps]
    return [(hue("#10131c"), [tip((-.2, -.02), (.2, -.02), (.78, .82), (.78, 2.5), (-.78, 2.5), (-.78, .82))]),
            (hue("#d8a526"), [tip((-.12, .08), (.12, .08), (.64, .86), (.64, 1.12), (-.64, 1.12), (-.64, .86))]),
            (hue("#f6d67a"), [tip((-.12, .08), (-.02, .08), (-.26, .86), (-.26, 1.12), (-.64, 1.12), (-.64, .86))]),
            (hue("#8b94a5"), [tip((-.64, 1.26), (.64, 1.26), (.64, 2.36), (-.64, 2.36))]),
            (hue("#c9cfda"), [tip((-.64, 1.26), (-.26, 1.26), (-.26, 2.36), (-.64, 2.36))])]
layered(NOZZLE, nozzle(S * .78))
ring = lambda r: octagon(r)
layered(tNOZZLE, [(hue("#10131c"), [ring(ST * .55)]), (hue("#f6d67a"), [ring(ST * .42)]), (hue("#10131c"), [ring(ST * .15)])])
def pill(at, v, align=.5):
    x, y = at(v)
    x += (.5 - align) * 2 * (240 if v < 10 else 350)
    def box(rim, k=110):
        wide, high = (330 if v < 10 else 440) + rim, 320 + rim
        return [[(x - wide + k, y - high), (x + wide - k, y - high), (x + wide, y - high + k), (x + wide, y + high - k),
                 (x + wide - k, y + high), (x - wide + k, y + high), (x - wide, y + high - k), (x - wide, y - high + k)]]
    hide = []
    for t in (v - 1, v + 1):
        if at in (xnum, ynum) and t % 5 == 0 and 0 <= t <= N:
            a, b = at(t)
            hide.append([(a - 300, b - 220), (a + 300, b - 220), (a + 300, b + 220), (a - 300, b + 220)])
    return hide + box(80, 140), box(0), write(str(v), x, y, 520, bold)
for block, guide, places, steps_, k in ((LABEL, GUIDE, ((xnum, .5), (ynum, .5), (lambda v: add(iso(0, N, v), 330, 0), 0)), (ex, ey, ez), S),
                                        (tLABEL, tGUIDE, ((xtop, .5), (ytop, 1), (ztopnum, 0)), ((ST, 0), (0, ST), (0, 0)), ST)):
    for i, (at, align) in enumerate(places):
        for v in range(SIZE[i]):
            rim, shape, number = pill(at, v, align)
            layered(block[i] + v, [(hue("#ffffff"), rim), (hue(INKS[i]), shape), (hue("#ffffff"), number)], BOX[0] // 2)
            e = steps_[i]
            back = -1 if i == 0 else 1              # the X guide runs back to the Y axis
            way = dashes((0, 0), (back * v * e[0], back * v * e[1]), 60, 170, 110)
            if way:                                 # its colour is that of the axis it leads to
                layered(guide[i] + v, [(hue("#ffffff"), dashes((0, 0), (back * v * e[0], back * v * e[1]), 120, 1e6, 0)),
                                       (hue([GREEN, RED, BLUE][i]), way)])

# -- letters ------------------------------------------------------------------
def letter(g, ch):
    gs, cm, k = mono.getGlyphSet(), mono.getBestCmap(), EM / mono["head"].unitsPerEm
    if ord(ch) in cm:
        outlines[g] = draw([(mono, cm[ord(ch)], k, 0, 0)])
for i, ch in enumerate(CH):
    letter(SRC + i, ch)
    for block in (COMMENT, PAREN, WORD):
        layers[block + i] = [(SRC + i, hue("#7b8494"))]
for a, col, xx in zip(AXIS, INKS, ("Xx", "Yy", "Zz")):
    for k, ch in enumerate(NUMERIC + xx):
        layers[a + k] = [(src[ch], hue(col))]
outlines[0] = polygons([[(60, 0), (540, 0), (540, 700), (60, 700)]])

# =====================================================================
# 9. Assemble
# =====================================================================
TOTAL = _n
assert TOTAL < 65535, TOTAL
names = [name(i) for i in range(TOTAL)]
empty = Glyph()
empty.numberOfContours = 0
fb = FontBuilder(EM, isTTF=True)
fb.setupGlyphOrder(names)
fb.setupCharacterMap({**{ord(ch): name(src[ch]) for ch in CH}, 9: name(src[" "]), 10: name(src[" "]), 13: name(src[" "])})
fb.setupGlyf({name(i): outlines.get(i, empty) for i in range(TOTAL)})
glyf = fb.font["glyf"]
typed = U(ALL, R(COMMENT, 3 * NC), *(R(a, len(NUMERIC) + 2) for a in AXIS), 0)
for g in set(layers) - typed:               # see same_size()
    parts = [glyf[name(o)] for o, _ in layers[g] if glyf[name(o)].numberOfContours]
    assert not parts or max(x.xMax for x in parts) - min(x.xMin for x in parts) == 2 * BOX[0], g
fb.setupHorizontalMetrics({name(i): (600 if i in typed else BOX[0] if i == PAD else 0, getattr(glyf[name(i)], "xMin", 0) or 0) for i in range(TOTAL)})
fb.setupHorizontalHeader(ascent=ASC, descent=-DESC)
fb.setupNameTable({
    "familyName": "gcode.ttf", "styleName": "Regular", "uniqueFontIdentifier": "gcode.ttf 1.0", "fullName": "gcode.ttf",
    "psName": "gcode-ttf", "version": "Version 1.000",
    "copyright": "Glyph outlines derived from the Liberation fonts 2.1, (c) 2012 Red Hat, Inc., digitized data (c) 2010 Google Corporation.",
    "licenseDescription": "This Font Software is licensed under the SIL Open Font License, Version 1.1.",
    "licenseInfoURL": "https://openfontlicense.org"})
fb.setupOS2(sTypoAscender=ASC, sTypoDescender=-DESC, usWinAscent=ASC, usWinDescent=DESC, fsType=0)
fb.setupPost(keepGlyphNames=False)
font = fb.font
for tag, lay in (("GSUB", L), ("GPOS", P)):
    font[tag] = newTable(tag)
    font[tag].table = lay.finish(tag)
# GSUB and GPOS number their mark filtering sets separately; GDEF has one list
sets = {}
for lay in (L, P):
    inv = {i: s for s, i in lay.filters.items()}
    for lk in lay.order + lay.nested:
        if lk.LookupFlag & 0x10:
            lk.MarkFilteringSet = sets.setdefault(inv[lk.MarkFilteringSet], len(sets))
gdef = ot.GDEF()
gdef.Version = 0x00010002
gdef.AttachList = gdef.LigCaretList = gdef.MarkAttachClassDef = None
gdef.GlyphClassDef = ot.GlyphClassDef()
gdef.GlyphClassDef.classDefs = {name(i): 1 if i in typed or i in (WSP, PAD) or i in R(BACK, SPACES) else 3 for i in range(1, TOTAL)}
gdef.MarkGlyphSetsDef = ot.MarkGlyphSetsDef()
gdef.MarkGlyphSetsDef.MarkSetTableFormat = 1
gdef.MarkGlyphSetsDef.Coverage = [cov(s) for s in sets]
gdef.MarkGlyphSetsDef.MarkSetCount = len(sets)
font["GDEF"] = newTable("GDEF")
font["GDEF"].table = gdef
colr, first = ot.COLR(), {}
colr.Version = 0
colr.BaseGlyphRecordArray, colr.LayerRecordArray = ot.BaseGlyphRecordArray(), ot.LayerRecordArray()
bases, records = [], []
for g in sorted(layers):
    key = tuple(layers[g])
    if key not in first:                    # glyphs that look the same point to the same layers
        first[key] = len(records)
        for o, col in key:
            lr = ot.LayerRecord()
            lr.LayerGlyph, lr.PaletteIndex = name(o), col
            records.append(lr)
    br = ot.BaseGlyphRecord()
    br.BaseGlyph, br.FirstLayerIndex, br.NumLayers = name(g), first[key], len(key)
    bases.append(br)
assert len(records) < 65536, len(records)
colr.BaseGlyphRecordArray.BaseGlyphRecord, colr.LayerRecordArray.LayerRecord = bases, records
colr.BaseGlyphRecordCount, colr.LayerRecordCount = len(bases), len(records)
font["COLR"] = newTable("COLR")
font["COLR"].version, font["COLR"].table = 0, colr
font["CPAL"] = buildCPAL([[(r / 255, g / 255, b / 255, 1) for r, g, b in PALETTE]])

os.makedirs(OUT, exist_ok=True)
ttf, woff = (os.path.join(OUT, "gcode." + x) for x in ("ttf", "woff2"))
font.save(ttf)
# for dbg.py and the tests: register names, and what the final glyphs show
json.dump(dict(chars=CH, registers=REGISTERS, N=N, M=M, iso=ISO, top=TOP, FI=FI, FT=FT, NOZZLE=NOZZLE, tNOZZLE=tNOZZLE,
               LABEL=LABEL, tLABEL=tLABEL, WSP=WSP, SPACES=SPACES, size=SIZE, origin=[OX, OY], torigin=[TX, TY], S=S, ST=ST, passes=L.where),
          open(os.path.join(HERE, "meta.json"), "w"))
print(f"{TOTAL} glyphs, {len(L.order)} passes, {len(layers)} colour glyphs, {len(records)} colour layers, {len(PALETTE)} colours, "
      f"ttf {os.path.getsize(ttf) / 1e3:.0f} kB, {time.time() - T0:.0f}s")
if os.path.exists(woff):
    os.remove(woff)                         # from an earlier build
if "--woff2" in sys.argv:
    woff2.compress(ttf, woff)
    print(f"woff2 {os.path.getsize(woff) / 1e3:.0f} kB, {time.time() - T0:.0f}s")

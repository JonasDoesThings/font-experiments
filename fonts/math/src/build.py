#!/usr/bin/env python3
"""math.ttf - type "12*(3+4)=" and the font draws the answer after the "=". GSUB only.

Every typed character becomes a visible glyph plus an invisible "work" glyph. All
glyphs are marks while the program runs, so a mark filtering set lets each lookup
see only the registers it needs. A number is W digit cells, lowest digit first
(carries then travel in reading order), closed by a tail glyph that holds the sign.
GSUB has no loops, but lookup offsets may be shared: a loop is the same lookup
listed many times, at 4 bytes per pass.
"""
import json
import os
import struct
import sys
import time

from fontTools.colorLib.builder import buildCOLR, buildCPAL
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import otTables as ot
from fontTools.ttLib.tables.DefaultTable import DefaultTable
from fontTools.ttLib.tables._g_l_y_f import Glyph
from fontTools.ttLib.tables.otBase import OTTableWriter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'shared'))
from otl import Layout, name  # noqa: E402

T0 = time.time()
os.environ.setdefault('SOURCE_DATE_EPOCH', '1798761600')   # same input, same file
OUT_DIR = os.path.join(HERE, '..', 'dist')
I, F = 12, 8                # integer and fraction digits
SHOW = 6                    # fraction digits shown; the rest are guard digits
W = I + F + 1               # plus one top cell that must stay 0
ROUNDS = '110100101000'      # 1: this round can also divide
ADDS, MAXPOW = 2, 99        # additions per round, largest exponent
FONT = os.path.join(os.environ.get('LIBERATION', '/usr/share/fonts/truetype/liberation/'), 'LiberationSans-%s.ttf')

_n = 1
def alloc(k):
    global _n
    _n += k
    return _n - k
R = lambda b, k: range(b, b + k)
U = lambda *a: set().union(*[{x} if isinstance(x, int) else set(x) for x in a])
L = Layout()
multi, switch, chain, reverse = L.multi, L.switch, L.chain, L.reverse
_memo = {}
def single(mapping, feature=None):
    """One subtable always: HarfBuzz rejects a GSUB with 16384 subtable visits, loops included."""
    key = frozenset(mapping.items())
    if feature is None and key in _memo: return _memo[key]
    st = ot.SingleSubst(); st.mapping = {name(a): name(b) for a, b in mapping.items()}
    lk = L._add(L._lookup(1, [st]), feature)
    if feature is None: _memo[key] = lk
    return lk
L.single = single
c = 'calt'
RESULT_ONLY = 'RSLT'
kill = lambda gs: multi({g: [] for g in gs})

def prog(f):
    """Record the lookups f() makes, as a list that can be repeated."""
    k = len(L.order); f(); out = L.order[k:]; del L.order[k:]
    return out

def either(*fs):
    """One lookup whose subtables are tried in turn."""
    a, *rest = [prog(f)[0] for f in fs]
    for b in rest:
        assert b.MarkFilteringSet == a.MarkFilteringSet
        a.SubTable += b.SubTable
    a.SubTableCount = len(a.SubTable); L.order.append(a)

# ------------------------------------------------------------------ glyphs
src = TTFont(FONT % 'Regular'); cm = src.getBestCmap()
CH = [x for x in map(chr, [*range(160, 256), *range(32, 127), 0x2212, 0x2013, 0x2014, 0x2018, 0x2019, 0x201c, 0x201d, 0x2026, 0x20ac]) if ord(x) in cm]
ci = {x: i for i, x in enumerate(CH)}
SRC, DISP = alloc(len(CH)), alloc(len(CH))               # typed / while working
# HarfBuzz skips a pass if no glyph ID on the line looks (modulo 4096) like one it needs, and charges
# for it otherwise. So every unit gets its own ID range, and output glyphs come last.
RCH = '0123456789.-overflwundi '; rg = lambda ch: RES + RCH.index(ch)
MARK0 = _n
DIG = alloc(10); DOT, SPC, START, BAD, LP, RP, EQ, NEG, X_ = (alloc(1) for _ in range(9))
PLUS, MINUS, MUL, DIV, POW = (alloc(1) for _ in range(5)); OPS = {PLUS, MINUS, MUL, DIV, POW}
DL = alloc(10 * (W - 1)); DLX, NE = alloc(1), alloc(1); SL = alloc(W)
N = alloc(10)
T = alloc(4); TP_, TN_, TX, TZ = R(T, 4)                 # tail: + - overflow div-by-zero
TM, TL, TV, TVN = (alloc(2) for _ in range(4))           # multiplying, same with digits lost, dividing, borrow
TA, TS, TSN = alloc(2), alloc(2), alloc(2)
TQ, TQP, TMR = alloc(4), alloc(4), alloc(4)              # right operand: of + - * /, of ^, sign on its way to the left
TAILS = set(range(T, _n))
OA = alloc(5); OS = alloc(16)                            # active operator, + left sign
ADD_, SUB_, MUL_, DIV_, POW_ = range(5)
NK = alloc(40); NA, Q = alloc(10), alloc(10); PA = alloc(100)
B, AX, V, S = alloc(10), alloc(100), alloc(1000), alloc(1000)   # multiplier registers
TOK = U(START, BAD, LP, RP, EQ, NEG, OPS, R(T, 4), R(OA, 5))

# ------------------------------------------------------------------ 1. read the text
def read():
    work = {}
    for ch in CH:
        w = {'.': DOT, ' ': SPC, '\u00a0': SPC, '(': LP, ')': RP, '=': EQ, '+': PLUS, '-': MINUS, '\u2212': MINUS, '\u2013': MINUS,
             '*': MUL, '\u00d7': MUL, '\u00b7': MUL, '/': DIV, '\u00f7': DIV, '^': POW, ':': START, ';': START}.get(ch)
        work[ch] = DIG + int(ch) if ch in '0123456789' else w or BAD
    # Safari gives every glyph that comes from a space the width of a space, even those the font has deleted.
    # So a space only becomes a space, and the character after it brings the SPC.
    multi({SRC + i: [DISP + i] if work[ch] == SPC else [DISP + i, work[ch]] for i, ch in enumerate(CH)}, c)
    D0 = U(R(DISP, len(CH))); blank = {DISP + i for i, ch in enumerate(CH) if work[ch] == SPC}; D1 = D0 - blank
    chain([([D1], [D1], [], {}), ([], [D1], [], {0: multi({g: [START, g] for g in D1})})], c, D1)
    chain([([blank], [D1], [], {0: multi({g: [SPC, g] for g in D1})})], c, D0)
    dg = R(DIG, 10); allw = U(work.values(), START)
    chain([([], [{BAD}], [{SPC}, U(dg, DOT, LP)], {0: single({BAD: START})})], c, allw)   # "Total 3*4="
    chain([([], [{EQ}], [dg], {0: single({EQ: START})})], c, allw)                          # "2+2=4": already answered
    # label digits with their place value: fraction forwards, integers backwards
    lab = lambda p: R(DL + 10 * p, 10); f = U(allw, R(DL, 10 * (W - 1)), DLX, NE)
    to = lambda p: single({DIG + d: DL + 10 * p + d if 0 <= p < W - 1 else DLX for d in range(10)})
    gone = single({g: X_ for g in dg})
    switch(dg, [({DOT}, to(F - 1))] + [(lab(p), to(p - 1)) for p in range(F - 1, 0, -1)] + [(U(lab(0), X_), gone)], filt=f | {X_})
    multi({X_: []}, c)
    chain([([lab(p)], [{DOT}], [], {0: single({DOT: BAD})}) for p in range(F)], c, f)       # 1.2.3
    # a dot needs a digit next to it, and "5." loses its dot
    fr = R(DL, 10 * F)
    chain([([], [{DOT}], [fr], {}), ([dg], [{DOT}], [], {0: kill([DOT])}), ([], [{DOT}], [], {0: single({DOT: BAD})})], c, f)
    reverse([([], {DIG + d: DL + 10 * (p + 1) + d if p + 1 < W - 1 else DLX for d in range(10)}, [lab(p)]) for p in range(F, W - 1)]
            + [([], {g: DLX for g in dg}, [{DLX}]), ([], {DIG + d: DL + 10 * F + d for d in range(10)}, [])], c, f)
    al = U(R(DL, 10 * (W - 1)), DLX)
    chain([([], [al], [U(al, DOT)], {}), ([], [al], [], {0: multi({g: [g, NE] for g in al})})], c, f)
    multi({NE: [*R(SL, W), TP_], SPC: [], DOT: []}, c)
    for p in range(W - 1):
        switch([SL + p], [({START, TP_}, single({SL + p: N}))] + [({DL + 10 * p + d}, single({SL + p: N + d})) for d in range(1, 10)], single({SL + p: N}), filt=U(SL + p, lab(p), TP_, START))
    chain([([{DLX}], [{TP_}], [], {0: single({TP_: TX})})], c, {DLX, TP_, TX})
    multi({**{g: [] for g in al}, SL + W - 1: [N]}, c)
    # unary signs, implied multiplication
    un = U(START, LP, EQ, NEG, OPS)
    chain([([un], [{MINUS}], [], {0: single({MINUS: NEG})}), ([un], [{PLUS}], [], {0: kill([PLUS])})], c, TOK)
    chain([([U(R(T, 4), RP)], [{LP}], [], {0: multi({LP: [MUL, LP]})}), ([], [{RP}], [R(T, 4)], {0: multi({RP: [RP, MUL]})})], c, TOK)

# ------------------------------------------------------------------ power bookkeeping
def ops(n): return ''.join('S' + 'M' * int(b) for b in bin(n)[3:])
PWS = sorted({ops(n)[i:] for n in range(1, MAXPOW + 1) for i in range(len(ops(n)) + 1)}, key=lambda s: (len(s), s))
PW = alloc(4 * len(PWS)); pw = lambda s, t: PW + 4 * PWS.index(s) + t    # work left, tail of the base
PWO, PWB = alloc(1), alloc(1)                                            # x^0, unsupported exponent
TPN = alloc(MAXPOW + 1); TPU = alloc(10); G, GX, NZ = (alloc(10) for _ in range(3)); GS, GA, GB = (alloc(1) for _ in range(3))
PWF = alloc(4 * len(PWS))
PWA = U(R(PW, 4 * len(PWS)), PWO, PWB); TOK |= PWA
Tn = set(R(T, 4))
neg = {TP_: TN_, TN_: TP_, TX: TX, TZ: TZ}
act_tail = lambda t: {TP_: TM, TN_: TM + 1}.get(t, t)
def mulsign(a, b): return TZ if TZ in (a, b) else TX if TX in (a, b) else TP_ if a == b else TN_

# ------------------------------------------------------------------ 2. pick operations that are ready
def reduce():
    x = lambda *g: single({i: X_ for i in g})
    chain([([], [{LP}, Tn, {RP}], [], {0: x(LP), 2: x(RP)})], c, TOK)
    multi({X_: []}, c)
    chain([([], [{NEG}, Tn], [U(POW, PWA)], {}), ([], [{NEG}, Tn], [], {0: x(NEG), 1: single(neg)})], c, TOK)
    multi({X_: []}, c)
def ready_add():
    chain([([{START, LP, EQ}, Tn], [{PLUS, MINUS}], [Tn, TOK - U(MUL, DIV, POW, PWA, Tn, R(OA, 5))], {0: single({PLUS: OA + ADD_, MINUS: OA + SUB_})})], c, TOK)
def ready_all(): ready({MUL: OA + MUL_, DIV: OA + DIV_})
def ready_mul(): ready({MUL: OA + MUL_})
def ready(now):
    tight = {MUL, DIV, POW, NEG}
    chain([([TOK - tight - Tn - set(R(OA, 5)), Tn], [set(now)], [Tn, TOK - U(POW, PWA, Tn)], {0: single(now)}),
           ([Tn], [{POW}], [Tn, TOK - U(POW, PWA, Tn)], {0: single({POW: OA + POW_})})], c, TOK)
    ready_add()

# ------------------------------------------------------------------ 3. turn the operands into registers
KD, KR = alloc(16), alloc(1)
def zip_():
    cells, oa = R(N, 10), R(OA, 5); z = U(cells, Tn, oa, R(NK, 40), R(NA, 10), R(Q, 10), R(AX, 100), R(PA, 100))
    kinds = [(0, {OA + ADD_, OA + SUB_}), (1, {OA + MUL_}), (2, {OA + DIV_}), (3, {OA + POW_})]
    switch(cells, [(U(o, R(NK + 10 * k, 10)), single({N + d: NK + 10 * k + d for d in range(10)})) for k, o in kinds], filt=z)
    mark = lambda ops_, m, done: [([], m, [Tn, ops_]), ([], m, [done])]
    reverse(mark({OA + DIV_}, {N + d: Q + d for d in range(10)}, R(Q, 10)) + mark({OA + MUL_}, {N + d: AX + 10 * d for d in range(10)}, R(AX, 100))
            + mark({OA + ADD_, OA + SUB_}, {N + d: NA + d for d in range(10)}, R(NA, 10)), c, z)
    switch(Tn, [(R(NK, 30), single({T + t: TQ + t for t in range(4)})), (R(NK + 30, 10), single({T + t: TQP + t for t in range(4)}))], filt=z)
    # addition works on digit pairs: fetch the left digit, W + 2 glyphs back
    anyz = U(R(NA, 10), R(NK, 10), R(PA, 100), Tn, oa)
    chain([([{NA + a}] + [anyz] * (W + 1), [R(NK, 10)], [], {0: single({NK + b: PA + 10 * a + b for b in range(10)})}) for a in range(10)], c, z)
    single({NK + 10 + b: B + b for b in range(10)}, c)
def power_start():
    tq = R(TQP, 4); nk = R(NK + 30, 10); f = U(nk, tq, OA + POW_, R(TPU, 10), R(TPN, MAXPOW + 1), PWB); z = {NK + 30}
    chain([([{OA + POW_}] + [z] * F + [{NK + 30 + u}, nk] + [z] * (W - F - 2), [{TQP}], [], {0: single({TQP: TPU + u})}) for u in range(10)]
          + [([], [tq], [], {0: single({t: PWB for t in tq})})], c, f)
    chain([([{NK + 30 + t}] + [z] * (W - F - 2), [R(TPU, 10)], [], {0: single({TPU + u: TPN + 10 * t + u for u in range(10)})}) for t in range(10)], c, f)
    multi({g: [] for g in U(nk, OA + POW_)}, c)
    tp = R(TPN, MAXPOW + 1)
    switch(tp, [({t}, single({TPN + n: pw(ops(n), t - T) - PW + PWF if n or t in (TX, TZ) else PWO for n in range(MAXPOW + 1)})) for t in Tn], filt=U(Tn, tp))
    # keep a copy of the base behind the power glyph
    multi({PWF + i: [PW + i] + [GS] * W for i in range(4 * len(PWS))}, c)
    cells = R(N, 10); f = U(cells, GS, R(G, 10)); anyg = f
    chain([([{N + d}] + [anyg] * (W - 1), [{GS}], [], {0: single({GS: G + d})}) for d in range(10)], c, f)
    f = U(cells, R(NZ, 10), Tn, PWO)
    reverse([([], {N + d: NZ + d for d in range(10)}, lk) for lk in ([Tn, {PWO}], [R(NZ, 10)])], c, f)
    one = [N] * F + [N + 1] + [N] * (W - F - 1) + [TP_]
    chain([([], [Tn], [{PWO}], {0: kill(Tn)})], c, U(Tn, PWO))
    multi({**{NZ + d: [] for d in range(10)}, PWO: one}, c)
def power_step():           # one squaring (S) or multiplication by the base (M)
    act = lambda o: {pw(s, t) for s in PWS if s[:1] == o for t in range(4)}; cells = R(N, 10); axs = R(AX, 100)
    to = {N + d: AX + 10 * d for d in range(10)}
    reverse([([], to, [Tn, U(act('S'), act('M'))]), ([], to, [axs])], c, U(cells, axs, Tn, PWA))
    f = U(Tn, PWA)
    chain([([], [Tn], [act('S')], {0: single({t: act_tail(mulsign(t, t)) for t in Tn})})]
          + [([], [Tn], [{pw(s, a - T) for s in PWS if s[:1] == 'M'}], {0: single({t: act_tail(mulsign(t, a)) for t in Tn})}) for a in Tn], c, f)
    # lay out the multiplier: a copy of the value itself, or of the base
    multi({pw(s, t): [pw(s[1:], t)] + [GA if s[0] == 'S' else GB] * W for s in PWS if s for t in range(4)}, c)
    f = U(axs, GA, R(B, 10)); chain([([{AX + 10 * d}] + [f] * (W - 1), [{GA}], [], {0: single({GA: B + d})}) for d in range(10)], c, f)
    f = U(R(G, 10), GB, R(B, 10)); chain([([], [{GB}], [f] * (W - 1) + [{G + d}], {0: single({GB: B + d})}) for d in range(10)], c, f)
def power_end():
    done = {pw('', t) for t in range(4)}
    switch(R(G, 10), [(U(done, R(GX, 10)), single({G + d: GX + d for d in range(10)}))], filt=U(R(G, 10), R(GX, 10), PWA))
    multi({g: [] for g in U(R(GX, 10), done)}, c)
def signs():
    oa, os_, tq = R(OA, 4), R(OS, 16), R(TQ, 4); f = U(Tn, oa, os_, tq)
    multi({NA + d: [] for d in range(10)}, c)
    switch(oa, [({t}, single({OA + k: OS + 4 * k + t - T for k in range(4)})) for t in Tn], filt=f)
    chain([([], [Tn], [os_], {0: kill(Tn)})], c, f)
    # division by zero: no non-zero divisor digit between operator and tail
    dv = R(OS + 12, 4)
    chain([([dv], [tq], [], {0: single({t: TZ for t in tq})})], c, U(dv, tq, R(NK + 21, 9)))
    cases = []
    for k in range(4):
        for a in Tn:
            m = {}
            for b in Tn:
                r = mulsign(a, b)
                if k == MUL_: v = TMR + r - T
                elif r in (TX, TZ): v = r
                elif k == DIV_: v = TV + r - T
                else: v = (TA if a == (neg[b] if k == SUB_ else b) else TS) + (a - T)
                m[TQ + b - T] = v
            cases.append(({OS + 4 * k + a - T}, single(m)))
    switch(tq, cases, filt=U(os_, tq))
    mo = R(OS + 8, 4)
    switch(mo, [({TMR + t}, single({o: (TM, TM + 1, TX, TZ)[t] for o in mo})) for t in range(4)], ahead=True, filt=U(mo, R(TMR, 4)))
    multi({**{OS + 4 * k + t: [] for k in (0, 1) for t in range(4)}, **{TMR + t: [] for t in range(4)}, **{OS + 12 + t: [KD, KR] for t in range(4)}}, c)

# ------------------------------------------------------------------ 4. addition and subtraction
VA, VS, UU = alloc(19), alloc(19) + 9, alloc(30) + 10
def add():
    pa = R(PA, 100); va, vs, uu = R(VA, 19), R(VS - 9, 19), R(UU - 10, 30)
    reverse([([], {PA + 10 * a + b: VS + a - b for a in range(10) for b in range(10)}, [U(R(TS, 2), vs)]),
             ([], {PA + 10 * a + b: VA + a + b for a in range(10) for b in range(10)}, [])], c, U(pa, va, vs, TAILS))
    def carry():
        v = {**{VA + i: i for i in range(19)}, **{VS + i: i for i in range(-9, 10)}}
        switch(v, [({UU + u for u in range(-10, 30 - 10) if u // 10 == k}, single({g: UU + i + k for g, i in v.items()})) for k in (-1, 1)],
               single({g: UU + i for g, i in v.items()}), filt=U(va, vs, uu, TAILS))
    carry()
    chain([([R(UU - 10, 10)], [R(TS, 2)], [], {0: single({TS: TSN, TS + 1: TSN + 1})})], c, U(uu, TAILS))
    reverse([([], {UU + u: VS - u % 10 for u in range(-10, 20)}, [U(R(TSN, 2), vs)]), ([], {UU + u: N + u % 10 for u in range(-10, 20)}, [])], c, U(uu, vs, R(N, 10), TAILS))
    carry()
    single({**{UU + u: N + u % 10 for u in range(-10, 20)}, TA: TP_, TA + 1: TN_, TS: TP_, TS + 1: TN_, TSN: TN_, TSN + 1: TP_}, c)
def check():
    chain([([R(N + 1, 9)], [{TP_, TN_}], [], {0: single({TP_: TX, TN_: TX})})], c, U(R(N, 10), TAILS))

# ------------------------------------------------------------------ 5. multiplication
# [cells: A digit, X digit][tail][digits of B left]; per digit m of B, lowest first: X += A * m, then X /= 10 or A *= 10.
# The line is charged for every glyph a filter skips, per rule tried, so neighbours that interact sit side by side.
b_, ax, v_, s_ = R(B, 10), R(AX, 100), R(V, 1000), R(S, 1000)
DD = [(a, x) for a in range(10) for x in range(10)]
V0 = {V + 100 * m for m in range(1, 10)}                 # zero cells stay as they are unless a carry or digit arrives
ZV = {**{S + 100 * a + z: (a, z) for a in range(10) for z in range(100)}, **{AX + 10 * a + x: (a, x) for a, x in DD}, **{g: (0, 0) for g in V0}}
def mul_acc():              # a zero digit of B skips all of this
    reverse([([], {AX + i: V + 100 * m + i for i in range(100)}, [U(B + m, R(V + 100 * m, 100))]) for m in range(1, 10)], c, U(ax, v_, b_))
    chain([([], [TAILS, b_], [], {1: kill(b_)})], c, U(TAILS, b_))
    add = lambda k, skip=(): single({V + 100 * m + 10 * a + x: S + 100 * a + x + a * m + k for m in range(1, 10) for a, x in DD if V + 100 * m + 10 * a + x not in skip})
    f = U(v_, s_, TAILS)
    either(lambda: switch(v_, [({S + 100 * a + 10 * k + d for a, d in DD}, add(k)) for k in range(1, 10)], filt=f),
           lambda: chain([([], [set(v_) - V0 - set(R(V, 100))], [], {0: add(0, V0)})], c, f))
def mul_right():            # fraction digits of B
    mul_acc()
    f = U(ZV, TAILS); near = lambda d: {g for g, (a, z) in ZV.items() if z % 10 == d}
    todo = {g: v for g, v in ZV.items() if v[1]} | {S + 100 * a: (a, 0) for a in range(10)}
    either(lambda: switch(set(ZV), [(near(d), single({g: AX + 10 * a + d for g, (a, z) in ZV.items()})) for d in range(1, 10)], ahead=True, filt=f),
           lambda: switch(set(todo), [(near(0), single({g: AX + 10 * a for g, (a, z) in todo.items()}))], single({g: AX + 10 * a + z // 10 for g, (a, z) in todo.items()}), ahead=True, filt=f))
    single({g: AX for g in V0}, c)
def mul_left():             # integer digits of B
    chain([([], [R(TL, 2)], [R(B + 1, 9)], {0: single({TL: TX, TL + 1: TX})})], c, U(b_, TAILS))
    mul_acc(); f = U(ZV, TAILS)
    chain([([{S + 100 * a + z for a in range(10) for z in range(10, 100)}], [U(R(TM, 2), R(TL, 2))], [], {0: single({TM: TX, TM + 1: TX, TL: TX, TL + 1: TX})})], c, f)
    chain([([{g for g, (a, z) in ZV.items() if a}], [R(TM, 2)], [], {0: single({TM: TL, TM + 1: TL + 1})})], c, f)
    to = lambda n: {g: AX + 10 * n + z % 10 for g, (a, z) in ZV.items() if n or AX + 10 * n + z % 10 != g}
    reverse([([{g for g, (a, z) in ZV.items() if a == n}], to(n), []) for n in range(1, 10)] + [([], {g: h for g, h in to(0).items() if g not in V0}, [])], c, f)
    single({g: AX for g in V0}, c)
def mul_end(): multi({**{g: [] for g in b_}, **{AX + 10 * a + x: [N + x] for a, x in DD}, TM: [TP_], TM + 1: [TN_], TL: [TP_], TL + 1: [TN_]}, c)

# ------------------------------------------------------------------ 6. long division, one quotient digit as 8+4+2+1
# [numerator digits left][KD: current digit][quotient so far][cells: B digit, remainder digit][tail]
BR, BN, EE, CC, XC, BX = alloc(100), alloc(100), alloc(900), alloc(10), alloc(1), alloc(1)
q_, br, bn, ee, kd = R(Q, 10), R(BR, 100), R(BN, 100), R(EE, 900), R(KD, 16)
def div_take(): chain([([], [q_, kd], [], {0: kill(q_)})], c, U(q_, kd))
def div_start():
    single({NK + 20 + b: BR + 10 * b for b in range(10)}, c); div_take()          # the top digit is always 0
    # the remainder is at most one digit longer than the divisor: drop the cells above that
    f = U(br, BX, KR, TAILS)
    reverse([([], {BR: BX}, [U(TAILS, BX)])], c, f)
    chain([([], [U(br, KR), {BX}], [], {1: single({BX: BR})})], c, f)      # both are input, so this cannot cascade
    multi({BX: []}, c)
def div_shift():            # remainder = remainder * 10 + KD
    to = lambda d: {BR + 10 * b + r: BR + 10 * b + d for b, r in DD if r != d}
    reverse([([{BR + 10 * b + d for b in range(10)} | {KD + d}], to(d), []) for d in range(10)], c, U(br, kd))
    single({k: KD for k in kd}, c)
def div_pull():
    switch(kd, [({Q + d}, single({k: KD + d for k in kd})) for d in range(10)], filt=U(q_, kd)); div_take(); div_shift()
def div_sub(k):             # if R >= k*B: R -= k*B, q += k
    def f():
        e = [(b, r, j) for b, r in DD for j in range(9)]; eg = lambda b, r, j: EE + 100 * j + 10 * b + r
        out = lambda j: {eg(b, r, i) for b, r, i in e if -((r - k * b - i) // 10) == j}
        mp = lambda j: single({BR + i: EE + 100 * j + i for i in range(100)})
        f = U(br, ee, KR); some = R(BR + 1, 99)          # cells that are not 0 in both divisor and remainder
        either(lambda: switch(br, [(out(j), mp(j)) for j in range(1, 9) if out(j)], filt=f), lambda: chain([([], [some], [], {0: mp(0)})], c, f))
        chain([([U(*[out(j) for j in range(1, 10)])], [R(TV, 2)], [], {0: single({TV: TVN, TV + 1: TVN + 1})})], c, U(ee, br, TAILS))
        reverse([([], {eg(b, r, i): BN + 10 * b + r for b, r, i in e}, [U(bn, R(TVN, 2))]),
                 ([], {eg(b, r, i): BR + 10 * b + (r - k * b - i) % 10 for b, r, i in e}, [])], c, U(ee, bn, some, TAILS))
        chain([([], [kd], [some], {0: single({KD + i: KD + min(i + k, 9) for i in range(16)})})], c, U(kd, some, bn, TAILS))
        single({**{BN + i: BR + i for i in range(100)}, TVN: TV, TVN + 1: TV + 1}, c)
    return f
def div_high(): multi({KD: [KD], **{KD + q: [KD, XC] for q in range(1, 16)}}, c)  # quotient digit beyond the top cell
def div_emit(): multi({KD + q: [KD, CC + min(q, 9)] for q in range(16)}, c)
def div_end():
    chain([([{XC}], [R(TV, 2)], [], {0: single({TV: TX, TV + 1: TX})})], c, U(XC, TAILS))
    multi({**{g: [] for g in U(kd, KR, br, XC)}, **{CC + d: [N + d] for d in range(10)}, TV: [TP_], TV + 1: [TN_]}, c)

# ------------------------------------------------------------------ 7. write the answer
OUT = alloc(len(CH)); RES = alloc(len(RCH))
LB = alloc(11 * W); SD = alloc(11 * W); HEAD, PT, SG, TR, GAP = alloc(4), alloc(1), alloc(1), alloc(1), alloc(1)
HIDE = alloc(1)
def answer():
    f = U(TOK)
    # only if exactly one number is left between the start and the "="
    chain([([U(START, EQ, R(HEAD, 4)), {t}], [{EQ}], [], {0: single({EQ: HEAD + t - T})}) for t in Tn], c, f | set(R(HEAD, 4)) | {EQ})
    hd = R(HEAD, 4); cells = R(N, 10); lb = R(LB, 11 * W)
    f = U(cells, lb, TAILS, hd)
    L.tree(list(cells), [(R(LB + 11 * p, 11), single({N + d: LB + 11 * (p + 1) + d for d in range(10)})) for p in range(W - 1)], single({N + d: LB + d for d in range(10)}), width=6, filt=f)
    g = F - SHOW
    switch([LB + 11 * p + d for p in range(g, W) for d in range(10)], [(U(R(LB + 11 * (g - 1) + 5, 5), [LB + 11 * p + 10 for p in range(W)]),
           single({LB + 11 * p + d: LB + 11 * p + d + 1 for p in range(g, W) for d in range(10)}))], filt=f)
    sl = lambda p: SD + 11 * p + 10
    body = [sl(p) for p in range(W - 1, F - 1, -1)] + [PT] + [sl(p) for p in range(F - 1, g - 1, -1)]
    gap = GAP                                               # a mark for now: filters cannot skip other glyphs
    multi({HEAD: [gap, TR, *body], HEAD + 1: [gap, SG, TR, *body], HEAD + 2: [gap] + [rg(x) for x in 'overflow'], HEAD + 3: [gap] + [rg(x) for x in 'undefined']}, c)
    for p in range(g, W):
        switch([sl(p)], [(U(LB + 11 * p + d, [LB + 11 * p + 10] if d == 0 else []), single({sl(p): SD + 11 * p + d})) for d in range(10)], filt=U(sl(p), R(LB + 11 * p, 11)))
    sd = [SD + 11 * p + d for p in range(W) for d in range(10)]; f = U(sd, PT, SG, TR)
    chain([([{TR}], [{SD + 11 * p for p in range(F + 1, W)}], [], {0: single({SD + 11 * p: TR for p in range(F + 1, W)})})], c, f)
    fz = {**{SD + 11 * p: TR for p in range(g, F)}, PT: TR}
    last = {SD + 11 * g: TR}
    reverse([([], last, []), ([], fz, [{TR}])], c, f)
    multi({TR: []}, c)
    chain([([], [{SG}], [{SD + 11 * F}, {PT}], {}), ([], [{SG}], [{SD + 11 * F}], {0: kill([SG])})], c, U(sd, PT, SG))

def result_only():
    display = set(R(DISP, len(CH)))
    spaces = {DISP + ci[ch] for ch in (' ', '\u00a0') if ch in ci}
    # GAP marks an emitted answer. Walk back to its START or preceding equals,
    # skipping spaces so the next pass can keep whitespace before the expression.
    reverse([([], {g: HIDE for g in display - spaces}, [{GAP, HIDE}])], RESULT_ONLY,
            U(display - spaces, GAP, HIDE, START, EQ))
    chain([([{HIDE}], [spaces], [], {0: single({g: HIDE for g in spaces})})],
          RESULT_ONLY, U(display, HIDE, GAP))
    multi({GAP: []}, RESULT_ONLY)

MARKS = set(range(MARK0, _n)) - set(R(OUT, len(CH))) - set(R(RES, len(RCH)))
def finish():
    m = {DISP + i: [OUT + i] for i in range(len(CH))}
    m.update({SD + 11 * p + d: [rg(str(d))] for p in range(W) for d in range(10)}); m.update({PT: [rg('.')], SG: [rg('-')], GAP: [rg(' ')]})
    junk = MARKS - set(m)
    multi({**m, **{g: [] for g in junk}}, c)

# ------------------------------------------------------------------ the program
P = {f.__name__: prog(f) for f in (read, reduce, ready_all, ready_mul, ready_add, zip_, power_start, power_step, power_end, signs, add, check,
     mul_right, mul_left, mul_end, div_start, div_pull, div_shift, div_high, div_emit, div_end, answer, result_only, finish)}
SUBS = sum((prog(div_sub(k)) for k in (8, 4, 2, 1)), [])
adds = P['reduce'] + P['ready_add'] + P['zip_'] + P['signs'] + P['add'] + P['check']
def rnd(div):
    return (P['reduce'] + P['ready_all' if div else 'ready_mul'] + P['zip_'] + P['power_start'] + P['power_step'] + P['signs'] + P['add']
            + P['mul_right'] * F + P['mul_left'] * I + P['mul_end']
            + (P['div_start'] + sum(((P['div_pull'] if i < W - 1 else P['div_shift']) + SUBS + P['div_emit' if i >= F - 1 else 'div_high']
                                     for i in range(W - 1 + F)), []) + P['div_end']) * div
            + P['power_end'] + P['check'] + adds * ADDS)
order = P['read'] + sum((rnd(int(d)) for d in ROUNDS), []) + P['reduce'] * 3 + P['answer'] + P['result_only'] + P['finish']
visits = sum(len(l.SubTable) for l in order + L.nested); assert visits < 16384, visits

# ------------------------------------------------------------------ font file
fb = FontBuilder(1000, isTTF=True); names = ['.notdef'] + [name(i) for i in range(1, _n)]
fb.setupGlyphOrder(names); fb.setupCharacterMap({ord(ch): name(SRC + i) for i, ch in enumerate(CH)})
glyphs, adv = {n: Glyph() for n in names}, {n: 0 for n in names}
def draw(g, font, ch):
    gs = font.getGlyphSet(); n = font.getBestCmap()[ord({'-': '\u2212'}.get(ch, ch) if g >= RES else ch)]; k = 1000 / font['head'].unitsPerEm
    r = DecomposingRecordingPen(gs); gs[n].draw(r); p = TTGlyphPen(None); r.replay(TransformPen(p, (k, 0, 0, k, 0, 0)))
    glyphs[name(g)] = p.glyph(); adv[name(g)] = round(gs[n].width * k)
bold = TTFont(FONT % 'Bold')
for i, ch in enumerate(CH): draw(OUT + i, src, ch); draw(SRC + i, src, ch)
for i, ch in enumerate(RCH): draw(RES + i, bold, ch)
fb.setupGlyf(glyphs); fb.setupHorizontalMetrics({n: (adv[n], getattr(glyphs[n], 'xMin', 0) if glyphs[n].numberOfContours else 0) for n in names})
fb.setupHorizontalHeader(ascent=905, descent=-212); fb.setupNameTable({
    'familyName': 'math.ttf', 'styleName': 'Regular', 'uniqueFontIdentifier': 'math.ttf 1.0', 'fullName': 'math.ttf',
    'psName': 'math-ttf', 'version': 'Version 1.000',
    'copyright': 'Glyph outlines derived from the Liberation fonts 2.1, (c) 2012 Red Hat, Inc., digitized data (c) 2010 Google Corporation.',
    'licenseDescription': 'This Font Software is licensed under the SIL Open Font License, Version 1.1.',
    'licenseInfoURL': 'https://openfontlicense.org'})
fb.setupOS2(sTypoAscender=905, sTypoDescender=-212, usWinAscent=905, usWinDescent=212); fb.setupPost(keepGlyphNames=False)
font = fb.font
font['COLR'] = buildCOLR({name(RES + i): [(name(RES + i), 0)] for i in range(len(RCH) - 1)}, version=0); font['CPAL'] = buildCPAL([[(.16, .48, .93, 1)]])

uniq = []; seen = {}
for lk in L.nested + order:
    if id(lk) not in seen: seen[id(lk)] = len(uniq); uniq.append(lk)
nest = {id(lk): i for i, lk in enumerate(L.nested)}
def data(st):
    for cs in [st] + [x for x in getattr(st, 'ChainSubClassSet', None) or [] if x]:
        for ru in getattr(cs, 'ChainSubClassRule', [cs]):
            for r in getattr(ru, 'SubstLookupRecord', None) or []:
                if not isinstance(r.LookupListIndex, int): r.LookupListIndex = nest[id(r.LookupListIndex)]
    w = OTTableWriter(tableTag='GSUB'); w['LookupType'] = type('Ref', (), {'setValue': lambda self, v: None})(); st.compile(w, font); return w.getAllData()
body, heads, pool = b'', [], {}
index = [seen[id(lk)] for lk in L.nested + order]; H = 2 + 2 * len(index)
for lk in uniq:
    subs = []
    for st in lk.SubTable:
        d = data(st)
        if d not in pool: pool[d] = len(body); body += d + b'\0' * (len(d) % 2)
        subs.append((st.LookupType if hasattr(st, 'LookupType') else lk.LookupType, pool[d], len(d)))
    heads.append((lk, subs))
size = [8 + 2 * len(s) + 8 * len(s) for _, s in heads]; at = []; p = H
for s in size: at.append(p); p += s
assert p < 65536, ('lookup list too long', p)
ll = struct.pack('>H', len(index)) + b''.join(struct.pack('>H', at[i]) for i in index)
for (lk, subs), a in zip(heads, at):
    k = len(subs); ll += struct.pack('>HHH', 7, 0x10 if lk.LookupFlag else 0, k) + b''.join(struct.pack('>H', 8 + 2 * k + 8 * j) for j in range(k)) + struct.pack('>H', getattr(lk, 'MarkFilteringSet', 0) or 0)
    for j, (ty, o, _) in enumerate(subs): ll += struct.pack('>HHI', 1, ty, p - (a + 8 + 2 * k + 8 * j) + o)
ll += body
tags = sorted(L.top)
records = struct.pack('>H', len(tags))
tables = b''
for tag in tags:
    lookup_ids = {id(lk) for lk in L.top[tag]}
    indices = [i for i, lk in enumerate(order, len(L.nested)) if id(lk) in lookup_ids]
    records += struct.pack('>4sH', tag.encode('ascii'), 2 + 6 * len(tags) + len(tables))
    tables += struct.pack(f'>HH{len(indices)}H', 0, len(indices), *indices)
feat = records + tables
lang = struct.pack(f'>HHH{len(tags)}H', 0, 0xFFFF, len(tags), *range(len(tags)))
script = struct.pack('>HH', 4, 0) + lang
scr = struct.pack('>H4sH4sH', 2, b'DFLT', 14, b'latn', 14) + script
gsub = struct.pack('>HHHHH', 1, 0, 10, 10 + len(scr), 10 + len(scr) + len(feat))
assert 10 + len(scr) + len(feat) < 65536
gsub += scr + feat + ll
# HarfBuzz validates at most 64 bytes of work per byte of table. Loops are validated once per pass, so pad.
visit = sum(size[i] + sum(n for _, _, n in heads[i][1]) for i in index); need = visit // 64 * 5 // 4
gsub += b'\0' * max(0, need - len(gsub))
t = font['GSUB'] = DefaultTable('GSUB'); t.data = gsub
gd = newTable('GDEF'); gd.table = ot.GDEF(); gd.table.Version = 0x00010002
for a in ('AttachList', 'LigCaretList', 'MarkAttachClassDef'): setattr(gd.table, a, None)
marks = U(R(DISP, len(CH)), MARKS)
gd.table.GlyphClassDef = ot.GlyphClassDef(); gd.table.GlyphClassDef.classDefs = {name(g): 3 if g in marks else 1 for g in range(1, _n)}
ms = gd.table.MarkGlyphSetsDef = ot.MarkGlyphSetsDef(); ms.MarkSetTableFormat = 1; ms.Coverage = []
for f in L.filters:
    cv = ot.Coverage(); cv.glyphs = [name(g) for g in sorted(f)]; ms.Coverage.append(cv)
ms.MarkSetCount = len(ms.Coverage); font['GDEF'] = gd
os.makedirs(OUT_DIR, exist_ok=True)
ttf, woff = (os.path.join(OUT_DIR, 'math.' + x) for x in ('ttf', 'woff2'))
font.save(ttf); f = TTFont(ttf); f.flavor = 'woff2'; f.save(woff)
# for dbg.py and the tests: what the final glyphs show, register names, which unit a pass belongs to
regs = sorted((v, k) for k, v in list(globals().items()) if isinstance(v, int) and k.rstrip('_').isupper() and len(k) < 6 and MARK0 <= v < _n)
unit = {seen[id(lk)]: k for k, v in [*P.items(), ('div_sub', SUBS)] for lk in v}
json.dump(dict(text={OUT + i: ch for i, ch in enumerate(CH)}, answer={RES + i: ch for i, ch in enumerate(RCH)}, registers=regs,
               nested=len(L.nested), passes=[unit[i] for i in index[len(L.nested):]]), open(os.path.join(HERE, 'meta.json'), 'w'))
print(f'{_n} glyphs, {len(order)} passes, {visits} subtable visits, {len(uniq)} distinct lookups, rules {len(body)/1e3:.0f} kB, '
      f'GSUB {len(gsub)/1e3:.0f} kB, woff2 {os.path.getsize(woff)/1e3:.0f} kB, {time.time()-T0:.0f}s')

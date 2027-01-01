"""Tiny DSL over fontTools' otTables. Glyphs are plain ints (glyph IDs).

Every glyph except the "view source" ones is a GDEF *mark*. That buys us two
things: mark filtering sets let any lookup look at just the glyphs it cares
about, and mark-to-mark attachment lets GPOS place a glyph relative to any
earlier glyph, which is what makes 2D layout possible.
"""
import sys

from fontTools.ttLib.tables import otTables as ot


def name(g):
    return "g%05d" % g


_cov = {}


def cov(glyphs):
    key = frozenset(glyphs)
    assert key, "empty coverage"
    c = _cov.get(key)
    if c is None:
        c = ot.Coverage()
        c.glyphs = [name(g) for g in sorted(key)]
        _cov[key] = c
    return c


class Layout:
    def __init__(self):
        self.top = {}       # feature tag -> [Lookup]
        self.order = []     # top level lookups, in order of application
        self.nested = []
        self.filters = {}   # frozenset -> index
        self._shared = {}
        self.flag = 0       # LookupFlag of the lookups added from now on
        self.where = []     # generator line of each pass, for the profiler

    # -- lookups -----------------------------------------------------------
    def _lookup(self, type_, subtables, filt=None):
        lk = ot.Lookup()
        lk.LookupType = type_
        lk.LookupFlag = self.flag
        if filt is not None:
            lk.LookupFlag |= 0x10
            lk.MarkFilteringSet = self.filters.setdefault(
                frozenset(filt), len(self.filters))
        lk.SubTable = subtables
        lk.SubTableCount = len(subtables)
        return lk

    def _add(self, lk, feature):
        if feature is None:
            self.nested.append(lk)
        else:
            self.order.append(lk)
            f = sys._getframe(1)
            while f.f_code.co_filename == __file__:
                f = f.f_back
            self.where.append(f.f_lineno)
            self.top.setdefault(feature, []).append(lk)
        return lk

    # -- GSUB builders -------------------------------------------------------
    def single(self, mapping, feature=None, filt=None):
        """One-to-one. Constant deltas compile to a handful of bytes."""
        if feature is None and filt is None:
            key = ("s", frozenset(mapping.items()))
            if key in self._shared:
                return self._shared[key]
        # split by delta so that block moves stay tiny, unless that explodes
        by = {}
        for a, b in mapping.items():
            by.setdefault(b - a, {})[a] = b
        parts = list(by.values()) if len(by) <= 4 else [mapping]
        subs = []
        for p in parts:
            st = ot.SingleSubst()
            st.mapping = {name(a): name(b) for a, b in p.items()}
            subs.append(st)
        lk = self._add(self._lookup(1, subs, filt), feature)
        if feature is None and filt is None:
            self._shared[key] = lk
        return lk

    def multi(self, mapping, feature=None, filt=None):
        """One-to-many, or one-to-none (delete)."""
        st = ot.MultipleSubst()
        st.mapping = {name(a): [name(b) for b in bs] for a, bs in mapping.items()}
        return self._add(self._lookup(2, [st], filt), feature)

    def alternates(self, mapping, feature):
        st = ot.AlternateSubst()
        st.alternates = {name(a): [name(b) for b in bs] for a, bs in mapping.items()}
        return self._add(self._lookup(3, [st]), feature)

    def ligatures(self, mapping, feature=None):
        st = ot.LigatureSubst()
        st.ligatures = {}
        for seq in sorted(mapping, key=lambda s: (-len(s), s)):
            lig = ot.Ligature()
            lig.Component = [name(g) for g in seq[1:]]
            lig.CompCount = len(seq)
            lig.LigGlyph = name(mapping[seq])
            st.ligatures.setdefault(name(seq[0]), []).append(lig)
        return self._add(self._lookup(4, [st]), feature)

    def chain(self, rules, feature="calt", filt=None):
        """rules: (backtrack, input, lookahead, {index: nested lookup}).
        Contexts are written in reading order; the first matching rule wins."""
        subs = []
        for back, inp, look, acts in rules:
            st = ot.ChainContextSubst()
            st.Format = 3
            st.BacktrackCoverage = [cov(s) for s in reversed(back)]
            st.BacktrackGlyphCount = len(back)
            st.InputCoverage = [cov(s) for s in inp]
            st.InputGlyphCount = len(inp)
            st.LookAheadCoverage = [cov(s) for s in look]
            st.LookAheadGlyphCount = len(look)
            st.SubstLookupRecord = []
            for i, lks in sorted(acts.items()):
                for lk in lks if isinstance(lks, list) else [lks]:
                    r = ot.SubstLookupRecord()
                    r.SequenceIndex = i
                    r.LookupListIndex = lk   # resolved in finish()
                    st.SubstLookupRecord.append(r)
            st.SubstCount = len(st.SubstLookupRecord)
            subs.append(st)
        return self._add(self._lookup(6, subs, filt), feature)

    def switch(self, inputs, cases, default=None, ahead=False, feature="calt", filt=None):
        """`inputs` glyph, decided by the one neighbour before (or after) it.
        cases: [(disjoint neighbour set, nested lookup)], most common first.
        One class-based subtable, however many cases there are."""
        st = ot.ChainContextSubst()
        st.Format = 2
        st.Coverage = cov(inputs)
        classes = {}
        for i, (near, _) in enumerate(cases, 1):
            for g in near:
                assert g not in classes, "cases overlap"
                classes[g] = i
        near_def, in_def, empty = ot.ClassDef(), ot.ClassDef(), ot.ClassDef()
        near_def.classDefs = {name(g): k for g, k in classes.items()}
        in_def.classDefs = {name(g): 1 for g in inputs}
        empty.classDefs = {}
        st.BacktrackClassDef = empty if ahead else near_def
        st.InputClassDef = in_def
        st.LookAheadClassDef = near_def if ahead else empty
        cs = ot.ChainSubClassSet()
        cs.ChainSubClassRule = []
        todo = [([i], lk) for i, (_, lk) in enumerate(cases, 1)]
        if default is not None:
            todo.append(([], default))
        for ctx, lk in todo:
            ru = ot.ChainSubClassRule()
            ru.Backtrack = [] if ahead else ctx
            ru.LookAhead = ctx if ahead else []
            ru.Input = []
            ru.BacktrackGlyphCount, ru.LookAheadGlyphCount = len(ru.Backtrack), len(ru.LookAhead)
            ru.InputGlyphCount = 1
            ru.SubstLookupRecord = []
            for k in lk if isinstance(lk, list) else [lk] if lk is not None else []:
                rec = ot.SubstLookupRecord()
                rec.SequenceIndex, rec.LookupListIndex = 0, k
                ru.SubstLookupRecord.append(rec)
            ru.SubstCount = len(ru.SubstLookupRecord)
            cs.ChainSubClassRule.append(ru)
        cs.ChainSubClassRuleCount = len(cs.ChainSubClassRule)
        st.ChainSubClassSet = [None, cs]
        st.ChainSubClassSetCount = 2
        return self._add(self._lookup(6, [st], filt), feature)

    def tree(self, inputs, cases, default=None, width=25, filt=None, feature="calt"):
        """Same as switch(), but for hundreds of cases: find the group first, then
        the case. HarfBuzz tries rules one by one, so this is a 10x speedup."""
        groups = []
        for i in range(0, len(cases), width):
            part = cases[i:i + width]
            near = set().union(*(n for n, _ in part))
            groups.append((near, self.switch(inputs, part, feature=None, filt=filt)))
        return self.switch(inputs, groups, default, filt=filt, feature=feature)

    def reverse(self, rules, feature="calt", filt=None):
        """Right-to-left pass. rules: (backtrack, {in: out}, lookahead)."""
        subs = []
        for back, mapping, look in rules:
            st = ot.ReverseChainSingleSubst()
            st.Format = 1
            keys = sorted(mapping)
            st.Coverage = cov(keys)
            st.BacktrackCoverage = [cov(s) for s in reversed(back)]
            st.BacktrackGlyphCount = len(back)
            st.LookAheadCoverage = [cov(s) for s in look]
            st.LookAheadGlyphCount = len(look)
            st.GlyphCount = len(keys)
            st.Substitute = [name(mapping[k]) for k in keys]
            subs.append(st)
        return self._add(self._lookup(8, subs, filt), feature)

    # -- a finite state machine as one lookup ----------------------------------
    def dfa(self, states, start, kinds, events, ev_base, init=None, feature="calt"):
        """`states`: list, most common first. `kinds`: {marker glyph: block}; the
        marker becomes block+state. `events`: {glyph: fn(state) -> state}; an
        event becomes ev_base+new state, so it carries the state onwards."""
        index = {s: i for i, s in enumerate(states)}
        init = init or {}
        kinds = {k: b if isinstance(b, tuple) else (b, lambda s: s) for k, b in kinds.items()}
        if not isinstance(ev_base, dict):
            ev_base = {e: ev_base for e in events}
        inputs = set(kinds) | set(events)
        filt = set(inputs)
        rules = []
        maps = {}
        for s in states:
            i = index[s]
            m = {k: b + index[fn(s)] for k, (b, fn) in kinds.items()}
            for e, fn in events.items():
                m[e] = ev_base[e] + index[fn(s)]
            maps[s] = self.single(m)
            back = {b + i for b, _ in kinds.values()} | {b + i for b in ev_base.values()} \
                | set(init.get(s, ()))
            filt |= back
            rules.append((back, maps[s]))
        return self.switch(inputs, rules, maps[start], feature=feature, filt=filt)

    # -- output ----------------------------------------------------------------
    def finish(self, tag):
        lookups = self.order + self.nested
        idx = {id(lk): i for i, lk in enumerate(lookups)}
        for lk in lookups:
            for st in lk.SubTable:
                recs = list(getattr(st, "SubstLookupRecord", []))
                for cs in getattr(st, "ChainSubClassSet", []):
                    for ru in cs.ChainSubClassRule if cs else []:
                        recs += ru.SubstLookupRecord
                for r in recs:
                    r.LookupListIndex = idx[id(r.LookupListIndex)]
        table = getattr(ot, tag)()
        table.Version = 0x00010000
        ll = ot.LookupList()
        ll.Lookup = lookups
        ll.LookupCount = len(lookups)
        table.LookupList = ll
        fl = ot.FeatureList()
        fl.FeatureRecord = []
        for t in sorted(self.top):
            fr = ot.FeatureRecord()
            fr.FeatureTag = t
            fr.Feature = ot.Feature()
            fr.Feature.FeatureParams = None
            fr.Feature.LookupListIndex = [idx[id(lk)] for lk in self.top[t]]
            fr.Feature.LookupCount = len(fr.Feature.LookupListIndex)
            fl.FeatureRecord.append(fr)
        fl.FeatureCount = len(fl.FeatureRecord)
        table.FeatureList = fl
        sl = ot.ScriptList()
        sl.ScriptRecord = []
        for s in ("DFLT", "latn"):
            sr = ot.ScriptRecord()
            sr.ScriptTag = s
            sr.Script = ot.Script()
            ls = ot.DefaultLangSys()
            ls.ReqFeatureIndex = 0xFFFF
            ls.LookupOrder = None
            ls.FeatureIndex = list(range(fl.FeatureCount))
            ls.FeatureCount = fl.FeatureCount
            sr.Script.DefaultLangSys = ls
            sr.Script.LangSysRecord = []
            sr.Script.LangSysCount = 0
            sl.ScriptRecord.append(sr)
        sl.ScriptCount = 2
        table.ScriptList = sl
        return table


# -- GPOS ------------------------------------------------------------------------
def anchor(x, y, _c={}):
    k = (int(round(x)), int(round(y)))
    if k not in _c:
        a = ot.Anchor()
        a.Format = 1
        a.XCoordinate, a.YCoordinate = k
        _c[k] = a
    return _c[k]


def advance(layout, widths, feature="mkmk"):
    """Add to the advance width of single glyphs: {glyph: units}."""
    st = ot.SinglePos()
    st.Format, st.ValueFormat = 2, 4
    st.Coverage = cov(widths)
    st.Value = []
    for g in sorted(widths):
        v = ot.ValueRecord()
        v.XAdvance = widths[g]
        st.Value.append(v)
    st.ValueCount = len(st.Value)
    return layout._add(layout._lookup(1, [st]), feature)


def markmark(layout, mark1, mark2, feature="mkmk", filt=None, chunk=10000):
    """Attach each mark1 glyph to the nearest earlier mark2 glyph.
    mark1: {glyph: (x, y)}, mark2: {glyph: (x, y)}."""
    subs = []
    keys = sorted(mark1)
    m2 = sorted(mark2)
    for i in range(0, len(keys), chunk):
        part = keys[i:i + chunk]
        st = ot.MarkMarkPos()
        st.Format = 1
        st.ClassCount = 1
        st.Mark1Coverage = cov(part)
        st.Mark2Coverage = cov(m2)
        arr = ot.Mark1Array()
        arr.MarkRecord = []
        for g in part:
            r = ot.MarkRecord()
            r.Class = 0
            r.MarkAnchor = anchor(*mark1[g])
            arr.MarkRecord.append(r)
        arr.MarkCount = len(part)
        st.Mark1Array = arr
        arr2 = ot.Mark2Array()
        arr2.Mark2Record = []
        for g in m2:
            r = ot.Mark2Record()
            r.Mark2Anchor = [anchor(*mark2[g])]
            arr2.Mark2Record.append(r)
        arr2.Mark2Count = len(m2)
        st.Mark2Array = arr2
        subs.append(st)
    return layout._add(layout._lookup(6, subs, filt), feature)

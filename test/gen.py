"""Random documents in the dialect the font claims to support."""
import random
WORDS = ("the quick brown fox jumps over a lazy dog while HarfBuzz quietly shapes every glyph, "
         "Times metrics are (mostly) exact; nobody expects 1994 to return. Wow! It-works: yes/no "
         "extraordinary internationalization minimum illicit WWW jjj fffi AVAWA to of in").split()
COL = "red green orange purple gray teal navy tomato hotpink blue".split()

CSS = "<style>h2{color:teal} strong { color: tomato; } li{color:navy}</style>\n"

def words(r, n): return " ".join(r.choice(WORDS) for _ in range(n))

def inline(r, depth, head=False):
    out = []
    for _ in range(r.randint(1, 5)):
        k = r.random()
        if depth <= 0 or k < .5: out.append(words(r, r.randint(1, 9))); continue
        t = r.choice(["b","i","em","strong","code","u","s","a","span","mark","br","ent"] + ([] if head else ["small","sub","sup"]))
        if t == "br": out.append("<br>" if r.random() < .5 else "<br/>"); continue
        if t == "ent": out.append(r.choice(["&lt;tag&gt;", "&amp;", "&copy;", "fish &amp; chips", "&#8364;5", "&quot;q&quot;"])); continue
        inner = inline(r, 0, head) if t in ("a","span","code","b","i","em","strong","small","sub","sup") and r.random()<.6 else inline_safe(r, depth - 1, t, head)
        if t == "a": out.append('<a href="https://x.y/?a=1&b=<2>">%s</a>' % inner)
        elif t == "span": out.append('<span style="color:%s%s">%s</span>' % (r.choice(["", " "]), r.choice(COL), inner))
        else: out.append("<%s>%s</%s>" % (t, inner, t))
    return r.choice([" ", " ", ""]).join(out) if len(out) < 3 else " ".join(out)

def inline_safe(r, depth, parent, head):
    """avoid nesting an element in itself: the font has no stack for that"""
    fam = {"b":"b","strong":"b","i":"i","em":"i","small":"sz","sub":"sz","sup":"sz"}
    for _ in range(20):
        s = inline(r, depth, head)
        bad = [k for k, v in fam.items() if v == fam.get(parent, parent)] + [parent]
        if not any("<%s>" % b in s or "<%s " % b in s for b in bad): return s
    return words(r, 3)

def lst(r, depth):
    t = r.choice(["ul", "ol"]); o = "<%s>" % t
    for _ in range(r.randint(1, 4)):
        o += r.choice(["", "\n", " "]) + "<li>" + inline(r, 1)
        if depth and r.random() < .35: o += lst(r, depth - 1)
        o += r.choice(["</li>", ""])
    return o + "</%s>" % t

def block(r):
    k = r.choice(["p","p","p","h","h","list","list","quote","div","pstyle","center","right","hr","bare"])
    if k == "p": return "<p>%s%s" % (inline(r, 2), r.choice(["</p>", ""]))
    if k == "h": n = r.randint(1, 6); return "<h%d>%s</h%d>" % (n, inline(r, 1, True), n)
    if k == "list": return lst(r, 2)
    if k == "quote": return "<blockquote>%s</blockquote>" % inline(r, 2)
    if k == "div": return "<div>%s</div>" % inline(r, 2)
    if k == "pstyle": return '<p style="color: %s">%s</p>' % (r.choice(COL), inline(r, 1))
    if k == "center": return "<center>%s</center>" % inline(r, 1)
    if k == "right": return '<p align="right">%s</p>' % inline(r, 1)
    if k == "bare": return "<section>%s</section>" % words(r, 5)
    return "<hr>"

def doc(seed):
    r = random.Random(seed)
    w = r.choice(range(16, 37, 2))
    return dict(seed=seed, width=w, html=r.choice(["", "", CSS]) + r.choice(["", " ", "\n"]).join(block(r) for _ in range(r.randint(1, 5))))

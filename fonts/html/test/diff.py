"""diff.py <docs.json> <chromium.json> [-v]: compare per-character layout."""
import json, sys, os, collections, time
import uharfbuzz as hb
H = os.path.dirname(os.path.abspath(__file__)); S = os.path.join(H, "..", "src")
lab = {int(k): v for k, v in json.load(open(S + "/labels.json")).items()}
M = json.load(open(S + "/meta.json")); NC = len(M["chars"]); NF = len(M["faces"]); TOP = M["main"] + 13 * NF * NC
font = hb.Font(hb.Face(hb.Blob.from_file_path(H + "/../dist/html.ttf")))
def layout(html, width):
    b = hb.Buffer(); b.add_str(html.replace("\n", " ")); b.guess_segment_properties()
    hb.shape(font, b, {"VWPT": width}); out = []
    for i, p in zip(b.glyph_infos, b.glyph_positions):
        g = i.codepoint - M["main"]
        if 0 <= g < 13 * NF * NC:
            ch = M["chars"][g % NC]; f = M["faces"][g // NC % NF]; c = g // NC // NF
            if ch not in " \u00a0\u200b":
                out.append((ch, p.x_offset / 900 * 16, p.y_offset / 900 * 16, round(M["sizes"][f[0]] * 16 * (5/6 if f[1][0] == "M" else 1), 1),
                            "B" in f[1], "I" in f[1], f[1][0] == "M", M["colors"][c - 1] if c else ""))
    return out
if __name__ == "__main__":
    docs = json.load(open(sys.argv[1])); ref = json.load(open(sys.argv[2])); tot = collections.Counter(); bad = []; dx = []; t0 = time.time()
    for d, r in zip(docs, ref):
        a = layout(d["html"], d["width"]); why = None
        ta, tr = "".join(x[0] for x in a), "".join(x[0] for x in r)
        if ta != tr: why = "text: font %r... vs %r" % next((ta[max(0,i-20):i+20], tr[max(0,i-20):i+20]) for i in range(max(len(ta),len(tr))+1) if ta[:i+1] != tr[:i+1])
        else:
            tot["chars"] += len(a)
            for i, (x, y) in enumerate(zip(a, r)):
                st = [n for n, u, v in zip(("bold","italic","mono","color"), x[4:], y[4:]) if u != v]
                if abs(x[3] - y[3]) > .6: st.append("size %s/%s" % (x[3], y[3]))
                if st and not why: why = "style %s at %r of %r" % (st, x[0], ta[max(0,i-15):i+15])
                if i:
                    u, v = a[i-1][1] > x[1] + 1, r[i-1][1] > y[1] + 1
                    tot["breaks"] += u or v; tot["same"] += u and v
                if abs(x[1] - y[1]) > 6:
                    tot["moved"] += 1
                    if not why: tot["wraps early" if x[1] < y[1] else "wraps late"] += 1
                    if not why: why = "x %.1f vs %.1f at %r" % (x[1], y[1], ta[max(0,i-15):i+15])
                else: dx.append(abs(x[1] - y[1]))
        if why: bad.append((d, why))
    print("%d/%d documents identical; %s; mean |dx| %.2fpx; shaping %.1f ms/doc" % (len(docs) - len(bad), len(docs), dict(tot, same_breaks="%.1f%%" % (100 * tot["same"] / max(1, tot["breaks"]))), sum(dx)/max(1,len(dx)), (time.time()-t0)/len(docs)*1000))
    k = collections.Counter(w.split(" ")[0] + " " + (w.split("]")[0] if w[0]=="s" else "") for _, w in bad); print(k.most_common())
    for d, w in sorted(bad, key=lambda x: len(x[0]["html"]))[:int(sys.argv[3]) if len(sys.argv) > 3 else 6]: print("\n#%d w=%d %s\n  %s" % (d["seed"], d["width"], w, d["html"][:420]))

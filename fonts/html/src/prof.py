"""prof.py: where does shaping time go? (HarfBuzz, per top-level lookup)"""
import dbg, uharfbuzz as hb, time, collections, sys
sys.path.insert(0,'../test'); import gen
t=' '.join(gen.doc(s)['html'] for s in range(3000,3003)).replace('\n',' ')
b=hb.Buffer(); b.add_str(t); b.guess_segment_properties(); tm=collections.OrderedDict(); st=[0]
def f(m):
    n=time.perf_counter()
    if m.startswith('start lookup'): st[0]=n
    elif m.startswith('end lookup'): tm[int(m.split()[2])+(1000 if b.content_type==0 else 0)]=(n-st[0])*1000
    return True
ts=[]
for _ in range(5):
    c=hb.Buffer(); c.add_str(t); c.guess_segment_properties(); a=time.perf_counter(); hb.shape(dbg.font,c,{}); ts.append((time.perf_counter()-a)*1000)
b.set_message_func(f); hb.shape(dbg.font,b,{})
print(len(t),'chars',len(c.glyph_infos),'glyphs, best %.1f ms'%min(ts)); 
for k,v in sorted(tm.items(),key=lambda x:-x[1])[:16]: print('%7.2f ms  '%v, k, open('build.py').read().split(chr(10))[dbg.json.load(open('meta.json'))['passes'][k]-1][:110] if k<300 else k)

"""dbg.py <file|-> [--trace]: shape with HarfBuzz and print labelled glyphs."""
import sys, json, time, uharfbuzz as hb
lab={int(k):v for k,v in json.load(open('labels.json')).items()}
face=hb.Face(hb.Blob.from_file_path('../dist/html.ttf')); font=hb.Font(face)
def shape(t,feats=None,trace=False):
    b=hb.Buffer(); b.add_str(t); b.guess_segment_properties()
    last=[None]
    if trace:
        def f(msg):
            s=' '.join(lab.get(g.codepoint,'#%d'%g.codepoint) for g in b.glyph_infos)
            if s!=last[0]: print(msg,'\n   ',s); last[0]=s
            return True
        b.set_message_func(f)
    a=time.time(); hb.shape(font,b,feats or {}); return b,(time.time()-a)*1000
if __name__=='__main__':
    t=(sys.stdin if sys.argv[1]=='-' else open(sys.argv[1])).read().strip().replace('\n',' ')
    b,ms=shape(t,trace='--trace' in sys.argv)
    for i,p in zip(b.glyph_infos,b.glyph_positions):
        if '-q' not in sys.argv: print('%-28s %6d %6d adv %d'%(lab.get(i.codepoint,i.codepoint),p.x_offset,p.y_offset,p.x_advance))
    print(len(t),'chars',len(b.glyph_infos),'glyphs','%.1f ms'%ms)

// reference.mjs <docs.json> <out.json>: per-character layout from Chromium's own engine
import fs from 'fs'; import pw from 'playwright-core';
const docs = JSON.parse(fs.readFileSync(process.argv[2])); const br = await pw.chromium.launch(); const p = await br.newPage({ viewport: { width: 700, height: 900 } });
await p.setContent('<iframe style="border:0;height:800px"></iframe>'); const out = [];
const css = `body{margin:0;font:16px "Liberation Serif";text-rendering:geometricPrecision;font-kerning:none;font-variant-ligatures:none}
code,pre{font-family:"Liberation Mono";font-size:.83333em}a{color:#0000ee}h3{font-size:18.667px}h5{font-size:13.333px}mark{color:inherit}`;
const names = { '0,0,238': 'blue', '0,0,255': 'blue', '255,0,0': 'red', '0,128,0': 'green', '255,165,0': 'orange', '128,0,128': 'purple', '128,128,128': 'gray', '0,128,128': 'teal', '0,0,128': 'navy', '255,99,71': 'tomato', '255,105,180': 'hotpink', '0,0,0': '' };
for (const d of docs) out.push(await p.evaluate(([d, css, names]) => new Promise(res => { const f = document.querySelector('iframe'); f.style.width = d.width * 16 + 'px';
  f.onload = () => { const D = f.contentDocument, w = D.createTreeWalker(D.body, 4), r = D.createRange(), o = []; let n;
    while (n = w.nextNode()) { const e = n.parentElement; if (['STYLE', 'TITLE', 'SCRIPT'].includes(e.tagName)) continue; const s = f.contentWindow.getComputedStyle(e);
      const c = names[s.color.match(/\d+/g).slice(0, 3).join()] ?? s.color;
      for (let i = 0; i < n.length; i++) { if (/[\s\u00a0]/.test(n.data[i])) continue; r.setStart(n, i); r.setEnd(n, i + 1); const q = r.getBoundingClientRect();
        o.push([n.data[i], q.left, q.top, Math.round(parseFloat(s.fontSize) * 10) / 10, +s.fontWeight >= 600, s.fontStyle == 'italic', /Mono/.test(s.fontFamily), c]); } } res(o); };
  f.srcdoc = '<!DOCTYPE html><style>' + css + '</style>' + d.html; }), [d, css, names]));
fs.writeFileSync(process.argv[3], JSON.stringify(out)); await br.close();

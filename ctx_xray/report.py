"""Render a parsed session as a self-contained HTML dashboard."""
from __future__ import annotations

import html
import json
import os
import re

from .parse import CATS, CAT_LABELS, Session

COLORS = {
    "system": "#5B7FE0",
    "user": "#3FB8A6",
    "tool_output": "#E58A4E",
    "tool_input": "#E0B04E",
    "assistant": "#9B7BE0",
}


def _fmt(n: float) -> str:
    n = float(n)
    if n >= 1e6:
        return f"{n / 1e6:.2f}M"
    if n >= 1e3:
        return f"{n / 1e3:.1f}k"
    return f"{int(n)}"


def _redact(label: str) -> str:
    return re.sub(r"[\w./\[\]-]+\.(\w+)", lambda m: f"file.{m.group(1)}", label)


def build_data(s: Session, redact: bool = False) -> dict:
    calls = s.calls
    peak = max(calls, key=lambda c: c.input_tokens)
    total_in = sum(c.input_tokens for c in calls)
    total_cached = sum(c.cached_tokens for c in calls)
    total_out = sum(c.output_tokens for c in calls)
    lab = _redact if redact else (lambda x: x)

    biggest = sorted((it for it in s.items if it.kind != "assistant" or it.label != "reasoning"), key=lambda it: -it.tokens)[:8]
    reads = sorted(s.reads.items(), key=lambda kv: -kv[1]["reread"])[:6]
    reread_total = sum(v["reread"] for v in s.reads.values())
    comp = peak.breakdown
    dyn = max(1, peak.input_tokens - comp.get("system", 0))

    insights = []
    share_tools = (comp.get("tool_output", 0) + comp.get("tool_input", 0)) / max(1, peak.input_tokens)
    if share_tools > 0.35:
        insights.append(dict(level="warn", title=f"Tool traffic is {share_tools:.0%} of the context",
                             body="Command output and patches make up most of what the model rereads on every call. "
                                  "Targeted reads (rg -n, small line ranges) and capped output sizes keep it down."))
    if reread_total > 0:
        insights.append(dict(level="warn", title=f"{_fmt(reread_total)} tokens of re-reads",
                             body=f"{len(s.reads)} files were read more than once, overlapping lines it had already seen. "
                                  "Those copies stay in the window for the rest of the session."))
    cache_rate = total_cached / max(1, total_in)
    insights.append(dict(level="good" if cache_rate > 0.8 else "warn", title=f"{cache_rate:.1%} of input was cached",
                         body="A stable prefix and append-only history let the provider reuse earlier work, so most of the "
                              f"{_fmt(total_in)} input tokens were cheap cache reads." if cache_rate > 0.8 else
                         "Something near the top of the prompt is changing between calls, so the cache keeps missing."))
    if s.window:
        pk = peak.input_tokens / s.window
        insights.append(dict(level="warn" if pk > 0.7 else "good", title=f"Peak at {pk:.0%} of the window",
                             body="Close to the limit: expect compaction and lost detail soon." if pk > 0.7 else
                             "Plenty of headroom, but every extra call still resends the whole window."))

    return dict(
        agent=s.agent, model=s.model, title=lab(re.sub(r"^Codex Companion Task:\s*", "", s.title).replace("<task>", "").strip()) or "Untitled session",
        project=os.path.basename(s.project.rstrip("/")) if s.project else "", started=s.started[:10], window=s.window,
        cats=CATS, labels=CAT_LABELS, colors=COLORS,
        calls=[dict(i=c.index, inp=c.input_tokens, cached=c.cached_tokens, out=c.output_tokens, bd=c.breakdown,
                    comp=c.compacted) for c in calls],
        kpi=dict(calls=len(calls), peak=peak.input_tokens, peak_i=peak.index, total_in=total_in,
                 cached=total_cached, cache_rate=cache_rate, total_out=total_out, reread=reread_total),
        peak_comp=comp, dyn=dyn,
        biggest=[dict(kind=it.kind, tokens=it.tokens, label=lab(it.label), call=it.call_index,
                      pct=it.tokens / max(1, peak.input_tokens)) for it in biggest],
        reads=[dict(path=lab(p), **v) for p, v in reads],
        insights=insights[:4],
    )


def render(s: Session, redact: bool = False) -> str:
    data = build_data(s, redact)
    return TEMPLATE.replace("__DATA__", json.dumps(data)).replace("__TITLE__", html.escape(data["title"][:80]))


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ctx-xray · __TITLE__</title>
<style>
:root{--bg:#121011;--card:#1c1918;--card2:#242120;--line:#34302d;--txt:#f3eee8;--mut:#a59d95;--good:#58d185;--warn:#f2ad40;--bad:#eb4d42}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--txt);font:15px/1.45 Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:1240px;margin:0 auto;padding:28px 28px 48px}
header{display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:16px;margin-bottom:22px}
.brand{display:flex;align-items:center;gap:12px;font-weight:700;letter-spacing:.3px;color:var(--mut);font-size:14px}
.brand b{color:var(--txt);font-size:18px}
.logo{width:34px;height:34px;border-radius:9px;background:#5B7FE0;display:grid;place-items:center}
h1{margin:6px 0 4px;font-size:26px;line-height:1.2;max-width:820px}
.meta{color:var(--mut);font-size:14px}
.meta span{margin-right:14px}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-bottom:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:18px 20px}
.kpi .v{font-size:32px;font-weight:700;letter-spacing:-.5px}
.kpi .l{color:var(--mut);font-size:13px;margin-top:2px}
.kpi .s{font-size:13px;margin-top:8px;color:var(--mut)}
.bar{height:8px;border-radius:5px;background:#2d2927;overflow:hidden;margin-top:10px}
.bar i{display:block;height:100%}
.row{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(0,1fr);gap:14px;margin-top:14px}
h2{font-size:16px;margin:0 0 4px}
.sub{color:var(--mut);font-size:13px;margin:0 0 12px}
.legend{display:flex;flex-wrap:wrap;gap:14px;font-size:13px;color:var(--mut);margin:6px 0 4px}
.legend i{display:inline-block;width:11px;height:11px;border-radius:3px;margin-right:6px;vertical-align:-1px}
#chart{width:100%;height:340px;display:block}
.tip{position:fixed;pointer-events:none;background:#0d0b0b;border:1px solid var(--line);border-radius:10px;padding:10px 12px;font-size:12.5px;display:none;min-width:200px;z-index:5}
.tip .h{font-weight:700;margin-bottom:6px}
.tip div{display:flex;justify-content:space-between;gap:16px}
.toggle{float:right;background:var(--card2);color:var(--mut);border:1px solid var(--line);border-radius:8px;padding:6px 10px;font:inherit;font-size:12.5px;cursor:pointer;min-height:32px}
.comp{display:flex;height:30px;border-radius:8px;overflow:hidden;margin:8px 0 14px}
.comp i{display:block;height:100%}
.crow{display:flex;justify-content:space-between;font-size:14px;padding:6px 0;border-bottom:1px solid var(--line)}
.crow:last-child{border-bottom:0}
.crow i{display:inline-block;width:11px;height:11px;border-radius:3px;margin-right:8px;vertical-align:-1px}
table{width:100%;border-collapse:collapse;font-size:13.5px}
td,th{padding:8px 6px;border-bottom:1px solid var(--line);text-align:left;vertical-align:middle}
th{color:var(--mut);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.5px}
td.num,th.num{text-align:right;white-space:nowrap}
td code{font:12.5px ui-monospace,SFMono-Regular,Menlo,monospace;color:#e9e2da;word-break:break-all}
.pill{display:inline-block;font-size:11px;padding:2px 8px;border-radius:20px;color:#121011;font-weight:700;white-space:nowrap}
.mini{height:6px;border-radius:4px;background:#2d2927;margin-top:5px;overflow:hidden}
.mini i{display:block;height:100%}
.ins{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin-top:14px}
.ins .card{border-left:4px solid var(--warn)}
.ins .good{border-left-color:var(--good)}
.ins h3{margin:0 0 6px;font-size:16px}
.ins p{margin:0;color:var(--mut);font-size:14px}
footer{color:var(--mut);font-size:12px;margin-top:22px}
@media (max-width:900px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.row,.ins{grid-template-columns:1fr}}
</style></head>
<body><div class="wrap">
<header>
  <div>
    <div class="brand"><div class="logo"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M7 15h3M7 11h6M7 7h10"/></svg></div><b>ctx-xray</b> · where did your agent's context go?</div>
    <h1 id="title"></h1>
    <div class="meta" id="meta"></div>
  </div>
</header>

<section class="kpis" id="kpis"></section>

<section class="card">
  <button class="toggle" id="tog" type="button">Show full window</button>
  <h2>Context sent on every model call</h2>
  <p class="sub">Each bar is one call to the model: everything it had to read before answering. Hover a bar for the breakdown.</p>
  <div class="legend" id="legend"></div>
  <svg id="chart" role="img" aria-label="Stacked bar chart of context size per model call"></svg>
</section>

<div class="row">
  <section class="card">
    <h2>Biggest single items</h2>
    <p class="sub">The largest things that landed in the context and stayed there.</p>
    <table><thead><tr><th>Item</th><th>Type</th><th class="num">Tokens</th><th class="num">Of peak</th></tr></thead><tbody id="big"></tbody></table>
  </section>
  <section class="card">
    <h2>At peak (call <span id="pk"></span>)</h2>
    <p class="sub">What filled the window at its fullest.</p>
    <div class="comp" id="comp"></div>
    <div id="crows"></div>
  </section>
</div>

<div class="row">
  <section class="card">
    <h2>Files read more than once</h2>
    <p class="sub">Overlapping reads of lines the agent had already seen. Each copy stays in the window.</p>
    <table><thead><tr><th>File</th><th class="num">Reads</th><th class="num">Re-read tokens</th></tr></thead><tbody id="reads"></tbody></table>
  </section>
  <section>
    <div class="ins" id="ins" style="grid-template-columns:1fr;margin-top:0"></div>
  </section>
</div>

<footer>Token totals per call come from the agent's own usage records. The split between categories is estimated from content size and scaled to those totals.</footer>
</div>
<div class="tip" id="tip"></div>
<script>
const D = __DATA__;
const $ = id => document.getElementById(id);
const fmt = n => n>=1e6 ? (n/1e6).toFixed(2)+'M' : n>=1e3 ? (n/1e3).toFixed(1)+'k' : String(Math.round(n));
const pct = x => (x*100).toFixed(x<0.1?1:0)+'%';
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

$('title').textContent = D.title;
$('meta').innerHTML = [D.agent, D.model, D.project && ('project: '+D.project), D.started].filter(Boolean).map(x=>'<span>'+esc(x)+'</span>').join('');

const K = D.kpi;
const peakPct = D.window ? K.peak/D.window : null;
const kp = [
  {v: fmt(K.peak), l: 'Peak context' + (D.window ? ' of '+fmt(D.window)+' window' : ''), bar: peakPct, col: peakPct>0.7?'var(--bad)':peakPct>0.5?'var(--warn)':'var(--good)', s: peakPct!=null ? pct(peakPct)+' full at call '+K.peak_i : ''},
  {v: String(K.calls), l: 'Model calls', s: 'Each one resends the whole window'},
  {v: fmt(K.total_in), l: 'Input tokens processed', s: fmt(K.total_out)+' output tokens'},
  {v: (K.cache_rate*100).toFixed(1)+'%', l: 'Input served from cache', bar: K.cache_rate, col: 'var(--good)', s: fmt(K.cached)+' cached tokens'},
];
$('kpis').innerHTML = kp.map(k => `<div class="card kpi"><div class="v">${k.v}</div><div class="l">${esc(k.l)}</div>${k.bar!=null?`<div class="bar"><i style="width:${(k.bar*100).toFixed(1)}%;background:${k.col}"></i></div>`:''}<div class="s">${esc(k.s)}</div></div>`).join('');

$('legend').innerHTML = D.cats.map(c => `<span><i style="background:${D.colors[c]}"></i>${D.labels[c]}</span>`).join('') + '<span><i style="background:transparent;border:2px solid #58d185;width:11px;height:11px"></i>Cached</span>';

let full = false;
function draw(){
  const svg = $('chart'); const W = svg.clientWidth || 1100, H = 340;
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  const pad = {l:54, r:12, t:12, b:28};
  const maxv = full && D.window ? D.window : Math.max(...D.calls.map(c=>c.inp))*1.12;
  const n = D.calls.length, bw = (W-pad.l-pad.r)/n;
  const y = v => H-pad.b - v/maxv*(H-pad.t-pad.b);
  let out = '';
  for (let g=0; g<=4; g++){
    const v = maxv*g/4, yy = y(v);
    out += `<line x1="${pad.l}" x2="${W-pad.r}" y1="${yy}" y2="${yy}" stroke="#34302d" stroke-width="1"/>`;
    out += `<text x="${pad.l-8}" y="${yy+4}" fill="#a59d95" font-size="11" text-anchor="end">${fmt(v)}</text>`;
  }
  D.calls.forEach((c,i) => {
    let acc = 0; const x = pad.l + i*bw;
    D.cats.forEach(cat => {
      const v = c.bd[cat]||0; if (v<=0) return;
      const y0 = y(acc), y1 = y(acc+v);
      out += `<rect x="${x+bw*0.12}" y="${y1}" width="${Math.max(1,bw*0.76)}" height="${Math.max(0,y0-y1)}" fill="${D.colors[cat]}"/>`;
      acc += v;
    });
    out += `<rect class="hit" data-i="${i}" x="${x}" y="${pad.t}" width="${bw}" height="${H-pad.t-pad.b}" fill="transparent"/>`;
  });
  let path = '';
  D.calls.forEach((c,i) => { path += (i?'L':'M') + (pad.l+(i+0.5)*bw).toFixed(1)+','+y(c.cached).toFixed(1); });
  out += `<path d="${path}" fill="none" stroke="#58d185" stroke-width="2" stroke-dasharray="4 3"/>`;
  if (D.window && full){ out += `<line x1="${pad.l}" x2="${W-pad.r}" y1="${y(D.window)}" y2="${y(D.window)}" stroke="#eb4d42" stroke-width="2" stroke-dasharray="6 4"/><text x="${W-pad.r}" y="${y(D.window)+16}" fill="#eb4d42" font-size="12" text-anchor="end">context window limit</text>`; }
  D.calls.forEach((c,i) => { if (c.comp) out += `<line x1="${pad.l+i*bw}" x2="${pad.l+i*bw}" y1="${pad.t}" y2="${H-pad.b}" stroke="#eb4d42" stroke-width="2"/><text x="${pad.l+i*bw+4}" y="${pad.t+12}" fill="#eb4d42" font-size="11">compacted</text>`; });
  const step = Math.max(1, Math.ceil(n/12));
  for (let i=0;i<n;i+=step) out += `<text x="${pad.l+(i+0.5)*bw}" y="${H-8}" fill="#a59d95" font-size="11" text-anchor="middle">${i}</text>`;
  svg.innerHTML = out;
  svg.querySelectorAll('.hit').forEach(r => {
    r.addEventListener('mousemove', e => {
      const c = D.calls[+r.dataset.i]; const t = $('tip');
      t.innerHTML = `<div class="h">Call ${c.i} · ${fmt(c.inp)} tokens</div>` + D.cats.map(cat => `<div><span style="color:${D.colors[cat]}">${D.labels[cat]}</span><b>${fmt(c.bd[cat]||0)}</b></div>`).join('') + `<div><span style="color:#58d185">Cached</span><b>${pct(c.cached/Math.max(1,c.inp))}</b></div>`;
      t.style.display='block'; t.style.left=Math.min(e.clientX+14, innerWidth-240)+'px'; t.style.top=(e.clientY+14)+'px';
    });
    r.addEventListener('mouseleave', () => $('tip').style.display='none');
  });
}
$('tog').onclick = () => { full = !full; $('tog').textContent = full ? 'Fit to data' : 'Show full window'; draw(); };
addEventListener('resize', draw); draw();

const pk = D.calls[K.peak_i]; $('pk').textContent = K.peak_i;
$('comp').innerHTML = D.cats.map(c => `<i title="${D.labels[c]}" style="width:${(pk.bd[c]||0)/pk.inp*100}%;background:${D.colors[c]}"></i>`).join('');
$('crows').innerHTML = D.cats.map(c => `<div class="crow"><span><i style="background:${D.colors[c]}"></i>${D.labels[c]}</span><b>${fmt(pk.bd[c]||0)} <span style="color:var(--mut);font-weight:400">· ${pct((pk.bd[c]||0)/pk.inp)}</span></b></div>`).join('');
if (D.window) $('crows').innerHTML += `<div class="crow" style="margin-top:10px;border-top:1px dashed var(--line);border-bottom:0;padding-top:12px"><span style="color:var(--mut)">Still free in the window</span><b>${fmt(D.window-pk.inp)} <span style="color:var(--mut);font-weight:400">· ${pct(1-pk.inp/D.window)}</span></b></div>`;

const kindName = {tool_output:'tool result', tool_input:'tool call', user:'your message', assistant:'agent', system:'system'};
const maxBig = Math.max(...D.biggest.map(b=>b.tokens));
$('big').innerHTML = D.biggest.map(b => `<tr><td><code>${esc(b.label)}</code><div class="mini"><i style="width:${b.tokens/maxBig*100}%;background:${D.colors[b.kind]}"></i></div></td><td><span class="pill" style="background:${D.colors[b.kind]}">${kindName[b.kind]}</span></td><td class="num">${fmt(b.tokens)}</td><td class="num">${pct(b.pct)}</td></tr>`).join('');

$('reads').innerHTML = D.reads.length ? D.reads.map(r => `<tr><td><code>${esc(r.path)}</code></td><td class="num">${r.reads}×</td><td class="num">${fmt(r.reread)}</td></tr>`).join('') : '<tr><td colspan="3" style="color:var(--mut)">No overlapping re-reads found.</td></tr>';

$('ins').innerHTML = D.insights.map(x => `<div class="card ${x.level}"><h3>${esc(x.title)}</h3><p>${esc(x.body)}</p></div>`).join('');
</script></body></html>
"""

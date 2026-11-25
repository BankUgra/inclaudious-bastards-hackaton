"""
Live (animated) emergency-call stream for the Chisinau map.

Instead of drawing every call at once, the calls appear one by one on a
simulated clock while you watch the map. Two arrival modes (switchable in the
on-map panel):

  * replay  - calls appear at their real timestamps from calls.csv, sped up by
              a factor (the generator already made those arrivals Poisson-like,
              with daily patterns).
  * poisson - timestamps are ignored; arrivals are drawn on the fly from a
              Poisson process: inter-arrival time ~ Exponential(lambda), with
              lambda set by a "calls / hour" box. Call attributes (location,
              triage, type...) are sampled from the calls in the window.

Everything runs in the browser (plain JS + Leaflet), so the output is still a
single static HTML file.
"""
from __future__ import annotations

import json
import re

import pandas as pd

TRIAGE_COLORS = {"red": "#ef4444", "yellow": "#f59e0b", "green": "#22c55e"}


def calls_to_payload(df: pd.DataFrame, start_sec: int) -> list[list]:
    """DataFrame (with a 'timestamp' column) -> compact JSON rows for the browser."""
    rows = []
    for r in df.itertuples():
        t = r.timestamp
        sec_of_day = t.hour * 3600 + t.minute * 60 + t.second + t.microsecond / 1e6
        popup = (
            f"<b>#{r.call_id}</b> {t:%H:%M}<br>"
            f"{r.call_type} | {r.triage.upper()}<br>"
            f"age {r.age} ({r.sex}){' | pediatric' if r.pediatric else ''}<br>"
            f"{r.district}{' | needs ICU' if r.needs_icu else ''}"
        )
        rows.append([
            round(sec_of_day, 1),
            round(float(r.lat), 6),
            round(float(r.lon), 6),
            r.triage,
            int(r.call_id),
            r.call_type,
            r.district,
            popup,
        ])
    rows.sort(key=lambda x: x[0])
    return rows


def build_live_snippets(
    rows: list[list],
    start_sec: int,
    end_sec: int,
    map_name: str,
    day_label: str,
    clear_static_dots: bool = False,
) -> tuple[str, str]:
    """Return (panel_html_with_css, js) ready to be injected into a Folium/Leaflet page."""
    hours = max((end_sec - start_sec) / 3600.0, 1e-6)
    default_rate = round(len(rows) / hours, 1) if rows else 10.0
    cfg = {
        "map": map_name,
        "day": day_label,
        "startSec": start_sec,
        "endSec": end_sec,
        "defaultRate": default_rate,
        "colors": TRIAGE_COLORS,
        "clearStatic": clear_static_dots,
        "calls": rows,
    }
    js = _JS.replace("__CONFIG__", json.dumps(cfg, separators=(",", ":")))
    return _PANEL, js


def inject_into_html(html: str, panel: str, js: str) -> str:
    """Patch an already-saved Folium HTML file (no need to re-run the whole map build)."""
    html = html.replace("</body>", panel + "\n<script>\n" + js + "\n</script>\n</body>", 1)
    return html


def find_map_name(html: str) -> str:
    m = re.search(r"var (map_[0-9a-f]{32}) = L\.map\(", html)
    if not m:
        raise ValueError("could not find the Leaflet map variable in the HTML")
    return m.group(1)


_PANEL = """
<style>
#live-panel{position:fixed;bottom:20px;right:20px;z-index:9999;width:290px;background:rgba(15,23,42,.94);
 color:#f8fafc;padding:12px 14px;border-radius:10px;border:1px solid rgba(148,163,184,.25);
 font-family:sans-serif;font-size:12px;line-height:1.45}
#live-panel .row{display:flex;align-items:center;gap:6px;margin-top:6px}
#live-panel .title{font-weight:700;font-size:13px;display:flex;justify-content:space-between;align-items:center}
#live-clock{font-family:monospace;font-size:20px;font-weight:700;letter-spacing:1px}
#live-panel button,#live-panel select,#live-panel input{background:#1e293b;color:#f8fafc;border:1px solid #475569;
 border-radius:6px;padding:4px 8px;font-size:12px}
#live-panel button{cursor:pointer}#live-panel button:hover{background:#334155}
#live-panel input[type=number]{width:64px}
#live-panel .pill{display:inline-block;min-width:34px;text-align:center;border-radius:10px;padding:1px 8px;font-weight:700;color:#0f172a}
#live-feed{margin-top:8px;max-height:110px;overflow:hidden;border-top:1px solid rgba(148,163,184,.2);padding-top:6px}
#live-feed div{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;opacity:.9}
.live-pulse{position:relative;width:0;height:0}
.live-pulse i{position:absolute;left:-14px;top:-14px;width:28px;height:28px;border-radius:50%;
 border:3px solid var(--c);animation:livepulse 1.8s ease-out forwards;pointer-events:none}
@keyframes livepulse{0%{transform:scale(.2);opacity:1}100%{transform:scale(2.2);opacity:0}}
</style>
<div id="live-panel">
  <div class="title"><span>Live call stream</span><span id="live-state" style="color:#94a3b8;font-weight:400">paused</span></div>
  <div class="row"><span id="live-clock">--:--:--</span><span id="live-day" style="color:#94a3b8"></span></div>
  <div class="row">
    <button id="live-play">&#9654; Play</button>
    <button id="live-reset">&#8635; Restart</button>
    <select id="live-speed" title="Simulated seconds per real second">
      <option value="1">1x</option><option value="10">10x</option><option value="60">60x</option>
      <option value="120" selected>120x</option><option value="300">300x</option>
      <option value="600">600x</option><option value="1800">1800x</option>
    </select>
  </div>
  <div class="row">
    <select id="live-mode" title="How call arrival times are produced">
      <option value="replay">Replay CSV times</option>
      <option value="poisson">Poisson process</option>
    </select>
    <span id="live-rate-wrap" style="display:none"><input id="live-rate" type="number" min="1" step="1"> /h</span>
  </div>
  <div class="row">
    <span style="color:#94a3b8">Keep on map</span>
    <select id="live-keep">
      <option value="0">all calls</option><option value="1800">last 30 min</option>
      <option value="7200">last 2 h</option>
    </select>
  </div>
  <div class="row">Calls: <b id="live-total">0</b>
    <span class="pill" id="live-r" style="background:#ef4444">0</span>
    <span class="pill" id="live-y" style="background:#f59e0b">0</span>
    <span class="pill" id="live-g" style="background:#22c55e">0</span></div>
  <div id="live-feed"></div>
</div>
"""

_JS = r"""
(function(){
var CFG = __CONFIG__;
function init(){
  var map = window[CFG.map];
  if(!map){ console.error('live calls: map not found', CFG.map); return; }
  var $ = function(id){return document.getElementById(id);};
  L.DomEvent.disableClickPropagation($('live-panel'));
  L.DomEvent.disableScrollPropagation($('live-panel'));

  // Old "all at once" dots (only needed when patching a pre-built map)
  if(CFG.clearStatic){
    map.eachLayer(function(l){
      if(l instanceof L.CircleMarker && !(l instanceof L.Circle) && l.options.radius===5) map.removeLayer(l);
    });
  }

  var layer = L.layerGroup().addTo(map);
  var calls = CFG.calls;
  $('live-day').textContent = CFG.day;
  $('live-rate').value = CFG.defaultRate;

  var simT = CFG.startSec, playing = false, last = null;
  var idx = 0;                 // replay cursor
  var nextPoisson = null;      // next Poisson arrival time (sim seconds)
  var shown = [];              // {t, marker}
  var counts = {total:0, red:0, yellow:0, green:0};

  function expSample(ratePerSec){ return -Math.log(1 - Math.random()) / ratePerSec; }
  function rateSec(){ return Math.max(1, parseFloat($('live-rate').value)||CFG.defaultRate) / 3600; }
  function fmt(t){
    t = Math.floor(t) % 86400;
    var h=Math.floor(t/3600), m=Math.floor(t%3600/60), s=t%60;
    return [h,m,s].map(function(x){return String(x).padStart(2,'0');}).join(':');
  }

  function addCall(c, t){
    var col = CFG.colors[c[3]] || '#3b82f6';
    var mk = L.circleMarker([c[1], c[2]], {radius:6, color:'#fff', weight:1.2, fill:true,
        fillColor:col, fillOpacity:.95})
      .bindTooltip(fmt(t).slice(0,5)+' '+c[5]+' ('+c[3]+')')
      .bindPopup(c[7], {maxWidth:250})
      .addTo(layer);
    // pulse ring
    var ring = L.marker([c[1], c[2]], {interactive:false, keyboard:false,
        icon:L.divIcon({className:'live-pulse', html:'<i style="--c:'+col+'"></i>', iconSize:[0,0]})}).addTo(layer);
    setTimeout(function(){ layer.removeLayer(ring); }, 1900);
    shown.push({t:t, marker:mk});
    counts.total++; counts[c[3]]++;
    $('live-total').textContent = counts.total;
    $('live-r').textContent = counts.red; $('live-y').textContent = counts.yellow; $('live-g').textContent = counts.green;
    var feed = $('live-feed'), d = document.createElement('div');
    d.innerHTML = '<span style="color:'+col+'">&#9679;</span> '+fmt(t).slice(0,5)+' #'+c[4]+' '+c[5]+' &middot; '+c[6];
    feed.insertBefore(d, feed.firstChild);
    while(feed.children.length > 6) feed.removeChild(feed.lastChild);
  }

  function prune(){
    var keep = parseInt($('live-keep').value, 10);
    if(!keep) return;
    while(shown.length && shown[0].t < simT - keep){ layer.removeLayer(shown.shift().marker); }
  }

  function clearAll(){
    layer.clearLayers(); shown = [];
    counts = {total:0, red:0, yellow:0, green:0};
    ['total','r','y','g'].forEach(function(k){ $('live-'+k).textContent = 0; });
    $('live-feed').innerHTML = '';
  }

  function reset(){
    clearAll(); simT = CFG.startSec; idx = 0; nextPoisson = null; last = null;
    $('live-clock').textContent = fmt(simT);
  }

  function step(now){
    if(!playing) return;
    if(last === null) last = now;
    var dt = Math.min((now - last)/1000, 0.25);   // cap so a background tab doesn't dump a burst
    last = now;
    var speed = parseFloat($('live-speed').value);
    var newT = Math.min(simT + dt*speed, CFG.endSec);
    var mode = $('live-mode').value;

    if(mode === 'replay'){
      while(idx < calls.length && calls[idx][0] <= newT){
        if(calls[idx][0] >= CFG.startSec) addCall(calls[idx], calls[idx][0]);
        idx++;
      }
    } else {
      if(nextPoisson === null) nextPoisson = simT + expSample(rateSec());
      while(nextPoisson <= newT){
        var c = calls[Math.floor(Math.random()*calls.length)];
        addCall(c, nextPoisson);
        nextPoisson += expSample(rateSec());
      }
    }
    simT = newT;
    $('live-clock').textContent = fmt(simT);
    prune();
    if(simT >= CFG.endSec){ setPlaying(false); $('live-state').textContent = 'finished'; return; }
    requestAnimationFrame(step);
  }

  function setPlaying(p){
    playing = p; last = null;
    $('live-play').innerHTML = p ? '&#10074;&#10074; Pause' : '&#9654; Play';
    $('live-state').textContent = p ? 'live' : 'paused';
    if(p){
      if(simT >= CFG.endSec) reset();
      requestAnimationFrame(step);
    }
  }

  $('live-play').onclick = function(){ setPlaying(!playing); };
  $('live-reset').onclick = function(){ var w = playing; setPlaying(false); reset(); if(w) setPlaying(true); };
  $('live-mode').onchange = function(){
    $('live-rate-wrap').style.display = this.value==='poisson' ? '' : 'none';
    var w = playing; setPlaying(false); reset(); if(w) setPlaying(true);
  };
  $('live-keep').onchange = prune;
  $('live-clock').textContent = fmt(simT);
}
if(document.readyState === 'complete') init(); else window.addEventListener('load', init);
})();
"""
"""
Live (animated) emergency-call stream for the Chisinau map.

Instead of drawing every call at once, the calls appear one by one on a
simulated clock while you watch the map. Two arrival modes (switchable in the
on-map panel):

- replay  - calls appear at their real timestamps from calls.csv, sped up by
              a factor (the generator already made those arrivals Poisson-like,
              with daily patterns).
- poisson - timestamps are ignored; arrivals are drawn on the fly from a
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
    dispatch_segments: list | None = None,
    snapshots: list | None = None,
    hospitals: list | None = None,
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
        "segments": dispatch_segments or [],
        "snapshots": snapshots or [],
        "hospitals": hospitals or [],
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
      <option value="-1">until patient arrives at hospital</option>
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
  var routeLayer = L.layerGroup().addTo(map);
  var calls = CFG.calls;
  var segments = CFG.segments || [];
  var hospCount = (CFG.hospitals && CFG.hospitals.length) ? CFG.hospitals.length : 11;
  $('live-day').textContent = CFG.day;
  $('live-rate').value = CFG.defaultRate;

  // IDs that actually have a dispatch route anywhere in the simulation
  var everRoutedIds = {};
  segments.forEach(function(s){
    if((s.kind === 'to_patient' || s.kind === 'to_hospital') && s.patient != null){
      everRoutedIds[String(s.patient)] = true;
    }
  });

  // sim-second at which each patient reaches the hospital (end of the last to_hospital segment)
  var arrivalSec = {};
  segments.forEach(function(s){
    if(s.kind === 'to_hospital' && s.patient != null){
      var k = String(s.patient), t = s.t1 * 60;
      if(arrivalSec[k] === undefined || t > arrivalSec[k]) arrivalSec[k] = t;
    }
  });

  // Track which calls have arrived so far
  var arrivedCallIds = {};

  var simT = CFG.startSec, playing = false, last = null;
  var idx = 0;                 // replay cursor
  var segIdx = 0;              // segments cursor
  var routedSegIdx = 0;        // cursor for counting routed calls
  var routedIds = {};          // unique patient/call IDs that have received a dispatch route
  var routedCount = 0;
  var nextPoisson = null;      // next Poisson arrival time (sim seconds)
  var shown = [];              // {t, marker}
  var activeRoutes = [];       // {t0, t1, polyline, marker}
  var counts = {total:0, red:0, yellow:0, green:0};

  // Segment colors
  var segColors = {
    'to_patient': '#3b82f6',
    'to_hospital': '#ef4444',
    'return': '#94a3b8'
  };

  function collectSummarySlots(){
    var slots = [];
    var panel = $('live-panel');
    var candidates = document.querySelectorAll('div, p, span, li');
    var idxCounter = 0;

    for(var i = 0; i < candidates.length; i++){
      var el = candidates[i];
      if(panel && panel.contains(el)) continue;
      if(el.children.length > 6) continue;
      var txt = (el.textContent || '').replace(/\s+/g, ' ').trim();
      if(txt.indexOf('Hospitals:') !== -1 && txt.indexOf('Calls:') !== -1 && txt.indexOf('Routed:') !== -1){
        var hasInnerMatch = false;
        for(var j = 0; j < el.children.length; j++){
          var ctxt = (el.children[j].textContent || '');
          if(ctxt.indexOf('Hospitals:') !== -1 && ctxt.indexOf('Routed:') !== -1){
            hasInnerMatch = true;
            break;
          }
        }
        if(hasInnerMatch) continue;

        var hId = 'sum-left-h-' + idxCounter;
        var cId = 'sum-left-c-' + idxCounter;
        var rId = 'sum-left-r-' + idxCounter;
        var uId = 'sum-left-u-' + idxCounter;
        idxCounter++;

        el.innerHTML =
          'Hospitals: <b id="' + hId + '">0</b> | ' +
          'Calls: <b id="' + cId + '">0</b> ' +
          '(Routed: <b id="' + rId + '">0</b>, Unrouted: <b id="' + uId + '">0</b>)';

        slots.push({
          h: $(hId),
          c: $(cId),
          r: $(rId),
          u: $(uId)
        });
      }
    }
    return slots;
  }

  var summarySlots = collectSummarySlots();

  function syncRouted(tSec){
    var curMin = tSec / 60.0;
    while(routedSegIdx < segments.length && segments[routedSegIdx].t0 <= curMin){
      var s = segments[routedSegIdx];
      if((s.kind === 'to_patient' || s.kind === 'to_hospital') && s.patient != null){
        var pid = String(s.patient);
        if(arrivedCallIds[pid] && everRoutedIds[pid] && !routedIds[pid]){
          routedIds[pid] = true;
          routedCount++;
        }
      }
      routedSegIdx++;
    }
  }

  function updateSummary(tSec){
    if(!summarySlots || !summarySlots.length){
      summarySlots = collectSummarySlots();
    }
    if(!summarySlots || !summarySlots.length) return;

    var mode = ($('live-mode') && $('live-mode').value) ? $('live-mode').value : 'replay';
    var totalCalls = Math.max(0, counts.total || 0);
    var routed = 0;

    if(mode === 'replay'){
      syncRouted(tSec);
      routed = Math.min(totalCalls, Math.max(0, routedCount || 0));
    } else {
      var ratio = (calls && calls.length && routedCount > 0)
        ? Math.min(1, routedCount / calls.length)
        : 0.85;
      routed = Math.min(totalCalls, Math.round(totalCalls * ratio));
    }

    var unrouted = Math.max(0, totalCalls - routed);
    var nextKey = hospCount + '|' + totalCalls + '|' + routed + '|' + unrouted;

    summarySlots.forEach(function(s){
      if(!s || !s.h || !s.c || !s.r || !s.u) return;
      if(s._lastKey === nextKey) return;
      s._lastKey = nextKey;
      s.h.textContent = String(hospCount);
      s.c.textContent = String(totalCalls);
      s.r.textContent = String(routed);
      s.u.textContent = String(unrouted);
    });
  }

  function expSample(ratePerSec){ return -Math.log(1 - Math.random()) / ratePerSec; }
  function rateSec(){ return Math.max(1, parseFloat($('live-rate').value)||CFG.defaultRate) / 3600; }
  function fmt(t){
    t = Math.floor(t) % 86400;
    var h=Math.floor(t/3600), m=Math.floor(t%3600/60), s=t%60;
    return [h,m,s].map(function(x){return String(x).padStart(2,'0');}).join(':');
  }

  function addCall(c, t){
    if(c[4] != null) arrivedCallIds[String(c[4])] = true;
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
    shown.push({t:t, marker:mk, id:c[4] != null ? String(c[4]) : null});
    counts.total++; counts[c[3]]++;
    $('live-total').textContent = counts.total;
    $('live-r').textContent = counts.red; $('live-y').textContent = counts.yellow; $('live-g').textContent = counts.green;
    var feed = $('live-feed'), d = document.createElement('div');
    d.innerHTML = '<span style="color:'+col+'">&#9679;</span> '+fmt(t).slice(0,5)+' #'+c[4]+' '+c[5]+' &middot; '+c[6];
    feed.insertBefore(d, feed.firstChild);
    while(feed.children.length > 6) feed.removeChild(feed.lastChild);
  }

  function addSegment(seg, t){
    var col = segColors[seg.kind] || '#3b82f6';
    var from = seg.from, to = seg.to;
    var t0 = seg.t0 * 60, t1 = seg.t1 * 60;  // convert minutes to seconds

    // Use route coordinates if available, otherwise fall back to straight line
    var routeCoords = seg.route && seg.route.length > 0 ? seg.route : [from, to];

    // Create the route line
    var line = L.polyline(routeCoords, {
      color: col,
      weight: seg.kind === 'to_hospital' ? 5 : 4,
      opacity: 0.8,
      dashArray: seg.kind === 'return' ? '6 6' : null
    }).addTo(routeLayer);

    // Create moving car marker
    var carMarker = L.circleMarker(from, {
      radius: 5,
      color: '#fff',
      weight: 2,
      fillColor: col,
      fillOpacity: 1
    }).addTo(routeLayer);

    activeRoutes.push({
      t0: t0,
      t1: t1,
      line: line,
      marker: carMarker,
      from: from,
      to: to,
      route: routeCoords,
      kind: seg.kind,
      car: seg.car
    });
  }

  function updateRoutes(t){
    var i = 0;
    while(i < activeRoutes.length){
      var r = activeRoutes[i];
      if(t < r.t0){
        i++; continue;
      }
      if(t >= r.t1){
        routeLayer.removeLayer(r.line);
        routeLayer.removeLayer(r.marker);
        activeRoutes.splice(i, 1);
        continue;
      }
      // Animate car position along the route
      var progress = (t - r.t0) / (r.t1 - r.t0);
      var lat, lon;
      
      if(r.route && r.route.length > 2){
        // Interpolate along the multi-point route
        var totalSegments = r.route.length - 1;
        var segmentProgress = progress * totalSegments;
        var segmentIndex = Math.floor(segmentProgress);
        var segmentT = segmentProgress - segmentIndex;
        
        if(segmentIndex >= totalSegments){
          // At the end
          lat = r.route[r.route.length - 1][0];
          lon = r.route[r.route.length - 1][1];
        } else {
          var p1 = r.route[segmentIndex];
          var p2 = r.route[segmentIndex + 1];
          lat = p1[0] + (p2[0] - p1[0]) * segmentT;
          lon = p1[1] + (p2[1] - p1[1]) * segmentT;
        }
      } else {
        // Fallback to straight line interpolation
        lat = r.from[0] + (r.to[0] - r.from[0]) * progress;
        lon = r.from[1] + (r.to[1] - r.from[1]) * progress;
      }
      
      r.marker.setLatLng([lat, lon]);
      i++;
    }
  }

  function prune(){
    var keep = parseInt($('live-keep').value, 10);
    if(!keep) return;
    if(keep < 0){                      // "until patient arrives at hospital" (needs the replay + dispatch data)
      if($('live-mode').value !== 'replay') return;
      shown = shown.filter(function(e){
        var a = e.id !== null ? arrivalSec[e.id] : undefined;
        if(a !== undefined && simT >= a){ layer.removeLayer(e.marker); return false; }
        return true;
      });
      return;
    }
    while(shown.length && shown[0].t < simT - keep){ layer.removeLayer(shown.shift().marker); }
  }

  function clearAll(){
    layer.clearLayers(); shown = [];
    routeLayer.clearLayers(); activeRoutes = [];
    counts = {total:0, red:0, yellow:0, green:0};
    arrivedCallIds = {};
    routedIds = {}; routedCount = 0; routedSegIdx = 0;
    ['total','r','y','g'].forEach(function(k){ $('live-'+k).textContent = 0; });
    $('live-feed').innerHTML = '';
  }

  function reset(){
    clearAll(); simT = CFG.startSec; idx = 0; segIdx = 0; nextPoisson = null; last = null;
    $('live-clock').textContent = fmt(simT);
    updateSummary(simT);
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
      // Add dispatch segments based on time
      while(segIdx < segments.length && segments[segIdx].t0 * 60 <= newT){
        addSegment(segments[segIdx], newT);
        segIdx++;
      }
    } else {
      if(nextPoisson === null) nextPoisson = simT + expSample(rateSec());
      while(nextPoisson <= newT){
        var c = calls[Math.floor(Math.random()*calls.length)];
        addCall(c, nextPoisson);
        nextPoisson += expSample(rateSec());
      }
    }

    updateRoutes(newT);
    simT = newT;
    $('live-clock').textContent = fmt(simT);
    updateSummary(simT);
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
  updateSummary(simT);
}
if(document.readyState === 'complete') init(); else window.addEventListener('load', init);
})();
"""
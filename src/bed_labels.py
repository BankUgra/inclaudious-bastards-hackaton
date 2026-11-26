"""
Live bed labels above every hospital marker.

The labels follow the clock of the live-calls panel (#live-clock) using
occupancy updates from outputs/dispatch_events.json (key "bed_events",
[t, hospital_id, occ_green, occ_yellow, occ_red, icu_occ]).
"""
from __future__ import annotations

import json
from pathlib import Path

EVENTS = Path("outputs/dispatch_events.json")


def inject_bed_labels(html: str, map_name: str, events_path: Path = EVENTS) -> str:
    ev = json.loads(events_path.read_text(encoding="utf-8"))
    if "bed_events" not in ev:
        raise SystemExit("dispatch_events.json has no 'bed_events' - re-run: python -m src.run_dispatch ...")

    by_h: dict[str, list] = {str(h["id"]): [] for h in ev["hospitals"]}
    for t, hid, g, y, r, icu in ev["bed_events"]:
        by_h[str(hid)].append([round(t * 60, 1), g, y, r, icu])

    cfg = {
        "map": map_name,
        "startSec": ev["meta"]["start_min"] * 60,
        "hospitals": [{
            "id": str(h["id"]),
            "name": h["short_name"],
            "lat": h["lat"],
            "lon": h["lon"],
            "cap": [h["beds"]["green"], h["beds"]["yellow"], h["beds"]["red"]],
            "icuCap": int(h.get("icu", 0)),
            "events": by_h[str(h["id"])],
        } for h in ev["hospitals"]],
    }
    safe_cfg = json.dumps(cfg, separators=(",", ":"), ensure_ascii=False).replace("<", "\\u003c")
    snippet = _TEMPLATE.replace("__CFG__", safe_cfg)
    return html.replace("</body>", snippet + "\n</body>", 1)


_TEMPLATE = r"""
<style>
.bedlbl{pointer-events:none}
.bedlbl .bl{width:126px;text-align:center;background:rgba(15,23,42,.92);color:#f8fafc;border-radius:8px;
 border:2px solid var(--c,#16a34a);padding:3px 6px;font-family:sans-serif;line-height:1.15;
 box-shadow:0 1px 4px rgba(0,0,0,.4);
 transition:border-color .45s ease,background-color .45s ease,transform .35s ease,opacity .35s ease}
.bedlbl .nm{font-size:10px;color:#cbd5e1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bedlbl .n{font-size:18px;font-weight:800;color:var(--c,#16a34a);
 transition:color .45s ease,opacity .3s ease}
.bedlbl .ryg{font-size:10px;color:#94a3b8;white-space:nowrap;transition:opacity .3s ease}
</style>
<script>
(function(){
var CFG = __CFG__;
function init(){
  var map = window[CFG.map];
  if(!map){ console.error('bed labels: map not found', CFG.map); return; }
  var clock = document.getElementById('live-clock');
  var items = CFG.hospitals.map(function(h){
    var icon = L.divIcon({className:'bedlbl', iconSize:[126,54], iconAnchor:[63,96],
      html:'<div class="bl"><div class="nm"></div><div class="n"></div><div class="ryg"></div></div>'});
    var mk = L.marker([h.lat,h.lon], {icon:icon, interactive:false, keyboard:false, zIndexOffset:1000}).addTo(map);
    var el = mk.getElement();
    return {
      h:h, mk:mk, el:el.querySelector('.bl'),
      nmEl:el.querySelector('.nm'), nEl:el.querySelector('.n'), rygEl:el.querySelector('.ryg'),
      last:null, icuTotal:Math.max(0, h.icuCap || 0)
    };
  });

  function occAt(ev, tSec){
    var lo=0, hi=ev.length-1, r=-1;
    while(lo<=hi){ var m=(lo+hi)>>1; if(ev[m][0] <= tSec){ r=m; lo=m+1; } else hi=m-1; }
    return r<0 ? [0,0,0,0] : [ev[r][1],ev[r][2],ev[r][3],ev[r][4]];
  }
  function clockSec(){
    var m = /(\d+):(\d+):(\d+)/.exec(clock ? clock.textContent : '');
    return m ? (+m[1])*3600 + (+m[2])*60 + (+m[3]) : CFG.startSec;
  }
  function color(free, total){
    if(total <= 0) return '#64748b';
    if(free <= 0) return '#dc2626';
    var f = free / total;
    return f > 0.35 ? '#16a34a' : (f > 0.15 ? '#f59e0b' : '#ea580c');
  }
  function render(){
    var t = clockSec();
    items.forEach(function(it){
      var o = occAt(it.h.events, t), c = it.h.cap;
      var fg = Math.max(0, c[0] - o[0]);
      var fy = Math.max(0, c[1] - o[1]);
      var fr = Math.max(0, c[2] - o[2]);
      var icuOcc = o[3] || 0;
      var icuFree = Math.max(0, it.icuTotal - icuOcc);
      var totalFree = icuFree + fg + fy + fr;
      var totalCap = it.icuTotal + c[0] + c[1] + c[2];
      var key = totalFree + '/' + icuFree + '/' + it.icuTotal + '|' + fr + ',' + fy + ',' + fg;
      if(key === it.last) return;
      it.last = key;
      it.el.style.setProperty('--c', color(totalFree, totalCap));
      it.nmEl.textContent = it.h.name;
      it.nEl.style.opacity = '0.45';
      it.rygEl.style.opacity = '0.45';
      requestAnimationFrame(function(){
        it.nEl.textContent = totalCap > 0 ? (totalFree > 0 ? String(totalFree) : 'FULL') : '—';
        it.rygEl.textContent = icuFree + '/' + it.icuTotal + ' · R' + fr + ' Y' + fy + ' G' + fg;
        it.nEl.style.opacity = '1';
        it.rygEl.style.opacity = '1';
      });
    });
  }
  render();
  setInterval(render, 150);
}
if (document.readyState === 'complete') init();
else window.addEventListener('load', init);
})();
</script>
"""
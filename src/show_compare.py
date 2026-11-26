"""
Show our dispatcher and the greedy baseline SIDE BY SIDE, with one shared Play / Pause / Restart / speed.

    python -m src.run_dispatch --algo smart  --day 2026-11-23 --start 08:00 --end 12:00
    python -m src.run_dispatch --algo greedy --day 2026-11-23 --start 08:00 --end 12:00
    python -m src.show_compare --day 2026-11-23 --start 08:00 --end 12:00

Builds outputs/map_smart.html and outputs/map_greedy.html (same options as show_calls), wraps them in
outputs/compare_view.html (two panes) and opens that page through the local web server.
Use the same --day/--start/--end that you used for run_dispatch.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from src.show_calls import serve

PAGE = """<!doctype html><meta charset="utf-8"><title>Smart vs greedy dispatch</title>
<style>
html,body{margin:0;height:100%;font-family:sans-serif;background:#0f172a;color:#f8fafc}
#bar{height:44px;display:flex;align-items:center;gap:10px;padding:0 12px;box-sizing:border-box}
#bar button,#bar select,#bar a{background:#1e293b;color:#f8fafc;border:1px solid #475569;border-radius:6px;
 padding:5px 12px;font-size:13px;cursor:pointer;text-decoration:none}
#bar button:hover,#bar a:hover{background:#334155}
#panes{display:flex;height:calc(100% - 44px);gap:4px}
.pane{flex:1;display:flex;flex-direction:column;min-width:0}
.pane h3{margin:0;padding:4px 10px;font-size:13px}
.pane iframe{flex:1;border:0;width:100%}
</style>
<div id="bar">
  <b>Dispatch comparison</b>
  <button id="play">&#9654; Play both</button>
  <button id="pause">&#10074;&#10074; Pause both</button>
  <button id="restart">&#8635; Restart both</button>
  <select id="speed" title="simulated seconds per real second">
    <option value="60">60x</option><option value="120" selected>120x</option><option value="300">300x</option>
    <option value="600">600x</option><option value="1800">1800x</option></select>
  <a href="comparison.html" target="_blank">metrics table</a>
</div>
<div id="panes">
  <div class="pane"><h3 style="color:#4ade80">OUR DISPATCHER</h3><iframe id="fa" src="map_smart.html"></iframe></div>
  <div class="pane"><h3 style="color:#fbbf24">GREEDY (nearest car, nearest hospital)</h3><iframe id="fb" src="map_greedy.html"></iframe></div>
</div>
<script>
var frames = [document.getElementById('fa'), document.getElementById('fb')];
function each(fn){ frames.forEach(function(f){ try{ fn(f.contentDocument); }catch(e){ console.error(e); } }); }
function btn(d){ return d.getElementById('live-play'); }
document.getElementById('play').onclick = function(){
  each(function(d){ if(btn(d) && btn(d).textContent.indexOf('Play') >= 0) btn(d).click(); }); };
document.getElementById('pause').onclick = function(){
  each(function(d){ if(btn(d) && btn(d).textContent.indexOf('Pause') >= 0) btn(d).click(); }); };
document.getElementById('restart').onclick = function(){ each(function(d){ d.getElementById('live-reset').click(); }); };
document.getElementById('speed').onchange = function(){ var v = this.value;
  each(function(d){ var s = d.getElementById('live-speed'); if(s) s.value = v; }); };
frames.forEach(function(f){ f.onload = function(){ try{
  var s = f.contentDocument.getElementById('live-speed'); if(s) s.value = document.getElementById('speed').value; }catch(e){} }; });
</script>
"""


def build(args, events: Path, out: Path) -> None:
    cmd = [sys.executable, "-m", "src.show_calls", "--dispatch", "--no-serve",
           "--csv", str(args.csv), "--start", args.start, "--end", args.end,
           "--events", str(events), "--out", str(out)]
    if args.day:
        cmd += ["--day", args.day]
    print(">", " ".join(cmd))
    subprocess.run(cmd, check=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", type=Path, default=Path("outputs/calls.csv"))
    ap.add_argument("--day")
    ap.add_argument("--start", default="00:00")
    ap.add_argument("--end", default="23:59")
    ap.add_argument("--smart", type=Path, default=Path("outputs/dispatch_events.json"))
    ap.add_argument("--greedy", type=Path, default=Path("outputs/dispatch_events_greedy.json"))
    ap.add_argument("--out-dir", type=Path, default=Path("outputs"))
    ap.add_argument("--no-serve", action="store_true")
    args = ap.parse_args()

    for p in (args.smart, args.greedy):
        if not p.exists():
            raise SystemExit(f"{p} not found - run `python -m src.run_dispatch --algo smart|greedy ...` first")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    build(args, args.smart, args.out_dir / "map_smart.html")
    build(args, args.greedy, args.out_dir / "map_greedy.html")
    page = args.out_dir / "compare_view.html"
    page.write_text(PAGE, encoding="utf-8")
    print(f"Saved {page.resolve()}")
    if not args.no_serve:
        serve(page)


if __name__ == "__main__":
    main()
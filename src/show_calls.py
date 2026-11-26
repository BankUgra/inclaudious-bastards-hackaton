"""
Draw calls from a CSV (made by call_generator) on the Chisinau hospital map.

    python -m src.show_calls                                  # first 200 calls, 30 routed
    python -m src.show_calls --start 08:00 --end 10:00        # only a time window
    python -m src.show_calls --day 2026-11-24 --routes 50
    python -m src.show_calls --csv outputs/calls.csv --out outputs/other_name.html
    python -m src.show_calls --dispatch --day 2026-11-23 --start 08:00 --end 12:00

All calls in the window are shown as dots (colored by triage, with a popup).
Only the first --routes of them also get a route line to the nearest hospital,
because computing routes for thousands of calls makes the map very slow.

--dispatch also draws the ambulance routes from outputs/dispatch_events.json
(road-following lines: to patient, to hospital, return to base).
"""
from __future__ import annotations

import argparse
import functools
import http.server
import threading
import webbrowser
from pathlib import Path

import folium
import pandas as pd

from src.live_calls import build_live_snippets, calls_to_payload, find_map_name, inject_into_html
from src.map_viz import build_ed_map

TRIAGE_COLORS = {"red": "#ef4444", "yellow": "#f59e0b", "green": "#22c55e"}


def serve(html_path: Path, port: int = 8000) -> None:
    """Open the map through http://localhost instead of file://.

    OpenStreetMap tile servers refuse requests that come from a local file (no Referer -> 403/blank tiles),
    so the street map only shows reliably when the page is served over http. Ctrl+C stops the server.
    """
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a, **k):                  # keep the console quiet
            pass

    handler = functools.partial(Quiet, directory=str(html_path.parent.resolve()))
    http.server.ThreadingHTTPServer.allow_reuse_address = True
    for p in range(port, port + 20):
        try:
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", p), handler)
            break
        except OSError:
            continue
    else:
        print("no free port; open the HTML file manually")
        return
    url = f"http://localhost:{p}/{html_path.name}"
    print(f"Serving {url}   (Ctrl+C to stop)")
    threading.Timer(0.6, webbrowser.open, args=(url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("stopped")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", type=Path, default=Path("outputs/calls.csv"))
    ap.add_argument("--out", type=Path, default=Path("outputs/chisinau_ed_map.html"))
    ap.add_argument("--base", type=Path, default=Path("outputs/base_map.html"),
                    help="cached base map (roads + hospitals) reused in live mode")
    ap.add_argument("--rebuild-base", action="store_true",
                    help="rebuild the cached base map (use after changing graph/hospitals)")
    ap.add_argument("--day", help="YYYY-MM-DD (default: first day in the file)")
    ap.add_argument("--start", default="00:00", help="HH:MM")
    ap.add_argument("--end", default="23:59", help="HH:MM")
    ap.add_argument("--max-calls", type=int, default=None,
                    help="max calls (default: 200 with --static, all calls in the window when live)")
    ap.add_argument("--routes", type=int, default=None,
                    help="static route lines (default: 30 with --static, 0 when live)")
    ap.add_argument("--static", action="store_true",
                    help="old behaviour: draw all calls at once instead of the live stream")
    ap.add_argument("--dispatch", action="store_true",
                    help="draw ambulance routes from outputs/dispatch_events.json")
    ap.add_argument("--events", type=Path, default=Path("outputs/dispatch_events.json"),
                    help="dispatch result to show, e.g. outputs/dispatch_events_greedy.json for the baseline")
    ap.add_argument("--no-serve", action="store_true",
                    help="only write the HTML; do not start the local web server / open the browser")
    args = ap.parse_args()
    if args.max_calls is None:
        args.max_calls = 200 if args.static else 10**9
    if args.routes is None:
        args.routes = 30 if args.static else 0

    df = pd.read_csv(args.csv, parse_dates=["timestamp"])
    day = args.day or df["timestamp"].dt.date.min().isoformat()
    df = df[df["timestamp"].dt.date.astype(str) == day]
    df = df.set_index("timestamp").between_time(args.start, args.end).reset_index()
    df = df.head(args.max_calls)
    print(f"{len(df)} calls on {day} between {args.start} and {args.end}")

    if not args.static:
        # LIVE mode: heavy base map (roads, hospitals) is built once and cached;
        # each run only injects the small panel + calls payload into a copy of it.
        if args.dispatch:
            # dispatch routes are added to the map, so the cached base map can't be reused
            import src.route_map as _rm
            from src.route_map import add_dispatch_routes
            _rm.EVENTS = args.events
            fmap = build_ed_map()
            add_dispatch_routes(fmap)
            html = fmap.get_root().render()
            # Load dispatch segments for animation
            import json
            events_path = args.events
            if events_path.exists():
                dispatch_data = json.loads(events_path.read_text(encoding="utf-8"))
                segments = dispatch_data.get("segments", [])
                snapshots = dispatch_data.get("snapshots", [])
                hospitals_data = dispatch_data.get("hospitals", [])
            else:
                segments = []
                snapshots = []
                hospitals_data = []
        else:
            import src.map_viz as _mv
            stale = args.base.exists() and args.base.stat().st_mtime < Path(_mv.__file__).stat().st_mtime
            if args.rebuild_base or stale or not args.base.exists():     # map_viz.py changed -> rebuild
                args.base.parent.mkdir(parents=True, exist_ok=True)
                build_ed_map().save(str(args.base))
                print(f"Built base map {args.base.resolve()}")
            html = args.base.read_text(encoding="utf-8")
            segments = []
            snapshots = []
            hospitals_data = []
        h1, m1 = map(int, args.start.split(":"))
        h2, m2 = map(int, args.end.split(":"))
        start_sec = h1 * 3600 + m1 * 60
        end_sec = h2 * 3600 + m2 * 60 + (59 if (h2, m2) == (23, 59) else 0)
        rows = calls_to_payload(df, start_sec)
        panel, js = build_live_snippets(rows, start_sec, end_sec, find_map_name(html), day, dispatch_segments=segments, snapshots=snapshots, hospitals=hospitals_data)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        out_html = inject_into_html(html, panel, js)
        if args.dispatch:
            from src.bed_labels import inject_bed_labels
            out_html = inject_bed_labels(out_html, find_map_name(html), args.events)
        args.out.write_text(out_html, encoding="utf-8")
        print(f"Saved {args.out.resolve()}  -> open it in your browser and press Play")
        if not args.no_serve:
            serve(args.out)
        return

    # STATIC mode: base map + routes for the first N calls
    routed = df.head(args.routes)
    sample = [(r.lat, r.lon, r.triage, int(r.pediatric)) for r in routed.itertuples()]
    fmap = build_ed_map(sample_calls=sample)

    if args.dispatch:
        import src.route_map as _rm
        from src.route_map import add_dispatch_routes
        _rm.EVENTS = args.events
        add_dispatch_routes(fmap)

    # 2) a dot for every call in the window, one toggleable layer per triage level
    layers = {t: folium.FeatureGroup(name=f"Calls: {t}", show=True) for t in TRIAGE_COLORS}
    for r in df.itertuples():
        popup = (
            f"<b>#{r.call_id}</b> {r.timestamp:%H:%M}<br>"
            f"{r.call_type} | {r.triage.upper()}<br>"
            f"age {r.age} ({r.sex}){' | pediatric' if r.pediatric else ''}<br>"
            f"{r.district}{' | needs ICU' if r.needs_icu else ''}"
        )
        folium.CircleMarker(
            location=[r.lat, r.lon],
            radius=5,
            color="#ffffff",
            weight=1,
            fill=True,
            fill_color=TRIAGE_COLORS[r.triage],
            fill_opacity=0.9,
            tooltip=f"{r.timestamp:%H:%M} {r.call_type} ({r.triage})",
            popup=folium.Popup(popup, max_width=250),
        ).add_to(layers[r.triage])
    for layer in layers.values():
        layer.add_to(fmap)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    fmap.save(str(args.out))
    print(f"Saved {args.out.resolve()}  -> open it in your browser")
    if not args.no_serve:
        serve(args.out)


if __name__ == "__main__":
    main()
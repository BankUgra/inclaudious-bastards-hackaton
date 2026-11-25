"""
Draw calls from a CSV (made by call_generator) on the Chisinau hospital map.

    python -m src.show_calls                                  # first 200 calls, 30 routed
    python -m src.show_calls --start 08:00 --end 10:00        # only a time window
    python -m src.show_calls --day 2026-11-24 --routes 50
    python -m src.show_calls --csv outputs/calls.csv --out outputs/other_name.html

All calls in the window are shown as dots (colored by triage, with a popup).
Only the first --routes of them also get a route line to the nearest hospital,
because computing routes for thousands of calls makes the map very slow.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import folium
import pandas as pd

from src.map_viz import build_ed_map

TRIAGE_COLORS = {"red": "#ef4444", "yellow": "#f59e0b", "green": "#22c55e"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", type=Path, default=Path("outputs/calls.csv"))
    ap.add_argument("--out", type=Path, default=Path("outputs/chisinau_ed_map.html"))
    ap.add_argument("--day", help="YYYY-MM-DD (default: first day in the file)")
    ap.add_argument("--start", default="00:00", help="HH:MM")
    ap.add_argument("--end", default="23:59", help="HH:MM")
    ap.add_argument("--max-calls", type=int, default=200, help="max dots on the map")
    ap.add_argument("--routes", type=int, default=30, help="how many calls also get a route line")
    args = ap.parse_args()

    df = pd.read_csv(args.csv, parse_dates=["timestamp"])
    day = args.day or df["timestamp"].dt.date.min().isoformat()
    df = df[df["timestamp"].dt.date.astype(str) == day]
    df = df.set_index("timestamp").between_time(args.start, args.end).reset_index()
    df = df.head(args.max_calls)
    print(f"{len(df)} calls on {day} between {args.start} and {args.end}")

    # 1) base map + routes for the first N calls (existing code does the routing)
    routed = df.head(args.routes)
    sample = [(r.lat, r.lon, r.triage, int(r.pediatric)) for r in routed.itertuples()]
    fmap = build_ed_map(sample_calls=sample)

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


if __name__ == "__main__":
    main()
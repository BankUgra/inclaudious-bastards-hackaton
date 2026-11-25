import math
from pathlib import Path
import folium
import networkx as nx
import osmnx as ox
import pandas as pd

from src.graph import load_graph
from src.routing import (
    TriageLevel,
    get_route_coords,
    load_hospitals_table,
    rank_hospitals_for_call,
    snap_call_to_node,
)

OUT_HTML = Path("outputs/chisinau_ed_map.html")


def _edge_coords(G: nx.MultiDiGraph) -> list[list[tuple[float, float]]]:
    """One [(lat, lon), ...] list per road edge, rounded to 5 decimals (~1 m)."""
    lines = []
    try:
        geoms = ox.graph_to_gdfs(G, nodes=False, fill_edge_geometry=True).geometry
        for geom in geoms:
            if geom is None or geom.is_empty:
                continue
            lines.append([(round(lat, 5), round(lon, 5)) for lon, lat in geom.coords])
    except Exception:
        for u, v, data in G.edges(data=True):
            if "geometry" in data:
                lines.append([(round(lat, 5), round(lon, 5)) for lon, lat in data["geometry"].coords])
            else:
                lines.append([
                    (round(float(G.nodes[u]["y"]), 5), round(float(G.nodes[u]["x"]), 5)),
                    (round(float(G.nodes[v]["y"]), 5), round(float(G.nodes[v]["x"]), 5)),
                ])
    return lines


def add_road_network_layer(m: folium.Map, G: nx.MultiDiGraph) -> None:
    """Render road edges as ONE multi-polyline (a single JS object instead of one per edge)."""
    road_layer = folium.FeatureGroup(name="Chișinău Road Network (Offline Graph)", show=True)
    lines = _edge_coords(G)
    if lines:
        folium.PolyLine(locations=lines, color="#64748b", weight=1.1, opacity=0.35,
                        smooth_factor=1.5, no_clip=False).add_to(road_layer)
    road_layer.add_to(m)


def build_ed_map(
    hospitals_df: pd.DataFrame | None = None,
    G: nx.MultiDiGraph | None = None,
    occupancy: float = 0.80,
    bays_mult: float = 1.5,
    sample_calls: list[tuple[float, float, TriageLevel, int]] | None = None,
    include_base_roads: bool = True,
) -> folium.Map:
    if G is None:
        G = load_graph()
    if hospitals_df is None:
        hospitals_df = load_hospitals_table()

    avg_lat = float(hospitals_df["lat"].mean())
    avg_lon = float(hospitals_df["lon"].mean())

    # Default tiles=None avoids 403 tile blocks; optional tile layers can be toggled in LayerControl
    m = folium.Map(location=[avg_lat, avg_lon], zoom_start=12, tiles=None, prefer_canvas=True)

    folium.TileLayer(
        tiles="https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
        attr="&copy; OpenStreetMap contributors &copy; CARTO",
        name="CartoDB Dark Matter (Optional)",
        opacity=0.85,
        show=False,
    ).add_to(m)

    folium.TileLayer(
        tiles="https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png",
        attr="&copy; OpenStreetMap contributors &copy; CARTO",
        name="CartoDB Positron Light (Optional)",
        opacity=0.75,
        show=False,
    ).add_to(m)

    folium.TileLayer(
        tiles="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
        attr="&copy; OpenStreetMap contributors",
        name="OpenStreetMap Standard (Optional)",
        opacity=0.55,
        show=False,
    ).add_to(m)

    if include_base_roads:
        add_road_network_layer(m, G)

    ped_layer = folium.FeatureGroup(name="Pediatric UPUs (pediatric=1)", show=True)
    adult_red_layer = folium.FeatureGroup(name="Adult / General UPUs (accepts_red=1)", show=True)
    adult_other_layer = folium.FeatureGroup(name="Adult / Specialized UPUs (accepts_red=0)", show=True)

    for _, row in hospitals_df.iterrows():
        hid = int(row["id"])
        is_ped = int(row["pediatric"]) == 1
        accepts_red = int(row["accepts_red"]) == 1
        base_bays = int(row["bays_base"]) if int(row["bays_base"]) > 0 else int(row["bays_min"])
        sim_bays = max(1, math.ceil(base_bays * bays_mult))
        icu_total = int(row["icu_beds"])
        icu_free = max(0, round(icu_total * (1.0 - occupancy)))
        daily_rate = float(row.get("ref_annual_visits", 0.0)) / 365.0

        if is_ped:
            target_layer = ped_layer
            icon_color = "purple"
        elif accepts_red:
            target_layer = adult_red_layer
            icon_color = "red"
        else:
            target_layer = adult_other_layer
            icon_color = "cadetblue"

        popup_html = (
            f"<div style='font-family: sans-serif; font-size: 12px; line-height: 1.45;'>"
            f"<b>#{hid} {row['short_name']}</b> (Class <b>{row['ed_class']}</b>)<br>"
            f"<span style='color:#475569;'>{row['name']}</span><br>"
            f"<b>Address:</b> {row['address']}<br>"
            f"<b>Graph Node:</b> <code>{int(row['node'])}</code><br>"
            f"<b>Bays (base / {bays_mult}x):</b> {base_bays} / <b>{sim_bays}</b> "
            f"[R:{int(row['red_bays'])} Y:{int(row['yellow_bays'])} G:{int(row['green_bays'])}]<br>"
            f"<b>ICU Beds:</b> {icu_total} total | <b>~{icu_free} free</b> @ {int(occupancy * 100)}% occ<br>"
            f"<b>Flags:</b> accepts_red={int(accepts_red)}, pediatric={int(is_ped)}<br>"
            f"<b>Ref Volume:</b> {int(row.get('ref_annual_visits', 0))}/yr (~{daily_rate:.1f}/day)<br>"
            f"<hr style='margin:6px 0;'>"
            f"<small style='color:#64748b;'>Modeled capacity &amp; reference assumptions (not live ED data).</small>"
            f"</div>"
        )

        folium.Marker(
            location=[float(row["lat"]), float(row["lon"])],
            popup=folium.Popup(popup_html, max_width=350),
            tooltip=f"#{hid} {row['short_name']} (Class {row['ed_class']})",
            icon=folium.Icon(color=icon_color, icon="plus-sign"),
        ).add_to(target_layer)

    ped_layer.add_to(m)
    adult_red_layer.add_to(m)
    adult_other_layer.add_to(m)

    routed_count = 0
    unrouted_count = 0

    if sample_calls:
        calls_layer = folium.FeatureGroup(name="Sample Calls & Shortest-ETA Routes", show=True)
        triage_colors = {"red": "#ef4444", "yellow": "#f59e0b", "green": "#22c55e"}

        for idx, (c_lat, c_lon, triage, ped) in enumerate(sample_calls, start=1):
            c_node = snap_call_to_node(c_lat, c_lon, G)
            ranked = rank_hospitals_for_call(
                call_node=c_node,
                triage=triage,
                pediatric=ped,
                occupancy=occupancy,
                hospitals_df=hospitals_df,
            )
            color = triage_colors.get(triage, "#3b82f6")
            age_label = "Pediatric" if ped == 1 else "Adult"

            folium.CircleMarker(
                location=[c_lat, c_lon],
                radius=8,
                color="#ffffff",
                weight=1.5,
                fill=True,
                fill_color=color,
                fill_opacity=0.95,
                tooltip=f"Call #{idx}: {triage.upper()} ({age_label})",
            ).add_to(calls_layer)

            if ranked:
                routed_count += 1
                best = ranked[0]
                route_coords = get_route_coords(c_node, best.node, G)
                if route_coords:
                    folium.PolyLine(
                        locations=route_coords,
                        color=color,
                        weight=4.5,
                        opacity=0.9,
                        tooltip=(
                            f"Call #{idx} → {best.short_name} "
                            f"({best.eta_min:.1f} min | {triage.upper()} | {age_label})"
                        ),
                    ).add_to(calls_layer)
            else:
                unrouted_count += 1

        calls_layer.add_to(m)

    total_calls = len(sample_calls) if sample_calls else 0
    hud_html = (
        "<div style='position: fixed; bottom: 20px; left: 20px; z-index: 9999; "
        "background: rgba(15, 23, 42, 0.92); color: #f8fafc; padding: 12px 14px; "
        "border-radius: 10px; border: 1px solid rgba(148, 163, 184, 0.25); "
        "font-family: sans-serif; font-size: 12px; line-height: 1.45; max-width: 340px;'>"
        "<div style='font-weight: 700; font-size: 13px; margin-bottom: 4px;'>"
        "Chișinău UPU Routing Prototype"
        "</div>"
        f"<div>Hospitals: <b>{len(hospitals_df)}</b> | Calls: <b>{total_calls}</b> "
        f"(Routed: <b>{routed_count}</b>, Unrouted: <b>{unrouted_count}</b>)</div>"
        f"<div>Params: occ=<b>{int(occupancy * 100)}%</b>, bays_mult=<b>{bays_mult}x</b></div>"
        "<hr style='border: none; border-top: 1px solid rgba(148,163,184,0.2); margin: 6px 0;'>"
        "<div>"
        "<span style='color:#c084fc;'>●</span> Pediatric UPU &nbsp;"
        "<span style='color:#f87171;'>●</span> Adult Red-capable &nbsp;"
        "<span style='color:#38bdf8;'>●</span> Adult Other"
        "</div>"
        "<div>"
        "<span style='color:#ef4444;'>—</span> Red &nbsp;"
        "<span style='color:#f59e0b;'>—</span> Yellow &nbsp;"
        "<span style='color:#22c55e;'>—</span> Green"
        "</div>"
        "<div style='color:#94a3b8; font-size: 11px; margin-top: 4px;'>"
        "Offline graph + modeled capacity (not live telemetry)."
        "</div>"
        "</div>"
    )
    m.get_root().html.add_child(folium.Element(hud_html))

    folium.LayerControl(collapsed=False).add_to(m)
    return m


if __name__ == "__main__":
    OUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    example_calls: list[tuple[float, float, TriageLevel, int]] = [
        (47.0245, 28.8323, "red", 0),     # Центр Кишинёва, взрослый red
        (47.0050, 28.8550, "yellow", 1),  # Ботаника/Центр, детский yellow
        (47.0480, 28.8650, "red", 0),     # Рышкановка, взрослый red
        (46.9950, 28.8200, "green", 1),   # Телецентр/Малая Малина, детский green
    ]
    fmap = build_ed_map(sample_calls=example_calls)
    fmap.save(str(OUT_HTML))
    print(f"Saved map to {OUT_HTML.resolve()}")
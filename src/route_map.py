import json
from functools import lru_cache
from pathlib import Path

import folium
import networkx as nx
import osmnx as ox

from src.graph import load_graph

EVENTS = Path("outputs/dispatch_events.json")
OUT = Path("outputs/routes_map.html")
KIND_STYLE = {                       # kind -> (color, weight, dash)
    "to_patient":  ("#3b82f6", 4, None),
    "to_hospital": ("#ef4444", 5, None),
    "return":      ("#94a3b8", 2, "6 6"),
}


def make_router(G):
    @lru_cache(maxsize=None)
    def node(lat, lon):
        return int(ox.nearest_nodes(G, X=lon, Y=lat))

    @lru_cache(maxsize=None)
    def path(a, b):
        try:
            return nx.shortest_path(G, a, b, weight="travel_time")
        except nx.NetworkXNoPath:
            return None

    def coords(p_from, p_to):
        p = path(node(*p_from), node(*p_to))
        if not p:
            return [tuple(p_from), tuple(p_to)]
        pts = [(G.nodes[n]["y"], G.nodes[n]["x"]) for n in p]
        return [tuple(p_from), *pts, tuple(p_to)]

    return coords

def add_dispatch_routes(m, G=None, kinds=("to_patient", "to_hospital"), car=None):
    """Add ambulance routes from dispatch_events.json to an existing folium map."""
    G = G or load_graph()
    route = make_router(G)
    ev = json.loads(EVENTS.read_text(encoding="utf-8"))
    sev = {p["id"]: p["severity"] for p in ev["patients"]}

    layers = {k: folium.FeatureGroup(name=f"Dispatch: {k}", show=True).add_to(m)
              for k in kinds}

    n = 0
    for s in ev["segments"]:
        if s["kind"] not in kinds or (car and s["car"] != car):
            continue
        color, w, dash = KIND_STYLE[s["kind"]]
        folium.PolyLine(
            route(s["from"], s["to"]), color=color, weight=w, dash_array=dash, opacity=.8,
            tooltip=f'{s["car"]} {s["kind"]} | pt {s.get("patient")} '
                    f'({sev.get(s.get("patient"), "-")}) | {s["t1"] - s["t0"]:.1f} min',
        ).add_to(layers[s["kind"]])
        n += 1

    print(f"dispatch routes drawn: {n} (segments in file: {len(ev['segments'])})")


if __name__ == "__main__":      # standalone map (optional)
    from src.map_viz import build_ed_map
    fmap = build_ed_map()
    add_dispatch_routes(fmap)
    fmap.save(OUT)
    print("saved", OUT.resolve())
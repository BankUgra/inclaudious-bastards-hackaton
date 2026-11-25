from pathlib import Path
import pickle
import networkx as nx
import osmnx as ox
import pandas as pd

DATA = Path("data")
DATA.mkdir(exist_ok=True)
G_PATH = DATA / "chisinau.graphml"
CSV_IN = "configs/chisinau_ed_hackathon.csv"
CSV_OUT = "configs/hospital_nodes.csv"
TT_PATH = DATA / "tt.pkl"


def load_graph() -> nx.MultiDiGraph:
    if G_PATH.exists():
        G = ox.load_graphml(G_PATH)
    else:
        G = ox.graph_from_point((47.0245, 28.8323), dist=12000, network_type="drive")
        ox.save_graphml(G, G_PATH)

    if not any("travel_time" in d for _, _, d in G.edges(data=True)):
        G = ox.add_edge_speeds(G)
        G = ox.add_edge_travel_times(G)
    return G


def _queries(r: pd.Series) -> list[str]:
    qs: list[str] = []
    if isinstance(r.get("address"), str) and r["address"].strip():
        addr = r["address"].strip()
        expanded = addr.replace("str.", "strada").replace("bd.", "bulevardul")
        qs.extend([f"{addr}, Chișinău, Moldova", f"{expanded}, Chișinău, Moldova"])
    if pd.notna(r.get("name")):
        qs.append(f"{r['name']}, Chișinău, Moldova")
    if pd.notna(r.get("short_name")):
        qs.append(f"{r['short_name']} spital, Chișinău, Moldova")
    return qs


def build_hospitals(G: nx.MultiDiGraph | None = None) -> pd.DataFrame:
    from geopy.extra.rate_limiter import RateLimiter
    from geopy.geocoders import Nominatim

    if G is None:
        G = load_graph()

    df = pd.read_csv(CSV_IN, encoding="utf-8-sig")
    df["lat"] = pd.to_numeric(df["lat"], errors="coerce")
    df["lon"] = pd.to_numeric(df["lon"], errors="coerce")

    geo = RateLimiter(
        Nominatim(user_agent="chisinau-ed-hackathon").geocode,
        min_delay_seconds=1.1,
    )

    for i, r in df.iterrows():
        if pd.isna(r["lat"]) or pd.isna(r["lon"]):
            for q in _queries(r):
                loc = geo(q)
                if loc:
                    df.loc[i, ["lat", "lon"]] = float(loc.latitude), float(loc.longitude)
                    print(f"OK   {r['short_name']}: {q}")
                    break
            else:
                print(f"MISS {r['short_name']} -> fill lat/lon by hand")

    df["node"] = pd.Series(pd.NA, index=df.index, dtype="Int64")
    ok = df.dropna(subset=["lat", "lon"])
    if not ok.empty:
        nearest = ox.nearest_nodes(
            G,
            ok["lon"].astype(float).to_numpy(),
            ok["lat"].astype(float).to_numpy(),
        )
        df.loc[ok.index, "node"] = [int(n) for n in nearest]

    bad = df[
        df["node"].isna()
        | ~df["lat"].between(46.9, 47.12, inclusive="both")
        | ~df["lon"].between(28.72, 28.95, inclusive="both")
    ]
    if len(bad):
        print("CHECK MANUALLY:\n", bad[["id", "short_name", "address", "lat", "lon"]])

    Path(CSV_OUT).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(CSV_OUT, index=False)
    return df


def build_travel_table(
    hosp_df: pd.DataFrame,
    G: nx.MultiDiGraph | None = None,
    out: Path = TT_PATH,
) -> dict[int, dict[int, float]]:
    """tt[hospital_id][node] = travel minutes from node TO hospital."""
    if G is None:
        G = load_graph()
    Gr = G.reverse(copy=False)
    tt: dict[int, dict[int, float]] = {}

    for hid, node in zip(hosp_df["id"], hosp_df["node"]):
        if pd.isna(node):
            continue
        lengths = nx.single_source_dijkstra_path_length(Gr, int(node), weight="travel_time")
        tt[int(hid)] = {int(n): sec / 60.0 for n, sec in lengths.items()}

    with open(out, "wb") as f:
        pickle.dump(tt, f)
    return tt


_TT: dict[int, dict[int, float]] | None = None


def travel_min(node: int, hospital_id: int) -> float:
    global _TT
    if _TT is None:
        with open(TT_PATH, "rb") as f:
            _TT = pickle.load(f)
    return _TT.get(int(hospital_id), {}).get(int(node), 999.0)


if __name__ == "__main__":
    graph = load_graph()
    hospitals = build_hospitals(graph)
    build_travel_table(hospitals, graph)
    print(hospitals[["id", "short_name", "lat", "lon", "node"]])
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
import networkx as nx
import osmnx as ox
import pandas as pd

from src.graph import load_graph, travel_min

NODES_CSV = Path("configs/hospital_nodes.csv")
TriageLevel = Literal["red", "yellow", "green"]


@dataclass
class HospitalCandidate:
    hospital_id: int
    short_name: str
    name: str
    ed_class: str
    node: int
    lat: float
    lon: float
    eta_min: float
    red_bays: int
    yellow_bays: int
    green_bays: int
    bays_base: int
    icu_beds: int
    icu_free_est: int
    accepts_red: int
    pediatric: int


def load_hospitals_table(csv_path: Path = NODES_CSV) -> pd.DataFrame:
    df = pd.read_csv(csv_path, encoding="utf-8-sig")
    df["id"] = df["id"].astype(int)
    df["lat"] = pd.to_numeric(df["lat"], errors="coerce")
    df["lon"] = pd.to_numeric(df["lon"], errors="coerce")
    df["node"] = pd.to_numeric(df["node"], errors="coerce").astype("Int64")
    df["accepts_red"] = pd.to_numeric(df["accepts_red"], errors="coerce").fillna(0).astype(int)
    df["pediatric"] = pd.to_numeric(df["pediatric"], errors="coerce").fillna(0).astype(int)
    df["red_bays"] = pd.to_numeric(df["red_bays"], errors="coerce").fillna(0).astype(int)
    df["yellow_bays"] = pd.to_numeric(df["yellow_bays"], errors="coerce").fillna(0).astype(int)
    df["green_bays"] = pd.to_numeric(df["green_bays"], errors="coerce").fillna(0).astype(int)
    df["bays_base"] = pd.to_numeric(df["bays_base"], errors="coerce").fillna(0).astype(int)
    df["icu_beds"] = pd.to_numeric(df["icu_beds"], errors="coerce").fillna(0).astype(int)
    return df.dropna(subset=["lat", "lon", "node"]).copy()


def snap_call_to_node(lat: float, lon: float, G: nx.MultiDiGraph | None = None) -> int:
    if G is None:
        G = load_graph()
    return int(ox.nearest_nodes(G, X=[float(lon)], Y=[float(lat)])[0])


def rank_hospitals_for_call(
    call_node: int,
    triage: TriageLevel = "yellow",
    pediatric: int = 0,
    occupancy: float = 0.80,
    hospitals_df: pd.DataFrame | None = None,
) -> list[HospitalCandidate]:
    """Return eligible hospitals sorted by shortest travel time from call_node."""
    if hospitals_df is None:
        hospitals_df = load_hospitals_table()

    filtered = hospitals_df[hospitals_df["pediatric"] == int(pediatric)]
    if triage == "red":
        filtered = filtered[filtered["accepts_red"] == 1]

    candidates: list[HospitalCandidate] = []
    for _, row in filtered.iterrows():
        hid = int(row["id"])
        node = int(row["node"])
        eta = travel_min(call_node, hid)
        if eta >= 999.0:
            continue

        icu_free_est = round(int(row["icu_beds"]) * (1.0 - float(occupancy)))
        candidates.append(
            HospitalCandidate(
                hospital_id=hid,
                short_name=str(row["short_name"]),
                name=str(row["name"]),
                ed_class=str(row["ed_class"]),
                node=node,
                lat=float(row["lat"]),
                lon=float(row["lon"]),
                eta_min=float(eta),
                red_bays=int(row["red_bays"]),
                yellow_bays=int(row["yellow_bays"]),
                green_bays=int(row["green_bays"]),
                bays_base=int(row["bays_base"]),
                icu_beds=int(row["icu_beds"]),
                icu_free_est=int(icu_free_est),
                accepts_red=int(row["accepts_red"]),
                pediatric=int(row["pediatric"]),
            )
        )

    candidates.sort(key=lambda c: c.eta_min)
    return candidates


def get_route_coords(
    call_node: int,
    hospital_node: int,
    G: nx.MultiDiGraph | None = None,
) -> list[tuple[float, float]]:
    """Return [(lat, lon), ...] along shortest travel_time path from call_node to hospital."""
    if G is None:
        G = load_graph()
    try:
        path = nx.shortest_path(G, int(call_node), int(hospital_node), weight="travel_time")
    except nx.NetworkXNoPath:
        return []
    return [(float(G.nodes[n]["y"]), float(G.nodes[n]["x"])) for n in path]


if __name__ == "__main__":
    graph = load_graph()
    hosp_df = load_hospitals_table()

    # Пример: детский вызов (pediatric=1, triage="yellow") в центре Кишинёва
    c_node = snap_call_to_node(47.0245, 28.8323, graph)
    ranked = rank_hospitals_for_call(c_node, triage="yellow", pediatric=1, hospitals_df=hosp_df)
    print(f"Call node: {c_node}")
    for rank, item in enumerate(ranked, start=1):
        print(
            f"{rank}. #{item.hospital_id} {item.short_name} (Class {item.ed_class}) "
            f"| ETA: {item.eta_min:.2f} min | ped={item.pediatric} red={item.accepts_red}"
        )
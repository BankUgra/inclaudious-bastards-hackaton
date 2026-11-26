"""
Run the Dispatcher (dispatch.py) over the calls of one day and export a timeline for the live map.

    python -m src.run_dispatch                                   # whole first day in outputs/calls.csv
    python -m src.run_dispatch --start 08:00 --end 12:00 --cars-per-hospital 3
    python -m src.run_dispatch --eta haversine                   # no graph needed (quick test)

Output (outputs/dispatch_events.json) is plain data, nothing is drawn here:
    meta        day / window / parameters
    hospitals   id, short_name, lat, lon, beds, icu
    patients    one record per call: when called, which car, pickup / arrival time, hospital, bed level
    segments    every car movement: to_patient | to_hospital | return  (t0, t1, from, to) - the JS animates these
    snapshots   hospital occupancy every --snap-min minutes
    log         the dispatcher's own decision log (DIVERT, PREEMPT, OVERBOOKED, ...)

All times are MINUTES since midnight of the chosen day (the dispatcher works in minutes).

Cars drive back to their home hospital after delivering a patient. While driving home they are IDLE for the
dispatcher (it may send them to a new call from wherever they are right now).
"""
from __future__ import annotations

import argparse
import heapq
import json
from collections import OrderedDict
from pathlib import Path

import pandas as pd

from src.dispatch import (
    Config, Dispatcher, ETAProvider, GreedyDispatcher, HaversineETA, Hospital, Patient, Sev,
)

Point = tuple[float, float]
SEV = {"red": Sev.RED, "yellow": Sev.YELLOW, "green": Sev.GREEN}


# --------------------------------------------------------------------------- hospitals
def build_hospitals(df: pd.DataFrame, bays_mult: float = 1.0) -> tuple[list[Hospital], dict[str, dict]]:
    """hospital_nodes.csv rows -> dispatch.Hospital objects using exact bay counts from the table."""
    hospitals, meta = [], {}
    for _, r in df.iterrows():
        hid = str(int(r["id"]))
        beds = {
            Sev.RED: int(r["red_bays"]),
            Sev.YELLOW: int(r["yellow_bays"]),
            Sev.GREEN: int(r["green_bays"]),
        }
        hospitals.append(Hospital(hid, (float(r["lat"]), float(r["lon"])), beds, int(r["icu_beds"])))
        meta[hid] = {
            "pediatric": int(r["pediatric"]), "accepts_red": int(r["accepts_red"]),
            "short_name": str(r["short_name"]), "node": int(r["node"]),
        }
    return hospitals, meta


# --------------------------------------------------------------------------- ETA providers
class GraphETA:
    """Travel minutes on the real road graph.

    hospital ETAs  -> tt.pkl lookup (fast, precomputed by graph.build_travel_table)
    car -> patient -> one reverse Dijkstra per destination node, cached (LRU)
    """

    def __init__(self, hosp_node: dict[str, int], cache_size: int = 128):
        import networkx as nx
        import osmnx as ox
        from src.graph import load_graph, travel_min

        self._nx, self._ox, self._travel_min = nx, ox, travel_min
        self.G = load_graph()
        self.Gr = self.G.reverse(copy=False)
        self.hosp_node = hosp_node          # hospital_id(str) -> graph node
        self._nodes: dict[Point, int] = {}
        self._to: OrderedDict[int, dict[int, float]] = OrderedDict()
        self._cache_size = cache_size

    def node(self, p: Point) -> int:
        n = self._nodes.get(p)
        if n is None:
            n = int(self._ox.nearest_nodes(self.G, X=[p[1]], Y=[p[0]])[0])
            self._nodes[p] = n
        return n

    def _times_to(self, dest: int) -> dict[int, float]:
        t = self._to.get(dest)
        if t is None:
            t = self._nx.single_source_dijkstra_path_length(self.Gr, dest, weight="travel_time")
            self._to[dest] = t
            if len(self._to) > self._cache_size:
                self._to.popitem(last=False)
        else:
            self._to.move_to_end(dest)
        return t

    def eta(self, a: Point, b: Point) -> float:
        na, nb = self.node(a), self.node(b)
        if na == nb:
            return 0.0
        sec = self._times_to(nb).get(na)
        return 999.0 if sec is None else sec / 60.0

    def eta_to_hospitals(self, origin: Point) -> dict[str, float]:
        n = self.node(origin)
        return {hid: self._travel_min(n, int(hid)) for hid in self.hosp_node}


class EligibleETA:
    """Wraps an ETA provider and hides hospitals a given patient may not go to.

    dispatch.py asks `eta_to_hospitals(origin)` with no patient information, so run_dispatch registers the
    patient's location up front. Cars carrying a patient keep the patient's pickup point as their dispatcher
    position, so redirects / diversions are filtered with the same key.
    Rules (same as routing.rank_hospitals_for_call): pediatric patients -> pediatric UPUs only, adults ->
    non-pediatric only, red -> accepts_red only.
    """

    def __init__(self, base: ETAProvider, meta: dict[str, dict]):
        self.base, self.meta = base, meta
        self.allowed: dict[Point, set[str]] = {}

    def register(self, loc: Point, sev: Sev, pediatric: int) -> None:
        ped = {h for h, m in self.meta.items() if m["pediatric"] == pediatric}
        red = {h for h in ped if self.meta[h]["accepts_red"] == 1}
        # relax the rules instead of leaving a patient with no hospital at all
        self.allowed[loc] = (red or ped or set(self.meta)) if sev == Sev.RED else (ped or set(self.meta))

    def eta(self, a: Point, b: Point) -> float:
        return self.base.eta(a, b)

    def eta_to_hospitals(self, origin: Point) -> dict[str, float]:
        etas = self.base.eta_to_hospitals(origin)
        allowed = self.allowed.get(origin)
        return {h: m for h, m in etas.items() if m < 999.0 and (allowed is None or h in allowed)}


# --------------------------------------------------------------------------- simulation
class Simulation:
    def __init__(self, d: Dispatcher, eta: EligibleETA, scene_min: float, handover_min: float,
                 snap_min: float, tick_min: float = 1.0, use_route_coords: bool = True):
        self.d, self.eta = d, eta
        self.scene, self.handover = scene_min, handover_min
        self.snap_min, self.tick_min = snap_min, tick_min
        self.heap: list[tuple] = []
        self.seq = 0
        self.ver = {c: 0 for c in d.cars}          # bump to invalidate a car's scheduled events
        self.seg: dict[str, dict | None] = {c: None for c in d.cars}
        self.segments: list[dict] = []
        self.patients: dict[str, dict] = {}
        self.snapshots: list[dict] = []
        self._last_snap = -1e9
        self.bed_events: list[list] = []
        self._occ: dict[str, tuple] = {}
        self.use_route_coords = use_route_coords
        # Initialize routing infrastructure if needed
        if use_route_coords:
            import networkx as nx
            import osmnx as ox
            from src.graph import load_graph
            self._nx = nx
            self._ox = ox
            self.G = load_graph()
            self._route_cache = {}

    def _get_route_coords(self, a: Point, b: Point) -> list[list[float]]:
        """Get route coordinates along actual roads between two points."""
        if not self.use_route_coords:
            return [[round(a[0], 6), round(a[1], 6)], [round(b[0], 6), round(b[1], 6)]]

        cache_key = (a, b)
        if cache_key in self._route_cache:
            return self._route_cache[cache_key]

        try:
            node_a = int(self._ox.nearest_nodes(self.G, X=[a[1]], Y=[a[0]])[0])
            node_b = int(self._ox.nearest_nodes(self.G, X=[b[1]], Y=[b[0]])[0])
            path = self._nx.shortest_path(self.G, node_a, node_b, weight="travel_time")
            coords = [[round(float(self.G.nodes[n]["y"]), 6), round(float(self.G.nodes[n]["x"]), 6)] for n in path]
            self._route_cache[cache_key] = coords
            return coords
        except Exception:
            # Fallback to straight line if routing fails
            return [[round(a[0], 6), round(a[1], 6)], [round(b[0], 6), round(b[1], 6)]]

    # ---- event queue
    def push(self, t: float, kind: str, car: str | None = None, **kw) -> None:
        self.seq += 1
        heapq.heappush(self.heap, (t, self.seq, kind, car, self.ver.get(car, 0) if car else 0, kw))

    # ---- car movement bookkeeping
    def pos(self, car: str, now: float) -> Point:
        s = self.seg[car]
        if s is None:
            return self.d.cars[car].position
        if now >= s["t1"] or s["t1"] <= s["t0"]:
            return s["to"]
        f = (now - s["t0"]) / (s["t1"] - s["t0"])
        return (s["from"][0] + f * (s["to"][0] - s["from"][0]),
                s["from"][1] + f * (s["to"][1] - s["from"][1]))

    def _close(self, car: str, now: float) -> Point:
        """End the car's current segment (finished or cut short) and return where the car is."""
        s = self.seg[car]
        if s is None:
            return self.d.cars[car].position
        here = self.pos(car, now)
        if now < s["t1"]:
            s["cut"] = True
            s["t1"], s["to"] = now, here
        self.segments.append(s)
        self.seg[car] = None
        return here

    def _start(self, car: str, kind: str, t0: float, a: Point, b: Point, dt: float, **info) -> float:
        self.ver[car] += 1
        route_coords = self._get_route_coords(a, b)
        self.seg[car] = {"car": car, "kind": kind, "t0": t0, "t1": t0 + dt, "from": a, "to": b,
                         "route": route_coords, **info}
        return t0 + dt

    # ---- commands from the dispatcher
    def issue(self, cmds, now: float) -> None:
        for c in cmds:
            car = c.car_id
            here = self._close(car, now)
            if c.action == "go_to_patient":
                dt = self.eta.eta(here, c.target)
                t = self._start(car, "to_patient", now, here, c.target, dt, patient=c.patient_id)
                p = self.patients[c.patient_id]
                if p["t_assigned"] is None:
                    p["t_assigned"] = round(now, 2)
                else:
                    p["reassigned"] += 1
                p["car"] = car
                self.push(t + self.scene, "pickup", car)
            else:  # go_to_hospital
                hosp = self.d.hospitals[c.hospital_id]
                dt = self._eta_hospital(here, c)
                t = self._start(car, "to_hospital", now, here, hosp.location, dt,
                                patient=c.patient_id, hospital=c.hospital_id, reason=c.reason)
                self.push(t + self.handover, "arrival", car)

    def _eta_hospital(self, here: Point, c) -> float:
        origin_eta = self.eta.base.eta_to_hospitals(here)
        m = origin_eta.get(c.hospital_id)
        return m if m is not None and m < 999.0 else self.eta.base.eta(here, c.target)

    def _go_home(self, car: str, now: float) -> None:
        base = self.d.hospitals[self.d.cars[car].base].location
        here = self.d.cars[car].position
        if here == base:
            return
        delay = 0.03
        dt = self.eta.base.eta(here, base)
        t = self._start(car, "return", now + delay, here, base, dt)
        self.push(t, "home", car)

    # ---- event handlers
    def on_call(self, t: float, row: dict) -> None:
        loc = (row["lat"], row["lon"])
        sev = SEV[row["triage"]]
        self.eta.register(loc, sev, row["pediatric"])
        pid = str(row["call_id"])
        self.patients[pid] = {"id": pid, "call_id": row["call_id"], "severity": sev.name.lower(),
                              "pediatric": row["pediatric"], "location": loc, "t_call": round(t, 2),
                              "t_assigned": None, "t_pickup": None, "t_arrival": None, "car": None,
                              "hospital": None, "bed_level": None, "reassigned": 0}
        self.issue(self.d.add_patient(Patient(pid, sev, loc, t), t), t)

    def on_pickup(self, t: float, car: str) -> None:
        pid = self.d.cars[car].patient_id
        self._close(car, t - self.scene)
        cmds = self.d.on_pickup(car, t)
        self.patients[pid]["t_pickup"] = round(t, 2)
        self.issue(cmds, t)

    def on_arrival(self, t: float, car: str) -> None:
        pid = self.d.cars[car].patient_id
        a = self.d.assign[pid]
        rec = self.patients[pid]
        rec["hospital"], rec["bed_level"] = a.hospital_id, a.level.name.lower() if a.level is not None else None
        rec["t_arrival"] = round(t - self.handover, 2)
        self._close(car, t - self.handover)
        cmds = self.d.on_arrival(car, t)
        self._go_home(car, t)
        self.issue(cmds, t)

    def on_home(self, t: float, car: str) -> None:
        self._close(car, t)
        self.d.update_car_position(car, self.d.hospitals[self.d.cars[car].base].location)

    def on_tick(self, t: float) -> None:
        for car, s in self.seg.items():
            if s and s["kind"] in ("return", "to_patient"):
                self.d.update_car_position(car, self.pos(car, t))
        self.issue(self.d.tick(t), t)
        if t - self._last_snap >= self.snap_min:
            self._last_snap = t
            st = self.d.status()
            self.snapshots.append({"t": round(t, 1), "pending": len(st["pending"]),
                                   "busy_cars": sum(1 for v in st["cars"].values() if v[0] != "idle"),
                                   "hospitals": st["hospitals"]})

    def _track(self, t: float) -> None:
        """Log every change of ED bed occupancy: [t, hospital_id, occ_green, occ_yellow, occ_red, icu_occ]."""
        for hid, h in self.d.hospitals.items():
            cur = (h.occupied[Sev.GREEN], h.occupied[Sev.YELLOW], h.occupied[Sev.RED], h.icu_occupied)
            if self._occ.get(hid, (0, 0, 0, 0)) != cur:
                self._occ[hid] = cur
                self.bed_events.append([round(t, 2), hid, *cur])

    # ---- main loop
    def run(self, calls: pd.DataFrame, start_min: float, end_min: float, grace_min: float) -> None:
        for r in calls.itertuples():
            ts = r.timestamp
            t = ts.hour * 60 + ts.minute + ts.second / 60.0
            self.push(t, "call", row={"call_id": int(r.call_id), "lat": float(r.lat), "lon": float(r.lon),
                                      "triage": r.triage, "pediatric": int(r.pediatric)})
        t = start_min
        while t <= end_min + grace_min:
            self.push(t, "tick")
            t += self.tick_min
        self._track(start_min)
        horizon = end_min + grace_min
        while self.heap:
            t, _, kind, car, ver, kw = heapq.heappop(self.heap)
            if t > horizon:
                break
            if car is not None and ver != self.ver[car]:
                continue
            if kind == "call":
                self.on_call(t, kw["row"])
            elif kind == "tick":
                self.on_tick(t)
                self._track(t)
            elif kind == "pickup":
                self.on_pickup(t, car)
            elif kind == "arrival":
                self.on_arrival(t, car)
                self._track(t)
            elif kind == "home":
                self.on_home(t, car)
        for car in list(self.seg):
            if self.seg[car]:
                self.segments.append(self.seg[car])
                self.seg[car] = None


# --------------------------------------------------------------------------- CLI
def _hm(s: str) -> float:
    h, m = map(int, s.split(":"))
    return h * 60 + m


def _pt(p: Point) -> list[float]:
    return [round(p[0], 6), round(p[1], 6)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", type=Path, default=Path("outputs/calls.csv"))
    ap.add_argument("--hospitals", type=Path, default=Path("configs/hospital_nodes.csv"))
    ap.add_argument("--out", type=Path, default=None,
                    help="default: outputs/dispatch_events.json (smart) or outputs/dispatch_events_greedy.json")
    ap.add_argument("--algo", choices=["smart", "greedy"], default="smart",
                    help="smart = our dispatcher; greedy = baseline (nearest car, nearest hospital)")
    ap.add_argument("--day", help="YYYY-MM-DD (default: first day in the file)")
    ap.add_argument("--start", default="00:00")
    ap.add_argument("--end", default="23:59")
    ap.add_argument("--cars-per-hospital", type=int, default=3)
    ap.add_argument("--bays-mult", type=float, default=1.0)
    ap.add_argument("--scene-min", type=float, default=5.0, help="minutes spent on scene before leaving")
    ap.add_argument("--handover-min", type=float, default=0.0, help="minutes between arriving and being admitted")
    ap.add_argument("--snap-min", type=float, default=5.0, help="hospital snapshot interval")
    ap.add_argument("--grace-min", type=float, default=180.0,
                    help="keep simulating this long after --end so the last patients are delivered")
    ap.add_argument("--eta", choices=["graph", "haversine"], default="graph")
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    if args.out is None:
        args.out = Path("outputs/dispatch_events.json" if args.algo == "smart"
                        else "outputs/dispatch_events_greedy.json")

    from src.routing import load_hospitals_table
    hosp_df = load_hospitals_table(args.hospitals)
    hospitals, meta = build_hospitals(hosp_df, args.bays_mult)

    if args.eta == "graph":
        base: ETAProvider = GraphETA({h: m["node"] for h, m in meta.items()})
    else:
        base = HaversineETA(hospitals)
    eta = EligibleETA(base, meta)

    df = pd.read_csv(args.csv, parse_dates=["timestamp"])
    day = args.day or df["timestamp"].dt.date.min().isoformat()
    df = df[df["timestamp"].dt.date.astype(str) == day]
    df = df.set_index("timestamp").between_time(args.start, args.end).reset_index()
    print(f"{len(df)} calls on {day} between {args.start} and {args.end}")

    Algo = Dispatcher if args.algo == "smart" else GreedyDispatcher
    d = Algo(hospitals, eta, Config(), cars_per_hospital=args.cars_per_hospital, seed=args.seed)
    sim = Simulation(d, eta, args.scene_min, args.handover_min, args.snap_min)
    start_min, end_min = _hm(args.start), _hm(args.end)
    sim.run(df, start_min, end_min, args.grace_min)

    out = {
        "meta": {"day": day, "start_min": start_min, "end_min": end_min, "eta": args.eta,
                 "cars_per_hospital": args.cars_per_hospital, "bays_mult": args.bays_mult,
                 "scene_min": args.scene_min, "handover_min": args.handover_min, "seed": args.seed,
                 "algo": args.algo},
        "hospitals": [{"id": h.id, "short_name": meta[h.id]["short_name"], "lat": h.location[0],
                       "lon": h.location[1], "beds": {s.name.lower(): h.beds[s] for s in Sev},
                       "icu": h.icu_beds, **{k: meta[h.id][k] for k in ("pediatric", "accepts_red")}}
                      for h in hospitals],
        "cars": [{"id": c.id, "base": c.base} for c in d.cars.values()],
        "patients": [{**p, "location": _pt(p["location"]),
                      "t_bed": (round(d.admitted_at[p["id"]], 2) if p["id"] in d.admitted_at else None),
                      "bed_level_actual": (d.admitted_level[p["id"]].name.lower() if p["id"] in d.admitted_level else None)}
                     for p in sim.patients.values()],
        "segments": sorted(({**s, "t0": round(s["t0"], 2), "t1": round(s["t1"], 2),
                             "from": _pt(s["from"]), "to": _pt(s["to"])} for s in sim.segments),
                           key=lambda s: s["t0"]),
        "snapshots": sim.snapshots,
        "bed_events": sim.bed_events,
        "log": d.log,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")

    done = [p for p in out["patients"] if p["t_arrival"] is not None]
    waits = sorted(p["t_pickup"] - p["t_call"] for p in out["patients"] if p["t_pickup"] is not None)
    print(f"patients: {len(out['patients'])}, delivered: {len(done)}, segments: {len(out['segments'])}")
    if waits:
        print(f"call -> pickup minutes: median {waits[len(waits) // 2]:.1f}, p90 {waits[int(len(waits) * .9)]:.1f}, "
              f"max {waits[-1]:.1f}")
    print(f"decision log lines: {len(d.log)} (DIVERT/PREEMPT/OVERBOOKED/...)")
    print(f"Saved {args.out.resolve()}")


if __name__ == "__main__":
    main()
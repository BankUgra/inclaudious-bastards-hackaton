"""
Synthetic ambulance-call generator for Chisinau.

Produces a realistic stream of emergency calls (type, triage, age, location,
time) that plugs straight into the existing routing code:

    from src.call_generator import generate_calls, to_sample_calls
    calls = generate_calls(days=1, seed=42)
    fmap = build_ed_map(sample_calls=to_sample_calls(calls[:30]))

Run it directly to dump a CSV:

    python -m src.call_generator --days 7 --seed 1 --out outputs/calls.csv
    python -m src.call_generator --days 1 --snap      # also adds graph "node"

Realism comes from four things:
  1. Volume matches the hospital config (~535 calls/day = sum(ref_annual_visits)/365).
  2. Each call type has its own 24h curve (heart attacks in the morning,
     alcohol/assaults at night, road crashes at rush hour, ...).
  3. Each call type has its own age distribution and triage mix, so
     children, elderly falls, obstetric calls, etc. look right.
  4. Locations cluster around real city districts (weighted by population),
     not uniformly across the map.

All numbers are plausible EMS assumptions, NOT official Moldovan statistics.
Tune the tables below to taste.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Tunable assumptions
# ---------------------------------------------------------------------------

DEFAULT_DAILY_CALLS = 535  # ~ 195k annual ED visits / 365, from configs/

# name: (lat, lon, population weight, spread in degrees ~ 1 deg lat = 111 km)
DISTRICTS: dict[str, tuple[float, float, float, float]] = {
    "Centru":    (47.0245, 28.8323, 0.17, 0.0075),
    "Botanica":  (46.9750, 28.8650, 0.22, 0.0090),
    "Riscani":   (47.0480, 28.8650, 0.17, 0.0090),
    "Ciocana":   (47.0450, 28.8950, 0.13, 0.0070),
    "Buiucani":  (47.0300, 28.7950, 0.11, 0.0080),
    "Telecentru": (46.9980, 28.8230, 0.07, 0.0060),
    "Sculeni":   (47.0600, 28.8300, 0.07, 0.0060),
    "Durlesti":  (47.0230, 28.7600, 0.06, 0.0070),
}

# Hard bounds (same box the repo uses to sanity-check hospital coords)
LAT_BOUNDS = (46.90, 47.12)
LON_BOUNDS = (28.72, 28.95)

SEXES = ("M", "F")


def _curve(peaks: list[tuple[float, float, float]], floor: float = 0.15) -> np.ndarray:
    """24 hourly weights (sum=1) built from gaussian bumps: (hour, width, height)."""
    h = np.arange(24)
    w = np.full(24, floor, dtype=float)
    for centre, width, height in peaks:
        d = np.minimum(np.abs(h - centre), 24 - np.abs(h - centre))  # wrap at midnight
        w += height * np.exp(-0.5 * (d / width) ** 2)
    return w / w.sum()


# Daily rhythm shapes
GENERAL = _curve([(11, 2.5, 1.0), (19, 2.5, 0.9)], floor=0.25)     # quiet 3-5am, peaks late morning + evening
CARDIO = _curve([(8, 2.5, 1.3), (19, 3.0, 0.6)], floor=0.25)       # morning surge
RUSH = _curve([(8, 1.5, 1.2), (18, 2.0, 1.4)], floor=0.15)         # commute-linked
NIGHT_OUT = _curve([(23, 2.5, 1.4), (2, 2.5, 1.0), (20, 2.0, 0.4)], floor=0.10)
ELDERLY = _curve([(10, 3.0, 1.0), (21, 3.0, 0.5)], floor=0.30)
CHILD = _curve([(20, 3.0, 1.0), (1, 2.5, 0.6), (12, 3.0, 0.5)], floor=0.20)  # kids get sick in the evening/night
FLAT = np.full(24, 1 / 24)


@dataclass(frozen=True)
class CallType:
    share: float                       # share of all calls
    triage: tuple[float, float, float]  # P(red), P(yellow), P(green)
    age: tuple[str, float, float]      # ("normal", mean, sd) | ("child", ...) | ("mix", p_child, ...)
    hours: np.ndarray                  # 24h rhythm
    weekend_mult: float = 1.0
    icu_prob: float = 0.0              # P(needs ICU | red); yellow gets 12% of this
    scene_min: tuple[float, float] = (12.0, 4.0)  # on-scene time, mean/sd (min)


CALL_TYPES: dict[str, CallType] = {
    "cardiac":       CallType(0.09, (0.30, 0.50, 0.20), ("normal", 65, 13), CARDIO,    1.00, 0.55, (25, 8)),
    "stroke":        CallType(0.04, (0.35, 0.50, 0.15), ("normal", 71, 12), ELDERLY,   1.00, 0.50, (20, 6)),
    "respiratory":   CallType(0.09, (0.12, 0.50, 0.38), ("mix", 0.22, 5, 3, 68, 14), CHILD, 1.00, 0.35, (18, 6)),
    "hypertension":  CallType(0.12, (0.01, 0.35, 0.64), ("normal", 66, 13), CARDIO,    0.90, 0.10, (15, 5)),
    "syncope_dizzy": CallType(0.05, (0.03, 0.40, 0.57), ("normal", 58, 22), GENERAL,   1.00, 0.10, (14, 5)),
    "abdominal":     CallType(0.08, (0.04, 0.46, 0.50), ("normal", 46, 20), GENERAL,   1.05, 0.15, (15, 5)),
    "fever_infection": CallType(0.08, (0.02, 0.28, 0.70), ("mix", 0.45, 3, 3, 52, 22), CHILD, 1.00, 0.10, (12, 4)),
    "fall_fracture": CallType(0.11, (0.04, 0.46, 0.50), ("mix", 0.05, 8, 4, 77, 10), ELDERLY, 0.95, 0.08, (18, 6)),
    "trauma_road":   CallType(0.04, (0.28, 0.50, 0.22), ("normal", 36, 15), RUSH,      1.15, 0.45, (28, 9)),
    "trauma_other":  CallType(0.06, (0.08, 0.47, 0.45), ("mix", 0.12, 9, 4, 36, 15), NIGHT_OUT, 1.35, 0.20, (16, 6)),
    "intoxication":  CallType(0.05, (0.06, 0.34, 0.60), ("normal", 38, 14), NIGHT_OUT, 1.50, 0.15, (15, 6)),
    "psychiatric":   CallType(0.03, (0.02, 0.38, 0.60), ("normal", 36, 15), NIGHT_OUT, 1.10, 0.05, (25, 10)),
    "obstetric":     CallType(0.03, (0.08, 0.52, 0.40), ("normal", 28, 5),  GENERAL,   1.00, 0.10, (20, 7)),
    "diabetic":      CallType(0.025, (0.08, 0.47, 0.45), ("normal", 60, 17), GENERAL,  1.00, 0.20, (18, 6)),
    "seizure":       CallType(0.02, (0.10, 0.55, 0.35), ("mix", 0.20, 6, 5, 42, 20), GENERAL, 1.05, 0.20, (20, 7)),
    "allergic":      CallType(0.015, (0.15, 0.45, 0.40), ("mix", 0.30, 8, 5, 35, 15), GENERAL, 1.00, 0.15, (15, 5)),
    "general_weak":  CallType(0.065, (0.00, 0.20, 0.80), ("normal", 62, 20), GENERAL,  0.95, 0.00, (12, 4)),
    "pain_other":    CallType(0.05, (0.01, 0.30, 0.69), ("normal", 52, 20), GENERAL,   1.00, 0.02, (12, 4)),
}

# Day of week effect on total volume (Mon=0). Weekends a bit busier overall.
DOW_VOLUME = np.array([1.02, 0.98, 0.97, 0.98, 1.02, 1.04, 1.00])

# Rare multi-casualty event (e.g. multi-vehicle crash): off by default.
MCI_SIZE = (3, 6)


# ---------------------------------------------------------------------------
# Output record
# ---------------------------------------------------------------------------

@dataclass
class Call:
    call_id: int
    timestamp: datetime
    call_type: str
    triage: str            # "red" | "yellow" | "green"  (same labels as routing.py)
    age: int
    sex: str
    pediatric: int         # 1 if age < 18   (same flag routing.py filters on)
    needs_icu: int
    scene_min: float       # on-scene time before transport
    district: str
    lat: float
    lon: float
    node: int | None = None  # filled when snap=True
    incident_id: int | None = None  # set for multi-casualty groups


# ---------------------------------------------------------------------------
# Sampling helpers
# ---------------------------------------------------------------------------

def _sample_age(spec: tuple, rng: np.random.Generator) -> int:
    kind = spec[0]
    if kind == "normal":
        _, mean, sd = spec
        return int(np.clip(rng.normal(mean, sd), 18, 99))
    # ("mix", p_child, child_mean, child_sd, adult_mean, adult_sd)
    _, p_child, c_mean, c_sd, a_mean, a_sd = spec
    if rng.random() < p_child:
        return int(np.clip(rng.normal(c_mean, c_sd), 0, 17))
    return int(np.clip(rng.normal(a_mean, a_sd), 18, 99))


def _sample_location(rng: np.random.Generator, district: str | None = None) -> tuple[str, float, float]:
    names = list(DISTRICTS)
    if district is None:
        w = np.array([DISTRICTS[n][2] for n in names])
        district = names[rng.choice(len(names), p=w / w.sum())]
    lat0, lon0, _, spread = DISTRICTS[district]
    for _ in range(10):  # keep inside the city box
        lat = rng.normal(lat0, spread)
        lon = rng.normal(lon0, spread * 1.35)  # 1 deg lon is shorter than 1 deg lat
        if LAT_BOUNDS[0] <= lat <= LAT_BOUNDS[1] and LON_BOUNDS[0] <= lon <= LON_BOUNDS[1]:
            break
    else:
        lat, lon = lat0, lon0
    return district, round(float(lat), 6), round(float(lon), 6)


def _make_call(call_id, ts, ctype, rng, location=None, force_triage=None) -> Call:
    spec = CALL_TYPES[ctype]
    triage = force_triage or rng.choice(["red", "yellow", "green"], p=spec.triage)
    age = _sample_age(spec.age, rng)
    district, lat, lon = location or _sample_location(rng)

    icu_p = spec.icu_prob if triage == "red" else (spec.icu_prob * 0.12 if triage == "yellow" else 0.0)
    if ctype == "obstetric":
        sex = "F"
    else:
        sex = SEXES[int(rng.random() < 0.5)]
    mean, sd = spec.scene_min

    return Call(
        call_id=call_id,
        timestamp=ts,
        call_type=ctype,
        triage=str(triage),
        age=age,
        sex=sex,
        pediatric=int(age < 18),
        needs_icu=int(rng.random() < icu_p),
        scene_min=round(float(max(5.0, rng.normal(mean, sd))), 1),
        district=district,
        lat=lat,
        lon=lon,
    )


# ---------------------------------------------------------------------------
# Main generator
# ---------------------------------------------------------------------------

def generate_calls(
    days: int = 1,
    daily_calls: float = DEFAULT_DAILY_CALLS,
    start: datetime | None = None,
    seed: int | None = 42,
    mci_per_week: float = 0.0,
    snap: bool = False,
) -> list[Call]:
    """
    Generate `days` days of calls, sorted by time.

    daily_calls  average calls/day (use e.g. 1.3x to stress-test the system)
    mci_per_week average multi-casualty incidents per week (0 = off)
    snap         add the nearest road-graph node to each call (needs osmnx + data/chisinau.graphml)
    """
    rng = np.random.default_rng(seed)
    start = start or datetime(2026, 11, 23)  # a Monday
    start = start.replace(hour=0, minute=0, second=0, microsecond=0)

    names = list(CALL_TYPES)
    shares = np.array([CALL_TYPES[n].share for n in names])
    shares = shares / shares.sum()

    calls: list[Call] = []
    cid = 1

    for d in range(days):
        day0 = start + timedelta(days=d)
        dow = day0.weekday()
        weekend = dow >= 5
        day_total = daily_calls * DOW_VOLUME[dow]

        for ti, tname in enumerate(names):
            spec = CALL_TYPES[tname]
            mult = spec.weekend_mult if weekend else 1.0
            expected_day = day_total * shares[ti] * mult
            hourly = rng.poisson(expected_day * spec.hours)  # Poisson count per hour
            for hour, n in enumerate(hourly):
                for _ in range(int(n)):
                    ts = day0 + timedelta(hours=hour, seconds=float(rng.uniform(0, 3600)))
                    calls.append(_make_call(cid, ts, tname, rng))
                    cid += 1

        # rare multi-casualty events
        if mci_per_week > 0:
            for _ in range(rng.poisson(mci_per_week / 7)):
                hour = int(rng.choice(24, p=RUSH))
                t0 = day0 + timedelta(hours=hour, seconds=float(rng.uniform(0, 3600)))
                loc = _sample_location(rng)
                inc = int(rng.integers(1_000_000))
                for _ in range(int(rng.integers(MCI_SIZE[0], MCI_SIZE[1] + 1))):
                    ts = t0 + timedelta(seconds=float(rng.uniform(0, 240)))
                    c = _make_call(cid, ts, "trauma_road", rng, location=loc)
                    c.incident_id = inc
                    calls.append(c)
                    cid += 1

    calls.sort(key=lambda c: c.timestamp)
    for i, c in enumerate(calls, start=1):  # renumber chronologically
        c.call_id = i

    if snap:
        from src.graph import load_graph
        import osmnx as ox
        G = load_graph()
        nodes = ox.nearest_nodes(G, X=[c.lon for c in calls], Y=[c.lat for c in calls])
        for c, n in zip(calls, nodes):
            c.node = int(n)

    return calls


# ---------------------------------------------------------------------------
# Adapters
# ---------------------------------------------------------------------------

def to_dataframe(calls: list[Call]) -> pd.DataFrame:
    return pd.DataFrame([asdict(c) for c in calls])


def to_sample_calls(calls: list[Call]) -> list[tuple[float, float, str, int]]:
    """Format expected by map_viz.build_ed_map(sample_calls=...)."""
    return [(c.lat, c.lon, c.triage, c.pediatric) for c in calls]


def summary(calls: list[Call]) -> str:
    df = to_dataframe(calls)
    days = max(1, df["timestamp"].dt.normalize().nunique())
    lines = [
        f"{len(df)} calls over {days} day(s)  (~{len(df) / days:.0f}/day)",
        "triage:    " + ", ".join(f"{k} {v:.0%}" for k, v in df["triage"].value_counts(normalize=True).items()),
        f"pediatric: {df['pediatric'].mean():.0%}   needs ICU: {df['needs_icu'].mean():.1%}   median age: {int(df['age'].median())}",
        "top types: " + ", ".join(f"{k} {v:.0%}" for k, v in df["call_type"].value_counts(normalize=True).head(6).items()),
        "busiest hours: " + ", ".join(f"{h:02d}:00" for h in df["timestamp"].dt.hour.value_counts().head(3).index),
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Generate synthetic ambulance calls for Chisinau")
    ap.add_argument("--days", type=int, default=1)
    ap.add_argument("--daily-calls", type=float, default=DEFAULT_DAILY_CALLS)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--mci-per-week", type=float, default=0.0)
    ap.add_argument("--snap", action="store_true", help="add nearest graph node per call")
    ap.add_argument("--out", type=Path, default=Path("outputs/calls.csv"))
    args = ap.parse_args()

    result = generate_calls(args.days, args.daily_calls, seed=args.seed,
                            mci_per_week=args.mci_per_week, snap=args.snap)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    to_dataframe(result).to_csv(args.out, index=False)
    print(summary(result))
    print(f"Saved {args.out}")
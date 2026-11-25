"""PERSON 3. Seeded scenario generator.

DEMAND points are APPROXIMATE district centres, placeholders for Person 1's
population-weighted demand points (WorldPop) if time allows.
"""
import numpy as np

import config
from contracts import Incident, Scenario

DEMAND = [  # name, lat, lon, weight
    ("Centru", 47.0245, 28.8323, 3), ("Botanica", 46.9800, 28.8650, 3),
    ("Riscani", 47.0500, 28.8600, 2), ("Ciocana", 47.0450, 28.8900, 2),
    ("Buiucani", 47.0350, 28.7900, 2), ("Telecentru", 46.9900, 28.8100, 1),
]


def _point(rng, center=None, sigma=0.008):
    if center is None:
        w = np.array([d[3] for d in DEMAND], float)
        d = DEMAND[rng.choice(len(DEMAND), p=w / w.sum())]
        center = (d[1], d[2])
    return center[0] + rng.normal(0, sigma), center[1] + rng.normal(0, sigma * 1.4)


def _poisson_times(rng, rate_per_min, horizon):
    t, out = 0.0, []
    while True:
        t += rng.exponential(1 / rate_per_min)
        if t >= horizon:
            return out
        out.append(t)


def generate(name, seed) -> Scenario:
    rng = np.random.default_rng(seed)
    rate = config.AMB_INCIDENTS_PER_HOUR / 60
    walkin = {}
    if name == "refugee_wave":
        rate *= config.REFUGEE_AMB_MULT
        walkin = {h: config.REFUGEE_LOAD_MULT for h in config.REFUGEE_HOSPITALS}
    elif name not in ("normal", "mass_casualty"):
        raise ValueError(f"unknown scenario {name}")

    mix = config.AMB_TRIAGE_MIX
    raw = []   # (t, lat, lon, triage)
    for t in _poisson_times(rng, rate, config.SIM_HORIZON_MIN):
        lat, lon = _point(rng)
        raw.append((t, lat, lon, rng.choice(list(mix), p=list(mix.values()))))

    if name == "mass_casualty":
        centre = _point(rng)
        for _ in range(config.MASS_CASUALTY_N):
            t = config.MASS_CASUALTY_START_MIN + rng.uniform(0, config.MASS_CASUALTY_WINDOW_MIN)
            lat, lon = _point(rng, centre, sigma=0.002)
            raw.append((t, lat, lon, rng.choice(["red", "yellow", "green"], p=[0.3, 0.4, 0.3])))

    raw.sort(key=lambda r: r[0])
    incidents = [Incident(i, t, la, lo, str(tr), bool(rng.random() < config.CHILD_SHARE))
                 for i, (t, la, lo, tr) in enumerate(raw)]
    return Scenario(name, seed, incidents, walkin)

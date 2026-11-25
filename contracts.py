"""Shared interfaces. Agree on these in the first 15 minutes; do not change silently.

Positions are (lat, lon) tuples. Person 1 may snap them to graph nodes internally
inside geo.travel_min, but the rest of the code only passes (lat, lon).

Interfaces
----------
geo.load_hospitals() -> DataFrame           (the CSV, with lat/lon filled in)
geo.travel_min(a, b) -> float               minutes by road between two (lat, lon)
scenarios.generate(name, seed) -> Scenario
policies.POLICIES[name](incident, amb_pos, state) -> hospital_id
    state[hospital_id] = {queue_len, free_bays, free_icu, inbound, bays,
                          lat, lon, pediatric, accepts_red}
simulate.run(scenario, policy, seed, **overrides) -> DataFrame with LOG_COLUMNS
evaluate.* reads those logs and writes results/summary.csv
"""
from dataclasses import dataclass, field

TRIAGE = ("red", "yellow", "green")


@dataclass
class Incident:
    id: int
    t_min: float          # minutes since simulation start
    lat: float
    lon: float
    triage: str           # "red" | "yellow" | "green"
    child: bool = False


@dataclass
class Scenario:
    name: str
    seed: int
    incidents: list = field(default_factory=list)
    walkin_mult: dict = field(default_factory=dict)   # hospital_id -> walk-in load multiplier


# One row per ambulance patient. t_treated is NaN if never treated before the horizon.
LOG_COLUMNS = [
    "scenario", "policy", "seed", "incident_id", "triage", "child",
    "t_incident", "t_dispatch", "t_arrive", "t_treated", "hospital_id",
]

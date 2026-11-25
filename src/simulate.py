"""PERSON 2. Run one scenario with one policy and one seed -> patient log."""
import numpy as np
import pandas as pd
import simpy

import config
from contracts import LOG_COLUMNS
from src import policies, scenarios
from src.ambulance import Fleet, handle_incident
from src.ed_model import ED
from src.geo import load_hospitals


def run(scenario, policy, seed, bay_mult=None, icu_occ=None, n_amb=None) -> pd.DataFrame:
    bay_mult = config.BAY_MULTIPLIER if bay_mult is None else bay_mult
    icu_occ = config.ICU_OCCUPANCY if icu_occ is None else icu_occ
    n_amb = config.N_AMBULANCES if n_amb is None else n_amb

    hosp = load_hospitals()
    sc = scenarios.generate(scenario, seed)
    env = simpy.Environment()
    eds = {int(r["id"]): ED(env, r, np.random.default_rng([seed, int(r["id"])]),
                            bay_mult, icu_occ, sc.walkin_mult.get(int(r["id"]), 1.0))
           for _, r in hosp.iterrows()}
    inbound = {hid: 0 for hid in eds}
    bases = list(zip(hosp["lat"], hosp["lon"]))
    fleet = Fleet(n_amb, bases)

    log, meta = [], dict(scenario=scenario, policy=policy, seed=seed)
    pol = policies.POLICIES[policy]
    for inc in sc.incidents:
        env.process(handle_incident(env, inc, fleet, eds, inbound, hosp, pol, log, meta))
    env.run(until=config.SIM_HORIZON_MIN)
    return pd.DataFrame(log, columns=LOG_COLUMNS)


if __name__ == "__main__":
    df = run("normal", "nearest", seed=0)
    print(df.head())
    print(f"{len(df)} patients, {df['t_treated'].notna().mean():.0%} treated before horizon")

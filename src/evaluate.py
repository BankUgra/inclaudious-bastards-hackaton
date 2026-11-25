"""PERSON 3. Metric + comparison table.

Metric: share of red patients treated within 60 min and yellow within 120 min, measured from
the incident time to the start of treatment. Patients never treated before the horizon count
as misses. Mean and 95% CI across seeds.

    python -m src.evaluate                 # tuning seeds
    python -m src.evaluate --final         # HIDDEN seeds: only after the policy is frozen
"""
import argparse

import numpy as np
import pandas as pd

import config
from src.simulate import run

SCENARIOS = ["normal", "mass_casualty", "refugee_wave"]
POLICY_NAMES = ["nearest", "smart"]


def hit_rates(log: pd.DataFrame) -> dict:
    ttc = log["t_treated"] - log["t_incident"]
    out = {}
    for tri, limit in config.TARGET_MIN.items():
        m = log["triage"] == tri
        out[tri] = float((ttc[m] <= limit).mean()) if m.any() else np.nan   # NaN ttc -> miss
    return out


def evaluate(seeds, **overrides):
    rows, balance = [], []
    for sc in SCENARIOS:
        for pol in POLICY_NAMES:
            per_seed = []
            for seed in seeds:
                log = run(sc, pol, seed, **overrides)
                per_seed.append(hit_rates(log))
                share = log["hospital_id"].value_counts(normalize=True)
                balance.append(dict(scenario=sc, policy=pol, seed=seed, max_hospital_share=share.max()))
            for tri in config.TARGET_MIN:
                v = np.array([p[tri] for p in per_seed], float)
                n = int(np.sum(~np.isnan(v)))
                ci = 1.96 * np.nanstd(v, ddof=1) / np.sqrt(n) if n > 1 else np.nan
                rows.append(dict(scenario=sc, policy=pol, triage=tri, mean_hit=np.nanmean(v),
                                 ci95=ci, n_seeds=n))
    summary = pd.DataFrame(rows)
    bal = pd.DataFrame(balance).groupby(["scenario", "policy"], as_index=False)["max_hospital_share"].mean()
    return summary, bal


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--final", action="store_true", help="use hidden test seeds")
    ap.add_argument("--n", type=int, default=None, help="limit number of seeds (quick check)")
    a = ap.parse_args()
    seeds = config.SEEDS_TEST if a.final else config.SEEDS_TUNE
    seeds = seeds[: a.n] if a.n else seeds
    summary, bal = evaluate(seeds)
    summary.to_csv("results/summary.csv", index=False)
    bal.to_csv("results/load_balance.csv", index=False)
    print(summary.pivot_table(index=["scenario", "triage"], columns="policy", values="mean_hit").round(3))
    print(bal.round(3))

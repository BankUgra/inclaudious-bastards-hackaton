"""Person 3: scenarios, policies, metrics. Depends on contracts: travel_min(a, b) -> minutes,
hospitals DataFrame with a 'node' column (Person 1), state dict (Person 2)."""
import numpy as np
import pandas as pd
from scipy import stats

# ---------- wiring (set by Person 2 / main script) ----------
HOSP = None          # DataFrame indexed by hospital id, columns incl. node, accepts_red, pediatric, bays_base
travel_min = None    # function(from_node, to_node) -> float

def init(hospitals_df, travel_fn):
    global HOSP, travel_min
    HOSP = hospitals_df.set_index("id")
    travel_min = travel_fn

# ---------- scenarios ----------
TRIAGE_NORMAL = (0.15, 0.35, 0.50)   # red, yellow, green  (assumption)
TRIAGE_MCI = (0.30, 0.45, 0.25)
CHILD_P = 0.12

def _mk(rng, i, t, node, probs):
    return {"id": i, "t_min": float(t), "node": int(node),
            "triage": str(rng.choice(["red", "yellow", "green"], p=probs)),
            "child": bool(rng.random() < CHILD_P)}

def generate(scenario, seed, demand_nodes, weights=None, hours=12, rate_per_h=8.0, hotspot=None):
    """Returns (incidents, extras). extras['ed_load_mult'] = {hospital_id: mult} for Person 2's walk-in stream."""
    rng = np.random.default_rng(seed)
    w = None if weights is None else np.asarray(weights) / np.sum(weights)
    rate = rate_per_h * (1.3 if scenario == "refugee" else 1.0)
    n = rng.poisson(rate * hours)
    ts = np.sort(rng.uniform(0, hours * 60, n))
    inc = [_mk(rng, i, t, rng.choice(demand_nodes, p=w), TRIAGE_NORMAL) for i, t in enumerate(ts)]
    extras = {"ed_load_mult": {}}
    if scenario == "mass_casualty":
        hotspot = hotspot if hotspot is not None else rng.choice(demand_nodes)
        t0 = rng.uniform(120, 480)
        for k in range(40):
            inc.append(_mk(rng, len(inc), t0 + rng.uniform(0, 20), hotspot, TRIAGE_MCI))
    if scenario == "refugee":
        ids = list(HOSP.index) if HOSP is not None else []
        pick = rng.choice(ids, size=min(3, len(ids)), replace=False) if ids else []
        extras["ed_load_mult"] = {int(h): 1.3 for h in pick}
    inc.sort(key=lambda x: x["t_min"])
    for i, x in enumerate(inc):
        x["id"] = i
    return inc, extras

# ---------- policies ----------
def _candidates(incident):
    c = HOSP
    if incident["triage"] == "red":
        c = c[c.accepts_red == 1]
    if incident["child"]:
        cp = c[c.pediatric == 1]
        c = cp if len(cp) else c           # fallback: nobody pediatric -> keep list
    return c if len(c) else HOSP

def nearest_policy(incident, ambulance_node, state):
    c = _candidates(incident)
    return min(c.index, key=lambda h: travel_min(ambulance_node, int(c.loc[h, "node"])))

SERVICE_MIN = {"red": 60.0, "yellow": 45.0, "green": 30.0}   # mean service per patient (tune/agree with Person 2)
ALPHA = 1.0   # weight on inbound ambulances; TUNE on seeds 0-9 only

def smart_policy(incident, ambulance_node, state, alpha=None):
    a = ALPHA if alpha is None else alpha
    c = _candidates(incident)
    svc = SERVICE_MIN[incident["triage"]]
    def cost(h):
        s = state[h]
        bays = max(1, int(c.loc[h, "bays_base"]))
        wait = max(0.0, (s["queue_len"] + a * s["inbound_count"] - s["free_bays"]) ) * svc / bays
        return travel_min(ambulance_node, int(c.loc[h, "node"])) + wait
    return min(c.index, key=cost)

# ---------- metrics ----------
def metrics(log):
    """log columns: t_incident, t_treated, hospital_id, triage, policy, scenario, seed.
    Returns table: per scenario/policy mean +- 95% CI over seeds of share red<=60, yellow<=120."""
    d = log.copy()
    d["wait"] = d.t_treated - d.t_incident          # untreated patients -> NaN -> counted as failure
    lim = {"red": 60, "yellow": 120}
    d = d[d.triage.isin(lim)]
    d["ok"] = d.apply(lambda r: r.wait <= lim[r.triage] if pd.notna(r.wait) else False, axis=1)
    per_seed = d.groupby(["scenario", "policy", "seed", "triage"]).ok.mean().reset_index()
    def ci(x):
        m, n = x.mean(), len(x)
        h = stats.sem(x) * stats.t.ppf(0.975, n - 1) if n > 1 else np.nan
        return pd.Series({"mean": m, "ci": h, "n_seeds": n})
    return per_seed.groupby(["scenario", "policy", "triage"]).ok.apply(ci).unstack()

def load_balance(log):
    """Share of patients per hospital, per policy (for the balance chart)."""
    return log.groupby(["scenario", "policy", "hospital_id"]).size().groupby(level=[0, 1]).transform(lambda x: x / x.sum())

if __name__ == "__main__":     # smoke test on fake data
    rng = np.random.default_rng(0)
    H = pd.DataFrame({"id": range(1, 5), "node": [10, 20, 30, 40], "accepts_red": [1, 1, 0, 1],
                      "pediatric": [0, 1, 1, 0], "bays_base": [10, 8, 6, 5]})
    init(H, lambda a, b: abs(a - b) * 0.5)
    for sc in ["normal", "mass_casualty", "refugee"]:
        inc, ex = generate(sc, 0, [10, 15, 25, 35, 45])
        print(sc, len(inc), pd.Series([i["triage"] for i in inc]).value_counts().to_dict(), ex)
    state = {h: {"queue_len": 2 * h, "free_bays": 1, "free_icu": 1, "inbound_count": 0} for h in H.id}
    inc = {"triage": "red", "child": False}
    print("nearest", nearest_policy(inc, 12, state), "smart", smart_policy(inc, 12, state))
    rows = [dict(t_incident=0, t_treated=rng.exponential(60), hospital_id=1, triage=rng.choice(["red", "yellow", "green"]),
                 policy=p, scenario="normal", seed=s) for p in ["nearest", "smart"] for s in range(10) for _ in range(30)]
    print(metrics(pd.DataFrame(rows)))
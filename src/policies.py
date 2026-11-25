"""PERSON 3. Dispatch policies: incident + ambulance position + hospital state -> hospital id.

nearest : baseline. Closest eligible hospital by drive time.
smart   : minimises drive time + predicted wait, where the predicted wait counts patients
          already queued AND ambulances already heading there (inbound). Without the
          inbound term every ambulance picks the same hospital (herding) and it overloads.
Eligibility: children -> pediatric hospitals only, adults -> non-pediatric only,
red -> accepts_red hospitals only. If nothing is eligible the constraints are relaxed.

TODO: tune smart on config.SEEDS_TUNE only. Ideas: weight on inbound, diversion threshold,
      stale-state noise, OR-Tools batch assignment during mass casualty.
"""
import config
from src.geo import travel_min


def _eligible(inc, state):
    ok = [h for h, s in state.items()
          if s["pediatric"] == int(inc.child) and (inc.triage != "red" or s["accepts_red"])]
    if not ok:   # relax: ignore the red constraint, then ignore age
        ok = [h for h, s in state.items() if s["pediatric"] == int(inc.child)] or list(state)
    return ok


def nearest(inc, pos, state):
    return min(_eligible(inc, state), key=lambda h: travel_min(pos, (state[h]["lat"], state[h]["lon"])))


def predicted_wait(inc, s):
    busy = s["bays"] - s["free_bays"]
    load = busy + s["queue_len"] + s["inbound"]
    return max(0, load - s["bays"] + 1) * config.SERVICE_MIN[inc.triage] / s["bays"]


def smart(inc, pos, state):
    return min(_eligible(inc, state),
               key=lambda h: travel_min(pos, (state[h]["lat"], state[h]["lon"]))
               + predicted_wait(inc, state[h]))


POLICIES = {"nearest": nearest, "smart": smart}

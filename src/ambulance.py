"""PERSON 2. Ambulance fleet and the incident -> pickup -> hospital process."""
import numpy as np

import config
from src.geo import travel_min


class Ambulance:
    def __init__(self, idx, pos):
        self.id, self.pos, self.busy = idx, pos, False


class Fleet:
    def __init__(self, n, base_positions):
        self.units = [Ambulance(i, base_positions[i % len(base_positions)]) for i in range(n)]

    def take_nearest(self, pos):
        free = [a for a in self.units if not a.busy]
        if not free:
            return None
        amb = min(free, key=lambda a: travel_min(a.pos, pos))
        amb.busy = True
        return amb

    def release(self, amb, new_pos):
        amb.pos, amb.busy = new_pos, False


def build_state(eds, inbound, hosp):
    """Snapshot of every ED as the policy sees it."""
    state = {}
    for hid, ed in eds.items():
        row = hosp.loc[hosp["id"] == hid].iloc[0]
        state[hid] = dict(queue_len=ed.queue_len, free_bays=ed.free_bays, free_icu=ed.free_icu,
                          inbound=inbound[hid], bays=ed.n_bays, lat=row["lat"], lon=row["lon"],
                          pediatric=int(row["pediatric"]), accepts_red=int(row["accepts_red"]))
    return state


def handle_incident(env, inc, fleet, eds, inbound, hosp, policy, log, meta):
    yield env.timeout(inc.t_min)
    row = dict(meta, incident_id=inc.id, triage=inc.triage, child=inc.child,
               t_incident=env.now, t_dispatch=np.nan, t_arrive=np.nan,
               t_treated=np.nan, hospital_id=-1)
    log.append(row)
    here = (inc.lat, inc.lon)
    while True:
        amb = fleet.take_nearest(here)
        if amb is not None:
            break
        yield env.timeout(1)                       # wait for a free ambulance
    row["t_dispatch"] = env.now
    yield env.timeout(travel_min(amb.pos, here) + config.ON_SCENE_MIN)
    hid = policy(inc, here, build_state(eds, inbound, hosp))
    pos = (float(hosp.loc[hosp["id"] == hid, "lat"].iloc[0]),
           float(hosp.loc[hosp["id"] == hid, "lon"].iloc[0]))
    inbound[hid] += 1
    yield env.timeout(travel_min(here, pos))
    inbound[hid] -= 1
    row["hospital_id"], row["t_arrive"] = hid, env.now
    env.process(eds[hid].treat(inc.triage, row))
    yield env.timeout(config.HANDOVER_MIN)
    fleet.release(amb, pos)

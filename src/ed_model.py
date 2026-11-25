"""PERSON 2. One emergency department as a SimPy priority queue.

Simplifications (state them in the pitch):
  * all treatment bays are one pool (red/yellow/green zones are not modelled separately);
    priority red > yellow > green decides who is served next, no pre-emption
  * red patients may need an ICU bed afterwards and HOLD their bay while waiting for it
    (boarding). Free ICU beds = icu_beds x (1 - ICU_OCCUPANCY).
"""
import math

import simpy

import config

PRIORITY = {"red": 0, "yellow": 1, "green": 2}


def _lognormal(rng, mean, sigma):
    mu = math.log(mean) - sigma ** 2 / 2
    return rng.lognormal(mu, sigma)


class ED:
    def __init__(self, env, row, rng, bay_mult, icu_occ, walkin_mult=1.0):
        self.env, self.rng = env, rng
        self.id = int(row["id"])
        self.n_bays = max(1, math.ceil(row["bays_min"] * bay_mult))
        self.n_icu = max(1, round(row["icu_beds"] * (1 - icu_occ)))
        self.bays = simpy.PriorityResource(env, capacity=self.n_bays)
        self.icu = simpy.Resource(env, capacity=self.n_icu)
        rate = row["ref_annual_visits"] / 365 / 1440 * config.WALKIN_SHARE * walkin_mult
        env.process(self._walkins(rate))

    # --- state exposed to policies -------------------------------------------------
    @property
    def queue_len(self):
        return len(self.bays.queue)

    @property
    def free_bays(self):
        return self.n_bays - self.bays.count

    @property
    def free_icu(self):
        return self.n_icu - self.icu.count

    # --- processes -----------------------------------------------------------------
    def _walkins(self, rate_per_min):
        mix = config.WALKIN_TRIAGE_MIX
        while True:
            yield self.env.timeout(self.rng.exponential(1 / rate_per_min))
            t = self.rng.choice(list(mix), p=list(mix.values()))
            self.env.process(self.treat(str(t), None))

    def treat(self, triage, log_row):
        """Patient process. log_row (dict) gets t_treated set when treatment starts."""
        icu_req = None
        with self.bays.request(priority=PRIORITY[triage]) as req:
            yield req
            if log_row is not None:
                log_row["t_treated"] = self.env.now
            yield self.env.timeout(_lognormal(self.rng, config.SERVICE_MIN[triage],
                                              config.SERVICE_SIGMA))
            if triage == "red" and self.rng.random() < config.ICU_NEED_PROB:
                icu_req = self.icu.request()
                yield icu_req              # boarding: the bay stays occupied until ICU frees up
        if icu_req is not None:
            yield self.env.timeout(_lognormal(self.rng, config.ICU_STAY_MIN, config.SERVICE_SIGMA))
            self.icu.release(icu_req)

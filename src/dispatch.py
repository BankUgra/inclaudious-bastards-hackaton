"""
dispatch.py - ambulance dispatching for ED patients (red / yellow / green).

The Dispatcher is EVENT DRIVEN and OWNS the hospital state (beds, ICU, reservations).
The simulation only does the following:
    1. calls add_patient(...)                      when a new patient appears
    2. calls on_pickup(...) / on_arrival(...)      when a car physically reaches a point
    3. calls tick(now)                             every simulated minute or so
    4. (optional) update_car_position(...)         while cars move, needed for ETA of moving cars
    5. executes the Commands the dispatcher returns (go to patient / go to hospital)

All times are in MINUTES. Points are (lat, lon).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import Optional, Protocol

Point = tuple[float, float]


class Sev(IntEnum):
    GREEN = 0
    YELLOW = 1
    RED = 2


class CarState(str, Enum):
    IDLE = "idle"
    TO_PATIENT = "to_patient"
    TO_HOSPITAL = "to_hospital"


# --------------------------------------------------------------------------- ETA
class ETAProvider(Protocol):
    """What your teammates must provide."""

    def eta(self, origin: Point, dest: Point) -> float:
        """Travel minutes between any two points."""

    def eta_to_hospitals(self, origin: Point) -> dict[str, float]:
        """Travel minutes from `origin` to EVERY hospital: {hospital_id: minutes}."""


class HaversineETA:
    """Stand-in for testing: straight-line distance * detour / speed."""

    def __init__(self, hospitals: list["Hospital"], speed_kmh: float = 35.0, detour: float = 1.3):
        self.h = {h.id: h.location for h in hospitals}
        self.speed, self.detour = speed_kmh, detour

    def eta(self, a: Point, b: Point) -> float:
        la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
        x = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
        km = 6371 * 2 * math.asin(math.sqrt(x)) * self.detour
        return km / self.speed * 60

    def eta_to_hospitals(self, origin: Point) -> dict[str, float]:
        return {hid: self.eta(origin, loc) for hid, loc in self.h.items()}


# --------------------------------------------------------------------------- config
def _w(r, y, g):
    return {Sev.RED: r, Sev.YELLOW: y, Sev.GREEN: g}


@dataclass
class Config:
    # how much each minute of waiting matters, per severity
    pickup_weight: dict = field(default_factory=lambda: _w(3.0, 1.5, 0.5))
    transport_weight: dict = field(default_factory=lambda: _w(2.0, 1.0, 0.5))
    # which bed levels a patient may use, in order of preference
    bed_fallbacks: dict = field(default_factory=lambda: {
        Sev.RED: [Sev.RED, Sev.YELLOW],
        Sev.YELLOW: [Sev.YELLOW, Sev.GREEN, Sev.RED],
        Sev.GREEN: [Sev.GREEN, Sev.YELLOW],
    })
    undercare_penalty: float = 10.0   # per level the patient sits BELOW what they need (red in yellow)
    overcare_penalty: float = 4.0     # per level ABOVE (green in yellow bed: wastes capacity)
    load_weight: float = 3.0          # spreads patients away from nearly full hospitals
    # redirecting a patient already en route: max extra minutes we accept, per severity
    max_diversion_delay: dict = field(default_factory=lambda: _w(0.0, 8.0, 20.0))
    diversion_weight: float = 1.0
    allow_preemption: bool = True     # red may steal a car that is driving to a lower-severity patient
    # random times (minutes) as (low, high, mode) for random.triangular
    service_minutes: dict = field(default_factory=lambda: _w((30, 120, 60), (20, 90, 45), (10, 60, 25)))
    icu_minutes: tuple = (240, 2880, 720)
    icu_prob: dict = field(default_factory=lambda: _w(1.0, 0.7, 0.1))
    downgrade_when_icu_full: bool = True


# --------------------------------------------------------------------------- data
@dataclass
class Patient:
    id: str
    severity: Sev
    location: Point
    created_at: float = 0.0


@dataclass
class Stay:
    pid: str
    severity: Sev
    level: Sev
    ready_at: float
    needs_icu: bool


@dataclass
class Hospital:
    id: str
    location: Point
    beds: dict          # {Sev: count}
    icu_beds: int
    occupied: dict = field(default_factory=lambda: {s: 0 for s in Sev})
    icu_occupied: int = 0
    stays: dict = field(default_factory=dict)     # pid -> Stay (in ED bed)
    icu: dict = field(default_factory=dict)       # pid -> release time
    waiting: list = field(default_factory=list)   # arrived but no bed (overflow)


@dataclass
class Car:
    id: str
    base: str
    position: Point
    state: CarState = CarState.IDLE
    patient_id: Optional[str] = None


@dataclass
class Assignment:
    patient: Patient
    car_id: str
    hospital_id: Optional[str] = None   # None = not decided yet (no free bed anywhere)
    level: Optional[Sev] = None         # None = overflow
    picked_up: bool = False


@dataclass
class Command:
    car_id: str
    action: str            # "go_to_patient" | "go_to_hospital"
    target: Point
    patient_id: str
    hospital_id: Optional[str] = None
    reason: str = ""


@dataclass
class Choice:
    cost: float
    hospital_id: str
    level: Optional[Sev]
    victim: Optional[Assignment] = None     # lower-priority patient that must be re-routed
    victim_to: Optional["Choice"] = None


# --------------------------------------------------------------------------- dispatcher
class Dispatcher:
    def __init__(self, hospitals: list[Hospital], eta: ETAProvider, config: Config | None = None,
                 cars_per_hospital: int = 3, seed: int | None = None):
        self.cfg = config or Config()
        self.eta = eta
        self.rng = random.Random(seed)
        self.hospitals = {h.id: h for h in hospitals}
        self.cars = {f"{h.id}-car{i}": Car(f"{h.id}-car{i}", h.id, h.location)
                     for h in hospitals for i in range(cars_per_hospital)}
        self.pending: list[Patient] = []
        self.assign: dict[str, Assignment] = {}   # patient_id -> Assignment
        self.now = 0.0
        self.log: list[str] = []
        self._walkins = 0
        self.admitted_at: dict[str, float] = {}   # patient id -> time he got an ED bed
        self.admitted_level: dict[str, Sev] = {}  # patient id -> bed level he actually got

    # ---------------------------------------------------------------- public API
    def add_patient(self, patient: Patient, now: float) -> list[Command]:
        self.now = now
        self.pending.append(patient)
        return self._dispatch_pending()

    def update_car_position(self, car_id: str, point: Point) -> None:
        self.cars[car_id].position = point

    def on_pickup(self, car_id: str, now: float) -> list[Command]:
        """Car reached the patient."""
        self.now = now
        car = self.cars[car_id]
        a = self.assign[car.patient_id]
        a.picked_up = True
        car.state = CarState.TO_HOSPITAL
        car.position = a.patient.location
        if a.hospital_id is None:
            etas = self.eta.eta_to_hospitals(car.position)
            ch = self._hospital_choice(a.patient.severity, etas)
            if ch:
                self._apply(a, ch)
            else:   # nowhere has a bed: go to the nearest one and wait there (overflow)
                a.hospital_id = min(etas, key=etas.get)
                a.level = None
                self._log(f"{a.patient.id} OVERFLOW -> {a.hospital_id}")
        h = self.hospitals[a.hospital_id]
        return [Command(car_id, "go_to_hospital", h.location, a.patient.id, h.id)]

    def on_arrival(self, car_id: str, now: float) -> list[Command]:
        """Car reached the hospital it was sent to."""
        self.now = now
        car = self.cars[car_id]
        a = self.assign.pop(car.patient_id)
        h = self.hospitals[a.hospital_id]
        p = a.patient
        order = ([a.level] if a.level is not None else []) + self.cfg.bed_fallbacks[p.severity]
        lvl = next((l for l in order if h.occupied[l] < h.beds[l]), None)
        if lvl is None:
            h.waiting.append(p)
            self._log(f"{p.id} waits in hall at {h.id}")
        else:
            self._admit(h, p.id, p.severity, lvl)
        car.state, car.patient_id, car.position = CarState.IDLE, None, h.location
        return self._resolve_overbooking() + self._dispatch_pending()

    def report_walk_in(self, hospital_id: str, level: Sev, now: float) -> list[Command]:
        """A patient we did not send occupied a bed (simulation / real world). Triggers re-checks."""
        self.now = now
        h = self.hospitals[hospital_id]
        if h.occupied[level] < h.beds[level]:
            self._walkins += 1
            self._admit(h, f"walkin-{self._walkins}", level, level)
        return self._resolve_overbooking()

    def tick(self, now: float) -> list[Command]:
        """Advance time: discharge to ICU / home, seat waiting patients, re-check every plan."""
        self.now = now
        for h in self.hospitals.values():
            for pid, until in list(h.icu.items()):
                if until <= now:
                    del h.icu[pid]
                    h.icu_occupied -= 1
            for st in list(h.stays.values()):
                if st.ready_at > now:
                    continue
                if not st.needs_icu:
                    self._release(h, st)
                elif h.icu_occupied < h.icu_beds:
                    self._release(h, st)
                    h.icu[st.pid] = now + self.rng.triangular(self.cfg.icu_minutes[0], self.cfg.icu_minutes[1],
                                                              self.cfg.icu_minutes[2])
                    h.icu_occupied += 1
                elif self.cfg.downgrade_when_icu_full:
                    for l2 in sorted((s for s in Sev if s < st.level), reverse=True):
                        if self._free(h, l2) > 0:
                            h.occupied[st.level] -= 1
                            h.occupied[l2] += 1
                            st.level = l2
                            break
            for p in sorted(h.waiting, key=lambda p: -int(p.severity)):
                lvl = next((l for l in self.cfg.bed_fallbacks[p.severity] if h.occupied[l] < h.beds[l]), None)
                if lvl is not None:
                    h.waiting.remove(p)
                    self._admit(h, p.id, p.severity, lvl)
        return self._assign_undecided() + self._resolve_overbooking() + self._dispatch_pending()

    def status(self) -> dict:
        return {
            "pending": [p.id for p in self.pending],
            "cars": {c.id: (c.state.value, c.patient_id) for c in self.cars.values()},
            "hospitals": {h.id: {
                "occupied": {s.name: f"{h.occupied[s]}/{h.beds[s]}" for s in Sev},
                "reserved": {s.name: self._reserved(h, s) for s in Sev},
                "icu": f"{h.icu_occupied}/{h.icu_beds}", "waiting": len(h.waiting)} for h in self.hospitals.values()},
        }

    # ---------------------------------------------------------------- bed accounting
    def _reserved(self, h: Hospital, lvl: Sev) -> int:
        return sum(1 for a in self.assign.values() if a.hospital_id == h.id and a.level == lvl)

    def _free(self, h: Hospital, lvl: Sev) -> int:
        """Beds that will be free once every car that is already on the way has arrived."""
        return h.beds[lvl] - h.occupied[lvl] - self._reserved(h, lvl)

    def _load(self, h: Hospital, lvl: Sev) -> float:
        cap = h.beds[lvl]
        return 1.0 if cap == 0 else (cap - self._free(h, lvl)) / cap

    def _pick_level(self, h: Hospital, sev: Sev) -> Optional[Sev]:
        return next((l for l in self.cfg.bed_fallbacks[sev] if self._free(h, l) > 0), None)

    def _bed_penalty(self, sev: Sev, lvl: Sev) -> float:
        d = int(sev) - int(lvl)
        return d * self.cfg.undercare_penalty if d > 0 else -d * self.cfg.overcare_penalty

    def _admit(self, h: Hospital, pid: str, sev: Sev, lvl: Sev) -> None:
        lo, hi, mode = self.cfg.service_minutes[sev]
        self.admitted_at[pid] = self.now
        self.admitted_level[pid] = lvl
        h.occupied[lvl] += 1
        h.stays[pid] = Stay(pid, sev, lvl, self.now + self.rng.triangular(lo, hi, mode),
                            self.rng.random() < self.cfg.icu_prob[sev])

    def _release(self, h: Hospital, st: Stay) -> None:
        h.occupied[st.level] -= 1
        del h.stays[st.pid]

    # ---------------------------------------------------------------- hospital choice
    def _where(self, a: Assignment) -> Point:
        """Point from which the patient still has to travel to the hospital."""
        return self.cars[a.car_id].position if a.picked_up else a.patient.location

    def _hospital_choice(self, sev: Sev, etas: dict, allow_displace: bool = True,
                         exclude: set = frozenset()) -> Optional[Choice]:
        best = None
        for h in self.hospitals.values():
            if h.id in exclude or h.id not in etas:
                continue
            base = self.cfg.transport_weight[sev] * etas[h.id]
            lvl = self._pick_level(h, sev)
            if lvl is not None:
                cand = Choice(base + self._bed_penalty(sev, lvl) + self.cfg.load_weight * self._load(h, lvl),
                              h.id, lvl)
            elif allow_displace:
                cand = self._displacement_choice(h, sev, base)
            else:
                cand = None
            if cand and (best is None or cand.cost < best.cost):
                best = cand
        return best

    def _displacement_choice(self, h: Hospital, sev: Sev, base: float) -> Optional[Choice]:
        """h is full, but a lower-priority patient is on the way to it: can THEY go elsewhere cheaply?"""
        best = None
        for v in self.assign.values():
            vsev = v.patient.severity
            if v.hospital_id != h.id or vsev >= sev or v.level not in self.cfg.bed_fallbacks[sev]:
                continue
            limit = self.cfg.max_diversion_delay[vsev]
            if limit <= 0:
                continue
            vetas = self.eta.eta_to_hospitals(self._where(v))
            alt = self._hospital_choice(vsev, vetas, allow_displace=False, exclude={h.id})
            if alt is None:
                continue
            delta = max(vetas[alt.hospital_id] - vetas[h.id], 0.0)
            if delta > limit:
                continue
            cost = base + self._bed_penalty(sev, v.level) + self.cfg.diversion_weight * delta
            if best is None or cost < best.cost:
                best = Choice(cost, h.id, v.level, victim=v, victim_to=alt)
        return best

    def _apply(self, a: Assignment, ch: Choice, reason: str = "") -> list[Command]:
        cmds: list[Command] = []
        if ch.victim:
            self._log(f"DIVERT {ch.victim.patient.id}: {ch.hospital_id} -> {ch.victim_to.hospital_id} "
                      f"(to free a bed for {a.patient.id})")
            cmds += self._apply(ch.victim, ch.victim_to, reason="redirect: bed needed for higher priority")
        a.hospital_id, a.level = ch.hospital_id, ch.level
        if a.picked_up:
            h = self.hospitals[a.hospital_id]
            cmds.append(Command(a.car_id, "go_to_hospital", h.location, a.patient.id, h.id, reason))
        return cmds

    # ---------------------------------------------------------------- dispatching
    def _idle_cars(self):
        return [c for c in self.cars.values() if c.state == CarState.IDLE]

    def _choose_car(self, p: Patient) -> Optional[Car]:
        cars = self._idle_cars()
        return min(cars, key=lambda c: self.eta.eta(c.position, p.location)) if cars else None

    def _preempt(self, p: Patient) -> Optional[Car]:
        """No idle car: take one that is still driving to a LOWER severity patient."""
        cands = [a for a in self.assign.values()
                 if not a.picked_up and a.patient.severity < p.severity]
        if not cands:
            return None
        v = min(cands, key=lambda a: self.eta.eta(self.cars[a.car_id].position, p.location))
        self._log(f"PREEMPT car {v.car_id}: {v.patient.id} -> back to queue, {p.id} first")
        del self.assign[v.patient.id]
        self.pending.append(v.patient)
        car = self.cars[v.car_id]
        car.state, car.patient_id = CarState.IDLE, None
        return car

    def _dispatch_pending(self) -> list[Command]:
        cmds: list[Command] = []
        progress = True
        while progress and self.pending:
            progress = False
            self.pending.sort(key=lambda p: (-int(p.severity), p.created_at))
            for p in list(self.pending):
                car = self._choose_car(p)
                if car is None and self.cfg.allow_preemption:
                    car = self._preempt(p)
                    if car:
                        progress = True   # queue changed, restart ordering
                if car is None:
                    break
                self.pending.remove(p)
                a = Assignment(p, car.id)
                ch = self._hospital_choice(p.severity, self.eta.eta_to_hospitals(p.location))
                cmds += self._apply(a, ch) if ch else []
                self.assign[p.id] = a
                car.state, car.patient_id = CarState.TO_PATIENT, p.id
                cmds.append(Command(car.id, "go_to_patient", p.location, p.id, a.hospital_id))
                self._log(f"{p.id} [{p.severity.name}] <- {car.id}, hospital={a.hospital_id} bed={a.level}")
                progress = True
                break
        return cmds

    def _assign_undecided(self) -> list[Command]:
        cmds: list[Command] = []
        for a in list(self.assign.values()):
            if a.hospital_id is None and not a.picked_up:
                ch = self._hospital_choice(a.patient.severity, self.eta.eta_to_hospitals(a.patient.location))
                if ch:
                    cmds += self._apply(a, ch)
        return cmds

    def _resolve_overbooking(self) -> list[Command]:
        """More cars heading to a hospital than it has beds (walk-ins, ICU boarding...): re-route the
        lowest-priority ones."""
        cmds: list[Command] = []
        for h in self.hospitals.values():
            for lvl in Sev:
                while self._free(h, lvl) < 0:
                    victims = sorted((a for a in self.assign.values()
                                      if a.hospital_id == h.id and a.level == lvl),
                                     key=lambda a: (int(a.patient.severity), -a.patient.created_at))
                    moved = False
                    for v in victims:
                        sev = v.patient.severity
                        l2 = next((l for l in self.cfg.bed_fallbacks[sev] if l != lvl and self._free(h, l) > 0), None)
                        if l2 is not None:
                            ch = Choice(0, h.id, l2)
                        else:
                            ch = self._hospital_choice(sev, self.eta.eta_to_hospitals(self._where(v)),
                                                       allow_displace=False, exclude={h.id})
                        if ch:
                            self._log(f"OVERBOOKED {h.id}/{lvl.name}: {v.patient.id} -> {ch.hospital_id}")
                            cmds += self._apply(v, ch, reason="redirect: hospital overbooked")
                            moved = True
                            break
                    if not moved:
                        break
        return cmds

    def _log(self, msg: str) -> None:
        self.log.append(f"[{self.now:7.1f}] {msg}")


# --------------------------------------------------------------------------- baseline
class GreedyDispatcher(Dispatcher):
    """BASELINE for comparison: "send the nearest ambulance to the nearest hospital".

    Differences from Dispatcher:
      * patients are served first-come-first-served (severity is ignored, no preemption)
      * the hospital is simply the one with the shortest travel time from the patient
        (no bed accounting, no reservations, no load balancing, no diversion)
      * if the hospital has no free bed when the car arrives, the patient waits in the hall
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cfg.allow_preemption = False

    def _hospital_choice(self, sev, etas, allow_displace=True, exclude=frozenset()):
        cand = [(m, h) for h, m in etas.items() if h in self.hospitals and h not in exclude]
        if not cand:
            return None
        m, h = min(cand)
        return Choice(m, h, None)      # level None: no bed reserved

    def _dispatch_pending(self) -> list[Command]:
        cmds: list[Command] = []
        for p in sorted(self.pending, key=lambda p: p.created_at):     # FIFO
            car = self._choose_car(p)
            if car is None:
                break
            self.pending.remove(p)
            a = Assignment(p, car.id)
            ch = self._hospital_choice(p.severity, self.eta.eta_to_hospitals(p.location))
            if ch:
                a.hospital_id = ch.hospital_id
            self.assign[p.id] = a
            car.state, car.patient_id = CarState.TO_PATIENT, p.id
            cmds.append(Command(car.id, "go_to_patient", p.location, p.id, a.hospital_id))
            self._log(f"{p.id} [{p.severity.name}] <- {car.id}, nearest hospital={a.hospital_id}")
        return cmds

    def _assign_undecided(self) -> list[Command]:
        return []

    def _resolve_overbooking(self) -> list[Command]:
        return []
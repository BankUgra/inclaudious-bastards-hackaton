import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from dispatch import *

def hosp(hid, lon, g=0, y=0, r=0, icu=1):
    return Hospital(hid, (47.0, lon), {Sev.GREEN: g, Sev.YELLOW: y, Sev.RED: r}, icu)

def make():
    hs = [hosp("A", 28.80, g=1), hosp("B", 28.86, g=2, y=0, r=0)]
    d = Dispatcher(hs, HaversineETA(hs), cars_per_hospital=1, seed=1)
    d.cfg.diversion_weight = 0.3
    return d

def test_green_diverted_for_yellow():
    d = make()
    g = Patient("g1", Sev.GREEN, (47.0, 28.801), 0)
    cmds = d.add_patient(g, 0)
    assert d.assign["g1"].hospital_id == "A"            # last green bed in A
    d.on_pickup(cmds[0].car_id, 3)                      # green is now in the car
    y = Patient("y1", Sev.YELLOW, (47.0, 28.802), 4)
    cmds = d.add_patient(y, 4)
    # yellow needs A (nearest, only free bed is the green one) -> green is redirected to B
    assert d.assign["y1"].hospital_id == "A"
    assert d.assign["g1"].hospital_id == "B"
    assert any(c.patient_id == "g1" and c.hospital_id == "B" for c in cmds)

def test_overbooking_after_walkin():
    d = make()
    d.add_patient(Patient("g1", Sev.GREEN, (47.0, 28.801), 0), 0)
    assert d.assign["g1"].hospital_id == "A"
    d.report_walk_in("A", Sev.GREEN, 1)                 # someone else took the bed
    assert d.assign["g1"].hospital_id == "B"

def test_preemption():
    d = make()
    d.add_patient(Patient("g1", Sev.GREEN, (47.0, 28.80), 0), 0)
    d.add_patient(Patient("g2", Sev.GREEN, (47.0, 28.84), 0), 0)   # both cars busy
    d.add_patient(Patient("r1", Sev.RED, (47.0, 28.805), 1), 1)
    assert "r1" in d.assign and d.pending and d.pending[0].severity == Sev.GREEN

def test_icu_full_downgrade():
    hs = [hosp("A", 28.80, g=2, y=1, r=1, icu=0)]
    d = Dispatcher(hs, HaversineETA(hs), cars_per_hospital=1, seed=3)
    d.cfg.icu_prob = {s: 1.0 for s in Sev}
    cmds = d.add_patient(Patient("r1", Sev.RED, (47.0, 28.801), 0), 0)
    d.on_pickup(cmds[0].car_id, 2); d.on_arrival(cmds[0].car_id, 5)
    d.tick(500)                                          # service over, ICU has 0 beds
    assert hs[0].occupied[Sev.RED] == 0 and hs[0].occupied[Sev.YELLOW] == 1   # moved to lower bed

if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"): f(); print("ok", n)

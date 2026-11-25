from contracts import LOG_COLUMNS
from src import policies, scenarios, simulate
from src.geo import load_hospitals, travel_min


def test_csv_columns():
    h = load_hospitals()
    for c in ["id", "short_name", "lat", "lon", "bays_min", "bays_base", "icu_beds",
              "icu_free_base", "accepts_red", "pediatric", "ref_annual_visits"]:
        assert c in h.columns
    assert len(h) == 11
    assert h["lat"].notna().all() and h["lon"].notna().all()


def test_travel_positive():
    assert travel_min((47.0, 28.8), (47.01, 28.85)) > 0


def test_scenarios_reproducible():
    for name in ["normal", "mass_casualty", "refugee_wave"]:
        a, b = scenarios.generate(name, 1), scenarios.generate(name, 1)
        assert [i.t_min for i in a.incidents] == [i.t_min for i in b.incidents]
    assert len(scenarios.generate("mass_casualty", 1).incidents) > len(scenarios.generate("normal", 1).incidents)


def test_policy_returns_valid_hospital():
    ids = set(load_hospitals()["id"])
    log = simulate.run("normal", "smart", 0)
    assert set(log["hospital_id"][log["hospital_id"] >= 0]) <= ids
    assert list(log.columns) == LOG_COLUMNS
    assert set(policies.POLICIES) == {"nearest", "smart"}

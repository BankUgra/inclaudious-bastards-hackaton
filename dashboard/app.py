"""PERSON 1. Streamlit dashboard.  Run: streamlit run dashboard/app.py

Currently shows the hospital table/map and the results table. TODO: bar chart of the
metric per scenario for both policies, load balance chart, a live "recommended
destination" panel for one incident.
"""
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.geo import load_hospitals  # noqa: E402

st.title("Chisinau ED surge and ambulance dispatch (simulation, synthetic patients)")
st.caption("Decision support only. Capacity figures are regulatory minimums scaled by assumption.")

hosp = load_hospitals()
st.subheader("Emergency departments")
st.map(hosp[["lat", "lon"]])
st.dataframe(hosp[["short_name", "ed_class", "bays_base", "icu_beds", "icu_free_base"]])

res = Path("results/summary.csv")
st.subheader("Share treated in time: nearest-hospital rule vs smart rule")
if res.exists():
    df = pd.read_csv(res)
    st.dataframe(df.pivot_table(index=["scenario", "triage"], columns="policy", values="mean_hit").round(3))
else:
    st.info("Run `python -m src.evaluate` first.")

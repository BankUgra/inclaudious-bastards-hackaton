"""PERSON 1. Hospital loading + travel times.

Currently a WORKING STUB: haversine x ROAD_FACTOR at DRIVE_SPEED_KMH, and
PLACEHOLDER coordinates when lat/lon are empty in the CSV.

TODO (Person 1):
  1. run src/geocode_hospitals.py to fill lat/lon in the CSV (check results by eye)
  2. download the OSMnx drive graph, SAVE IT to data/cache/, snap points to nodes
  3. replace travel_min with graph travel times (precompute tables so lookups are instant)
Keep the signature travel_min(a, b) with a, b = (lat, lon).
"""
import math
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

import config

CSV = Path(__file__).resolve().parents[1] / "data" / "chisinau_ed_hackathon.csv"
_warned = False


def load_hospitals(path=CSV) -> pd.DataFrame:
    global _warned
    df = pd.read_csv(path)
    df["lat"] = pd.to_numeric(df["lat"], errors="coerce")
    df["lon"] = pd.to_numeric(df["lon"], errors="coerce")
    missing = df["lat"].isna() | df["lon"].isna()
    if missing.any():
        if not _warned:
            warnings.warn("lat/lon empty: using PLACEHOLDER coordinates on a ring around "
                          "the city centre. Run src/geocode_hospitals.py.")
            _warned = True
        ang = 2 * np.pi * (df["id"] - 1) / len(df)
        df.loc[missing, "lat"] = config.CITY_CENTER[0] + 0.035 * np.sin(ang[missing])
        df.loc[missing, "lon"] = config.CITY_CENTER[1] + 0.050 * np.cos(ang[missing])
    return df


def travel_min(a, b) -> float:
    """Minutes by road between two (lat, lon) points. STUB: straight line x factor."""
    (la1, lo1), (la2, lo2) = a, b
    r = 6371.0
    p1, p2 = math.radians(la1), math.radians(la2)
    dphi, dl = p2 - p1, math.radians(lo2 - lo1)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    km = 2 * r * math.asin(math.sqrt(h)) * config.ROAD_FACTOR
    return max(1.0, km / config.DRIVE_SPEED_KMH * 60)

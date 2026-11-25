"""PERSON 1. Fill lat/lon in the CSV by geocoding addresses with OSMnx.

NOT TESTED (no network when the repo was built). Run it yourself, then check every
point by eye: some addresses may be outdated. Rows outside the Chisinau bounding box
are left empty.
"""
import re

import osmnx as ox
import pandas as pd

from src.geo import CSV

BBOX = (46.90, 47.12, 28.70, 29.00)   # lat_min, lat_max, lon_min, lon_max


def main():
    df = pd.read_csv(CSV)
    for i, row in df.iterrows():
        addr = re.sub(r"\s*\(.*?\)", "", str(row["address"]))   # drop notes like "(probable; verify)"
        query = f"{addr}, Chisinau, Moldova"
        try:
            lat, lon = ox.geocode(query)
        except Exception as e:
            print(f"FAILED {row['short_name']}: {e}")
            continue
        ok = BBOX[0] <= lat <= BBOX[1] and BBOX[2] <= lon <= BBOX[3]
        print(f"{row['short_name']:20s} {lat:.5f} {lon:.5f} {'OK' if ok else 'OUTSIDE BBOX'}")
        if ok:
            df.loc[i, ["lat", "lon"]] = lat, lon
    df.to_csv(CSV, index=False, encoding="utf-8-sig")


if __name__ == "__main__":
    main()

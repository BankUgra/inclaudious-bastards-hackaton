# chisinau_ed_hackathon.csv: data dictionary

One row per full emergency department (UPU) in Chisinau, Moldova (11 rows), for a simulation
of ambulance routing and ED queues with synthetic patients.

| column | meaning |
|---|---|
| id | hospital id 1..11, used everywhere in the code |
| short_name, name | short and full hospital name |
| ed_class | UPU class (A, B, C) |
| address | used for geocoding. Row 6 (Paladi) is marked "probable; verify": check by eye |
| lat, lon | EMPTY in the source: fill with src/geocode_hospitals.py (placeholder ring used until then) |
| red_bays, yellow_bays, green_bays | minimum bays per triage zone (the sim pools them) |
| bays_min | red + yellow + green minimum bays (sim uses bays_min x BAY_MULTIPLIER) |
| bays_base | baseline bays (= bays_min x 1.5 in this file) |
| icu_beds | ICU beds (sim free ICU = icu_beds x (1 - ICU_OCCUPANCY)) |
| icu_free_base | baseline free ICU beds (about 20% of icu_beds) |
| accepts_red | 1 if the ED takes red patients |
| pediatric | 1 if pediatric (children go only to these, adults only to others) |
| ref_annual_visits | reference annual visits (A: 30000, B: 15000, C: 10000), source of walk-ins |

Sources: MS Order 1059/2024 (which hospitals have a UPU, capacity standard per class),
MS Order 541/2023 (beds), 2013 accreditation list (addresses, possibly outdated).
Capacity figures are minimums scaled by assumption, not measured values.

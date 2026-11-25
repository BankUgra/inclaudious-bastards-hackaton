# chisinau_ed_hackathon.csv: data dictionary

One row per full emergency department (UPU) in Chisinau, Moldova (11 rows), for a simulation
of ambulance routing and ED queues with synthetic patients.

**The CSV currently in the repo is a PLACEHOLDER with invented numbers.** Replace it with
the real file (same columns) before reporting any result.

| column | meaning |
|---|---|
| id | hospital id 1..11, used everywhere in the code |
| short_name | short hospital name |
| address | address used for geocoding (check by eye, some may be outdated) |
| ed_class | UPU class from the ministry order |
| bays_min | regulatory minimum treatment bays (simulation uses bays_min x BAY_MULTIPLIER) |
| bays_base | baseline bay figure |
| icu_beds | ICU beds (free = icu_beds x (1 - ICU_OCCUPANCY)) |
| icu_free_base | baseline free ICU beds |
| accepts_red | 1 if the ED takes red (resuscitation) patients |
| pediatric | 1 if pediatric ED (children are routed only to these, adults only to others) |
| ref_annual_visits | reference annual ED visits, source of walk-in arrivals |
| lat, lon | filled by src/geocode_hospitals.py; placeholder ring if empty |

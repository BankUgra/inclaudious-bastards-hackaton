# Chisinau ED surge and ambulance dispatch

Decision-support simulation: ambulance routing coupled to a queue model (SimPy) of every
Chisinau emergency department, so dispatch knows which ED is already full. Synthetic patients
only. Metric: share of red patients treated within 60 min and yellow within 120 min, on hidden
scenarios, versus the nearest-hospital rule.

## Run
    pip install -r requirements.txt
    python -m src.simulate            # one end-to-end run (nearest policy)
    python -m src.evaluate --n 3      # quick comparison on 3 tuning seeds
    python -m src.evaluate --final    # HIDDEN seeds, only after the policy is frozen
    pytest                            # interface checks
    streamlit run dashboard/app.py

## Ownership
Person 1: src/geo.py, src/geocode_hospitals.py, dashboard/.  Person 2: src/ed_model.py,
src/ambulance.py, src/simulate.py.  Person 3: src/scenarios.py, src/policies.py, src/evaluate.py.
Shared: config.py, contracts.py (change only by agreement).

## Status of the skeleton
Everything runs end to end with stubs: straight-line travel times, placeholder coordinates,
placeholder hospital data. Not yet done: real road graph, real CSV, OR-Tools batch assignment,
sensitivity sweeps, full dashboard.

## Data sources
OSM / OSMnx (roads, geocoding), date.gov.md and ministry orders (hospital data), WorldPop (optional demand).

## Assumptions (update as you go)
All invented values are in config.py, marked ASSUMPTION: bay multiplier, ICU occupancy, fleet size,
service times, arrival rates, triage mix. The 600-ambulance figure is doubtful. Claims hold
only "in simulation, under these assumptions, across the sweeps". Decision support, never
autonomous triage.

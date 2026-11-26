# How to run the project

The project simulates ambulance dispatch for the Chișinău emergency departments (UPU). It compares **our dispatcher** with a **greedy baseline** (nearest ambulance → nearest hospital).

There is nothing to compile. It is plain Python.

**Always run commands from the project root** (the folder that contains `src/`, `configs/`, `data/`, `outputs/`) and use `python -m src.<name>`, not `python src/<name>.py`.

---

## How it works

```
call_generator ─► calls.csv ─┬─► run_dispatch --algo smart  ─► dispatch_events.json
                             └─► run_dispatch --algo greedy ─► dispatch_events_greedy.json
                                                                   │            │
                                          show_calls / show_compare ◄┴────────────┘   draw the map
                                          compare                  ◄── both files      metrics table
```

1. `call_generator` makes the synthetic emergency calls (`outputs/calls.csv`). Both algorithms use the same file.
2. `run_dispatch` runs the simulation with ONE algorithm and saves everything that has to be drawn (car movements, patients, hospital beds, decision log) in a JSON file. You run it twice, once per algorithm.
3. `show_calls` / `show_compare` only draw. They read the calls and a JSON file and replay them on the map. They do not simulate anything.
4. `compare` reads both JSON files and prints a table of metrics.

---

## 0. One-time setup

Python 3.10 or newer.

```bash
python -m venv .venv
# Windows:        .venv\Scripts\activate
# macOS / Linux:  source .venv/bin/activate

pip install folium pandas numpy networkx osmnx scikit-learn geopy pytest
```

`geopy` is only needed in step 1. `scikit-learn` is needed by osmnx.

---

## 1. Road graph and hospital data (only once)

Skip this step if `data/chisinau.graphml`, `data/tt.pkl` and `configs/hospital_nodes.csv` already exist.

```bash
python -m src.graph
```

It downloads the road graph (internet needed), finds the hospital coordinates from `configs/chisinau_ed_hackathon.csv`, saves `configs/hospital_nodes.csv` and builds the travel-time table `data/tt.pkl`. Hospitals marked `MISS` or `CHECK MANUALLY` need their lat/lon filled in by hand.

---

## 2. Generate the calls

```bash
python -m src.call_generator --days 7 --seed 1 --out outputs/calls.csv
```

| option | meaning |
|---|---|
| `--seed N` | different seed = different calls (same seed = same calls) |
| `--days N` | number of days (day 1 is Monday 2026-11-23) |
| `--daily-calls X` | calls per day, default about 535 (use more to stress the system) |
| `--mci-per-week X` | add multi-casualty incident bursts |
| `--out FILE` | output file |

---

## 3. Run the simulation twice (smart and greedy)

```bash
python -m src.run_dispatch --algo smart  --day 2026-11-23 --start 08:00 --end 12:00 --cars-per-hospital 3
python -m src.run_dispatch --algo greedy --day 2026-11-23 --start 08:00 --end 12:00 --cars-per-hospital 3
```

| `--algo` | writes |
|---|---|
| `smart` (default) | `outputs/dispatch_events.json` |
| `greedy` | `outputs/dispatch_events_greedy.json` |

**Both runs must use exactly the same options** (`--csv`, `--day`, `--start`, `--end`, `--cars-per-hospital`, `--bays-mult`, `--seed`, `--scene-min`, `--handover-min`). Only `--algo` may differ. Otherwise the comparison is not fair.

All options:

| option | meaning |
|---|---|
| `--algo smart\|greedy` | which dispatcher to run |
| `--csv FILE` | calls file, default `outputs/calls.csv` |
| `--day`, `--start`, `--end` | day and time window to simulate |
| `--cars-per-hospital N` | ambulances per hospital (default 3) |
| `--bays-mult X` | multiplier on the number of ED bays (default 1.0) |
| `--scene-min`, `--handover-min` | minutes on scene before leaving / minutes before admission |
| `--grace-min` | extra minutes simulated after `--end` so the last patients are delivered |
| `--seed N` | randomness of bed stay times |
| `--eta haversine` | quick test with straight-line distances, no graph needed |
| `--out FILE` | output file (the default depends on `--algo`) |

The two algorithms:
- **smart**: serves red patients first, can take a car from a less severe patient, reserves beds, balances the load between hospitals, and can divert patients already on the way when a hospital fills up.
- **greedy**: first come first served, nearest ambulance, nearest hospital. It ignores severity and free beds. If there is no bed, the patient waits in the hall.

---

## 4. Compare the two algorithms

```bash
python -m src.compare
```

It prints a table and saves `outputs/comparison.html` (open it in your browser). Lower is better in every row, and the better value is shown in green. Before the table it prints either `OK` or a `WARNING` that lists the options that differ between the two runs. If you see a warning, re-run step 3 with identical options.

Main metrics: time from call to ambulance arrival, call to hospital, call to bed (door-to-bed), waiting in the hall, red patients in a non-red bed, and the spread of patients between hospitals.

---

## 5. See it on the map

**Both side by side** (one shared Play / Pause / Restart):

```bash
python -m src.show_compare --day 2026-11-23 --start 08:00 --end 12:00
```

**One algorithm full screen:**

```bash
python -m src.show_calls --dispatch --day 2026-11-23 --start 08:00 --end 12:00
python -m src.show_calls --dispatch --events outputs/dispatch_events_greedy.json --day 2026-11-23 --start 08:00 --end 12:00
```

The first command shows our dispatcher and the second shows the greedy one.

- Use the same `--day`, `--start`, `--end` (and `--csv`) as in step 3.
- The page opens in your browser through a local web server (`http://localhost:8000/...`). Press `Ctrl+C` in the terminal to stop it.
- Press **Play** in the panel. Calls appear on a simulated clock and disappear when the patient arrives at the hospital. Ambulances move along their routes, and the number of free beds is shown above each hospital.
- The street map needs an internet connection.

Useful `show_calls` options:

| option | meaning |
|---|---|
| `--events FILE` | which dispatch result to show |
| `--no-serve` | only write the HTML, do not start the server or open the browser |
| `--rebuild-base` | rebuild the cached base map (roads and hospitals) |
| `--static` | draw all calls at once instead of the live stream |
| `--out FILE` | output HTML file |

Why a web server and not a double-click on the HTML? The OpenStreetMap tile servers refuse requests that come from a file opened from disk, so the street map would be blank.

---

## All steps in one go

```bash
python -m src.call_generator --days 7 --seed 1 --out outputs/calls.csv
python -m src.run_dispatch --algo smart  --day 2026-11-23 --start 08:00 --end 12:00
python -m src.run_dispatch --algo greedy --day 2026-11-23 --start 08:00 --end 12:00
python -m src.compare
python -m src.show_compare --day 2026-11-23 --start 08:00 --end 12:00
```

## Tests

```bash
pytest tests
```

## Common problems

| problem | fix |
|---|---|
| `ModuleNotFoundError: src` | run from the project root with `python -m src.<name>` |
| `FileNotFoundError: data/tt.pkl` or `hospital_nodes.csv` | run step 1 (`python -m src.graph`) |
| `compare` or `show_compare` says a file is missing | run step 3 for BOTH algorithms first |
| `compare` prints a WARNING | the two runs used different options, re-run step 3 with identical options |
| the map is blank, only roads | open it through the local server (do not use `--no-serve`) and check your internet connection |
| changes in `map_viz.py` do not show | run `show_calls` with `--rebuild-base` |
| no ambulances on the map | add `--dispatch`, and use the same day and time window as in step 3 |
| everything is slow | use a shorter `--start` / `--end` window, fewer days in step 2, or `--eta haversine` to test |
| the two algorithms look the same | the system is not busy enough: try `--cars-per-hospital 1` or `2`, or `--daily-calls 800` in step 2 |
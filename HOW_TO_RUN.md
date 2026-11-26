# How to run the project

There is nothing to compile. It is plain Python. You run four steps in order, and the last one opens the map in your browser.

**Always run commands from the project root** (the folder that contains `src/`, `configs/`, `data/`, `outputs/`) and use `python -m src.<name>`, not `python src/<name>.py`.

---

## 0. One-time setup

Python 3.10+ is needed.

```bash
python -m venv .venv
# Windows:        .venv\Scripts\activate
# macOS / Linux:  source .venv/bin/activate

pip install folium pandas numpy networkx osmnx scikit-learn geopy pytest
```

`scikit-learn` is required by osmnx for nearest-node lookups. `geopy` is only used when building the hospital table (step 1).

---

## 1. Prepare the road graph and hospital data (only once)

Skip this if `data/chisinau.graphml`, `data/tt.pkl` and `configs/hospital_nodes.csv` already exist (they are in the repo).

```bash
python -m src.graph
```

This downloads the road graph (internet needed the first time), geocodes the hospitals from `configs/chisinau_ed_hackathon.csv`, saves `configs/hospital_nodes.csv`, and builds the travel-time table `data/tt.pkl`. Rows marked `MISS` or `CHECK MANUALLY` in the output need their lat/lon filled in by hand.

Re-run it only if the hospital list or the graph changes.

---

## 2. Generate the calls

```bash
python -m src.call_generator --days 7 --seed 1 --out outputs/calls.csv
```

| option | meaning |
|---|---|
| `--seed N` | different seed = different calls (same seed = same calls) |
| `--days N` | number of days (day 1 is Monday 2026-11-23) |
| `--daily-calls X` | calls per day, default about 535 |
| `--mci-per-week X` | add multi-casualty incident bursts |
| `--out FILE` | output CSV |

---

## 3. Run the dispatch simulation

```bash
python -m src.run_dispatch --day 2026-11-23 --start 08:00 --end 12:00 --cars-per-hospital 3
```

This writes `outputs/dispatch_events.json` (car movements, hospital beds over time, decision log) and prints how many patients were delivered and the call-to-pickup waiting times.

| option | meaning |
|---|---|
| `--csv FILE` | calls file, default `outputs/calls.csv` |
| `--day`, `--start`, `--end` | the day and time window to simulate |
| `--cars-per-hospital N` | ambulances per hospital (default 3) |
| `--bays-mult X` | multiplier on the number of ED bays |
| `--scene-min`, `--handover-min` | minutes on scene / minutes before admission |
| `--grace-min` | extra minutes simulated after `--end` so the last patients are delivered |
| `--seed N` | randomness of bed stay times |
| `--eta haversine` | quick test without the road graph |

---

## 4. Build and open the map

```bash
python -m src.show_calls --dispatch --day 2026-11-23 --start 08:00 --end 12:00
```

- Use **the same `--csv`, `--day`, `--start`, `--end` as in step 3**, otherwise the map and the dispatch data do not match.
- It writes `outputs/chisinau_ed_map.html`, then starts a small local web server and opens `http://localhost:8000/chisinau_ed_map.html`.
- Press **Play** in the panel at the bottom right. Press `Ctrl+C` in the terminal to stop the server.

Useful options:

| option | meaning |
|---|---|
| `--no-serve` | only write the HTML, do not start the server or open the browser |
| `--rebuild-base` | rebuild the cached base map (roads + hospitals) now |
| `--static` | draw all calls at once instead of the live stream |
| `--routes N` | number of route lines in `--static` mode |
| `--out FILE` | output HTML file |

Without `--dispatch`, the map shows only the calls, with no ambulances.

**Why a web server and not double-clicking the HTML?** The OpenStreetMap tile servers refuse requests from a file opened from disk, so the street map would be blank. The map also needs an internet connection for the tiles.

---

## Everything in one go

```bash
python -m src.call_generator --days 7 --seed 1 --out outputs/calls.csv
python -m src.run_dispatch --day 2026-11-23 --start 08:00 --end 12:00
python -m src.show_calls --dispatch --day 2026-11-23 --start 08:00 --end 12:00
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
| the map is blank, only roads | open it through the local server (do not use `--no-serve`) and check your internet connection |
| map changes in `map_viz.py` do not show | run with `--rebuild-base` |
| no ambulances on the map | add `--dispatch`, and make sure step 3 used the same day and time window |
| steps are slow | use a shorter `--start` / `--end` window, and fewer days in step 2 |
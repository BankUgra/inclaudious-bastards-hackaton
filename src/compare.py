"""
Compare our dispatcher with the greedy baseline (nearest car -> nearest hospital).

    python -m src.run_dispatch --algo smart  --day 2026-11-23 --start 08:00 --end 12:00
    python -m src.run_dispatch --algo greedy --day 2026-11-23 --start 08:00 --end 12:00
    python -m src.compare                      # prints a table, writes outputs/comparison.html

Both runs must use the same calls (same --csv/--day/--start/--end) and the same --cars-per-hospital.
Times are in minutes. "Door-to-bed" = from the call until the patient actually has an ED bed -
that is the number that matters for the patient. LOWER IS BETTER for every row.
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path


def _q(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def metrics(ev: dict) -> dict:
    pats = ev["patients"]
    hosp = {h["id"]: h for h in ev["hospitals"]}
    red = [p for p in pats if p["severity"] == "red"]
    n = max(1, len(pats))

    def d(sel, a, b):
        return [p[b] - p[a] for p in sel if p.get(a) is not None and p.get(b) is not None]

    hall = [p["t_bed"] - p["t_arrival"] for p in pats if p.get("t_bed") is not None and p.get("t_arrival") is not None]
    wrong_bed = [p for p in pats if p["severity"] == "red" and p.get("bed_level_actual") not in (None, "red")]
    share = {}
    for p in pats:
        if p.get("hospital"):
            share[p["hospital"]] = share.get(p["hospital"], 0) + 1
    log = ev.get("log", [])
    return {
        "patients": len(pats),
        "no bed by end of simulation (%)": 100 * sum(1 for p in pats if p.get("t_bed") is None) / n,
        "call -> pickup, median": _q(d(pats, "t_call", "t_pickup"), .5),
        "call -> pickup, p90": _q(d(pats, "t_call", "t_pickup"), .9),
        "RED call -> pickup, median": _q(d(red, "t_call", "t_pickup"), .5),
        "RED call -> pickup, p90": _q(d(red, "t_call", "t_pickup"), .9),
        "call -> hospital, median": _q(d(pats, "t_call", "t_arrival"), .5),
        "call -> hospital, p90": _q(d(pats, "t_call", "t_arrival"), .9),
        "door-to-bed, median": _q(d(pats, "t_call", "t_bed"), .5),
        "door-to-bed, p90": _q(d(pats, "t_call", "t_bed"), .9),
        "RED door-to-bed, median": _q(d(red, "t_call", "t_bed"), .5),
        "RED door-to-bed, p90": _q(d(red, "t_call", "t_bed"), .9),
        "waiting in hall for a bed, p90": _q(hall, .9),
        "patients that waited in hall (%)": 100 * sum(1 for x in hall if x > 0.01) / n,
        "red patients put in a non-red bed (%)": 100 * len(wrong_bed) / max(1, len(red)),
        "busiest hospital share of patients (%)": 100 * max(share.values()) / n if share else None,
        "_diverts / preempts / overbooked": (
            sum("DIVERT" in l for l in log), sum("PREEMPT" in l for l in log), sum("OVERBOOKED" in l for l in log)),
    }


def _fmt(v) -> str:
    return "-" if v is None else (f"{v:.1f}" if isinstance(v, float) else str(v))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smart", type=Path, default=Path("outputs/dispatch_events.json"))
    ap.add_argument("--greedy", type=Path, default=Path("outputs/dispatch_events_greedy.json"))
    ap.add_argument("--out", type=Path, default=Path("outputs/comparison.html"))
    args = ap.parse_args()
    S, G = (json.loads(p.read_text(encoding="utf-8")) for p in (args.smart, args.greedy))
    for name, ev in (("smart", S), ("greedy", G)):
        print(f"{name}: algo={ev['meta'].get('algo', '?')} day={ev['meta']['day']} "
              f"{ev['meta']['start_min'] / 60:.0f}h-{ev['meta']['end_min'] / 60:.0f}h cars={ev['meta']['cars_per_hospital']}")
    # the two runs must be identical except for the algorithm
    keys = ["day", "start_min", "end_min", "cars_per_hospital", "bays_mult", "scene_min", "handover_min", "eta"]
    diff = [f"{k}: smart={S['meta'].get(k)} greedy={G['meta'].get(k)}" for k in keys
            if S["meta"].get(k) != G["meta"].get(k)]
    same_calls = {(p["call_id"], tuple(p["location"])) for p in S["patients"]} == \
                 {(p["call_id"], tuple(p["location"])) for p in G["patients"]}
    if not same_calls:
        diff.append("the two runs used different calls (different --csv / --day / window)")
    if S["meta"].get("algo") == G["meta"].get("algo"):
        diff.append(f"both files were made with algo={S['meta'].get('algo')} - one must be smart, one greedy")
    if diff:
        print("\nWARNING - the runs are not comparable, re-run both with the SAME options:")
        for line in diff:
            print("  -", line)
    else:
        print("\nOK: same calls and same settings, only the algorithm differs")

    ms, mg = metrics(S), metrics(G)
    rows = []
    print(f"\n{'metric':44s} {'greedy':>9s} {'ours':>9s}  better")
    for k in ms:
        a, b = mg[k], ms[k]
        if k.startswith("_"):
            print(f"{k[1:]:44s} {str(a):>9s} {str(b):>9s}")
            continue
        if k == "patients":
            print(f"{k:44s} {a:>9} {b:>9}")
            continue
        win = "" if a is None or b is None else ("ours" if b < a - 0.05 else ("greedy" if a < b - 0.05 else "="))
        print(f"{k:44s} {_fmt(a):>9s} {_fmt(b):>9s}  {win}")
        rows.append((k, a, b, win))

    trs = "".join(
        f"<tr><td>{html.escape(k)}</td><td class='n{' w' if w == 'greedy' else ''}'>{_fmt(a)}</td>"
        f"<td class='n{' w' if w == 'ours' else ''}'>{_fmt(b)}</td></tr>" for k, a, b, w in rows)
    page = f"""<!doctype html><meta charset="utf-8"><title>Dispatch comparison</title>
<style>body{{font-family:sans-serif;max-width:760px;margin:30px auto;color:#0f172a}}
table{{border-collapse:collapse;width:100%}}td,th{{padding:6px 10px;border-bottom:1px solid #e2e8f0;text-align:left}}
td.n,th.n{{text-align:right;font-variant-numeric:tabular-nums}}td.w{{background:#dcfce7;font-weight:700}}
small{{color:#64748b}}</style>
<h2>Greedy (nearest car &rarr; nearest hospital) vs our dispatcher</h2>
<p><small>{S['meta']['day']}, {S['meta']['start_min'] / 60:.0f}:00-{S['meta']['end_min'] / 60:.0f}:00,
{S['meta']['cars_per_hospital']} cars per hospital, {len(S['patients'])} patients. Minutes unless marked %.
Lower is better; green = the better algorithm.</small></p>
<table><tr><th>metric</th><th class="n">greedy</th><th class="n">ours</th></tr>{trs}</table>"""
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    print(f"\nSaved {args.out.resolve()}")


if __name__ == "__main__":
    main()
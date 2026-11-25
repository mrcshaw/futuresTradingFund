"""Measure the chosen blend for both accounts and write final_results.json."""
from __future__ import annotations

import json
import sys

import numpy as np

import blend as Bl
import final as Fi
import risk as Rk
import search as Se

C = 1.0
PATHS = ["merged_paths.json", "owner_runs.json"]
MEMBERS = json.load(open(sys.argv[1])) if len(sys.argv) > 1 else {
    "names": ["ES 15m Smart Trail + POC Delta Combined", "GC 15m EMA VWMA Cross", "YM 15m Smart Trail + POC Delta Combined",
              "NQ 15m Owner's NQ 15m BOS 17k Redesign 1 (as pasted)"],
    "eval": [2, 2, 2, 3], "eval_dial": [[1, 1, 1, 1], [1, 1, 2, 2], [1, 2, 2, 2], [2, 2, 2, 2], [2, 2, 2, 3], [2, 2, 3, 3], [3, 3, 3, 4]],
    "eval_ladder": [[1750, [2, 2, 2, 3]], [800, [1, 1, 1, 1]], [0, None]],
    "fifty": [1, 1, 1, 1], "fifty_dial": [[1, 1, 1, 1], [1, 1, 1, 2], [1, 1, 2, 2], [2, 2, 2, 2]],
    "fifty_ladder": [[6000, [3, 3, 3, 4]], [4000, [2, 2, 2, 3]], [500, [1, 1, 1, 1]], [0, None]],
}

book = Bl.Book(Bl.load(PATHS))
by = {s.name: s for s in book.strategies}
strats = [by[n] for n in MEMBERS["names"]]
rng = np.random.default_rng(2026)
picks = Rk.block_starts(book, rng, Fi.N_PATHS)


def w(units):
    return {s: k for s, k in zip(strats, units)}


def dial(rule, sizes, chosen):
    rows = []
    for units in sizes:
        ser = book.blend(w(units), C)
        rows.append({"R": round(float(np.mean([k * (s.unit_loss + 2 * C) for s, k in zip(strats, units)]))),
                     "micros": [int(k * s.trades[0]["q"]) for s, k in zip(strats, units)],
                     "profit": round(float(ser[0][-1])), "fall": round(Se.circular_dd(ser[0], ser[1], ser[2])),
                     "every_start": Bl.tally(Bl.rolling(book, ser, rule)),
                     "resampled": Rk.resampled(book, ser, rule, edge=1.0, picks=picks[:1000]),
                     "resampled_half_edge": Rk.resampled(book, ser, rule, edge=0.5, picks=picks[:1000]),
                     "chosen": units == chosen})
    return rows


def commission(rule, units):
    rows = []
    for c in (0.5, 1.0, 2.0, 3.0, 5.5):
        ser = book.blend(w(units), c)
        rows.append({"c": c, "profit": round(float(ser[0][-1])), "fall": round(Se.circular_dd(ser[0], ser[1], ser[2])), "every_start": Bl.tally(Bl.rolling(book, ser, rule))})
    return rows


out = {"meta": {"from": str(book.days[book.day_start[0]]), "through": str(book.days[-1]), "commission": C, "paths": Fi.N_PATHS, "strategies": len(book.strategies)}, "accounts": {}}
for key, rule, label in (("eval", Bl.EVAL, "100k evaluation"), ("fifty", Bl.FIFTY, "50k account")):
    units = MEMBERS[key]
    ladder_steps = [(room, None if u is None else w(u)) for room, u in MEMBERS[f"{key}_ladder"]]
    measured = Fi.measure(book, w(units), rule, C, picks, ladder_steps)
    ser = book.blend(w(units), C)
    measured["resampled_third_edge"] = Rk.resampled(book, ser, rule, edge=0.3, picks=picks)
    out["accounts"][key] = {"label": label, "rule": rule, "units": units, "plan": Fi.describe(book, w(units), C), "measure": measured,
                            "dial": dial(rule, MEMBERS[f"{key}_dial"], units), "commission": commission(rule, units),
                            "weekly": Fi.weekly(book, w(units), rule, C), "ladder_def": MEMBERS[f"{key}_ladder"]}
    m = measured
    print(f"\n== {label}: {units}")
    for k in ("profit", "fall", "worst_day", "longest_wait_days", "every_start", "every_start_eod", "resampled", "resampled_half_edge", "resampled_third_edge", "resampled_no_edge",
              "ladder_every_start", "ladder", "ladder_half_edge", "ladder_third_edge", "ladder_no_edge"):
        print(f"   {k:22} {m.get(k)}")
    for d in out["accounts"][key]["dial"]:
        print("   dial", d["micros"], "loss", d["R"], "profit", d["profit"], "fall", d["fall"], "| every", d["every_start"], "| reshuffled", d["resampled"], "| half", d["resampled_half_edge"])
    for c in out["accounts"][key]["commission"]:
        print("   commission", c)
json.dump(out, open("final_results.json", "w"), indent=1, default=float)
print("written")

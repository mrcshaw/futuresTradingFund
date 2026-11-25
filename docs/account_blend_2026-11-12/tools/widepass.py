"""Every plan inside the margin, in reshuffled years with half the edge. Writes widepass_<account>.json."""
import json, sys, time
import numpy as np
import blend as Bl, risk as Rk, search as Se
C, MARGIN = 1.0, 0.5
book = Bl.Book(Bl.load(["merged_paths.json", "owner_runs.json"]))
by = {s.name: s for s in book.strategies}
table = {r["name"]: r for r in Se.strategy_table(book, C)}
found = Se.plans(book, C)
rng = np.random.default_rng(5)
picks = Rk.block_starts(book, rng, 400)
for key, rule in (("eval", Bl.EVAL), ("fifty", Bl.FIFTY)):
    D = rule["dd"]
    ok, seen = [], set()
    for p in found:
        mark = (tuple(p["names"]), tuple(p["units"]))
        if mark in seen or p["dd"] > MARGIN * D or p["profit"] <= 0 or len(p["names"]) < 3 or any(table[n]["held_over"] > 6 for n in p["names"]):
            continue
        seen.add(mark); ok.append(p)
    t0 = time.time(); rows = []
    for p in ok:
        ser = book.blend({by[n]: k for n, k in zip(p["names"], p["units"])}, C)
        half = Rk.resampled(book, ser, rule, edge=0.5, picks=picks)
        rows.append({"names": p["names"], "units": p["units"], "profit": p["profit"], "dd": p["dd"], "h1": p["h1_profit"], "h2": p["h2_profit"], "half": half})
    json.dump(rows, open(f"widepass_{key}.json", "w"))
    print(key, len(rows), "plans", round(time.time() - t0), "s", flush=True)

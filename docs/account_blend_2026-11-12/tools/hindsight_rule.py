"""Does the size rule hold on days it was not set on?

Blends are picked on one half of the year (most profitable with the deepest fall under half the allowed drawdown).
The rule's two lines are set from that half only: full size while the room above the floor is at least twice the
worst day at full size, one micro each while it is at least twice the worst day at that size, stop below that.
Then every start day in the other half is run with the rule and without it."""
import json, sys, time
import numpy as np
import blend as Bl, risk as Rk, search as Se
C, MARGIN, TOP = 1.0, 0.5, 25
book = Bl.Book(Bl.load(["merged_paths.json", "owner_runs.json"]))
by = {s.name: s for s in book.strategies}
table = {r["name"]: r for r in Se.strategy_table(book, C)}
found = Se.plans(book, C)
m = len(book.day_start); half_i = m // 2; half = book.day_start[half_i]

def worst_day(series, a, b):
    B, low, high, close = series
    worst = 0.0
    for x, y in zip([0] + list(book.day_end[:-1] + 1), list(book.day_end + 1)):
        if x >= a and y <= b and y > x:
            worst = min(worst, float(low[x:y].min() - (close[x - 1] if x > 0 else 0.0)))
    return -worst

def paths(first, last):
    rows = []
    for j in range(first, last):
        row = []
        k = j
        while k + Rk.BLOCK_DAYS <= last:
            row.append(k); k += Rk.BLOCK_DAYS
        if row:
            rows.append(row)
    return rows

out = []
for fold, sel, a, b, test_first, test_last in (("picked on first half, tested on second", "h1", 0, half, half_i, m - 1),
                                              ("picked on second half, tested on first", "h2", half, book.n, 0, half_i)):
    ok_names = {n for n, r in table.items() if r[sel] > 0}
    usable = [p for p in found if all(n in ok_names for n in p["names"])]
    test = paths(test_first, test_last)
    for account, rule in (("100k evaluation", Bl.EVAL), ("50k", Bl.FIFTY)):
        D = rule["dd"]
        picks = sorted((p for p in usable if p[f"{sel}_dd"] <= MARGIN * D and p[f"{sel}_profit"] > 0 and len(p["names"]) >= 3), key=lambda p: -p[f"{sel}_profit"])[:TOP]
        tot = {"fixed": {}, "rule": {}}
        for p in picks:
            strats = [by[n] for n in p["names"]]
            full = book.blend({s: k for s, k in zip(strats, p["units"])}, C)
            small = book.blend({s: 1 for s in strats}, C)
            line_full = 2.0 * worst_day(full, a, b); line_small = 2.0 * worst_day(small, a, b)
            fixed = Rk.ladder(book, [(0, full)], rule, picks=test)
            ruled = Rk.ladder(book, [(line_full, full), (line_small, small), (0, None)], rule, picks=test)
            for key, res in (("fixed", fixed), ("rule", ruled)):
                for k in ("passed", "breached", "stopped", "open", "kept"):
                    tot[key][k] = tot[key].get(k, 0.0) + res.get(k, 0.0) / len(picks)
            tot["rule"].setdefault("worst_breach", 0.0); tot["rule"]["worst_breach"] = max(tot["rule"]["worst_breach"], ruled.get("breached", 0.0))
            tot["fixed"].setdefault("worst_breach", 0.0); tot["fixed"]["worst_breach"] = max(tot["fixed"]["worst_breach"], fixed.get("breached", 0.0))
        row = {"fold": fold, "account": account, "picks": len(picks), "starts": len(test), **{f"{k}_{x}": round(v, 1) for k, d in tot.items() for x, v in d.items()}}
        out.append(row)
        print(f"{fold} | {account:16} | {len(picks)} blends x {len(test)} start days | held at one size: breach {tot['fixed'].get('breached', 0):4.1f}% (worst blend {tot['fixed']['worst_breach']:4.1f}%), pass {tot['fixed'].get('passed', 0):4.1f}% | "
              f"with the rule: breach {tot['rule'].get('breached', 0):4.1f}% (worst blend {tot['rule']['worst_breach']:4.1f}%), stopped {tot['rule'].get('stopped', 0):4.1f}%, pass {tot['rule'].get('passed', 0):4.1f}%", flush=True)
json.dump(out, open("hindsight_rule.json", "w"), indent=1)

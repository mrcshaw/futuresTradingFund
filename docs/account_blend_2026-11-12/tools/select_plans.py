"""List the best plans for each account on the whole year: the most profitable whose strict worst fall stays under
a share (the margin) of the allowed drawdown."""
from __future__ import annotations

import sys
import time
from collections import Counter

import blend as Bl
import search as Se

C = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
MARGIN = float(sys.argv[2]) if len(sys.argv) > 2 else 0.5
PATHS = sys.argv[3:] or ["merged_paths.json", "owner_runs.json"]
t0 = time.time()
book = Bl.Book(Bl.load(PATHS))
table = {r["name"]: r for r in Se.strategy_table(book, C)}
found = Se.plans(book, C)
print(f"{len(book.strategies)} strategies, {len(found):,} plans, commission ${C} a side, margin {MARGIN}, {round(time.time() - t0, 1)} s")
for account, D in (("100k evaluation", 3500.0), ("50k", 2000.0)):
    for label, test in (("any strategy", lambda p: True),
                        ("made money in both halves, no trades held past 5 p.m. beyond 3", lambda p: all(table[n]["h1"] > 0 and table[n]["h2"] > 0 and table[n]["held_over"] <= 3 for n in p["names"]))):
        ok = sorted((p for p in found if p["dd"] <= MARGIN * D and p["profit"] > 0 and len(p["names"]) >= 3 and test(p)), key=lambda p: -p["profit"])
        print(f"\n== {account}: {len(ok):,} plans of 3+ strategies inside {MARGIN:.0%} of ${D:,.0f} ({label})")
        used = Counter(n for p in ok[:40] for n in p["names"])
        for p in ok[:12]:
            held = sum(table[n]["held_over"] for n in p["names"])
            print(f"  profit {p['profit']:>7,.0f} fall {p['dd']:>5,.0f} | halves {p['h1_profit']:>6,.0f} / {p['h2_profit']:>6,.0f} | R {p['R']:>3} | held {held:>3} | "
                  + " + ".join(f"{k}x {n[:44]}" for n, k in zip(p["names"], p["units"])))
        print("  most used in the top 40:", ", ".join(f"{n[:40]} ({c})" for n, c in used.most_common(8)))

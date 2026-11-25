"""Pick plans on one half of the year, measure them on the other half (both ways round).

A plan is picked on its half the same way the final plan is picked on the whole year: among plans whose strict
worst fall in that half stayed under a share (the margin) of the account's drawdown, take the most profitable.
The other half then shows what the pick did on days it was not chosen on: did it fall far enough to breach,
did it still make money, and how much deeper was its worst fall than the half it was picked on.
"""
from __future__ import annotations

import json
import sys
import time

import numpy as np

import blend as Bl
import search as Se

C = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
PATHS = sys.argv[2:] or ["merged_paths.json", "owner_runs.json"]
MARGINS = (0.35, 0.5, 0.65, 0.8)
TOP = 25


def series_of(book, by, plan, c):
    return book.blend({by[n]: k for n, k in zip(plan["names"], plan["units"])}, c)


def main():
    t0 = time.time()
    book = Bl.Book(Bl.load(PATHS))
    by = {s.name: s for s in book.strategies}
    table = {r["name"]: r for r in Se.strategy_table(book, C)}
    found = Se.plans(book, C)
    half_i = len(book.day_start) // 2
    half = book.day_start[half_i]
    print(f"{len(book.strategies)} strategies, {len(found):,} plans, commission ${C} a side, {round(time.time() - t0, 1)} s; half point {book.days[half]}")
    folds = {"picked on first half, tested on second": ("h1", "h2", book.day_start[half_i:], None),
             "picked on second half, tested on first": ("h2", "h1", book.day_start[:half_i], half)}
    out = {}
    for label, (sel, test, starts, end) in folds.items():
        print("\n==", label)
        ok_names = {n for n, r in table.items() if r[sel] > 0}
        usable = [p for p in found if all(n in ok_names for n in p["names"])]
        for account, rule in (("100k evaluation", Bl.EVAL), ("50k", Bl.FIFTY)):
            D = rule["dd"]
            for m in MARGINS:
                for min_size in (1, 3):
                    picks = sorted((p for p in usable if p[f"{sel}_dd"] <= m * D and p[f"{sel}_profit"] > 0 and len(p["names"]) >= min_size),
                                   key=lambda p: -p[f"{sel}_profit"])[:TOP]
                    if not picks:
                        continue
                    ratios, breach_any, profits, breach_rates, pass_rates, keep, sharpe_in, sharpe_out = [], 0, [], [], [], [], [], []
                    for p in picks:
                        ser = series_of(book, by, p, C)
                        rows = Bl.rolling(book, ser, rule, starts=starts, wrap=False, end=end)
                        tally = Bl.tally(rows)
                        breach_rates.append(tally.get("breached", 0.0)); pass_rates.append(tally.get("passed", 0.0))
                        ratios.append(p[f"{test}_dd"] / max(p[f"{sel}_dd"], 1.0))
                        keep.append(p[f"{test}_profit"] / max(p[f"{sel}_profit"], 1.0))
                        eod = ser[3][book.day_end]
                        daily = np.diff(np.concatenate(([0.0], eod)))
                        first = daily[book.day_end < half]; second = daily[book.day_end >= half]
                        sh = lambda x: float(x.mean() / x.std() * np.sqrt(365)) if x.std() > 0 else 0.0
                        sharpe_in.append(sh(first if sel == "h1" else second)); sharpe_out.append(sh(second if sel == "h1" else first))
                        breach_any += p[f"{test}_dd"] >= D
                        profits.append(p[f"{test}_profit"])
                    top = picks[0]
                    print(f"  {account:16} margin {m:4} min {min_size} strategies | top pick: picked-half profit {top[f'{sel}_profit']:>7,.0f} fall {top[f'{sel}_dd']:>5,.0f} -> "
                          f"other half profit {top[f'{test}_profit']:>7,.0f} fall {top[f'{test}_dd']:>5,.0f} | top {len(picks)}: fell past the limit {100 * breach_any / len(picks):3.0f}%, "
                          f"breach from a start {np.mean(breach_rates):4.1f}%, made money {100 * np.mean([x > 0 for x in profits]):3.0f}%, median profit {np.median(profits):>7,.0f}, "
                          f"fall vs picked half x{np.median(ratios):.2f} (9 in 10 under x{np.percentile(ratios, 90):.2f}), profit kept {100 * np.median(keep):.0f}%, "
                          f"Sharpe {np.median(sharpe_in):.1f} -> {np.median(sharpe_out):.1f}")
                    out[f"{label}|{account}|{m}|{min_size}"] = {"breach_any": breach_any / len(picks), "breach_rate": float(np.mean(breach_rates)), "made_money": float(np.mean([x > 0 for x in profits])),
                                                                  "median_profit": float(np.median(profits)), "ratio_median": float(np.median(ratios)), "ratio_p90": float(np.percentile(ratios, 90)), "profit_kept": float(np.median(keep)),
                                                                  "sharpe_in": float(np.median(sharpe_in)), "sharpe_out": float(np.median(sharpe_out)), "n": len(picks),
                                                                  "top": {"names": top["names"], "units": top["units"]}}
    json.dump(out, open(f"hindsight_{C}.json", "w"), indent=1)


if __name__ == "__main__":
    main()

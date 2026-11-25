"""Search blends and sizes on micro contracts for the two accounts.

A plan is up to four strategies, one per market, each sized so one losing trade costs about R dollars
(units = R / the strategy's usual loss on one micro, rounded, at least one).
For every plan: the year's profit and its strict worst fall (open profit counts in the high, every open trade at
its worst in the low), over the whole year, the first half and the second half.
"""
from __future__ import annotations

import itertools
import json
import sys
import time

import numpy as np

import blend as Bl

R_LEVELS = (40, 60, 80, 100, 125, 150, 200, 250, 300)


def circular_dd(B, low, high):
    """Worst fall from a high to a later low when the year is followed by itself (a start late in the year runs into its beginning)."""
    end = B[-1]
    low2 = np.concatenate((low, low + end)); high2 = np.concatenate((high, high + end))
    peak = np.maximum.accumulate(high2)
    return float(np.max(peak - low2))


def window_dd(low, high, a, b):
    peak = np.maximum.accumulate(high[a:b])
    return float(np.max(peak - low[a:b]))


def strategy_table(book, c):
    rows = []
    half = book.day_start[len(book.day_start) // 2]
    for s in book.strategies:
        B, L, H, C = book.unit(s, c)
        prev = np.concatenate(([0.0], B[:-1]))
        low, high, close = prev + L, prev + H, B + C
        eod = close[book.day_end]
        daily = np.diff(np.concatenate(([0.0], eod)))
        active = daily[np.array([d.weekday() < 5 for d in [book.days[i] for i in book.day_end]])]
        sharpe = float(active.mean() / active.std() * np.sqrt(252)) if active.std() > 0 else 0.0
        wins = sum(1 for t in s.trades if t["gross"] - 2 * c * t["q"] > 0)
        h1_dd = window_dd(low, high, 0, half)
        h2_dd = window_dd(low - B[half - 1], high - B[half - 1], half, len(B))
        rows.append({"h1_dd": round(h1_dd, 1), "h2_dd": round(h2_dd, 1),
                     "name": s.name, "market": s.market, "micro": s.micro, "tf": s.timeframe, "trades": len(s.trades), "win": round(100 * wins / max(1, len(s.trades)), 1),
                     "unit_loss": round(s.unit_loss, 1), "profit": round(float(B[-1]), 1), "h1": round(float(B[half - 1]), 1), "h2": round(float(B[-1] - B[half - 1]), 1),
                     "dd": round(circular_dd(B, low, high), 1), "sharpe": round(sharpe, 2), "held_over": s.held_over})
    return rows


def plans(book, c, max_size=4, allowed=None):
    """Every plan's numbers. allowed: strategy names to use (default all that made money on a micro in the year or in either half)."""
    half = book.day_start[len(book.day_start) // 2]
    table = {r["name"]: r for r in strategy_table(book, c)}
    pool = [s for s in book.strategies if (allowed is None or s.name in allowed) and s.unit_loss > 0
            and (table[s.name]["profit"] > 0 or table[s.name]["h1"] > 0 or table[s.name]["h2"] > 0)]
    series = {s.name: book.unit(s, c) for s in pool}
    out = []
    for size in range(1, max_size + 1):
        for combo in itertools.combinations(pool, size):
            if len({s.market for s in combo}) < size:
                continue
            for R in R_LEVELS:
                if any(s.unit_loss > 1.6 * R for s in combo):
                    continue
                ks = [max(1, int(round(R / s.unit_loss))) for s in combo]
                B = sum(k * series[s.name][0] for s, k in zip(combo, ks))
                L = sum(k * series[s.name][1] for s, k in zip(combo, ks))
                H = sum(k * series[s.name][2] for s, k in zip(combo, ks))
                prev = np.concatenate(([0.0], B[:-1]))
                low, high = prev + L, prev + H
                out.append({"names": [s.name for s in combo], "units": ks, "R": R, "profit": float(B[-1]), "dd": circular_dd(B, low, high),
                            "h1_profit": float(B[half - 1]), "h1_dd": window_dd(low, high, 0, half),
                            "h2_profit": float(B[-1] - B[half - 1]), "h2_dd": window_dd(low - B[half - 1], high - B[half - 1], half, len(B))})
    return out


if __name__ == "__main__":
    paths = sys.argv[1:]
    t0 = time.time()
    book = Bl.Book(Bl.load(paths))
    print(len(book.strategies), "strategies, built in", round(time.time() - t0, 1), "s")
    for c in (1.0, 5.5):
        print(f"\ncommission ${c} a side per micro")
        print(f"{'strategy':62} {'mkt':8} {'trades':>6} {'win%':>5} {'loss/u':>6} {'profit/u':>8} {'H1':>7} {'H2':>7} {'DD/u':>6} {'P/DD':>5} {'Sharpe':>6} {'held':>4}")
        for r in sorted(strategy_table(book, c), key=lambda r: -(r["profit"] / r["dd"] if r["dd"] else 0)):
            print(f"{r['name'][:62]:62} {r['market'][:8]:8} {r['trades']:>6} {r['win']:>5} {r['unit_loss']:>6} {r['profit']:>8,.0f} {r['h1']:>7,.0f} {r['h2']:>7,.0f} {r['dd']:>6,.0f} "
                  f"{(r['profit'] / r['dd'] if r['dd'] else 0):>5.2f} {r['sharpe']:>6.2f} {r['held_over']:>4}")
    t1 = time.time()
    found = plans(book, 1.0)
    print(len(found), "plans in", round(time.time() - t1, 1), "s")

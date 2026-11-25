"""Measure a chosen plan for an account in full: every start, resampled years, weaker edge, end-of-day rule,
size ladder, commission, and the week-by-week table. Writes a JSON the report is built from."""
from __future__ import annotations

import json
import sys
from datetime import timedelta

import numpy as np

import blend as Bl
import risk as Rk
import search as Se

N_PATHS = 2000


def weights_at(book, names, R):
    by = {s.name: s for s in book.strategies}
    return {by[n]: max(1, int(round(R / by[n].unit_loss))) for n in names}


def measure(book, weights, rule, c, picks, ladder_steps=None):
    ser = book.blend(weights, c)
    B, low, high, close = ser
    res = {"profit": round(float(B[-1])), "fall": round(Se.circular_dd(B, low, high)),
           "every_start": Bl.tally(Bl.rolling(book, ser, rule)),
           "every_start_eod": Bl.tally(Bl.rolling(book, ser, rule, eod=True)),
           "resampled": Rk.resampled(book, ser, rule, edge=1.0, picks=picks),
           "resampled_half_edge": Rk.resampled(book, ser, rule, edge=0.5, picks=picks),
           "resampled_no_edge": Rk.resampled(book, ser, rule, edge=0.0, picks=picks)}
    # the worst single session day (from the day's start to its lowest point) and the longest wait for a new high
    prev = np.concatenate(([0.0], B[:-1]))
    worst_day = 0.0
    for a_i, b_i in zip([0] + list(book.day_end[:-1] + 1), list(book.day_end + 1)):
        if b_i > a_i:
            worst_day = min(worst_day, float(low[a_i:b_i].min() - (close[a_i - 1] if a_i > 0 else 0.0)))
    eod = close[book.day_end]
    peak = np.maximum.accumulate(np.maximum(eod, 0.0))
    under, longest = 0, 0
    for i in range(1, len(eod)):
        under = 0 if eod[i] >= peak[i - 1] else under + 1
        longest = max(longest, under)
    res["worst_day"] = round(worst_day)
    res["longest_wait_days"] = int(longest)
    if ladder_steps:
        steps = [(room, None if w is None else book.blend(w, c)) for room, w in ladder_steps]
        res["ladder"] = Rk.ladder(book, steps, rule, edge=1.0, picks=picks[:1000])
        res["ladder_half_edge"] = Rk.ladder(book, steps, rule, edge=0.5, picks=picks[:1000])
        res["ladder_third_edge"] = Rk.ladder(book, steps, rule, edge=0.3, picks=picks[:1000])
        res["ladder_no_edge"] = Rk.ladder(book, steps, rule, edge=0.0, picks=picks[:1000])
        # the real year from every start day: blocks taken in order from that day
        m = len(book.day_start)
        need = -(-Rk.YEAR_DAYS // Rk.BLOCK_DAYS)
        in_order = np.array([[(i + Rk.BLOCK_DAYS * j) % m for j in range(need)] for i in range(m)])
        res["ladder_every_start"] = Rk.ladder(book, steps, rule, edge=1.0, picks=in_order)
    return res


def weekly(book, weights, rule, c):
    """Week by week from the first day: each strategy's banked profit, the total, and the least room above the floor."""
    ser = book.blend(weights, c)
    B, low, high, close = ser
    s0 = book.day_start[0]
    base = B[s0 - 1]
    peak = np.maximum.accumulate(np.maximum(high[s0:] - base, 0.0))
    floor = peak - rule["dd"]
    if rule.get("lock") is not None:
        floor = np.minimum(floor, rule["lock"])
    room = (low[s0:] - base) - floor
    weeks = {}
    for i in range(s0, book.n):
        d = book.days[i]
        monday = d - timedelta(days=d.weekday())
        w = weeks.setdefault(monday, {"first": i, "last": i})
        w["last"] = i
    rows, total = [], 0.0
    for monday in sorted(weeks):
        a, b = weeks[monday]["first"], weeks[monday]["last"]
        by = {}
        for s, k in weights.items():
            unit_b = book.unit(s, c)[0]
            by[s.name] = round(float(k * (unit_b[b] - unit_b[a - 1])), 2)
        week_total = sum(by.values())
        total += week_total
        rows.append({"week": monday.isoformat(), "by": by, "total": round(week_total, 2), "cumulative": round(total, 2),
                     "room": round(float(room[a - s0: b - s0 + 1].min()), 2), "floor": round(float(floor[b - s0]), 2)})
    return rows


def describe(book, weights, c):
    out = []
    for s, k in weights.items():
        B = book.unit(s, c)[0]
        out.append({"name": s.name, "chart": f"{s.root} {s.timeframe}", "order": s.micro, "micros": int(k * (s.trades[0]["q"] if s.trades else 1)), "units": int(k),
                    "usual_loss": round(k * (s.unit_loss + 2 * c)), "trades": len(s.trades), "year_profit": round(float(k * B[-1])), "held_over": s.held_over,
                    "title": s.raw.get("title"), "id": s.raw.get("id"), "stop": s.raw.get("stop"), "tp": s.raw.get("tp")})
    return out

"""Resampled years and a size ladder for a plan (owner, 2026-11-12).

A resampled year is built from blocks of 20 session days in a row taken at random from the last year (the year
is treated as a loop), so losing stretches stay together but arrive in a different order and can repeat.
edge: 1.0 keeps the backtest's profit, 0.5 halves it by taking an even amount away every 15 minutes.
"""
from __future__ import annotations

import numpy as np

import blend as Bl

BLOCK_DAYS = 20
YEAR_DAYS = 252


def doubled(book, series):
    B, low, high, close = series
    end = B[-1]
    return np.concatenate((B, B + end)), np.concatenate((low, low + end)), np.concatenate((high, high + end))


def block_starts(book, rng, n_paths):
    m = len(book.day_start)
    need = -(-YEAR_DAYS // BLOCK_DAYS)
    return rng.integers(0, m, size=(n_paths, need))


def resampled(book, series, rule, n_paths=2000, edge=1.0, seed=11, picks=None):
    """Outcome counts over resampled years for a plan held at one size."""
    B2, low2, high2 = doubled(book, series)
    ds = np.concatenate((book.day_start, np.array(book.day_start) + book.n, [book.day_start[0] + 2 * book.n]))
    rng = np.random.default_rng(seed)
    picks = block_starts(book, rng, n_paths) if picks is None else picks
    drag = (1.0 - edge) * series[0][-1] / book.n
    dd, target, lock = rule["dd"], rule.get("target"), rule.get("lock")
    out = {"passed": 0, "breached": 0, "open": 0, "kept": 0}
    days_pass, ends = [], []
    for row in picks:
        lows, highs, bals = [], [], []
        total = 0.0
        for i in row:
            a, b = ds[i], ds[min(i + BLOCK_DAYS, len(ds) - 1)]
            if b > len(B2):
                b = len(B2)
            shift = total - B2[a - 1]
            lows.append(low2[a:b] + shift); highs.append(high2[a:b] + shift); bals.append(B2[a:b] + shift)
            total = B2[b - 1] + shift
        lo = np.concatenate(lows); hi = np.concatenate(highs); bal = np.concatenate(bals)
        if drag:
            slope = drag * np.arange(1, len(lo) + 1)
            lo = lo - slope; hi = hi - slope; bal = bal - slope
        peak = np.maximum.accumulate(np.maximum(hi, 0.0))
        floor = peak - dd
        if lock is not None:
            floor = np.minimum(floor, lock)
        hit = lo <= floor
        ib = int(np.argmax(hit)) if hit.any() else None
        ip = None
        if target is not None:
            done = bal >= target
            ip = int(np.argmax(done)) if done.any() else None
        if ip is not None and (ib is None or ip < ib):
            out["passed"] += 1
            days_pass.append(ip * Bl.BUCKET / 86400.0)
        elif ib is not None:
            out["breached"] += 1
        else:
            out["open" if target is not None else "kept"] += 1
            ends.append(float(bal[-1]))
    n = len(picks)
    res = {k: round(100.0 * v / n, 1) for k, v in out.items() if v}
    res["median_days_pass"] = round(float(np.median(days_pass)), 0) if days_pass else None
    res["p90_days_pass"] = round(float(np.percentile(days_pass, 90)), 0) if days_pass else None
    res["median_end"] = round(float(np.median(ends)), 0) if ends else None
    return res


def ladder(book, steps, rule, n_paths=1000, edge=1.0, seed=11, picks=None):
    """A plan whose size follows the room left above the floor.

    steps: [(room_at_or_above, series)], largest room first; the last series is used below every level
    (pass None as a series to stand aside for the day). The size is chosen at the start of each session day.
    """
    # each size carries its own share of the edge that is taken away
    packs = [(room, None if s is None else (*doubled(book, s), (1.0 - edge) * s[0][-1] / book.n)) for room, s in steps]
    ds = np.concatenate((book.day_start, np.array(book.day_start) + book.n, [book.day_start[0] + 2 * book.n]))
    rng = np.random.default_rng(seed)
    picks = block_starts(book, rng, n_paths) if picks is None else picks
    dd, target, lock = rule["dd"], rule.get("target"), rule.get("lock")
    out = {"passed": 0, "breached": 0, "open": 0, "kept": 0, "stopped": 0}
    days_pass, ends = [], []
    for row in picks:
        eq = 0.0; peak = 0.0; result = None; elapsed = 0; parked = False
        for i in row:
            for d in range(BLOCK_DAYS):
                j = i + d
                if j + 1 >= len(ds):
                    break
                a, b = ds[j], ds[j + 1]
                floor0 = peak - dd if lock is None else min(peak - dd, lock)
                room = eq - floor0
                pack = packs[-1][1]
                for level, p in packs:
                    if room >= level:
                        pack = p
                        break
                n = b - a
                if pack is None:
                    parked = True
                    lo = np.full(n, eq); hi = lo; bal = lo
                else:
                    B2, low2, high2, drag = pack
                    if b > len(B2):
                        b = len(B2); n = b - a
                    base = eq - B2[a - 1]
                    lo = low2[a:b] + base; hi = high2[a:b] + base; bal = B2[a:b] + base
                    if drag:
                        slope = drag * np.arange(1, n + 1)
                        lo = lo - slope; hi = hi - slope; bal = bal - slope
                run = np.maximum(np.maximum.accumulate(hi), peak)
                floor = run - dd
                if lock is not None:
                    floor = np.minimum(floor, lock)
                hit = lo <= floor
                ib = int(np.argmax(hit)) if hit.any() else None
                ip = None
                if target is not None:
                    done = bal >= target
                    ip = int(np.argmax(done)) if done.any() else None
                if ip is not None and (ib is None or ip < ib):
                    result = "passed"; days_pass.append((elapsed + ip) * Bl.BUCKET / 86400.0); break
                if ib is not None:
                    result = "breached"; break
                eq = float(bal[-1]); peak = float(run[-1]); elapsed += n
            if result:
                break
        if result is None:
            result = "stopped" if parked else ("open" if target is not None else "kept")
            ends.append(eq)
        out[result] += 1
    n = len(picks)
    res = {k: round(100.0 * v / n, 1) for k, v in out.items() if v}
    res["median_days_pass"] = round(float(np.median(days_pass)), 0) if days_pass else None
    res["p90_days_pass"] = round(float(np.percentile(days_pass, 90)), 0) if days_pass else None
    res["median_end"] = round(float(np.median(ends)), 0) if ends else None
    return res

"""Blends of strategies on micro contracts against the two accounts' drawdown rules (owner, 2026-11-12).

Everything is on one 15-minute clock. A unit of a strategy is one micro contract for each contract the filed
result traded: a full-size result (NQ, ES, YM, GC) is shown a tenth as large, a micro result as it is.
Commission is charged per micro contract per side (c); slippage is already in the fill prices.

For every 15 minutes the blend has:
  B      banked profit after the trades that closed by the end of it
  low    the lowest the account could have been: banked before it + every open trade at its worst price
  high   the highest: banked before it + every open trade at its best price
  close  banked + every open trade at the last price
The strict rule (intraday trailing): the floor follows the highest point reached, open profit included, and the
account is breached when the lowest point touches it. Inside one 15 minutes the high is taken before the low.
The end-of-day rule: the floor follows the highest end-of-day balance only; a breach is still checked on the lows.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np

NY = ZoneInfo("America/New_York")
BUCKET = 900
MICRO_OF = {"NQ": "MNQ", "ES": "MES", "YM": "MYM", "GC": "MGC", "RTY": "M2K", "CL": "MCL"}
MARKET = {"NQ": "Nasdaq", "MNQ": "Nasdaq", "ES": "S&P 500", "MES": "S&P 500", "YM": "Dow", "MYM": "Dow", "GC": "Gold", "MGC": "Gold",
          "RTY": "Russell", "M2K": "Russell", "CL": "Oil", "MCL": "Oil"}


def session_day(epoch: int):
    t = datetime.fromtimestamp(int(epoch), timezone.utc).astimezone(NY)
    return (t + timedelta(hours=6)).date()


def _cluster(values, share=0.4, width=0.05):
    """The level most of the extreme results sit at (a fixed stop or target), or None when they are spread out."""
    if len(values) < 8:
        return None
    ordered = sorted(values, key=abs, reverse=True)
    top = ordered[: max(3, int(len(ordered) * share))]
    level = float(np.median(top))
    near = sum(1 for v in values if abs(v - level) <= width * abs(level))
    return level if near >= share * len(values) else None


class Strategy:
    def __init__(self, raw: dict, name: str):
        self.name = name
        self.root = raw["root"]
        self.market = MARKET.get(self.root, self.root)
        self.micro = MICRO_OF.get(self.root, self.root)
        self.timeframe = raw["timeframe"]
        self.scale = 0.1 if self.root in MICRO_OF else 1.0
        self.point = float(raw["point"])
        self.raw = raw
        self.trades = []
        for t in raw["trades"]:
            d = 1.0 if t["side"] == "long" else -1.0
            q = abs(float(t.get("size") or 1)) or 1.0
            e = float(t["entry_price"])
            gross = (float(t["exit_price"]) - e) * d * self.point * q * self.scale
            self.trades.append({"d": d, "q": q, "e": e, "gross": gross, "bars": t["bars"], "entry": t["bars"][0][0], "exit": t["bars"][-1][0],
                                "signal": t.get("exit_signal")})
        wins = [t["gross"] for t in self.trades if t["gross"] > 0]
        losses = [t["gross"] for t in self.trades if t["gross"] < 0]
        target, stop = _cluster(wins), _cluster(losses)
        self.hi_cap = target * 1.03 if target else float("inf")
        self.lo_cap = stop * 1.08 if stop else float("-inf")
        self.unit_loss = abs(float(np.median(losses))) if losses else 0.0
        self.held_over = sum(1 for t in self.trades if session_day(t["entry"]) != session_day(t["exit"]))
        self.arrays = None

    def build(self, grid0: int, n: int):
        bg = np.zeros(n); nx = np.zeros(n); lg = np.zeros(n); hg = np.zeros(n); cg = np.zeros(n); no = np.zeros(n); noc = np.zeros(n)
        mult = self.point * self.scale
        for t in self.trades:
            d, q, e, gross, bars = t["d"], t["q"], t["e"], t["gross"], t["bars"]
            per = {}
            last = len(bars) - 1
            for k in range(1, len(bars)):
                ep, h, l, c = bars[k]
                worst = ((l - e) if d > 0 else (e - h)) * mult * q
                best = ((h - e) if d > 0 else (e - l)) * mult * q
                close = (c - e) * d * mult * q
                if k == last:
                    close = gross
                    worst, best = min(worst, gross), max(best, gross)
                    if gross > 0 and self.hi_cap != float("inf"):
                        best = gross  # out at the target: it was never higher than that
                worst = min(max(worst, self.lo_cap), close)
                best = max(min(best, self.hi_cap), close)
                b = int(ep) // BUCKET - grid0
                if b in per:
                    item = per[b]
                    item[0] = min(item[0], worst); item[1] = max(item[1], best); item[2] = close
                else:
                    per[b] = [worst, best, close]
            exit_b = int(bars[-1][0]) // BUCKET - grid0
            if not per:
                per[exit_b] = [min(gross, 0.0), max(gross, 0.0), gross]
            first_b = min(per)
            carry = 0.0
            for b in range(first_b, exit_b + 1):
                item = per.get(b)
                worst, best, close = item if item else (carry, carry, carry)
                carry = close
                lg[b] += worst; hg[b] += best; no[b] += q
                if b < exit_b:
                    cg[b] += close; noc[b] += q
            bg[exit_b] += gross; nx[exit_b] += q
        self.arrays = {"bg": np.cumsum(bg), "nx": np.cumsum(nx), "lg": lg, "hg": hg, "cg": cg, "no": no, "noc": noc}

    def series(self, c: float):
        a = self.arrays
        return a["bg"] - 2 * c * a["nx"], a["lg"] - c * a["no"], a["hg"] - c * a["no"], a["cg"] - c * a["noc"]


class Book:
    """Strategies on one grid, with the session days."""

    def __init__(self, strategies: list[Strategy]):
        self.strategies = strategies
        lo = min(t["entry"] for s in strategies for t in s.trades)
        hi = max(t["exit"] for s in strategies for t in s.trades)
        self.grid0 = lo // BUCKET - 4
        self.n = hi // BUCKET - self.grid0 + 8
        for s in strategies:
            s.build(self.grid0, self.n)
        days = [session_day((self.grid0 + i) * BUCKET) for i in range(self.n)]
        self.days = days
        self.day_start = [i for i in range(1, self.n) if days[i] != days[i - 1] and days[i].weekday() < 5]
        self.day_end = np.array([i for i in range(self.n - 1) if days[i] != days[i + 1]] + [self.n - 1])
        self._cache = {}

    def unit(self, s: Strategy, c: float):
        key = (s.name, c)
        if key not in self._cache:
            self._cache[key] = s.series(c)
        return self._cache[key]

    def blend(self, weights: dict, c: float):
        """{strategy: units} -> (B, low, high, close) for the year."""
        B = np.zeros(self.n); L = np.zeros(self.n); H = np.zeros(self.n); C = np.zeros(self.n)
        for s, k in weights.items():
            b, l, h, cl = self.unit(s, c)
            B += k * b; L += k * l; H += k * h; C += k * cl
        prev = np.concatenate(([0.0], B[:-1]))
        return B, prev + L, prev + H, B + C


def max_drawdown(low, high):
    """The largest fall from a high point to a later low point (strict: open profit counts in the highs)."""
    peak = np.maximum.accumulate(np.maximum(high, 0.0))
    return float(np.max(peak - low))


def rolling(book: Book, series, rule: dict, starts=None, eod: bool = False, wrap: bool = True, end: int | None = None):
    """Start on each session day and run a year (the year repeats after its end when wrap is on).

    rule: {"dd": trailing drawdown, "target": profit target or None, "lock": the floor stops rising here or None}.
    Returns one row a start: outcome ('passed', 'breached', 'open' or 'kept'), days to it, and the profit at the end.
    """
    B, low, high, close = series
    n = book.n
    if wrap:
        end = B[-1]
        B2 = np.concatenate((B, B + end)); low2 = np.concatenate((low, low + end)); high2 = np.concatenate((high, high + end)); close2 = np.concatenate((close, close + end))
        day_end = np.concatenate((book.day_end, book.day_end + n))
    else:
        B2, low2, high2, close2, day_end = B, low, high, close, book.day_end
    eod_mark = np.full(len(B2), -np.inf)
    eod_mark[day_end] = close2[day_end]
    out = []
    dd, target, lock = rule["dd"], rule.get("target"), rule.get("lock")
    for s in (starts if starts is not None else book.day_start):
        stop = s + n if wrap else (end or len(B2))
        base = B2[s - 1]
        lo = low2[s:stop] - base
        bal = B2[s:stop] - base
        if eod:
            marks = eod_mark[s:stop] - base
            run = np.maximum.accumulate(np.maximum(marks, 0.0))
            peak = np.concatenate(([0.0], run[:-1]))  # the floor moves after the day ends
        else:
            peak = np.maximum.accumulate(np.maximum(high2[s:stop] - base, 0.0))
        floor = peak - dd
        if lock is not None:
            floor = np.minimum(floor, lock)
        hit = lo <= floor
        ib = int(np.argmax(hit)) if hit.any() else None
        ip = None
        if target is not None:
            done = bal >= target
            ip = int(np.argmax(done)) if done.any() else None
        length = len(lo)
        if ip is not None and (ib is None or ip < ib):
            outcome, at = "passed", ip
        elif ib is not None:
            outcome, at = "breached", ib
        else:
            outcome, at = ("open" if target is not None else "kept"), length - 1
        days = (book.grid0 + s + at) * BUCKET
        out.append({"start": book.days[s].isoformat(), "outcome": outcome, "days": round((at * BUCKET) / 86400.0, 1), "end_profit": float(bal[-1]),
                    "low": float(lo[: at + 1].min()) if at >= 0 else 0.0})
    return out


def tally(rows):
    n = len(rows)
    count = {}
    for r in rows:
        count[r["outcome"]] = count.get(r["outcome"], 0) + 1
    def med(kind):
        v = sorted(r["days"] for r in rows if r["outcome"] == kind)
        return v[len(v) // 2] if v else None
    return {"n": n, **{k: round(100.0 * v / n, 1) for k, v in count.items()}, "median_days_pass": med("passed"), "median_days_breach": med("breached")}


EVAL = {"dd": 3500.0, "target": 6000.0, "lock": None}
FIFTY = {"dd": 2000.0, "target": None, "lock": 2600.0}


def short_title(title: str) -> str:
    return str(title or "").split(" — ")[0].strip()


def load(paths: list[str]) -> list[Strategy]:
    found, seen, marks = [], {}, set()
    for path in paths:
        for raw in json.load(open(path)):
            if not raw.get("trades"):
                continue
            if raw.get("name"):
                name = raw["name"]
            else:
                name = f"{str(raw['contract']).replace('1!', '')} {raw['timeframe']} {short_title(raw['title'])}"
            if name in seen:
                seen[name] += 1
                name = f"{name} #{seen[name]}"
            else:
                seen[name] = 1
            made = Strategy(raw, name)
            mark = (made.root, made.timeframe, len(made.trades), round(sum(t["gross"] for t in made.trades), 1))
            if mark in marks:
                continue  # the same script and settings filed twice (or pasted by the owner)
            marks.add(mark)
            found.append(made)
    return found

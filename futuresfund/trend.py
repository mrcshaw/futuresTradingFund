"""The market trend on the 1-hour chart or higher (owner, 2026-11-19).

Each instrument's trend is read from its own 1-hour bars, or from 4-hour or daily bars folded from them.
A reading is up (1), down (-1) or ranging (0), and uses closed bars only: a trade that opens at a moment
is judged by the last higher-timeframe bar that had closed by then, so a backtest never sees the future.
The trend turns only once a new reading holds for CONFIRM_BARS closed bars in a row (owner, 2026-11-21).

The indicators (the owner picks one on the Trend blends page, or lets the desk use the one that scored best):
- EMA slope: close above a rising EMA is up, below a falling EMA is down, anything else is ranging.
- EMA cross: the fast EMA (four tenths of the length) against the slow one; within a quarter of an ATR is ranging.
- ADX / DMI: ADX at 20 or more is a trend, its direction from +DI against -DI; under 20 is ranging.
- Supertrend: ATR times 3 around the bar's middle; it always picks a side, so it never says ranging.
- Regression slope: the least-squares slope over the length, as a move in ATRs; within one ATR is ranging.
"""

from __future__ import annotations

import threading
from bisect import bisect_right
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")
TIMEFRAMES = ("1h", "4h", "1D")
INDICATORS = {
    "ema_slope": {"label": "EMA slope", "length": 50},
    "ema_cross": {"label": "EMA cross", "length": 50},
    "adx": {"label": "ADX / DMI", "length": 14},
    "supertrend": {"label": "Supertrend", "length": 10},
    "regression": {"label": "Regression slope", "length": 50},
}
ADX_TREND = 20.0
SUPERTREND_MULT = 3.0
WORDS = {1: "Up", -1: "Down", 0: "Ranging"}
# A new reading must hold this many closed bars in a row before the trend turns (owner, 2026-11-21): 12 hours
# on the 4-hour chart, 3 hours on the 1-hour chart, 3 sessions on the daily chart.
CONFIRM_BARS = 3

_CACHE: dict[tuple, tuple] = {}
_LOCK = threading.Lock()


# --------------------------------------------------------------------------- bars

def _session_day(epoch: int):
    return (datetime.fromtimestamp(epoch, NEW_YORK) + timedelta(hours=6)).date()


def _bucket(epoch: int, timeframe: str):
    if timeframe == "1D":
        return _session_day(epoch)
    moment = datetime.fromtimestamp(epoch, NEW_YORK)
    return (_session_day(epoch), ((moment.hour - 18) % 24) // 4)


def fold(hourly: list[dict], timeframe: str) -> list[dict]:
    """1-hour bars as they are, or folded into 4-hour bars from the 6:00pm session open, or session days.

    Each bar carries "close_at": the moment it had closed (its last hour's start plus an hour).
    """
    rows = []
    for bar in hourly:
        try:
            epoch = int(float(bar["t"]))
            o, h, l, c = float(bar["o"]), float(bar["h"]), float(bar["l"]), float(bar["c"])
        except (KeyError, TypeError, ValueError):
            continue
        rows.append((epoch, o, h, l, c))
    rows.sort()
    if timeframe == "1h":
        return [{"t": e, "o": o, "h": h, "l": l, "c": c, "close_at": e + 3600} for e, o, h, l, c in rows]
    out: list[dict] = []
    key = None
    for e, o, h, l, c in rows:
        k = _bucket(e, timeframe)
        if k != key:
            out.append({"t": e, "o": o, "h": h, "l": l, "c": c, "close_at": e + 3600})
            key = k
        else:
            bar = out[-1]
            bar["h"] = max(bar["h"], h)
            bar["l"] = min(bar["l"], l)
            bar["c"] = c
            bar["close_at"] = e + 3600
    return out


# --------------------------------------------------------------------------- indicators

def _ema(values: list[float], length: int) -> list[float]:
    alpha = 2.0 / (length + 1.0)
    out, last = [], None
    for value in values:
        last = value if last is None else last + alpha * (value - last)
        out.append(last)
    return out


def _rma(values: list[float], length: int) -> list[float]:
    out, last = [], None
    for value in values:
        last = value if last is None else last + (value - last) / length
        out.append(last)
    return out


def _true_range(bars: list[dict]) -> list[float]:
    out = []
    for i, bar in enumerate(bars):
        if i == 0:
            out.append(bar["h"] - bar["l"])
        else:
            prev = bars[i - 1]["c"]
            out.append(max(bar["h"] - bar["l"], abs(bar["h"] - prev), abs(bar["l"] - prev)))
    return out


def _atr(bars: list[dict], length: int = 14) -> list[float]:
    return _rma(_true_range(bars), length)


def _ema_slope(bars, length):
    closes = [b["c"] for b in bars]
    ema = _ema(closes, length)
    step = max(1, length // 10)
    states, notes = [], []
    for i, close in enumerate(closes):
        if i < max(length, step):
            states.append(None)
            notes.append("")
            continue
        rising, falling = ema[i] > ema[i - step], ema[i] < ema[i - step]
        state = 1 if close > ema[i] and rising else -1 if close < ema[i] and falling else 0
        states.append(state)
        notes.append(f"close {close:,.2f}, EMA {length} {ema[i]:,.2f} {'rising' if rising else 'falling' if falling else 'flat'}")
    return states, notes


def _ema_cross(bars, length):
    closes = [b["c"] for b in bars]
    fast_len = max(2, round(length * 0.4))
    fast, slow, atr = _ema(closes, fast_len), _ema(closes, length), _atr(bars)
    states, notes = [], []
    for i in range(len(bars)):
        if i < length:
            states.append(None)
            notes.append("")
            continue
        band = 0.25 * atr[i]
        gap = fast[i] - slow[i]
        states.append(1 if gap > band else -1 if gap < -band else 0)
        notes.append(f"EMA {fast_len} {fast[i]:,.2f} vs EMA {length} {slow[i]:,.2f}")
    return states, notes


def _adx_lines(bars, length):
    plus, minus = [0.0], [0.0]
    for i in range(1, len(bars)):
        up = bars[i]["h"] - bars[i - 1]["h"]
        down = bars[i - 1]["l"] - bars[i]["l"]
        plus.append(up if up > down and up > 0 else 0.0)
        minus.append(down if down > up and down > 0 else 0.0)
    tr = _rma(_true_range(bars), length)
    p, m = _rma(plus, length), _rma(minus, length)
    pdi = [100.0 * a / t if t else 0.0 for a, t in zip(p, tr)]
    mdi = [100.0 * a / t if t else 0.0 for a, t in zip(m, tr)]
    dx = [100.0 * abs(a - b) / (a + b) if a + b else 0.0 for a, b in zip(pdi, mdi)]
    return pdi, mdi, _rma(dx, length)


def _adx(bars, length):
    pdi, mdi, adx = _adx_lines(bars, length)
    states, notes = [], []
    for i in range(len(bars)):
        if i < 2 * length:
            states.append(None)
            notes.append("")
            continue
        state = (1 if pdi[i] > mdi[i] else -1) if adx[i] >= ADX_TREND else 0
        states.append(state)
        notes.append(f"ADX {adx[i]:.0f}, +DI {pdi[i]:.0f}, -DI {mdi[i]:.0f}")
    return states, notes


def _supertrend(bars, length):
    atr = _atr(bars, length)
    states, notes = [], []
    upper = lower = None
    direction = 1
    for i, bar in enumerate(bars):
        mid = (bar["h"] + bar["l"]) / 2.0
        up, low = mid + SUPERTREND_MULT * atr[i], mid - SUPERTREND_MULT * atr[i]
        if i == 0:
            upper, lower = up, low
        else:
            prev = bars[i - 1]["c"]
            upper = up if up < upper or prev > upper else upper
            lower = low if low > lower or prev < lower else lower
            if direction == 1 and bar["c"] < lower:
                direction = -1
            elif direction == -1 and bar["c"] > upper:
                direction = 1
        if i < 2 * length:
            states.append(None)
            notes.append("")
            continue
        states.append(direction)
        line = lower if direction == 1 else upper
        notes.append(f"close {bar['c']:,.2f}, Supertrend {line:,.2f}")
    return states, notes


def _regression(bars, length):
    import numpy as np

    closes = np.array([b["c"] for b in bars], dtype=float)
    atr = _atr(bars)
    n = length
    weights = np.arange(n, dtype=float) - (n - 1) / 2.0
    var_x = float((weights ** 2).sum())
    # The least-squares slope of every window of n closes at once: sum((x - mean x) * y) / sum((x - mean x)^2).
    slopes = np.convolve(closes, weights[::-1], mode="valid") / var_x if len(closes) >= n else np.array([])
    states, notes = [], []
    for i in range(len(bars)):
        if i < n:
            states.append(None)
            notes.append("")
            continue
        slope = float(slopes[i - n + 1])
        move = slope * n / atr[i] if atr[i] else 0.0
        states.append(1 if move > 1.0 else -1 if move < -1.0 else 0)
        notes.append(f"{move:+.1f} ATR over {n} bars")
    return states, notes


_FUNCTIONS = {"ema_slope": _ema_slope, "ema_cross": _ema_cross, "adx": _adx, "supertrend": _supertrend, "regression": _regression}


def held(states: list, notes: list, bars: int | None = None) -> tuple[list, list]:
    """The trend changes only once the new reading has held for CONFIRM_BARS closed bars in a row.

    Owner, 2026-11-21: "The indicator should not flip until it is definitely in that direction." A down trend
    stays down through a bar or two that read up or ranging; it turns only when the new reading holds. The
    first reading after the warm-up is taken as it is.
    """
    need = max(1, int(CONFIRM_BARS if bars is None else bars))
    out, words = [], []
    kept = None
    run_state, run = None, 0
    for state, note in zip(states, notes):
        if state is None:
            out.append(kept)
            words.append(note)
            continue
        if kept is None:
            kept = state
        if state == kept:
            run_state, run = None, 0
        else:
            run = run + 1 if state == run_state else 1
            run_state = state
            if run >= need:
                kept, run_state, run = state, None, 0
        out.append(kept)
        if state != kept:
            words.append(f"{note}; it reads {WORDS[state].lower()}, {run} of {need} bars in a row to turn, so the trend stays {WORDS[kept].lower()}")
        else:
            words.append(note)
    return out, words


def readings(bars: list[dict], indicator: str, length: int | None = None) -> tuple[list, list]:
    """One state per bar (None while warming up) and the words behind it."""
    length = int(length or INDICATORS[indicator]["length"])
    return _FUNCTIONS[indicator](bars, max(2, length))


# --------------------------------------------------------------------------- one instrument

def hourly(root: str) -> list[dict]:
    from futuresfund.research_bars import research_series

    return research_series(root, "1h")


def series(root: str, timeframe: str, indicator: str, length: int | None = None, bars_1h: list[dict] | None = None) -> dict:
    """{close_at, state, note, bars}: the instrument's trend after each closed bar, oldest first."""
    bars_1h = hourly(root) if bars_1h is None else bars_1h
    last = int(float(bars_1h[-1]["t"])) if bars_1h else 0
    ends = (float(bars_1h[0]["c"]), float(bars_1h[-1]["c"])) if bars_1h else ()
    key = (root, timeframe, indicator, int(length or INDICATORS[indicator]["length"]), len(bars_1h), last, ends)
    with _LOCK:
        if key in _CACHE:
            return _CACHE[key][1]
    bars = fold(bars_1h, timeframe)
    states, notes = held(*readings(bars, indicator, length))
    found = {"close_at": [b["close_at"] for b in bars], "state": states, "note": notes, "bars": len(bars)}
    with _LOCK:
        if len(_CACHE) > 400:
            _CACHE.clear()
        _CACHE[key] = (last, found)
    return found


def state_at(found: dict, epoch: int):
    """The trend as of a moment: the reading of the last bar closed by then, None before the first."""
    i = bisect_right(found["close_at"], epoch) - 1
    return found["state"][i] if i >= 0 else None


def current(found: dict) -> dict:
    """The latest reading, when it began, and the words behind it."""
    states = found["state"]
    if not states or states[-1] is None:
        return {"state": None, "word": "Not enough bars", "since": None, "as_of": None, "note": ""}
    state = states[-1]
    i = len(states) - 1
    while i > 0 and states[i - 1] == state:
        i -= 1
    return {"state": state, "word": WORDS[state], "since": _stamp(found["close_at"][i]),
            "as_of": _stamp(found["close_at"][-1]), "note": found["note"][-1]}


def _stamp(epoch) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(int(epoch), NEW_YORK).strftime("%Y-%m-%d %H:%M")


def epoch_of(text: str) -> int | None:
    """A New York 'YYYY-MM-DD HH:MM' as an epoch."""
    try:
        moment = datetime.strptime(str(text)[:16], "%Y-%m-%d %H:%M").replace(tzinfo=NEW_YORK)
    except (TypeError, ValueError):
        return None
    return int(moment.timestamp())


def allowed(state, side: str) -> bool:
    """Trading with the trend: a long in an up trend, a short in a down trend, either while ranging or unknown."""
    if state is None or state == 0:
        return True
    return (state == 1) == (side == "long")


# --------------------------------------------------------------------------- which indicator suits this desk

def score(trades_by_root: dict[str, list[dict]], hourly_by_root: dict[str, list[dict]],
          configs: list[tuple[str, str, int | None]] | None = None) -> list[dict]:
    """How each indicator would have changed the desk's own trades if only trades with the trend were taken.

    trades_by_root: {root: [{"in": "YYYY-MM-DD HH:MM", "side": "long"|"short", "pnl": dollars}, ...]}.
    A trade against the trend (a long in a down trend, a short in an up trend) is skipped; every other trade is
    kept. The change is the profit of the trades kept less the profit of all of them, measured separately on the
    first and the second half of the period, so a setting that only helped once does not come out on top.
    """
    configs = configs or [(ind, tf, None) for ind in INDICATORS for tf in TIMEFRAMES]
    entries = []
    for root, trades in trades_by_root.items():
        for t in trades:
            epoch = epoch_of(t.get("in"))
            if epoch is not None and t.get("side") in ("long", "short"):
                entries.append((root, epoch, t["side"], float(t["pnl"])))
    if not entries:
        return []
    middle = sorted(e for _r, e, _s, _p in entries)[len(entries) // 2]
    rows = []
    for indicator, timeframe, length in configs:
        found_by_root = {root: series(root, timeframe, indicator, length, bars) for root, bars in hourly_by_root.items() if bars}
        total = [0.0, 0.0]
        removed = [0.0, 0.0]
        skipped = with_trend = ranging = 0
        with_pnl = against_pnl = 0.0
        for root, epoch, side, pnl in entries:
            half = 0 if epoch < middle else 1
            total[half] += pnl
            found = found_by_root.get(root)
            state = state_at(found, epoch) if found else None
            if state is None or state == 0:
                ranging += 1
                continue
            if allowed(state, side):
                with_trend += 1
                with_pnl += pnl
            else:
                skipped += 1
                against_pnl += pnl
                removed[half] += pnl
        change = [-removed[0], -removed[1]]
        rows.append({
            "indicator": indicator, "label": INDICATORS[indicator]["label"], "timeframe": timeframe,
            "length": int(length or INDICATORS[indicator]["length"]),
            "trades": len(entries), "skipped": skipped, "skipped_share": round(100.0 * skipped / len(entries), 1),
            "ranging_share": round(100.0 * ranging / len(entries), 1),
            "all_profit": round(sum(total), 2), "change": round(sum(change), 2),
            "first_half": round(change[0], 2), "second_half": round(change[1], 2),
            "with_trend_avg": round(with_pnl / with_trend, 2) if with_trend else None,
            "against_avg": round(against_pnl / skipped, 2) if skipped else None,
        })
    rows.sort(key=lambda r: (-min(r["first_half"], r["second_half"]), -r["change"]))
    for number, row in enumerate(rows, start=1):
        row["rank"] = number
        row["helps_both_halves"] = row["first_half"] > 0 and row["second_half"] > 0
    return rows

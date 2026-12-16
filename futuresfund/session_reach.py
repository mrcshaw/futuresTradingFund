"""How far an average session moves, in dollars on one contract: the largest take profit research tries.

The owner (2026-12-14): a $39,000 take profit on SI "is not going to happen in the average session", and it
leaves the trade open until the session ends. The desk wants trades that finish inside the session. So a take
profit is never larger than the median distance from a trading day's high to its low over the last year
(TRADING_DAYS days), on the chart's own bars and point value. A trading day runs from 18:00 to 16:00 New York,
the hours the desk may hold a trade.

The reach is worked out once a day for each chart and kept in ~/.futuresfund/session_reach.json, so the
research workers do not each read a year of bars.
"""

from __future__ import annotations

import json
import os
import statistics
import threading
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
TRADING_DAYS = 252
# Fewer days than this and the median says little: no cap.
MIN_DAYS = 20
STEP = 50.0

_LOCK = threading.Lock()
_MEMORY: dict[tuple[str, str], float | None] = {}


def _store() -> Path:
    return Path.home() / ".futuresfund" / "session_reach.json"


def _today() -> str:
    return datetime.now(NY).strftime("%Y-%m-%d")


def _root(root: str | None) -> str:
    name = str(root or "").upper().strip()
    if name.endswith("1!"):
        name = name[:-2]
    name = name.split(":")[-1]
    try:
        from futuresfund.contracts import root_of

        return root_of(name)
    except (ValueError, ImportError):
        return name


def measure(rows: list[dict], point: float) -> float | None:
    """Median trading-day high-to-low range in dollars, rounded down to $50. Rows are {t, h, l} with t in epoch seconds."""
    days: dict = {}
    for row in rows or ():
        try:
            stamp = float(row["t"])
            high, low = float(row["h"]), float(row["l"])
        except (KeyError, TypeError, ValueError):
            continue
        moment = datetime.fromtimestamp(stamp if stamp < 1e11 else stamp / 1000, NY)
        # 18:00 starts the next trading day; 16:00 to 18:00 the desk is flat and the market mostly closed.
        if 16 <= moment.hour < 18:
            continue
        day = (moment + timedelta(hours=6)).date()
        span = days.get(day)
        if span is None:
            days[day] = [high, low]
        else:
            span[0] = max(span[0], high)
            span[1] = min(span[1], low)
    recent = sorted(days)[-TRADING_DAYS:]
    if len(recent) < MIN_DAYS or point <= 0:
        return None
    median = statistics.median((days[day][0] - days[day][1]) * point for day in recent)
    rounded = (median // STEP) * STEP
    return float(rounded) if rounded > 0 else None


def _compute(root: str) -> float | None:
    from futuresfund.research_bars import research_series
    from futuresfund.risk_style import point_value

    try:
        rows = research_series(root, "1h")
    except Exception:  # noqa: BLE001 - no bars means no cap, never a failed search
        return None
    return measure(rows, point_value(root))


def session_reach(root: str | None) -> float | None:
    """The take profit cap for this chart in dollars on one contract, or None when the chart has too few bars."""
    name = _root(root)
    if not name:
        return None
    key = (name, _today())
    with _LOCK:
        if key in _MEMORY:
            return _MEMORY[key]
    path = _store()
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    row = saved.get(name) if isinstance(saved, dict) else None
    if isinstance(row, dict) and row.get("day") == key[1]:
        value = row.get("dollars")
        value = float(value) if isinstance(value, (int, float)) else None
    else:
        value = _compute(name)
        if not isinstance(saved, dict):
            saved = {}
        saved[name] = {"day": key[1], "dollars": value}
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_name(f"session_reach.{os.getpid()}.tmp")
            temp.write_text(json.dumps(saved, indent=1, sort_keys=True), encoding="utf-8")
            temp.replace(path)
        except OSError:
            pass
    with _LOCK:
        _MEMORY[key] = value
    return value

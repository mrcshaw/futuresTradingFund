"""Acceptance on the older years (owner, 2026-12-24): a strategy is filed only when it also made money on years research never tuned on.

Research chooses a script's settings on the newest year (research_bars.RESEARCH_DAYS). Of 174 filed strategies, 91 percent
made money on that year and about half did on any year before it. So a run that passes everything else runs once more, with the
same settings, on the three older periods (research_bars.full_periods). It must make money on at least `older_up` of them
(the "Made money in the older years" box on the strategy library page).

A period counts only with MIN_DAYS trading days of bars, and a run on it only with MIN_TRADES trades. A chart whose history
is too short for `older_up` periods cannot pass: nothing there can show that a result was not luck.

Every look at the older years uses them up a little: a search that may look again and again tunes on them as well. So a
script gets LOOKS_MAX sets of settings a chart, kept in researchNotes/older_years.json, and a script that has used them is
not studied on that chart again. The results go to that file and to a filed row, never to a researcher.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from futuresfund.safe_write import write_text

LOOKS_MAX = 3
MIN_DAYS = 120
MIN_TRADES = 20
_LOCK = threading.Lock()
_ET = ZoneInfo("America/New_York")
_SEEN: dict[str, tuple] = {}


def path() -> Path:
    from futuresfund import library

    return library._NOTES / "older_years.json"


def _load() -> dict:
    """The looks taken so far, {"file|ROOT|chart": [look, ...]}. A damaged file raises: it must not read as no looks taken."""
    target = path()
    try:
        stat = target.stat()
    except FileNotFoundError:
        return {}
    stamp = (stat.st_mtime_ns, stat.st_size)
    kept = _SEEN.get(str(target))
    if kept is None or kept[0] != stamp:
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{target.name} is not a list of looks.")
        kept = _SEEN[str(target)] = (stamp, data)
    return kept[1]


def _key(name: str, root: str, timeframe: str) -> str:
    return f"{name}|{str(root or '').upper()}|{timeframe}"


def needed(limits: dict | None = None) -> int:
    """How many older periods must make money; 0 with the box off."""
    if limits is None:
        from futuresfund.book import strategy_acceptance

        limits = strategy_acceptance()
    return int(limits.get("older_up") or 0) if limits.get("use_older") else 0


def spent(name: str, root: str | None, timeframe: str) -> bool:
    """True when this script has used its looks on this chart, so nothing more of it can be filed there."""
    if not root:
        return False
    try:
        return len(_load().get(_key(name, root, timeframe)) or []) >= LOOKS_MAX and needed() > 0
    except (OSError, ValueError):
        return False


def _record(key: str, look: dict) -> None:
    with _LOCK:
        data = {name: list(looks) for name, looks in _load().items()}
        data.setdefault(key, []).append(look)
        target = path()
        target.parent.mkdir(parents=True, exist_ok=True)
        write_text(target, json.dumps(data, indent=1, default=str), swap_only=True)


def _days(bars: list[dict]) -> int:
    """Trading days with a bar. A trading day starts at 18:00 New York, 23:00 UTC in winter; the hour does not change the count."""
    return len({(int(bar["t"]) - 23 * 3600) // 86400 for bar in bars})


def periods_of(root: str, timeframe: str) -> list[tuple[str, int, int, list[dict]]]:
    """The older periods with enough history to count, as (name, start, end, bars)."""
    from futuresfund.full_data_test import _slice
    from futuresfund.research_bars import full_periods, full_series

    series = full_series(root, timeframe, include_live=True, until_hole=True)
    cut = [(name, start, end, _slice(series, start, end)) for name, start, end in full_periods(root, timeframe, rows=series)]
    return [item for item in cut if _days(item[3]) >= MIN_DAYS]


_FILEABLE: dict[tuple, tuple[float, bool]] = {}
FILEABLE_SECONDS = 6 * 3600


def can_file(root: str, timeframe: str) -> bool:
    """Whether this chart has the older history the acceptance asks for, so a strategy on it could be filed at all. Kept
    six hours: reading a chart's whole history takes seconds and it grows by a day a day. True with the box off."""
    want = needed()
    if want <= 0:
        return True
    key = (str(root).upper(), str(timeframe), want)
    kept = _FILEABLE.get(key)
    if kept is None or time.monotonic() - kept[0] > FILEABLE_SECONDS:
        try:
            found = len(periods_of(root, timeframe)) >= want
        except Exception:   # an instrument whose bars cannot be read cannot be filed today; it is asked again later
            found = False
        kept = _FILEABLE[key] = (time.monotonic(), found)
    return kept[1]


def checker(execute, name: str, root: str, timeframe: str):
    """The older-years check for one study: check(row) -> {"passed", "text", "periods", "up"}, or None for an executor without a chart.

    The run goes through the study's own execute, so it has the same script text, inputs, side and session as the year's.
    """
    holder = getattr(execute, "source", None)
    if not isinstance(holder, dict):
        return None
    key = _key(name, root, timeframe)

    def check(row: dict) -> dict:
        want = needed()
        if want <= 0:
            return {"passed": True, "text": "", "periods": None, "up": None}
        params = dict(row.get("params") or {})
        text = json.dumps([holder.get("text"), params], sort_keys=True, default=str)
        settings = hashlib.sha1(text.encode()).hexdigest()[:16]
        try:
            looks = _load().get(key) or []
        except (OSError, ValueError):
            return _no("The record of the older-years looks could not be read, so nothing is filed until it can be.")
        look = next((item for item in looks if item.get("settings") == settings), None)
        if look is None:
            if len(looks) >= LOOKS_MAX:
                return _no(f"This script has used its {LOOKS_MAX} looks at the older years on this chart, so it is not filed.")
            periods = periods_of(root, timeframe)
            if len(periods) < want:
                return _no(f"The {root} chart has {len(periods)} older {'period' if len(periods) == 1 else 'periods'} with enough "
                           f"history and the acceptance asks for {want}, so no {root} strategy can be filed yet.")
            measured = _measure(execute, holder, params, periods)
            if measured is None:
                return _no("The older-years test was stopped before it finished. It runs again on the next pass.")
            look = {"settings": settings, "at": datetime.now(_ET).strftime("%Y-%m-%d %H:%M"), "params": params,
                    "up": sum(1 for item in measured.values() if item["passed"]), "periods": measured}
            _record(key, look)
        up, periods = int(look["up"]), look["periods"]
        passed = up >= want
        return {"passed": passed, "periods": periods, "up": up,
                "text": f"It made money in {up} of {len(periods)} older periods that research never tuned on; the acceptance asks for {want}."}

    return check


def _no(text: str) -> dict:
    return {"passed": False, "text": text, "periods": None, "up": None}


def _measure(execute, holder: dict, params: dict, periods: list) -> dict | None:
    """The settings on each older period, cold from its first bar. None when the desk stopped the run."""
    from futuresfund.full_data_test import _et

    found = {}
    saved = {name: holder.get(name) for name in ("bars", "full", "sessions")}
    try:
        for name, start, end, bars in periods:
            holder.update(bars=bars, full=True, sessions=None)
            row = dict(execute(params) or {})
            if row.get("stopped"):
                return None
            full = (row.get("full_size") or {}) if row.get("trades_on") else {}
            profit = full.get("net_profit", row.get("net_profit"))
            ran = not row.get("error") and not row.get("fatal") and not row.get("blocked") and profit is not None
            trades = int(row.get("trades") or 0)
            found[name] = {
                "from": _et(start), "to": _et(end), "trades": trades, "win_rate": row.get("win_rate"),
                "net_profit": profit, "max_drawdown": full.get("max_drawdown", row.get("max_drawdown")),
                "profit_ratio": row.get("profit_ratio"),
                "passed": bool(ran and trades >= MIN_TRADES and float(profit) > 0),
            }
            if not ran:
                found[name]["note"] = str(row.get("error") or row.get("note") or "The run did not finish.")[:300]
    finally:
        holder.update(saved)
    return found

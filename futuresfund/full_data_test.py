"""The owner's full-data test: the Not tested rows run on the quarantined years (owner, 2026-12-17; plan Phase B.2).

Research never sees a bar older than research_bars.RESEARCH_DAYS before a chart's newest bar. The older bars stay
on disk and this module is the one research-side reader of them: the owner presses "Test on the full data set" on
the library page, and each chosen row on the Not tested list runs, with its exact filed values
(library.library_script), on the three quarantined periods (research_bars.full_periods): the year before research's
year, the year before that, and the older years back to the first bar on disk. Each period runs cold from its first
bar, with no warm-up, the way the desk's weeks do (execute_script with full=True), and is judged with
objective.acceptance_misses as a year is, with no pro-rating: the older years are held to the year's trade count,
the conservative side. A row that passes every period moves to the library shelf with full_dataset True
(library.record_full_test), the filing year's figures staying its headline with the periods beside them; a row that
fails stays on the list with its periods, so the owner sees how close it came. No researcher, engine or scheduler
starts this; only the owner's button does.

The rows run on engine slot 3's pool worker like library.recheck_recent, one at a time, behind a lock; a 2-minute
row is skipped with a reason. Progress and the last results are kept in researchNotes/full_data_test.json and
served by GET /api/library/full-test; POST /api/library/full-test with {"ids": [...]} starts a run in the
background (an empty list runs every row on the Not tested list).
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SLOT = 3                                   # the engine slot the library re-runs share (library.recheck_recent)
RESEARCH_CHARTS = ("5m", "15m", "1h")      # the charts the full data set is run on; a 2-minute chart is skipped
_NEW_YORK = ZoneInfo("America/New_York")
_RUN = threading.Lock()
_WRITE = threading.Lock()


def path() -> Path:
    """Where progress and the last results live: beside the library's own notes, so a test's notes folder holds it too."""
    from futuresfund import library

    return library._NOTES / "full_data_test.json"


def status() -> dict:
    """Progress and the last results for the page: {running, started_at, finished_at, total, done, current, results, error}."""
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    state = {"started_at": None, "finished_at": None, "total": 0, "done": 0, "current": None, "results": [], "error": None}
    state.update(data)
    state["running"] = _RUN.locked()
    return state


def start(ids: list | None = None) -> dict:
    """Start the test in the background for these ids (every Not tested row when empty). One run at a time."""
    if _RUN.locked():
        return {"started": False, "detail": "The full-data test is already running."}
    chosen = [str(item) for item in (ids or []) if str(item or "").strip()]
    threading.Thread(target=run, args=(chosen or None,), daemon=True, name="library-full-test").start()
    return {"started": True, "ids": len(chosen)}


def run(ids: list | None = None, cancel=None, slot: int = SLOT) -> dict:
    """Run the full-data test now for these ids (every Not tested row when None) and return the final state.

    Returns {"started": False, ...} when a run is already going; the rows run one at a time behind the lock.
    """
    if not _RUN.acquire(blocking=False):
        return {"started": False, "detail": "The full-data test is already running."}
    try:
        return _run(ids, cancel, slot)
    finally:
        _RUN.release()


def _run(ids: list | None, cancel, slot: int) -> dict:
    from futuresfund import library

    rows = library._load_untested()
    state = {
        "started": True,
        "running": True,
        "started_at": _now(),
        "finished_at": None,
        "total": 0,
        "done": 0,
        "current": None,
        "results": [],
        "error": None,
    }
    if rows is None:
        # A half-written or damaged untested_library.json: the page says so instead of a run of zero rows.
        state["error"] = "The Not tested list could not be read, so no row was run."
        state["running"] = False
        state["finished_at"] = _now()
        _save(state)
        return state
    wanted = {str(item) for item in ids} if ids else None
    chosen = [row for row in rows if row.get("kind") != "Added" and (wanted is None or str(row.get("id")) in wanted)]
    state["total"] = len(chosen)
    if wanted:
        for missing in sorted(wanted - {str(row.get("id")) for row in chosen}):
            state["results"].append({"id": missing, "verdict": "Not run", "filed": False, "periods": None,
                                     "reason": "The row is not on the Not tested list."})
    _save(state)
    limits = library._limits()
    frames: dict[tuple, list] = {}
    try:
        for row in chosen:
            if cancel is not None and cancel.is_set():
                state["error"] = "The run was stopped before every row was tested."
                break
            state["current"] = row.get("id")
            _save(state)
            try:
                result = _test_row(row, limits, cancel, slot, frames)
            except Exception as exc:  # noqa: BLE001 - one row's trouble is that row's result; the next row still runs
                result = {"id": str(row.get("id") or ""), "contract": str(row.get("contract") or ""),
                          "timeframe": str(row.get("timeframe") or ""), "title": row.get("title"), "verdict": "Not run",
                          "filed": False, "periods": None, "reason": f"The row could not be tested: {type(exc).__name__}: {exc}"}
            state["results"].append(result)
            state["done"] += 1
            state["current"] = None
            _save(state)
    except Exception as exc:  # noqa: BLE001 - the page shows what stopped the run; the desk keeps running
        state["error"] = f"The full-data test stopped: {exc}"
        state["current"] = None
    state["running"] = False
    state["finished_at"] = _now()
    _save(state)
    return state


def _test_row(row: dict, limits: dict | None, cancel, slot: int, frames: dict) -> dict:
    """One row on the three quarantined periods, written on the row and, when every period passed, moved to the shelf."""
    from futuresfund import library
    from futuresfund.research_bars import full_periods, full_series

    strategy_id = str(row.get("id") or "")
    contract = str(row.get("contract") or "")
    timeframe = str(row.get("timeframe") or "")
    result = {"id": strategy_id, "contract": contract, "timeframe": timeframe, "title": row.get("title"),
              "verdict": "Skipped", "filed": False, "periods": None, "reason": None}
    if timeframe not in RESEARCH_CHARTS:
        result["reason"] = (f"A {timeframe or 'blank'} chart is not one of the research charts (5m, 15m, 1h); "
                            "a 2-minute chart's full data set is too large to run here.")
        return result
    root = library._RESEARCH_ROOT.get(contract) or _root_of(contract)
    if not root:
        result["reason"] = f"{contract or 'The row'} names no chart folder the desk researches."
        return result
    script = library.library_script(strategy_id, contract)
    if not script or not script.get("pine"):
        result["reason"] = "The row's script could not be opened."
        return result
    key = (root, timeframe)
    if key not in frames:
        # The same newest bar as research sees (learn._load_frames reads until the first hole), so research's
        # year and the three periods tile the chart exactly; the periods all end before the alert tail.
        frames[key] = full_series(root, timeframe, include_live=True, until_hole=True)
    series = frames[key]
    periods = full_periods(root, timeframe, rows=series)
    if not periods:
        result["reason"] = f"The {root} {timeframe} chart has no bars."
        return result
    measured: dict = {}
    for name, start, end in periods:
        if cancel is not None and cancel.is_set():
            result["reason"] = "The run was stopped."
            return result
        label = f"Full data, {name}: {row.get('title') or strategy_id}"
        measured[name] = _run_period(script["pine"], _slice(series, start, end), timeframe, root, contract, row.get("params"),
                                     label, slot, cancel, limits, start, end)
    result["periods"] = measured
    failed = [name for name, item in measured.items() if not item.get("passed")]
    result["verdict"] = "Passed" if not failed else "Failed " + ", ".join(failed)
    filed = library.record_full_test(strategy_id, measured, contract)
    result["filed"] = bool(filed.get("filed"))
    result["reason"] = filed.get("detail")
    return result


def _run_period(pine: str, bars: list[dict], timeframe: str, root: str, contract: str, params: dict | None, label: str, slot: int,
                cancel, limits: dict | None, start: int, end: int) -> dict:
    """One period cold from its first bar, judged as a year: {from, to, trades, win_rate, net_profit, max_drawdown,
    profit_ratio, days, shape, holes, passed, misses} plus the bar count and a note when it could not run.

    The period is judged with the settings the filed script ran with (the row's params: the bracket rule reads the
    stop and the target from them, spec section 4) on the row's own contract; the engine's figures, its stop, the
    shape of its trades and the holes in its bars stay as measured. Only figures are copied from the engine's
    result, never its labels: execute_script marks a full=True run "five years", and that word on a row would make
    library.measured_on_one_year misread it. The dollars are the ones the library table shows: full-size when the
    trades were counted on a micro, as the recent check stores them.
    """
    item = {"from": _et(start), "to": _et(end), "bars": len(bars), "trades": 0, "win_rate": None, "net_profit": None,
            "max_drawdown": None, "profit_ratio": None, "shape": None, "holes": None, "passed": False, "misses": {}}
    if not bars:
        item["misses"] = {"error": None}
        item["note"] = "No bars in this period."
        return item
    from futuresfund.backtrader_engine import run_script
    from futuresfund.objective import acceptance_misses

    # full=True: the whole slice, cold from its first bar, with no warm-up (execute_script), and the worker pool
    # sends every bar of it instead of the last 260 sessions (engine_workers._payload).
    measured = run_script(pine, bars, timeframe, None, cancel, root, label, slot, full=True) or {}
    if (measured.get("error") or measured.get("fatal") or measured.get("blocked") or measured.get("stopped")
            or measured.get("net_profit") is None):
        item["misses"] = {"error": None}
        item["note"] = str(measured.get("error") or measured.get("note") or "The run did not finish.")
        return item
    judged = {**measured, "params": dict(params or {}), "instrument": root, "contract": contract, "timeframe": timeframe}
    misses = acceptance_misses(judged, limits=limits)
    full = (measured.get("full_size") or {}) if measured.get("trades_on") else {}
    item.update({
        "trades": measured.get("trades"),
        "win_rate": measured.get("win_rate"),
        "net_profit": full.get("net_profit", measured.get("net_profit")),
        "max_drawdown": full.get("max_drawdown", measured.get("max_drawdown")),
        "profit_ratio": measured.get("profit_ratio"),
        "days": measured.get("days"),
        "shape": measured.get("shape") if isinstance(measured.get("shape"), dict) else None,
        "holes": measured.get("holes"),
        "passed": not misses,
        "misses": misses,
    })
    return item


def _slice(series: list[dict], start: int, end: int) -> list[dict]:
    """The bars with start <= t < end, from a series oldest first."""
    from bisect import bisect_left

    first = bisect_left(series, int(start), key=lambda row: int(row["t"]))
    last = bisect_left(series, int(end), key=lambda row: int(row["t"]))
    return series[first:last]


def _root_of(contract: str) -> str | None:
    from futuresfund.contracts import root_of

    try:
        return root_of(contract) if contract else None
    except ValueError:
        return None


def _et(epoch: int) -> str:
    return datetime.fromtimestamp(int(epoch), timezone.utc).astimezone(_NEW_YORK).strftime("%Y-%m-%d %H:%M")


def _now() -> str:
    return datetime.now(_NEW_YORK).strftime("%Y-%m-%d %H:%M")


def _save(state: dict) -> None:
    target = path()
    with _WRITE:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(state, indent=1, default=str), encoding="utf-8")
        temp.replace(target)


# ===== The routes (server.py includes `router`) =====
try:
    from fastapi import APIRouter, Body
except ImportError:  # the desk always has FastAPI; run() still works without it
    router = None
else:
    router = APIRouter()

    @router.post("/api/library/full-test")
    def full_test_start(payload: dict | None = Body(default=None)) -> dict:
        """Start the owner's full-data test for the ids given (every Not tested row when the list is empty)."""
        ids = (payload or {}).get("ids") if isinstance(payload, dict) else None
        return start(list(ids) if isinstance(ids, list) else None)

    @router.get("/api/library/full-test")
    def full_test_status() -> dict:
        """Progress and the last results of the full-data test."""
        return status()

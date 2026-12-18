"""The weekly re-measure of the library on the newest year, and the re-search of a row that fell under the bar
(owner's one-shot 2-to-1 plan, 2026-12-18).

Every Saturday (REMEASURE_WEEKDAY at REMEASURE_AT New York, after the day's recent check) and on demand
(POST /api/library/remeasure) every shelf row and Not tested row is run once more with its exact values
(library.library_script, the script the recent check opens too) on the newest RESEARCH_DAYS of its chart
(research_bars.research_series, which is cut to that year) through backtrader_engine.run_script on engine slot 3
with sessions None: the year. The result is judged on today's acceptance bar (objective.acceptance_misses) and
stored in researchNotes/library_year_now.json as {id|contract: {checked_at, trades, win_rate, net_profit,
max_drawdown, profit_ratio, passed, misses}}; library._with_recent attaches it to the row as year_now for the page,
and GET /api/library/year-now serves the progress and the results.

The newest-year run is judged with the row's own settings (params), so the bracket and the second window's stop are
read as they were when the row was filed.

A row under the bar is re-opened only when it fell: its filed figures pass today's bar (objective.acceptance_misses
on the stored row is empty) and its newest-year figures do not. A row filed under an older bar never passed today's,
so it is marked under the bar and left where it is. At most REOPEN_WEEKLY_CAP rows are re-opened in one run, the
oldest filed first, so the front of the learning queue is never flooded. Re-opening copies the row's exact script
to learningStrategies as reopened_<slug>.txt with a note under researchNotes/reopened/ naming reopened_from (the old
row's id), and the copy goes first in the learning queue (researchNotes/queue_first.json), so the chart engines
search its inputs, values only, on the newest year. When that search files a passing row, library.record_untested
keeps the old row and files the new one beside it, and notifications.check_library emails both ids in one message.
One re-search per row: the note is the record, so a copy the engines parked in another folder, studied, or filed
from is not re-opened again.

Every run writes its stamp (started_at, finished_at and the counts) under RUN_KEY in the results file, measured rows
or not, so the Saturday loop sees the attempt and does not start the run again every minute when nothing was stored.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

RESULTS_NAME = "library_year_now.json"
REOPENED_NOTES = "reopened"
REMEASURE_WEEKDAY = 5     # Saturday: the week's bars are in and the desk is flat
REMEASURE_AT = (18, 0)    # New York; the daily recent check starts at 16:10 and this waits for it to finish
CATCH_UP_DAYS = 8         # at start, when the newest result is older than this, the run is made up
FIRST_WAIT_SECONDS = 180  # let the desk finish starting
# Every chart research_bars folds (research_bars._WIDTH), so a row filed on any of them gets its year-now entry;
# test_library_week pins the two sets equal.
CHARTS = {"1m", "2m", "3m", "5m", "15m", "30m", "1h"}
# The most rows re-opened in one run, the oldest filed first. A re-opened copy is studied on every instrument and
# chart before it is filed away, so a flood of them would hold the rest of the learning folder.
REOPEN_WEEKLY_CAP = 5
RUN_KEY = "_run"          # the run stamp's key in the results file; an id|contract key never starts with "_"
CACHE_SECONDS = 5         # the results file is stat'ed at most this often (the page reads it once per row)
NY = ZoneInfo("America/New_York")
_RUN = threading.Lock()
_STATE: dict = {"running": False, "done": 0, "total": 0, "under_bar": 0, "reopened": [], "started_at": "", "finished_at": "", "error": ""}
_BOARD: dict = {"board": None}
_CACHE: dict = {"checked": 0.0, "stamp": None, "data": {}}
_CACHE_LOCK = threading.Lock()


def slot() -> int:
    """Engine 4's slot, shared with the recent check and the draft development."""
    from futuresfund.roster import CREATION_ENGINE_ID

    return CREATION_ENGINE_ID - 1


def path() -> Path:
    from futuresfund import library

    return Path(library._NOTES) / RESULTS_NAME


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _load() -> dict:
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def year_results() -> dict:
    """{id|contract: {checked_at, trades, win_rate, net_profit, max_drawdown, profit_ratio, passed, misses}}; empty before
    the first run. The run stamp (RUN_KEY) is left out: last_run has it."""
    return {key: value for key, value in _stored().items() if not str(key).startswith("_")}


def last_run() -> dict:
    """The newest run's stamp {started_at, finished_at, rows, measured, under_bar, fell, reopened}; empty before the
    first run. Written at the start of a run and again at its end, measured rows or not."""
    found = _stored().get(RUN_KEY)
    return dict(found) if isinstance(found, dict) else {}


def _stored() -> dict:
    """The results file as stored. Read again only when the file changed, checked at most every CACHE_SECONDS."""
    with _CACHE_LOCK:
        now = time.monotonic()
        if _CACHE["stamp"] is not None and now - _CACHE["checked"] < CACHE_SECONDS:
            return dict(_CACHE["data"])
        file = path()
        try:
            stamp = (str(file), file.stat().st_mtime_ns)
        except OSError:
            stamp = (str(file), None)
        _CACHE["checked"] = now
        if stamp != _CACHE["stamp"]:
            _CACHE["stamp"] = stamp
            _CACHE["data"] = _load() if stamp[1] is not None else {}
        return dict(_CACHE["data"])


def _save(results: dict) -> None:
    file = path()
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_suffix(".tmp")
    temp.write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")
    temp.replace(file)
    with _CACHE_LOCK:
        _CACHE["stamp"] = None


def root_of(contract: str) -> str | None:
    """The research root of a library contract: library._RESEARCH_ROOT, then contracts.root_of; None when unknown."""
    from futuresfund import library

    name = str(contract or "").strip()
    root = library._RESEARCH_ROOT.get(name)
    if root or not name:
        return root
    try:
        from futuresfund.contracts import root_of as contract_root

        return contract_root(name)
    except ValueError:
        return None


def library_rows() -> list[dict]:
    """Every shelf row and Not tested row, once each by id and contract."""
    from futuresfund import library

    rows, seen = [], set()
    for row in list(library._rows()) + list(library._untested_rows()):
        key = f"{row.get('id')}|{row.get('contract')}"
        if row.get("id") and key not in seen:
            seen.add(key)
            rows.append(row)
    return rows


# --------------------------------------------------------------------------- the measure

def measure_row(row: dict, bars: list, cancel=None, engine_slot: int | None = None) -> dict | None:
    """Run one row's exact script on the newest year of these bars and judge it on today's acceptance bar.

    None when the row has no script to open or the run did not finish. The dollars are the ones the library
    table shows: full-size when the trades were counted on a micro (as the recent check does).
    """
    from futuresfund import library
    from futuresfund.backtrader_engine import run_script
    from futuresfund.objective import acceptance_misses

    contract = str(row.get("contract") or "")
    root = root_of(contract)
    timeframe = str(row.get("timeframe") or "")
    if not root or timeframe not in CHARTS:
        return None
    script = library.library_script(str(row.get("id") or ""), contract)
    if not script or not script.get("pine"):
        return None
    measured = run_script(script["pine"], bars, timeframe, None, cancel, root, f"Year now {row.get('title')}",
                          slot() if engine_slot is None else engine_slot, sessions=None) or {}
    if measured.get("error") or measured.get("fatal") or measured.get("blocked") or measured.get("stopped") or measured.get("net_profit") is None:
        return None
    # Judged with the row's own settings: the bracket (bracket_ratio) and a second window's stop (largest_stop) are
    # read from params, so the newest year is held to the same rules as the filing was.
    params = dict(row.get("params")) if isinstance(row.get("params"), dict) else {}
    judged = {**measured, "params": params, "instrument": root, "contract": contract, "timeframe": timeframe}
    misses = acceptance_misses(judged) or {}
    full = (measured.get("full_size") or {}) if measured.get("trades_on") else {}
    return {
        "checked_at": _now(),
        "trades": measured.get("trades"),
        "win_rate": measured.get("win_rate"),
        "net_profit": full.get("net_profit", measured.get("net_profit")),
        "max_drawdown": full.get("max_drawdown", measured.get("max_drawdown")),
        "profit_ratio": measured.get("profit_ratio"),
        "profit_factor": measured.get("profit_factor"),
        "tested_from": measured.get("tested_from"),
        "tested_through": measured.get("tested_through"),
        "passed": not misses,
        "misses": dict(misses),
    }


def progress() -> dict:
    return {key: (list(value) if isinstance(value, list) else value) for key, value in _STATE.items()}


def remeasure_all(cancel=None, rows: list[dict] | None = None, board=None) -> dict:
    """Every shelf and Not tested row with its exact values on the newest year, one row at a time on engine slot 3,
    stored as it goes; then the rows that fell (filed figures pass today's bar, newest-year figures do not) are
    re-opened, the oldest filed first, at most REOPEN_WEEKLY_CAP of them.

    The run's stamp (RUN_KEY: started_at, then finished_at and the counts) is stored whether or not a row was
    measured, so the week's loop sees the attempt. The board hears of a run only when it measured something.
    Returns {"running": True} when a run is already going; otherwise the counts: rows, measured, under_bar, fell,
    reopened.
    """
    from futuresfund.research_bars import research_series

    if not _RUN.acquire(blocking=False):
        return {"running": True, **progress()}
    try:
        started = _now()
        _STATE.update({"running": True, "done": 0, "under_bar": 0, "reopened": [], "started_at": started, "finished_at": "", "error": ""})
        listed = library_rows() if rows is None else list(rows)
        _STATE["total"] = len(listed)
        results = _load()
        results[RUN_KEY] = {"started_at": started, "finished_at": "", "rows": len(listed), "measured": 0, "under_bar": 0, "fell": 0, "reopened": []}
        _save(results)
        frames: dict[tuple, list] = {}
        under: list[tuple[dict, dict]] = []
        measured = 0
        for row in listed:
            if cancel is not None and cancel.is_set():
                break
            root = root_of(str(row.get("contract") or ""))
            timeframe = str(row.get("timeframe") or "")
            if not root or timeframe not in CHARTS:
                _STATE["done"] += 1
                continue
            if (root, timeframe) not in frames:
                frames[(root, timeframe)] = research_series(root, timeframe, until_hole=True)
            try:
                entry = measure_row(row, frames[(root, timeframe)], cancel)
            except Exception as exc:  # one row's fault does not end the week's run
                traceback.print_exc()
                entry = None
                _STATE["error"] = f"{row.get('id')}: {exc}"
            _STATE["done"] += 1
            if entry is None:
                continue
            measured += 1
            results[f"{row.get('id')}|{row.get('contract')}"] = entry
            _save(results)
            if entry.get("passed") is False:
                _STATE["under_bar"] += 1
                under.append((row, entry))
        # The re-search is for a row that fell: it passes today's bar as filed and fails it on the newest year. A row
        # filed under an older bar is marked under the bar and left where it is. The oldest filed goes first, and the
        # cap keeps the front of the learning queue open for the rest of the learning folder.
        fell = sorted((pair for pair in under if filed_passes(pair[0])), key=lambda pair: str(pair[0].get("added_at") or ""))
        reopened = []
        for row, entry in fell:
            if len(reopened) >= REOPEN_WEEKLY_CAP:
                break
            try:
                name = reopen(row, entry)
            except Exception as exc:  # the copy is tried again next week
                traceback.print_exc()
                _STATE["error"] = f"{row.get('id')}: {exc}"
                name = None
            if name:
                reopened.append(name)
        _STATE["reopened"] = reopened
        _STATE["finished_at"] = _now()
        counts = {"rows": len(listed), "measured": measured, "under_bar": len(under), "fell": len(fell), "reopened": reopened}
        results[RUN_KEY] = {"started_at": started, "finished_at": _STATE["finished_at"], **{key: (list(value) if isinstance(value, list) else value) for key, value in counts.items()}}
        _save(results)
        if board is not None and measured:
            try:
                board.post(
                    "Systems Administrator",
                    f"The library was measured again on the newest year with exact values: {measured} of {len(listed)} rows ran, "
                    f"{len(under)} under the bar, {len(fell)} of them fell (passed the bar when filed), "
                    f"{len(reopened)} re-opened for a values-only search"
                    + (f" ({', '.join(reopened)})" if reopened else "")
                    + (f"; {len(fell) - len(reopened)} not re-opened this run (already queued, or past the cap of {REOPEN_WEEKLY_CAP} a run)"
                       if len(fell) > len(reopened) else "")
                    + ". The Year now column has each one.",
                    kind="report",
                    channel="Systems Administrator",
                )
            except Exception:
                traceback.print_exc()
        return counts
    finally:
        _STATE["running"] = False
        _RUN.release()


# --------------------------------------------------------------------------- the re-opened search

def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text or "")).strip("_")[:60] or "script"


def reopen_name(row: dict) -> str:
    """reopened_<slug>.txt: the strategy's name and the old row's hash, so one old row has one copy."""
    tail = str(row.get("id") or "").rsplit("-", 1)[-1]
    return f"reopened_{_slug(row.get('script') or row.get('title') or row.get('id'))}_{tail}.txt"


def reopened_note_path(file_name: str) -> Path:
    from futuresfund import library

    return Path(library._NOTES) / REOPENED_NOTES / f"{Path(str(file_name or '')).stem}.json"


def reopened_from(file_name: str) -> str:
    """The old row's id a learning script was copied from, from its note; blank for any other script."""
    stem = Path(str(file_name or "")).stem
    if not stem.startswith("reopened_"):
        return ""
    try:
        data = json.loads(reopened_note_path(stem).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(data.get("reopened_from") or "") if isinstance(data, dict) else ""


def filed_passes(row: dict) -> bool:
    """Whether the row's filed figures pass today's bar: objective.acceptance_misses on the stored row is empty.

    The weekly run re-opens only a row that passes here and fails on the newest year: it fell. A row filed under an
    older bar never passed today's, so it is marked under the bar and left where it is. A judgement that fails is
    read as not passing, so a broken row is never copied into the learning queue.
    """
    from futuresfund.objective import acceptance_misses

    try:
        return not acceptance_misses(row)
    except Exception:
        traceback.print_exc()
        return False


def already_queued(row: dict) -> bool:
    """The row was re-opened once already. Its note is the record (reopen writes it before the copy), so a copy the
    engines parked in another folder still counts; a copy waiting or studied, or a row filed from it, counts too."""
    from futuresfund import learn, library

    name = reopen_name(row)
    if reopened_note_path(name).exists():
        return True
    if (Path(learn.LEARNING) / name).exists() or (Path(learn.LEARNED) / name).exists():
        return True
    old = str(row.get("id") or "")
    stored = list(library._load_untested() or []) + list(library._load_index_rows())
    return any(str(item.get("reopened_from") or "") == old for item in stored)


def _queue_first(name: str) -> None:
    """Put the copy first in the learning queue (researchNotes/queue_first.json, read by learn._pine_files)."""
    from futuresfund import learn

    file = Path(learn.NOTES) / "queue_first.json"
    try:
        names = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        names = []
    names = [str(item) for item in names if str(item) != name] if isinstance(names, list) else []
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_suffix(".tmp")
    temp.write_text(json.dumps([name] + names, indent=1), encoding="utf-8")
    temp.replace(file)


def reopen(row: dict, year_entry: dict | None = None) -> str | None:
    """Copy the row's exact script to learningStrategies as reopened_<slug>.txt, write its note (reopened_from) and put
    it first in the learning queue. The copy's name, or None when the row is already queued or has no script."""
    from futuresfund import learn, library

    if not row.get("id") or already_queued(row):
        return None
    script = library.library_script(str(row.get("id")), str(row.get("contract") or "") or None)
    if not script or not script.get("pine"):
        return None
    name = reopen_name(row)
    note = reopened_note_path(name)
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(json.dumps({
        "reopened_from": row.get("id"),
        "contract": row.get("contract"),
        "timeframe": row.get("timeframe"),
        "title": row.get("title"),
        "script": row.get("script"),
        "file": row.get("file"),
        "params": row.get("params") if isinstance(row.get("params"), dict) else {},
        "copied_at": _now(),
        "year_now": dict(year_entry or {}),
    }, indent=1, default=str), encoding="utf-8")
    try:
        folder = Path(learn.LEARNING)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(script["pine"], encoding="utf-8")
        _queue_first(name)
    except Exception:
        # No copy was made, so the note must not say the row was re-opened: next week tries again.
        note.unlink(missing_ok=True)
        raise
    return name


# --------------------------------------------------------------------------- the week

def newest_check() -> str:
    """The newest stamp over the stored results and the last run's start and end; blank before the first run.
    A run that stored no result still counts, so the week's loop does not start it again every minute."""
    stamps = [str(item.get("checked_at") or "") for item in year_results().values() if isinstance(item, dict)]
    run = last_run()
    stamps.extend(str(run.get(key) or "") for key in ("started_at", "finished_at"))
    stamps = [stamp for stamp in stamps if stamp]
    return max(stamps) if stamps else ""


def due(now: datetime, newest: str, catch_up: bool = False) -> bool:
    """Saturday at or after REMEASURE_AT New York, once: not again when a result or the run stamp (newest_check)
    already carries today's date. With catch_up (the first look after a start), also when the newest is older than
    CATCH_UP_DAYS days."""
    today = now.strftime("%Y-%m-%d")
    if newest[:10] >= today:
        return False
    if now.weekday() == REMEASURE_WEEKDAY and (now.hour, now.minute) >= REMEASURE_AT:
        return True
    if catch_up:
        if not newest:
            return True
        try:
            age = (now.replace(tzinfo=None) - datetime.strptime(newest[:16], "%Y-%m-%d %H:%M")).days
        except ValueError:
            return True
        return age >= CATCH_UP_DAYS
    return False


def _recent_check_running() -> bool:
    """Whether the desk's daily recent check (server._run_recent_check) holds its lock; read without importing the server."""
    module = sys.modules.get("futuresfund.server")
    lock = getattr(module, "_RECENT_RUN", None)
    try:
        return bool(lock is not None and lock.locked())
    except Exception:
        return False


def _run(board=None) -> dict:
    try:
        return remeasure_all(board=board)
    except Exception as exc:  # the board reports it; next week tries again
        traceback.print_exc()
        _STATE["error"] = str(exc)
        if board is not None:
            try:
                board.post("Systems Administrator", f"The weekly library re-measure stopped: {exc}", kind="error", channel="Systems Administrator")
            except Exception:
                pass
        return {"error": str(exc)}


def supervise(board=None) -> threading.Thread:
    """Run the week's re-measure every Saturday after the day's recent check, and make up a run missed for over a week."""
    _BOARD["board"] = board

    def loop() -> None:
        time.sleep(FIRST_WAIT_SECONDS)
        first = True
        while True:
            try:
                if due(datetime.now(NY), newest_check(), catch_up=first):
                    while _recent_check_running():
                        time.sleep(300)
                    _run(board)
            except Exception:
                traceback.print_exc()
            first = False
            time.sleep(60)

    thread = threading.Thread(target=loop, daemon=True, name="library-year-now")
    thread.start()
    return thread


try:
    from fastapi import APIRouter

    router = APIRouter()

    @router.post("/api/library/remeasure")
    def remeasure_now():
        """Start the newest-year re-measure of every library row now; the board reports when it is done."""
        if _RUN.locked():
            return {"started": False, "detail": "The re-measure is already running.", **progress()}
        threading.Thread(target=_run, args=(_BOARD["board"],), daemon=True, name="library-year-now-now").start()
        return {"started": True, **progress()}

    @router.get("/api/library/year-now")
    def year_now_view():
        """The run's progress, every stored result keyed id|contract, and the last run's stamp (last_run)."""
        return {**progress(), "results": year_results(), "last_run": last_run()}
except ImportError:  # the desk always has FastAPI; a bare test environment may not
    router = None

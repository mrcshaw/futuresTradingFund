"""One email when the learning folder runs out of scripts to research (owner, 2026-11-19).

The folder has run out when no script in learningStrategies still has a chart to run on any
timeframe. The email goes once. When scripts are added and a chart is open again, the next
time the folder runs out sends a new one. The sent mark is kept on disk, so a desk restart
does not send it again.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone

from futuresfund.mailer import MAIL_DIR
from futuresfund.safe_write import write_text

STATE = MAIL_DIR / "learning_empty.json"
SUBJECT = "Research needs more scripts"
CHECK_EVERY = 60.0  # seconds between checks across every engine

_lock = threading.Lock()
_last = {"at": 0.0}


def out_of_scripts(rows) -> bool:
    """True when the counts show no learning script still open on any timeframe."""
    rows = [row for row in (rows or []) if isinstance(row, dict)]
    return bool(rows) and all(int(row.get("learning_open") or 0) == 0 for row in rows)


def _sent() -> dict | None:
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _mark(data: dict | None) -> None:
    try:
        if data is None:
            STATE.unlink(missing_ok=True)
        else:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            write_text(STATE, json.dumps(data, indent=1))
    except OSError:
        pass


_compile_cache: dict = {"mark": None, "stuck": []}


def stuck_scripts() -> list[tuple[str, str]]:
    """(name, reason) for each learning script that still has a chart to run but does not compile on the desk, when
    every such script is stuck; empty when one can run (owner, 2026-11-20: the engines sat idle for hours while the
    only open scripts failed the compile and no email went out). Kept until the folder changes."""
    from futuresfund import learn as L
    from futuresfund.pine_runtime import compile_pine
    from futuresfund.roster import CHART_DESKS

    files = L._pine_files(L.LEARNING, False)
    mark = tuple(sorted((path.name, path.stat().st_mtime) for path in files))
    if _compile_cache["mark"] == mark:
        return list(_compile_cache["stuck"])
    charts = [(root, desk["timeframe"]) for desk in CHART_DESKS for root in L.research_instruments()]
    views = L._folder_views(L.LEARNING)
    stuck, runnable = [], False
    for path in files:
        if not any(L._needs(path, timeframe, views, root) for root, timeframe in charts):
            continue
        try:
            compile_pine(path.read_text(encoding="utf-8", errors="replace"))
            runnable = True
            break
        except Exception as error:
            stuck.append((path.name, str(error)[:200]))
    found = [] if runnable else stuck
    _compile_cache.update(mark=mark, stuck=found)
    return list(found)


def body_for(rows, stuck=None) -> str:
    lines = [
        "The learning folder has run out of scripts to research.",
        "",
        "Every script in learningStrategies has run on every chart, so the engines have nothing new to study.",
        "Add more scripts to the learningStrategies folder. Research picks them up on its own; no restart is needed.",
        "",
    ]
    if stuck:
        lines[2] = ("Every script left in learningStrategies does not compile on the desk, so the engines have nothing "
                    "they can run. Fix these or add more scripts:")
        lines[3:3] = [f"- {name}: {reason}" for name, reason in stuck] + [""]
    for row in rows or []:
        if isinstance(row, dict):
            lines.append(
                f"{row.get('timeframe')} charts: {row.get('learning_done', 0)} of {row.get('learning_total', 0)} "
                "scripts have run."
            )
    return "\n".join(lines)


def check(board=None, rows=None, *, force: bool = False) -> dict | None:
    """Send the email when the folder has just run out. Returns the send result, or None when nothing was sent."""
    now = time.monotonic()
    with _lock:
        if not force and now - _last["at"] < CHECK_EVERY:
            return None
        _last["at"] = now
        if rows is None:
            from futuresfund.learn import chart_progress

            progress = chart_progress()
            if not progress.get("ready"):
                return None
            rows = progress.get("rows")
        stuck = []
        if not out_of_scripts(rows):
            try:
                stuck = stuck_scripts()
            except Exception:
                stuck = []
        if not out_of_scripts(rows) and not stuck:
            if _sent() is not None:
                _mark(None)  # scripts were added: the next time it runs out sends again
            return None
        if _sent() is not None:
            return None
        from futuresfund.mailer import send_report

        result = send_report(body_for(rows, stuck), SUBJECT)
        _mark({"time": datetime.now(timezone.utc).isoformat(), "sent": bool(result.get("sent")),
               "reason": result.get("reason") or ""})
    if board is not None:
        text = (
            "The learning folder has run out of scripts. Emailed the owner that more scripts are needed."
            if result.get("sent")
            else f"The learning folder has run out of scripts. The email was not sent: {result.get('reason')}"
        )
        try:
            board.post("Portfolio Manager", text, kind="report", channel="Portfolio Manager")
        except Exception:
            pass
    return result

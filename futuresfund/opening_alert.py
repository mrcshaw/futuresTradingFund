"""An email when an opening-range strategy wins 70% or more of its trades (owner, 2026-12-15: "when a strategy gets
over 70% in the opening range send an email, we really want 75 percent"), and when one reaches the opening
researcher's goal: the take profit at least twice the stop with half or more of the trades won (creation_focus.GOAL).

Every engine attempt the desk counts (learn.py, beside consistency_track.record) is offered here. One is mailed when
its script is an opening-range strategy (creation_focus.has_core, or the owner's own opening-range script), it took
at least MIN_TRADES trades, it made money, and it won WIN_ALERT% or more, or it is two to one or better and won
GOAL_WIN% or more. Each script on each chart is mailed once for each of the three, so a search that keeps finding the
same result does not fill the inbox.
"""

from __future__ import annotations

import json
import threading
import time
import traceback
from pathlib import Path

WIN_ALERT = 70.0
WIN_GOAL = 75.0
MIN_TRADES = 30

_LOCK = threading.Lock()


def state_path() -> Path:
    return Path(__file__).resolve().parent / "researchNotes" / "opening_alerts.json"


def _is_opening(file: str) -> bool:
    from futuresfund.creation_focus import EXAMPLE_FILE, has_core
    from futuresfund.strategy import pine_text

    if str(file or "").strip() == EXAMPLE_FILE:
        return True
    try:
        return has_core(pine_text(file) or "")
    except Exception:
        return False


def _number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def check(row: dict, *, file: str, root: str, timeframe: str, stage_days: int | None = None, send=None) -> str | None:
    """Mail this attempt when it is due. Returns "alert", "goal" or None. `send` stands in for the mailer in tests."""
    if not isinstance(row, dict) or row.get("error"):
        return None
    from futuresfund.creation_focus import GOAL_RATIO, GOAL_WIN

    win, trades, profit = _number(row.get("win_rate")), int(row.get("trades") or 0), _number(row.get("net_profit"))
    params = row.get("params") or {}
    stop, target = _number(params.get("stop_dollars")), _number(params.get("tp_dollars"))
    two_to_one = bool(stop and target and stop > 0 and target >= GOAL_RATIO * stop)
    if win is None or trades < MIN_TRADES or profit is None or profit <= 0:
        return None
    if win < WIN_ALERT and not (two_to_one and win >= GOAL_WIN):
        return None
    if not _is_opening(file):
        return None
    level = "goal" if win >= WIN_GOAL else "alert" if win >= WIN_ALERT else "two to one"
    key = f"{file}|{root}|{timeframe}"
    with _LOCK:
        path = state_path()
        try:
            sent = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, json.JSONDecodeError):
            sent = {}
        done = sent.get(key) or {}
        if done.get(level):
            return None
        sent[key] = {**done, level: time.strftime("%Y-%m-%d %H:%M:%S"), f"{level}_win": win}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(sent, indent=2), encoding="utf-8")
    span = f"the last {stage_days} days" if stage_days else "its test window"
    if level == "goal":
        head = "reached the 75% goal"
    elif level == "alert":
        head = "won over 70%"
    else:
        head = f"met the goal: {target / stop:.1f} to 1 with {win:.0f}% won"
    subject = f"Opening range: {file} {head} on {root} {timeframe}"
    body = (
        f"An opening-range strategy {head}.\n\n"
        f"Script: {file}\nChart: {root} {timeframe}\nWindow: {span}\n"
        f"Won {win:.1f}% of {trades} trades, net profit ${profit:,.0f}, drawdown ${_number(row.get('max_drawdown')) or 0:,.0f}, "
        f"profit factor {row.get('profit_factor')}.\n"
        f"Settings: {json.dumps(row.get('params') or {}, default=str)}\n\n"
        "This is the engine's backtest on the bars it searched; it is not yet checked on bars it did not see or on TradingView."
    )

    def deliver() -> None:
        try:
            if send is not None:
                send(body, subject)
            else:
                from futuresfund.mailer import send_report

                send_report(body, subject=subject)
        except Exception:
            traceback.print_exc()

    if send is not None:
        deliver()
    else:
        threading.Thread(target=deliver, daemon=True, name="opening-alert").start()
    return level

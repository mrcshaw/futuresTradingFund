"""An email when a window strategy wins 70% or more of its trades (owner, 2026-12-15: "when a strategy gets over 70%
in the opening range send an email, we really want 75 percent"), and when one reaches the creation team's goal
(creation_focus.GOAL, 2026-12-18): a 2-to-1 bracket, the stop inside the ceiling, the one-shot shape kept, and
GOAL_WIN percent or more of the trades won.

Every engine attempt the desk counts (learn.py, beside consistency_track.record) is offered here. One is mailed when
its script is of the developers' focus (creation_focus.is_focus_file: the window skeleton's names, or one of the
owner's own scripts), it took at least MIN_TRADES trades, it made money, and it won WIN_ALERT% or more, or it met the
goal. Each script on each chart is mailed once for each of the three levels, so a search that keeps finding the same
result does not fill the inbox.

It must also have made the window's profit (owner, 2026-12-19: "i shouldnt get emails unless the script also meets
the profit portion of the acceptance criteria"). Before this the only profit bar here was "above $0", so a CL
5-minute window that won 58.1% of 31 trades for $2,539 of profit was mailed. The bar is now window_profit: the
profit box on the strategy library page, pro-rated to the window's share of a year, read through the same
objective.stage_bars the checks and that page read. The box is $30,000 a year, so the 7, 30 and 90-day windows
need $577, $2,423 and $7,385, and the CL result is held. Only the profit comes from that page; the win rate, the
fewest trades and the bracket are set here and in creation_focus.
"""

from __future__ import annotations

import json
import threading
import time
import traceback
from pathlib import Path

from futuresfund.safe_write import write_text

WIN_ALERT = 70.0
WIN_GOAL = 75.0
MIN_TRADES = 30

_LOCK = threading.Lock()


def state_path() -> Path:
    return Path(__file__).resolve().parent / "researchNotes" / "opening_alerts.json"


def _is_focus(file: str) -> bool:
    from futuresfund.creation_focus import is_focus_file
    from futuresfund.strategy import pine_text

    name = str(file or "").strip()
    try:
        return is_focus_file(name, pine_text(name) or "")
    except Exception:
        return is_focus_file(name, "")


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def bracket_of(params: dict) -> tuple[float | None, float | None]:
    """(stop, target) in dollars from a run's settings: the template's stop_dollars with target_mult, or stop_dollars
    with tp_dollars for an older script. None for either that the settings do not name."""
    stop = _number(params.get("stop_dollars"))
    multiple = _number(params.get("target_mult"))
    target = _number(params.get("tp_dollars"))
    if stop is not None and multiple is not None:
        return stop, stop * multiple
    return stop, target


def shape_misses(row: dict) -> list[str]:
    """The one-shot shape rules this row breaks, read from row["shape"] (trade_shape.shape_of, judged as
    objective.shape_misses does). A row without a shape, filed before the change, breaks none."""
    shape = row.get("shape") if isinstance(row.get("shape"), dict) else None
    if not shape:
        return []
    try:
        from futuresfund.objective import PER_DAY_MAX, PER_WINDOW_MAX, WINDOWS_MAX
    except ImportError:
        WINDOWS_MAX, PER_WINDOW_MAX, PER_DAY_MAX = 2, 3, 4
    missed = []
    windows = shape.get("windows") if isinstance(shape.get("windows"), list) else []
    if len(windows) > WINDOWS_MAX or (shape.get("declared") and (_number(shape.get("outside_window")) or 0) > 0):
        missed.append("windows")
    if (_number(shape.get("max_per_window")) or 0) > PER_WINDOW_MAX:
        missed.append("per_window")
    if (_number(shape.get("max_per_day")) or 0) > PER_DAY_MAX:
        missed.append("per_day")
    if (_number(shape.get("retries_after_win")) or 0) > 0:
        missed.append("retry")
    return missed


def window_profit(row: dict | None = None, stage_days: int | None = None, limits: dict | None = None) -> float:
    """The profit this window must make before it is mailed: the strategy library page's profit box, pro-rated.

    It is the same figure acceptance uses and it is read the same way, through objective.stage_bars and
    _profit_bar: the box's figure times the window's share of a 260-session year, the micro box on a micro
    chart, and nothing at all when the box's own tick is off. Nothing else about the email comes from that
    page (owner, 2026-12-19: "it should be getting the criteria from this in the strategy library tab but
    only the profit target otherwise it is set else where"): the win rate, the fewest trades and the bracket
    stay where they were. With the owner's box at $30,000 a year the windows need $577, $2,423 and $7,385.
    """
    from futuresfund.objective import _profit_bar, stage_bars

    if limits is None:
        from futuresfund.book import strategy_acceptance

        limits = strategy_acceptance()
    bars = stage_bars(stage_days, limits)
    if not bars.get("use_profit"):
        return 0.0
    try:
        return max(0.0, float(_profit_bar(row or {}, bars, limits)))
    except (TypeError, ValueError):
        return 0.0


def meets_goal(row: dict, root: str) -> bool:
    """The creation team's goal, short of the win rate: a target at least GOAL_RATIO times the stop, both stops inside
    the ceiling for this chart, and the one-shot shape kept."""
    from futuresfund.creation_focus import GOAL_RATIO, stop_ceiling

    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    stop, target = bracket_of(params)
    if not stop or stop <= 0 or not target or target < GOAL_RATIO * stop - 1e-9:
        return False
    second = _number(params.get("w2_stop_dollars"))
    ceiling = stop_ceiling(root)
    if max(stop, second or 0) > ceiling + 1e-9:
        return False
    return not shape_misses(row)


def check(row: dict, *, file: str, root: str, timeframe: str, stage_days: int | None = None, send=None) -> str | None:
    """Mail this attempt when it is due. Returns "alert", "goal", "two to one" or None. `send` stands in for the mailer in tests."""
    if not isinstance(row, dict) or row.get("error"):
        return None
    from futuresfund.creation_focus import GOAL_WIN

    win, trades, profit = _number(row.get("win_rate")), int(row.get("trades") or 0), _number(row.get("net_profit"))
    if win is None or trades < MIN_TRADES or profit is None or profit <= 0:
        return None
    # The window's share of the acceptance profit box (owner, 2026-12-19). A result that wins its trades but
    # makes a fraction of the profit the desk asks of the window is not news, so it is not mailed.
    floor = window_profit(row, stage_days)
    if floor > 0 and profit < floor:
        return None
    goal_met = win >= GOAL_WIN and meets_goal(row, root)
    if win < WIN_ALERT and not goal_met:
        return None
    if not _is_focus(file):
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
        write_text(path, json.dumps(sent, indent=2))
    span = f"the last {stage_days} days" if stage_days else "its test window"
    stop, target = bracket_of(row.get("params") if isinstance(row.get("params"), dict) else {})
    if level == "goal":
        head = "reached the 75% goal"
    elif level == "alert":
        head = "won over 70%"
    else:
        head = f"met the goal: {target / stop:.1f} to 1 with {win:.0f}% won"
    subject = f"Window strategy: {file} {head} on {root} {timeframe}"
    body = (
        f"A window strategy {head}.\n\n"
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

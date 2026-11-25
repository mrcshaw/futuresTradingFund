"""Watch for the TradingView alerts going quiet (owner, 2026-11-10).

When no TradingView alert reaches the desk for 5 minutes while the market is open, the portfolio
manager emails the current alert address, so the alerts can be pointed at it and the candles keep
coming. One email for each quiet spell: the next alert ends the spell, and a later spell gets its
own email. A spell is counted in open-market minutes, so the daily halt, weekends, and the
Sunday open do not trip it until five open minutes have passed with nothing.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
SILENCE_MINUTES = 5
CHECK_SECONDS = 60
SAVE_SECONDS = 30
_STATE = Path.home() / ".futuresfund" / "alert_watch.json"

_lock = threading.Lock()
_last = 0.0
_saved = 0.0
_started = False


def note_alert(now: float | None = None) -> None:
    """A TradingView alert reached the desk. Saved at most every 30 seconds; the memory copy is exact."""
    global _last, _saved
    moment = time.time() if now is None else float(now)
    with _lock:
        _last = max(_last, moment)
        if moment - _saved < SAVE_SECONDS:
            return
        _saved = moment
        state = _load()
        state["last_alert"] = _last
        _save(state)


def last_alert() -> float:
    """When the newest alert arrived: this process, the saved time, or the newest stored alert candle."""
    with _lock:
        newest = max(_last, float(_load().get("last_alert") or 0.0))
    return max(newest, _newest_candle())


def _newest_candle() -> float:
    try:
        from futuresfund.config import LIVE_BARS_PATH

        rows = json.loads(LIVE_BARS_PATH.read_text(encoding="utf-8") or "[]")
    except (OSError, ValueError, ImportError):
        return 0.0
    newest = 0.0
    for row in rows[-200:] if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        stamp = row.get("t")
        try:
            value = float(stamp)
            value = value / 1000 if value > 10_000_000_000 else value
        except (TypeError, ValueError):
            try:
                value = datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
        newest = max(newest, value)
    return newest


def quiet(since: float, now: float | None = None) -> bool:
    """True when the market was open SILENCE_MINUTES minutes or more after since with no alert."""
    from futuresfund.research_bars import _market_open

    moment = int(time.time() if now is None else now)
    minute = moment - moment % 60
    counted = 0
    while minute > since:
        if _market_open(minute):
            counted += 1
            if counted >= SILENCE_MINUTES:
                return True
        minute -= 60
    return False


def check(board=None, now: float | None = None) -> bool:
    """Email the alert address once when the alerts have gone quiet. Returns True when an email was sent."""
    moment = time.time() if now is None else float(now)
    since = last_alert()
    with _lock:
        state = _load()
    if not quiet(since, moment):
        if state.get("spell"):
            with _lock:
                state = _load()
                state.pop("spell", None)
                _save(state)
        return False
    spell = round(since, 3)
    if state.get("spell") == spell:
        return False
    with _lock:
        state = _load()
        state["spell"] = spell
        _save(state)
    _send(board, since, moment)
    return True


def message(since: float, now: float) -> tuple[str, str]:
    """The subject and body of the quiet-alerts email."""
    from futuresfund.tunnel import alert_link_ok, current_url, service_lines

    when = datetime.fromtimestamp(since, ET).strftime("%A %Y-%m-%d %I:%M %p ET") if since else "never"
    lines = [
        f"No TradingView alert has reached the desk since {when}, and the market has been open for at least {SILENCE_MINUTES} minutes since.",
        "The alerts may be sending to an old desk address. Put the alert address below in each TradingView alert's webhook URL so the candles keep coming.",
        "",
        *service_lines(),
    ]
    url = current_url()
    if url and not alert_link_ok(url):
        lines += ["", "The desk could not reach this address from outside just now. The tunnel may be down; the systems administrator has the details."]
    if not url:
        lines += ["", "The desk has no public address right now, so the alerts cannot reach it until the tunnel opens one."]
    return "TradingView alerts stopped: current alert address", "\n".join(lines)


def _send(board, since: float, now: float) -> None:
    subject, text = message(since, now)
    if board is not None:
        try:
            board.post("Portfolio Manager", text, kind="report", channel="Portfolio Manager")
        except Exception:
            pass
    try:
        from futuresfund.mailer import send_report

        send_report(text, subject)
    except Exception:
        pass


def supervise(board) -> None:
    """Check once a minute for quiet alerts."""
    global _started
    with _lock:
        if _started:
            return
        _started = True
    threading.Thread(target=_watch, args=(board,), daemon=True, name="futures-alert-watch").start()


def _watch(board) -> None:
    while True:
        try:
            check(board)
        except Exception as exc:
            if board is not None:
                try:
                    board.post("Systems Administrator", f"The TradingView alert watch could not run: {exc}", kind="error", channel="Systems Administrator")
                except Exception:
                    pass
        time.sleep(CHECK_SECONDS)


def _load() -> dict:
    try:
        data = json.loads(_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(state: dict) -> None:
    try:
        _STATE.parent.mkdir(parents=True, exist_ok=True)
        temporary = _STATE.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
        os.replace(temporary, _STATE)
    except OSError:
        pass

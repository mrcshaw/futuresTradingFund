"""Watch for the TradingView alerts going quiet (owner, 2026-11-10).

When no TradingView alert reaches the desk for 5 minutes while the market is open, the portfolio
manager emails the current alert address, so the alerts can be pointed at it and the candles keep
coming. One email for each quiet spell: the next alert ends the spell, and a later spell gets its
own email. A spell is counted in open-market minutes, so the daily halt, weekends, and the
Sunday open do not trip it until five open minutes have passed with nothing.

The address the alerts last reached is saved with each alert (owner, 2026-12-03: a 10-minute Cloudflare
tunnel outage sent an email asking for a new address when the address had not changed). When it is still
the desk's address, the email says no change is needed and names the tunnel; when the alerts return after
an email, a second email says they are back.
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
        url = _desk_url()
        if url:
            state["alert_url"] = url
        _save(state)


def _desk_url() -> str:
    try:
        from futuresfund.tunnel import current_url

        return current_url()
    except Exception:
        return ""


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


LIGHT_SECONDS = 180      # the light turns red after three minutes with no alert (owner, 2026-12-10: minute alerts)


MARKET_DAYS = 14         # a market whose alerts arrived in the last two weeks is expected to keep sending them


def market_candles(folder: Path | None = None) -> dict[str, float]:
    """The newest alert candle of each market, from the tail of its newest archive file (owner, 2026-12-10: the ES
    alert stayed dead while the other markets' alerts came back, and one light for all of them hid it)."""
    if folder is None:
        from futuresfund.chart_feed import _archive_dir

        folder = _archive_dir()
    newest: dict[str, tuple[str, Path]] = {}
    try:
        files = list(Path(folder).glob("*_*.jsonl"))
    except OSError:
        return {}
    for path in files:
        root, _sep, month = path.stem.rpartition("_")
        if root and (root not in newest or month > newest[root][0]):
            newest[root] = (month, path)
    out = {}
    for root, (_month, path) in newest.items():
        try:
            with open(path, "rb") as handle:
                handle.seek(0, 2)
                handle.seek(max(0, handle.tell() - 4096))
                tail = handle.read().decode("utf-8", "replace").strip().splitlines()
        except OSError:
            continue
        # The newest of the last lines, not the last line: a Yahoo fill appends older minutes after the live ones.
        stamps = []
        for line in tail[-60:]:
            try:
                stamps.append(json.loads(line).get("epoch") or 0)
            except (ValueError, AttributeError):
                continue
        stamp = max(stamps, default=0)
        if stamp:
            out[root] = float(stamp) / 1000
    return out


def _desk_families() -> dict[str, str]:
    """Each alert market the desk trades, named by its family (a micro, its full-size contract and gold's QO share
    one), for the engine markets of the roster."""
    from futuresfund.roster import ENGINE_ROOTS
    from futuresfund.script_trades import SAME_PRICE

    out = {}
    for root in ENGINE_ROOTS:
        family = next((group for group in SAME_PRICE if root in group), (root,))
        for member in family:
            out[member] = family[0]
    return out


def status(now: float | None = None, markets: dict[str, float] | None = None) -> dict:
    """The alert light: green while every market that sends alerts had one in the last three minutes, red when any
    of them went quiet longer while the market is open, gray while it is closed (owner, 2026-12-10)."""
    from futuresfund.research_bars import _market_open

    moment = time.time() if now is None else now
    since = last_alert()
    age = moment - since if since else None
    is_open = bool(_market_open(int(moment)))
    markets = market_candles() if markets is None else markets
    # A candle is stamped with its minute's start, so it is one minute older than the alert that carried it.
    rows = [{"root": root, "age_seconds": round(moment - stamp - 60),
             "last_et": datetime.fromtimestamp(stamp, ET).strftime("%Y-%m-%d %H:%M")}
            for root, stamp in sorted(markets.items()) if moment - stamp <= MARKET_DAYS * 86400]
    # Only the desk's own markets count (owner, 2026-12-11: natural gas and cattle left the desk on Dec 2 and QO
    # is not traded, yet their old candles kept the light red). A market counts when it, its micro or its
    # full-size contract is an engine market, and it is quiet only when no contract of its family is fresh.
    families = _desk_families()
    rows = [row for row in rows if row["root"] in families]
    fresh = {families[row["root"]] for row in rows if row["age_seconds"] <= LIGHT_SECONDS}
    quiet_markets = [row["root"] for row in rows
                     if row["age_seconds"] > LIGHT_SECONDS and families[row["root"]] not in fresh]
    if not is_open:
        state = "closed"
    elif age is None or age > LIGHT_SECONDS or quiet_markets:
        state = "red"
    else:
        state = "green"
    return {
        "state": state, "last_alert": since or None, "age_seconds": round(age) if age is not None else None,
        "last_alert_et": datetime.fromtimestamp(since, ET).strftime("%Y-%m-%d %H:%M:%S") if since else None,
        "market_open": is_open, "limit_seconds": LIGHT_SECONDS, "markets": rows, "quiet_markets": quiet_markets,
    }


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


REPEAT_MINUTES = 15   # owner, 2026-12-11: "send an email every 15 min we don't get data, we can't let that happen again"
# One market's alerts can pause for minutes on their own while the others arrive: palladium's 1-minute alerts had 13
# gaps of 5 to 7 minutes on Dec 11 (a minute with no trade has no bar). A market counts as stopped only after this
# long, well past those gaps; all alerts stopping still counts after SILENCE_MINUTES (owner, 2026-12-11).
MARKET_SILENCE_MINUTES = 20


def quiet_markets(now: float) -> list[str]:
    """Desk markets whose newest alert candle is MARKET_SILENCE_MINUTES or more old while the market is open, though
    other alerts still arrive (owner, 2026-12-10: the ES alert stayed dead for days while the others came back)."""
    try:
        shown = status(now=now)
    except Exception:
        return []
    if not shown.get("market_open"):
        return []
    rows = {row["root"]: row for row in shown.get("markets") or []}
    return [root for root in shown.get("quiet_markets") or []
            if (rows.get(root) or {}).get("age_seconds", 0) >= MARKET_SILENCE_MINUTES * 60]


def check(board=None, now: float | None = None) -> bool:
    """Email when the alerts have gone quiet, all of them or one market's, and again every REPEAT_MINUTES while they
    stay quiet; one "back" email when they return. Returns True when an email was sent."""
    moment = time.time() if now is None else float(now)
    since = last_alert()
    with _lock:
        state = _load()
    all_quiet = quiet(since, moment)
    markets = [] if all_quiet else quiet_markets(moment)
    if not all_quiet and not markets:
        if state.get("spell"):
            with _lock:
                state = _load()
                spell = state.pop("spell", None)
                state.pop("mailed", None)
                _save(state)
            if spell:
                _send_back(board, float(spell), since)
        return False
    with _lock:
        state = _load()
        if not state.get("spell") or (all_quiet and float(state["spell"]) < round(since, 3)):
            state["spell"] = round(since, 3)
            state.pop("mailed", None)
        if moment - float(state.get("mailed") or 0.0) < REPEAT_MINUTES * 60:
            _save(state)
            return False
        state["mailed"] = moment
        _save(state)
    _send(board, since, moment, markets)
    return True


def _when(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, ET).strftime("%A %Y-%m-%d %I:%M %p ET") if stamp else "never"


def back_message(quiet_since: float, back_at: float) -> tuple[str, str]:
    """The subject and body of the email that says the alerts reached the desk again."""
    minutes = max(0, round((back_at - quiet_since) / 60)) if quiet_since and back_at else 0
    gap = f" after {minutes} minutes without one" if minutes else ""
    lines = [
        f"TradingView alerts are reaching the desk again: the newest arrived {_when(back_at)}{gap}.",
        "Nothing needs to change in TradingView. The candles from the quiet minutes are missing from the live bars.",
    ]
    return "TradingView alerts are back", "\n".join(lines)


def _send_back(board, quiet_since: float, back_at: float) -> None:
    subject, text = back_message(quiet_since, back_at)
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


def market_message(markets: list[str], now: float) -> tuple[str, str]:
    """The subject and body of the email for markets whose alerts stopped while the others still arrive."""
    from futuresfund.tunnel import current_url

    shown = {row["root"]: row for row in (status(now=now).get("markets") or [])}
    lines = [f"Alerts stopped for {', '.join(markets)} while the other markets' alerts still arrive."]
    for root in markets:
        row = shown.get(root) or {}
        lines.append(f"  {root}: last candle {row.get('last_et') or 'unknown'} ET")
    url = current_url()
    lines += ["", "Check that each of these alerts is active in TradingView and posts to the desk's price-alert webhook:",
              f"{url}/hooks/tradingview/<the desk token>" if url else "The desk has no public address right now."]
    return f"TradingView alerts stopped: {', '.join(markets)}", "\n".join(lines)


def message(since: float, now: float) -> tuple[str, str]:
    """The subject and body of the quiet-alerts email."""
    from futuresfund.tunnel import alert_link_ok, current_url, service_lines

    url = current_url()
    reached = str(_load().get("alert_url") or "")
    first = f"No TradingView alert has reached the desk since {_when(since)}, and the market has been open for at least {SILENCE_MINUTES} minutes since."
    if url and reached == url:
        answers = alert_link_ok(url)
        lines = [
            first,
            "The desk's alert address has not changed since the last alert arrived, so the TradingView alerts do not need a new address.",
            "The address answers from outside right now, so the desk is reachable. If no email says the alerts are back within a few minutes, check that the alerts are still active in TradingView."
            if answers else
            "The desk could not reach its own address from outside just now: the Cloudflare tunnel between the desk and the internet is down. It normally reconnects by itself, and an email follows when the alerts are back.",
            "",
            *service_lines(),
        ]
        subject = "TradingView alerts stopped: address unchanged" if answers else "TradingView alerts stopped: tunnel down, address unchanged"
        return subject, "\n".join(lines)
    lines = [
        first,
        "The alerts may be sending to an old desk address. Put the alert address below in each TradingView alert's webhook URL so the candles keep coming.",
        "",
        *service_lines(),
    ]
    if url and not alert_link_ok(url):
        lines += ["", "The desk could not reach this address from outside just now. The tunnel may be down; the systems administrator has the details."]
    if not url:
        lines += ["", "The desk has no public address right now, so the alerts cannot reach it until the tunnel opens one."]
    return "TradingView alerts stopped: current alert address", "\n".join(lines)


def _send(board, since: float, now: float, markets: list[str] | None = None) -> None:
    if markets:
        subject, text = market_message(markets, now)
    else:
        subject, text = message(since, now)
    text += f"\n\nThis email repeats every {REPEAT_MINUTES} minutes until the alerts are back."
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

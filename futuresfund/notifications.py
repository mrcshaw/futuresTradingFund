"""Email notifications the owner sets on the Notifications page (owner, 2026-11-27).

Two kinds, each with its own list of addresses:

- "library": a strategy newly added to the strategy library (either list on the library page). A row filed by a
  re-opened search (library_week: the old row's values fell under the bar on the newest year) is announced with
  the old row in one line, "re-searched: old values under the bar, new values filed".
- "perfect_five": a strategy whose five most recent days with trades were all winners, every trade on them won.
  The email names the script, its timeframe and its instrument. It is checked on the Weekly strategies tab's rows
  only (owner, 2026-12-06), each as the version that tab shows.

Checked every CHECK_SECONDS inside the desk. Each strategy is emailed once: a library row once by its id, a
winning run once per streak (the streak's first day). The first check only notes what is already there, so
turning this on does not email the whole library.

The addresses live in notifications.json beside the book; what was already emailed in notifications_state.json.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

CHECK_SECONDS = 15 * 60
STREAK_DAYS = 5
# The run must reach this close to today, and the five days must fall inside this many sessions, so the
# email is about what the strategy is doing now.
FRESH_DAYS = 5
WITHIN_SESSIONS = 10

KINDS = {
    "library": {
        "title": "New strategies in the strategy library",
        "about": "An email when a strategy is added to the strategy library, on either list.",
    },
    "market_news": {
        "title": "Market news and big moves",
        "about": ("An email when a story scores 8 or more out of 10 within 20 minutes of being published for NQ, ES or gold, when NQ, ES or GC moves four times "
                  "its normal size in 5 minutes, and 15 minutes before a high-impact US calendar event such as an FOMC "
                  "decision or CPI. The Market news page lists every story with the move after it."),
    },
    "perfect_five": {
        "title": "Five days, every trade won",
        "about": (f"An email when a strategy's {STREAK_DAYS} most recent days with trades were all winners: every trade "
                  "on those days won. It names the script, its timeframe and its instrument. Checked on the strategies "
                  "of the Weekly strategies tab, each as the version that tab shows; the Win streaks tab lists them."),
    },
}

_EMAIL = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
_LOCK = threading.Lock()
_CACHE: dict = {}
_RUNNING = {"on": False}


def _folder() -> Path:
    from futuresfund.book import BOOK_PATH

    return Path(BOOK_PATH).parent


def settings_path() -> Path:
    return _folder() / "notifications.json"


def state_path() -> Path:
    return _folder() / "notifications_state.json"


def _now() -> str:
    return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %I:%M %p ET")


def _read(path: Path):
    """The file's JSON, or None when it is not there. On the desk's shared folder a file being replaced looks
    missing for a moment, so a file read before is retried and then its last good copy is used."""
    known = _CACHE.get(str(path))
    for attempt in range(8):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            _CACHE[str(path)] = data
            return data
        except (OSError, ValueError):
            pass
        time.sleep(0.05)
    return known


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(temp, path)
    _CACHE[str(path)] = data


def _default_recipients() -> list[str]:
    from futuresfund.mailer import report_recipients

    return list(report_recipients())


def clean_addresses(raw) -> list[str]:
    """A list of addresses from a list or a comma, semicolon or newline separated text. Each once, in order."""
    parts = raw if isinstance(raw, list) else re.split(r"[,;\s]+", str(raw or ""))
    out = []
    for part in parts:
        address = str(part or "").strip()
        if not address:
            continue
        if not _EMAIL.match(address):
            raise ValueError(f"{address} is not an email address.")
        if address.lower() not in {a.lower() for a in out}:
            out.append(address)
    return out


def settings() -> dict:
    """{kind: [addresses]} for every kind. A kind never saved starts with the report address."""
    with _LOCK:
        stored = _read(settings_path())
    stored = stored if isinstance(stored, dict) else {}
    recipients = stored.get("recipients") if isinstance(stored.get("recipients"), dict) else {}
    out = {}
    for kind in KINDS:
        listed = recipients.get(kind)
        out[kind] = [str(a) for a in listed] if isinstance(listed, list) else _default_recipients()
    return out


def set_recipients(kind: str, raw) -> dict:
    if kind not in KINDS:
        raise ValueError(f"There is no notification called {kind}.")
    addresses = clean_addresses(raw)
    with _LOCK:
        stored = _read(settings_path())
        stored = stored if isinstance(stored, dict) else {}
        recipients = dict(stored.get("recipients") or {})
        for other in KINDS:   # keep every kind written down, so a later default change cannot move them
            if other not in recipients:
                recipients[other] = _default_recipients()
        recipients[kind] = addresses
        stored["recipients"] = recipients
        stored["changed_at"] = _now()
        _write(settings_path(), stored)
    return settings()


def _state() -> dict:
    stored = _read(state_path())
    return stored if isinstance(stored, dict) else {}


def _save_state(state: dict) -> None:
    _write(state_path(), state)


def _remember_sent(state: dict, kind: str, subject: str, to: list[str], result: dict, count: int) -> None:
    sent = list(state.get("sent") or [])
    sent.append({"time": _now(), "kind": kind, "subject": subject, "to": ", ".join(to), "count": count,
                 "sent": bool(result.get("sent")), "reason": "" if result.get("sent") else str(result.get("reason") or "")})
    state["sent"] = sent[-50:]


def _send(kind: str, subject: str, body: str) -> tuple[list[str], dict]:
    from futuresfund.mailer import send_to

    to = settings()[kind]
    if not to:
        return to, {"sent": False, "reason": "No address is set for this notification."}
    return to, send_to(to, body, subject)


# --------------------------------------------------------------------------- new library strategies

def library_rows() -> list[dict]:
    from futuresfund import library

    rows = []
    for listed, where in ((library._rows(), "Strategy library"), (library._untested_rows(), "Not tested on the full dataset")):
        for row in listed:
            if row.get("id"):
                rows.append({**row, "_list": where})
    return rows


def _money(value) -> str:
    try:
        return f"${float(value):,.0f}"
    except (TypeError, ValueError):
        return "—"


def _library_line(row: dict) -> str:
    name = row.get("script") or row.get("title") or row.get("id")
    bits = [f"{name}", f"{row.get('contract') or row.get('instrument') or '?'} {row.get('timeframe') or '?'}"]
    bits.append(f"profit {_money(row.get('net_profit'))}, drawdown {_money(row.get('max_drawdown'))}")
    if row.get("trades") is not None:
        bits.append(f"{row.get('trades')} trades")
    if row.get("win_rate") is not None:
        bits.append(f"{float(row['win_rate']):.1f}% won")
    if row.get("profit_factor") is not None:
        bits.append(f"profit factor {float(row['profit_factor']):.2f}")
    bits.append(f"on the {row['_list']} list" + (f", added {row['added_at']}" if row.get("added_at") else ""))
    return " - ".join(bits[:2]) + ": " + "; ".join(bits[2:])


def _year_now(strategy_id: str, contract) -> dict:
    """The weekly newest-year re-measure of a row (library_week), or nothing when it was not measured."""
    try:
        from futuresfund.library_week import year_results

        return dict(year_results().get(f"{strategy_id}|{contract}") or {})
    except Exception:
        return {}


def _reopened_line(row: dict, by_id: dict) -> str:
    """One line naming both rows of a re-search: the old row whose values fell under the bar on the newest year, with
    that measure, and the new row the values-only search filed beside it."""
    old_id = str(row.get("reopened_from") or "")
    old = by_id.get(old_id) or {}
    year = _year_now(old_id, row.get("contract") or old.get("contract"))
    name = row.get("script") or row.get("title") or row.get("id")
    where = f"{row.get('contract') or row.get('instrument') or '?'} {row.get('timeframe') or '?'}"
    old_bits = [old_id]
    if year.get("win_rate") is not None or year.get("trades") is not None:
        old_bits.append(f"on the newest year {float(year.get('win_rate') or 0):.1f}% won, {year.get('trades') or 0} trades, "
                        f"profit {_money(year.get('net_profit'))}")
    if year.get("misses"):
        old_bits.append("misses " + ", ".join(sorted(str(key) for key in year["misses"])))
    new_bits = [str(row.get("id"))]
    if row.get("trades") is not None or row.get("win_rate") is not None:
        new_bits.append(f"{row.get('trades') or 0} trades, {float(row.get('win_rate') or 0):.1f}% won, "
                        f"profit {_money(row.get('net_profit'))}, drawdown {_money(row.get('max_drawdown'))}")
    new_bits.append(f"on the {row.get('_list') or 'Not tested on the full dataset'} list")
    return (f"{name} - {where}: re-searched: old values under the bar ({'; '.join(old_bits)}), "
            f"new values filed ({'; '.join(new_bits)})")


def check_library(rows: list[dict] | None = None) -> list[dict]:
    """Email the library rows not seen before. The first check only remembers what is there.

    A row a re-opened search filed (reopened_from: the old row whose values fell under the bar on the newest year,
    library_week) is announced with the old row in one line, "re-searched: old values under the bar, new values
    filed", in the same message as the rows simply added.
    """
    rows = library_rows() if rows is None else rows
    state = _state()
    first = "seen_library" not in state
    seen = set(state.get("seen_library") or [])
    new = [row for row in rows if row["id"] not in seen]
    if not new:
        return []
    state["seen_library"] = sorted(seen | {row["id"] for row in new})
    if first:
        _save_state(state)
        return []
    by_id = {row.get("id"): row for row in rows}
    reopened = [row for row in new if row.get("reopened_from")]
    added = [row for row in new if not row.get("reopened_from")]
    name = new[0].get("script") or new[0].get("title")
    if reopened and not added:
        subject = (f"Re-searched: {name}" if len(new) == 1
                   else f"{len(new)} strategies re-searched: old values under the bar, new values filed")
    else:
        subject = (f"New in the strategy library: {name}" if len(new) == 1 else f"{len(new)} new strategies in the strategy library")
    parts = []
    if added:
        parts.append("Added to the strategy library:\n\n" + "\n".join(f"- {_library_line(row)}" for row in added))
    if reopened:
        parts.append("Re-searched: old values under the bar, new values filed:\n\n"
                     + "\n".join(f"- {_reopened_line(row, by_id)}" for row in reopened))
    body = "\n\n".join(parts)
    to, result = _send("library", subject, body)
    _remember_sent(state, "library", subject, to, result, len(new))
    _save_state(state)
    return new


# --------------------------------------------------------------------------- five days, every trade won

def _session_day(stamp: str) -> date:
    from futuresfund.weekly_blend import session_day

    return session_day(stamp)


def _sessions_between(first: date, last: date) -> int:
    days, day = 0, first
    while day <= last:
        if day.weekday() < 5:
            days += 1
        day += timedelta(days=1)
    return days


def winning_streak(trades: list[dict]) -> dict | None:
    """The run's most recent days with trades, back from the newest, while every trade on the day won.
    Returned when it is at least STREAK_DAYS days long and its newest STREAK_DAYS fall within WITHIN_SESSIONS."""
    days: dict[date, list[float]] = {}
    for trade in trades or []:
        try:
            days.setdefault(_session_day(str(trade.get("out") or trade.get("exit_time"))), []).append(float(trade["pnl"]))
        except (KeyError, TypeError, ValueError):
            continue
    streak = []
    for day in sorted(days, reverse=True):
        if not all(p > 0 for p in days[day]):
            break
        streak.append(day)
    if len(streak) < STREAK_DAYS:
        return None
    if _sessions_between(streak[STREAK_DAYS - 1], streak[0]) > WITHIN_SESSIONS:
        return None
    pnls = [p for day in streak for p in days[day]]
    return {"first": streak[-1].isoformat(), "last": streak[0].isoformat(), "days": len(streak),
            "trades": len(pnls), "profit": round(sum(pnls), 2)}


VERSION_WORDS = {"both": "both sides", "trend": "with the trend", "short": "shorts only", "long": "longs only"}


def perfect_runs(rows: list[dict] | None = None, today: date | None = None) -> list[dict]:
    """The Weekly strategies rows whose STREAK_DAYS most recent days with trades all won (owner, 2026-12-06: "it should
    be the weekly strategies"). Each row is the version the Weekly strategies tab shows, and its streak is measured on
    that version's whole rerun (weekly_blend.win_streak)."""
    from futuresfund import weekly_blend as wb

    rows = (wb.view().get("strategies") or []) if rows is None else rows
    today = today or datetime.now(ZoneInfo("America/New_York")).date()
    found, seen = [], set()
    for row in rows:
        streak = row.get("streak") or {}
        if int(streak.get("days") or 0) < STREAK_DAYS or not streak.get("last"):
            continue
        try:
            through = _session_day(str(row.get("through"))) if row.get("through") else date.fromisoformat(streak["last"])
            last, first = date.fromisoformat(streak["last"]), date.fromisoformat(streak["day_first"])
        except (TypeError, ValueError):
            continue
        # The run reaches today and its newest winning day is recent too: a copy that stopped weeks ago is not news.
        if (today - through).days > FRESH_DAYS or (today - last).days > FRESH_DAYS:
            continue
        variant = VERSION_WORDS.get(row.get("version") or "both", row.get("version") or "both sides")
        same = (row.get("title"), row.get("root"), row.get("timeframe"), variant, streak["day_first"], streak["last"])
        if same in seen:   # the same script at other settings, with the same winning days
            continue
        seen.add(same)
        found.append({"key": row.get("key"), "variant": variant, "name": row.get("title") or row.get("key"),
                      "instrument": row.get("root") or "", "timeframe": row.get("timeframe") or "",
                      "in_week": bool(row.get("in_week")), "win1": row.get("win1"), "trades1": row.get("trades1"),
                      "through": str(row.get("through") or ""), "first": first.isoformat(), "last": last.isoformat(),
                      "days": int(streak["days"]), "trades": int(streak.get("day_trades") or 0),
                      "profit": float(streak.get("day_profit") or 0), "wins": int(streak.get("wins") or 0)})
    return found


def _perfect_line(row: dict) -> str:
    week = ("in for the week" if row.get("in_week") else "not in for the week")
    if row.get("win1") is not None:
        week += f", {row['win1']:g}% of {row.get('trades1') or 0} trades last week"
    return (f"{row['name']} - {row['instrument']} {row['timeframe']} ({row['variant']}): {row['days']} days with trades "
            f"from {row['first']} to {row['last']}, {row['trades']} trades, all won, {_money(row['profit'])} on one contract; "
            f"{row['wins']} wins in a row. Weekly strategies tab, {row['instrument']} ({week}); bars through {row['through']}.")


def check_perfect(found: list[dict] | None = None) -> list[dict]:
    found = perfect_runs() if found is None else found
    state = _state()
    sent = set(state.get("sent_perfect") or [])
    new = [row for row in found if f"{row['key']}|{row['variant']}|{row['first']}" not in sent]
    if not new:
        return []
    state["sent_perfect"] = sorted(sent | {f"{row['key']}|{row['variant']}|{row['first']}" for row in new})[-2000:]
    names = sorted({f"{row['name']} {row['instrument']} {row['timeframe']}" for row in new})
    subject = (f"Every trade won for {STREAK_DAYS} days: {names[0]}" if len(names) == 1
               else f"{len(names)} strategies won every trade for {STREAK_DAYS} days")
    body = (f"These Weekly strategies' {STREAK_DAYS} most recent days with trades were all winners: every trade on those days won. "
            "They are on the Weekly strategies tab under their instrument, and on the Win streaks tab.\n\n"
            + "\n".join(f"- {_perfect_line(row)}" for row in new)
            + "\n\nThese are backtests on the latest bars, not trades placed on an account.")
    to, result = _send("perfect_five", subject, body)
    _remember_sent(state, "perfect_five", subject, to, result, len(new))
    _save_state(state)
    return new


# --------------------------------------------------------------------------- the page and the loop

def view() -> dict:
    state = _state()
    chosen = settings()
    return {
        "kinds": [{"key": key, **about, "emails": chosen[key]} for key, about in KINDS.items()],
        "sent": list(reversed(state.get("sent") or []))[:20],
        "checked_at": state.get("checked_at") or "",
        "check_minutes": CHECK_SECONDS // 60,
    }


def check_all() -> None:
    for check in (check_library, check_perfect):
        try:
            check()
        except Exception:
            traceback.print_exc()
    try:
        state = _state()
        state["checked_at"] = _now()
        _save_state(state)
    except Exception:
        traceback.print_exc()


def supervise() -> None:
    """Check every CHECK_SECONDS inside the desk."""
    if _RUNNING["on"]:
        return
    _RUNNING["on"] = True

    def loop():
        time.sleep(60)   # let the desk finish starting
        while True:
            check_all()
            time.sleep(CHECK_SECONDS)

    threading.Thread(target=loop, daemon=True, name="notifications").start()

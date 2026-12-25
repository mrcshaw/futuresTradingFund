"""The live accounts in the 8:00am and 5:00pm emails (owner, 2026-11-16).

The owner runs these strategies on TradingView alerts. Trades of the desk's own account switch
(account_trader.py) are on the Active page. Each trade here
reaches the desk only as a copy of the script's alert, sent to the tracking address
(/hooks/trades/, script_trades.record). This module turns those tracked trades into a fixed block of
text: each account, the trades since the last meeting, and each strategy's live record with the
signs that the market has stopped suiting it. The block is added to the email word for word, after
the portfolio manager's written report, so a model never rewrites a live figure.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
# Meetings: 8:00am Monday to Friday, 5:00pm Sunday to Friday (discuss.hold_meeting).
MORNING = (8, 0)
EVENING = (17, 0)
# A meeting that started less than this long ago is the current one; the one before it starts the window.
MEETING_GRACE = timedelta(minutes=30)
SHOWN_TRADES = 15
# A strategy's change is judged once it has this many live trades: the last RECENT against the ones before.
JUDGE_AFTER = 20
RECENT = 10
WIN_RATE_DROP = 20.0      # points of win rate the recent trades lost against the earlier ones
LOSING_RUN = 3            # losses in a row at the end of the record
DAYS_SHOWN = 5


def previous_meeting(now: datetime | None = None) -> datetime:
    """The meeting before this one, as an aware datetime: the start of 'since the last email'."""
    moment = (now or datetime.now(timezone.utc)).astimezone(ET)
    cutoff = moment - MEETING_GRACE
    day = cutoff.date()
    for back in range(0, 8):
        date = day - timedelta(days=back)
        weekday = date.weekday()  # Monday 0 ... Sunday 6
        slots = []
        if weekday <= 4:
            slots.append(MORNING)
        if weekday <= 4 or weekday == 6:
            slots.append(EVENING)
        for hour, minute in sorted(slots, reverse=True):
            slot = datetime(date.year, date.month, date.day, hour, minute, tzinfo=ET)
            if slot <= cutoff:
                return slot
    return cutoff - timedelta(days=1)


def _money(value) -> str:
    if value is None:
        return "not recorded"
    number = float(value)
    sign = "-" if number < 0 else ""
    return f"{sign}${abs(number):,.2f}"


def _signed(value) -> str:
    if value is None:
        return "not recorded"
    number = float(value)
    return ("+" if number > 0 else "") + _money(number)


def _when(stamp) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(stamp))
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _et(stamp) -> str:
    moment = _when(stamp)
    if moment is None:
        return "time not recorded"
    return moment.astimezone(ET).strftime("%a %m-%d %I:%M %p ET")


def _name(row: dict) -> str:
    return row.get("strategy") or f"{row.get('root')} (no strategy name)"


def _price(value) -> str:
    if value is None:
        return "no price"
    return f"{float(value):,.2f}".rstrip("0").rstrip(".")


def _stats(trades: list[dict]) -> dict:
    """Win rate, profit factor, average trade, average win and loss of closed trades that have a P&L."""
    pnls = [float(row["pnl"]) for row in trades if row.get("pnl") is not None]
    wins = [pnl for pnl in pnls if pnl > 0]
    losses = [pnl for pnl in pnls if pnl <= 0]
    gross_loss = -sum(losses)
    return {
        "trades": len(pnls),
        "net": round(sum(pnls), 2),
        "win_rate": round(100.0 * len(wins) / len(pnls), 1) if pnls else None,
        "profit_factor": round(sum(wins) / gross_loss, 2) if gross_loss > 0 else None,
        "average": round(sum(pnls) / len(pnls), 2) if pnls else None,
        "avg_win": round(sum(wins) / len(wins), 2) if wins else None,
        "avg_loss": round(sum(losses) / len(losses), 2) if losses else None,
    }


def _losing_run(trades: list[dict]) -> int:
    run = 0
    for row in reversed(trades):
        if row.get("pnl") is None:
            continue
        if float(row["pnl"]) > 0:
            break
        run += 1
    return run


def changes(trades: list[dict]) -> list[str]:
    """Signs the market has changed for one strategy, from its own live trades in close order."""
    ordered = [row for row in sorted(trades, key=lambda row: row.get("closed") or "") if row.get("pnl") is not None]
    found = []
    run = _losing_run(ordered)
    if run >= LOSING_RUN:
        found.append(f"It has lost its last {run} trades in a row.")
    if len(ordered) < JUDGE_AFTER:
        found.append(f"{len(ordered)} live trades so far; a change against its own record is judged from {JUDGE_AFTER}.")
        return found
    recent, earlier = _stats(ordered[-RECENT:]), _stats(ordered[:-RECENT])
    if recent["win_rate"] is not None and earlier["win_rate"] is not None and earlier["win_rate"] - recent["win_rate"] >= WIN_RATE_DROP:
        found.append(
            f"Its last {RECENT} trades won {recent['win_rate']:g}% against {earlier['win_rate']:g}% before them."
        )
    if (recent["average"] or 0) < 0 < (earlier["average"] or 0):
        found.append(
            f"Its last {RECENT} trades average {_money(recent['average'])} a trade; before them it averaged {_money(earlier['average'])}."
        )
    if len(found) == (1 if run >= LOSING_RUN else 0):
        found.append(f"Its last {RECENT} trades are in line with its earlier live trades.")
    return found


def section(view: dict | None = None, events_ever: int | None = None, now: datetime | None = None, hook_line: str | None = None) -> str:
    """The live accounts block for the meeting email. Every figure comes from the Live trades page."""
    from futuresfund import script_trades

    moment = now or datetime.now(timezone.utc)
    every = None
    if view is None:
        view = script_trades.view(moment)
        with script_trades._LOCK:
            data = script_trades._load()
        listed = data.get("accounts") or {}
        # The page lists the newest 200 trades; a strategy's record uses all of them.
        every = [row for row in data.get("trades") or [] if not listed or row.get("account") in listed]
        if events_ever is None:
            events_ever = len(data.get("events") or []) + len(data.get("trades") or [])
    if events_ever is None:
        events_ever = len(view.get("events") or []) + len(view.get("trades") or [])
    since = previous_meeting(moment)
    lines = [
        "LIVE ACCOUNTS",
        "Trades the TradingView scripts placed, tracked from copies of their alerts and NinjaTrader's fills.",
    ]
    if not events_ever:
        lines.append(
            "No trade alert has reached the desk's tracking address yet, so there are no live trades to report. "
            "The figures below are the balances entered on the Live trades page."
        )
        if hook_line is None:
            try:
                from futuresfund.tunnel import trades_hook_line

                hook_line = trades_hook_line()
            except Exception:
                hook_line = ""
        lines.append(
            "To track them: in TradingView add a second alert on each live strategy with the same message, "
            "and set its webhook to the tracking address below. Add strategy=<name>; and price={{strategy.order.price}}; "
            "to the message so each trade carries its strategy and fill price."
        )
        if hook_line:
            lines.append(hook_line)
    lines.append("")
    for account in view.get("accounts") or []:
        scripts = f" ({account['scripts']})" if account.get("scripts") else ""
        lines.append(f"{account['account']}{scripts}")
        parts = []
        if account.get("balance") is not None:
            parts.append(f"balance entered {_money(account['balance'])}")
        if account.get("equity") is not None:
            parts.append(f"now {_money(account['equity'])}")
        parts.append(f"tracked profit {_signed(account.get('profit'))}")
        parts.append(f"today {_signed(account.get('day_pnl'))} on {account.get('day_trades') or 0} trades")
        if account.get("trades"):
            parts.append(f"{account['trades']} trades, {account.get('win_rate'):g}% won")
        lines.append("  " + ", ".join(parts) + ".")
        held = [row for row in view.get("positions") or [] if row.get("account") == account["account"]]
        for row in held:
            stale = " (price is stale)" if row.get("stale") else ""
            lines.append(
                f"  Open: {_name(row)} {row['side']} {row['qty']:g} {row.get('instrument')} from {_price(row.get('entry'))}, "
                f"open P&L {_signed(row.get('pnl'))}{stale}."
            )
        if not held:
            lines.append("  No open position.")
    if not view.get("accounts"):
        lines.append("No account is tracked on the Live trades page.")
    combined = view.get("combined") or {}
    if events_ever:
        lines.append(
            f"All accounts together: profit {_signed(combined.get('profit'))}, today {_signed(combined.get('day_profit'))}, "
            f"down {_money(combined.get('drawdown_now'))} from the peak, deepest fall {_money(combined.get('max_drawdown'))}."
        )
    trades = sorted(every if every is not None else view.get("trades") or [], key=lambda row: row.get("closed") or "")
    recent = [row for row in trades if (_when(row.get("closed")) or moment) >= since]
    lines.append("")
    lines.append(f"Closed since the last meeting ({since.strftime('%a %m-%d %I:%M %p ET')}): {len(recent)} trades, {_signed(sum(float(row.get('pnl') or 0) for row in recent))}.")
    for row in recent[-SHOWN_TRADES:]:
        lines.append(
            f"  {_et(row.get('closed'))} {row['account']} {_name(row)}: {row['side']} {row['qty']:g} {row.get('instrument')} "
            f"{_price(row.get('entry'))} to {_price(row.get('exit'))}, {_signed(row.get('pnl'))}."
        )
    if len(recent) > SHOWN_TRADES:
        lines.append(f"  The other {len(recent) - SHOWN_TRADES} are on the Live trades page.")
    names = sorted({_name(row) for row in trades})
    if names:
        lines.append("")
        lines.append("Each strategy live:")
    for label in names:
        mine = [row for row in trades if _name(row) == label]
        stats = _stats(mine)
        longs = _stats([row for row in mine if row.get("side") == "long"])
        shorts = _stats([row for row in mine if row.get("side") == "short"])
        factor = f", profit factor {stats['profit_factor']:g}" if stats["profit_factor"] is not None else ""
        lines.append(
            f"  {label}: {stats['trades']} trades, {_signed(stats['net'])}, "
            f"{stats['win_rate'] if stats['win_rate'] is not None else 0:g}% won{factor}, "
            f"expectancy {_signed(stats['average'])} a trade"
            + (f" ({stats['average'] / -stats['avg_loss']:.2f}R, 1R = the average loss)" if stats["average"] is not None and (stats["avg_loss"] or 0) < 0 else "")
            + ", "
            f"average win {_money(stats['avg_win'])}, average loss {_money(stats['avg_loss'])}. "
            f"Longs {longs['trades']} for {_signed(longs['net'])}, shorts {shorts['trades']} for {_signed(shorts['net'])}."
        )
        days = {}
        for row in mine:
            if row.get("day"):
                days[row["day"]] = days.get(row["day"], 0.0) + float(row.get("pnl") or 0)
        shown = sorted(days)[-DAYS_SHOWN:]
        if shown:
            lines.append("    By day: " + ", ".join(f"{day[5:]} {_signed(round(days[day], 2))}" for day in shown) + ".")
        for note in changes(mine):
            lines.append(f"    {note}")
    return "\n".join(lines)

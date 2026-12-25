"""Active strategies the traders execute on the live candles.

Start on an active strategy card hands its Pine script to a trader. The first
strategy started is the floor trader's and the second is the quantitative
trader's. Two is the most. Each trader has a thread. The thread checks the
chart on its own and also when ingestion records a 1-minute candle. It runs
the script on the bars since the day it started, the way a strategy stays on a
live TradingView chart, and does what the script did on the newest bar. A stop,
a target, and an entry the script is waiting on are checked against every
minute, so they fill inside the bar the way TradingView fills them in real time.

The traders book on paper, at the script's fill price. TradingView sends the
candles only. No order leaves this module: when the owner turns on trading for
an account (account_trader), that strategy's plan goes to the program beside
the TradingView window instead, and paper leaves the strategy alone until it is
turned off. The entry, the stop, the take profit, and the exit are the ones in
the copy of the script research proved (live_script), with the desk's $700 stop
under it, or the script's own stop for the strategy traded on the account.
A trade the script already closed before Start is not replayed. A position the
script is still in is taken at the latest incoming price, including a reversal
the script is still holding.
"""

from __future__ import annotations

import hashlib
import queue
import threading
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from futuresfund.book import BOOK_LOCK, _account_book, _account_size, _refresh_paper, active_strategies, load, save
from futuresfund.contracts import POINT_VALUE, TICK_SIZE, root_of

ET = ZoneInfo("America/New_York")
TRADERS = ("Floor Trader", "Quantitative Trader")
FEED_TV = "tradingview"
FEED_NT = "ninjatrader"
CONTRACTS = {"ES1!": "ES", "NQ1!": "NQ", "MNQ1!": "MNQ", "GC1!": "GC", "QO1!": "QO"}
WIDTH = {"1m": 60, "2m": 120, "5m": 300, "15m": 900, "1h": 3600}
PAPER = "paper"
_QUARTERLY = {"ES", "MES", "NQ", "MNQ", "YM", "MYM", "RTY", "M2K"}
_HANDLED_KEPT = 200

_queues: dict[str, queue.Queue] = {}
_waiting: set[str] = set()
_wait_lock = threading.Lock()
_runs: dict[tuple, tuple] = {}
_RUNS_KEPT = 4
_copies: dict[tuple, str] = {}
_charts: dict[tuple, tuple] = {}
# A trading engine process sets this. The desk and the tests read the download on every run.
_CHART_SECONDS = 0.0
# A bar made of live candles is made again from them on every look for this long. The chart in memory can be
# 20 minutes old, and a bar it made between its close and the arrival of its last candle misses that candle.
_REMADE_SECONDS = 2 * 3600
# The candles _execution_series read last, by root: the minutes after its newest bar come from the same read.
_read: dict[str, tuple] = {}
_WATCH_SECONDS = 30


def front_month(root: str, today: date | None = None) -> str:
    """NinjaTrader's name for the quarterly contract trading now. It rolls eight days before the third Friday."""
    if root not in _QUARTERLY:
        return ""
    day = today or datetime.now(ET).date()
    for year in (day.year, day.year + 1):
        for month in (3, 6, 9, 12):
            first = date(year, month, 1)
            third_friday = first + timedelta(days=(4 - first.weekday()) % 7 + 14)
            if day < third_friday - timedelta(days=8):
                return f"{root} {month:02d}-{year % 100:02d}"
    return ""


def _must_be_flat(held: dict, market_time: int, on_close: bool, width: int) -> bool:
    """A position is flat from 16:45 ET, and it stays flat if the desk wakes up after the 18:00 reopen."""
    if halt_window(market_time):
        return True
    entry_ms = held.get("entry_ms")
    if not entry_ms:
        return False
    entered = int(entry_ms) // 1000 + (width if on_close else 0)
    if entered < 1_000_000_000:
        return False
    from futuresfund.tv_broker import session_deadline

    entry_when = datetime.fromtimestamp(entered, timezone.utc).astimezone(ET)
    now = datetime.fromtimestamp(int(market_time), timezone.utc).astimezone(ET)
    return now >= session_deadline(entry_when)


def halt_window(epoch: float) -> bool:
    """From 4:45pm ET to the 6:00pm open, and while the market is shut for the weekend. No new risk, and open trades close."""
    when = datetime.fromtimestamp(epoch, timezone.utc).astimezone(ET)
    minute = when.hour * 60 + when.minute
    day = when.weekday()
    if day == 5 or (day == 6 and minute < 18 * 60) or (day == 4 and minute >= 16 * 60 + 45):
        return True
    return 16 * 60 + 45 <= minute < 18 * 60


def halt_clears(epoch: float) -> float:
    """When the halt that contains this moment ends and new risk is allowed again."""
    when = datetime.fromtimestamp(float(epoch), timezone.utc).astimezone(ET)
    minute = when.hour * 60 + when.minute
    day = when.weekday()
    if (day == 4 and minute >= 16 * 60 + 45) or day == 5 or (day == 6 and minute < 18 * 60):
        sunday = when if day == 6 else when + timedelta(days=(6 - day))
        reopen = sunday.replace(hour=18, minute=0, second=0, microsecond=0)
        return reopen.timestamp()
    reopen = when.replace(hour=18, minute=0, second=0, microsecond=0)
    if minute >= 18 * 60:
        reopen += timedelta(days=1)
    return reopen.timestamp()


# What the page and the desks read.


def executing_view(book: dict | None = None, positions: list[dict] | None = None) -> list[dict]:
    from futuresfund import account_trader
    from futuresfund.trading_engine import engines_view

    book = book if book is not None else load()
    rows = list(positions) if positions is not None else list((book.get("positions") or {}).values())
    engines = {row["trader"]: row for row in engines_view()}
    view = []
    for slot in _slots(book):
        held = next((row for row in rows if row.get("strategy_id") == slot["id"]), None)
        position = None
        if held:
            contracts = int(held.get("contracts") or 0)
            position = {
                "side": "long" if contracts > 0 else "short",
                "qty": abs(contracts),
                "contract": slot["contract"],
                "entry": held.get("average_price"),
                "last": held.get("last_price"),
                "pnl": held.get("pnl") if "pnl" in held else _open_pnl(held),
                "stop": held.get("stop"),
                "take_profit": held.get("take_profit"),
                "entry_time": held.get("entry_time"),
                "mode": held.get("mode") or PAPER,
                "account": held.get("account"),
            }
        real = account_trader.position_row(book, slot["id"])
        view.append({
            "id": slot["id"],
            "kind": slot.get("kind") or "strategy",
            "title": slot["title"],
            "contract": slot["contract"],
            "timeframe": slot["timeframe"],
            "account": slot["account"],
            "order_instrument": slot.get("order_instrument") or "",
            "trader": slot["trader"],
            "feed": _feed(slot),
            "started": slot["started"],
            "trades": int(slot.get("trades") or 0),
            "wins": int(slot.get("wins") or 0),
            "realized": round(float(slot.get("realized") or 0), 2),
            "note": slot.get("note") or "",
            "waiting": slot.get("waiting") or "",
            "last_bar": _clock(slot["last_bar"]) if slot.get("last_bar") else "",
            "position": real or position,
            "engine": engines.get(slot["trader"]),
        })
    return view


def record_lines(book: dict | None = None) -> list[str]:
    """Lines for the firm record, so every desk knows what is executing."""
    from futuresfund import account_trader

    book = book if book is not None else load()
    lines = [account_trader.line(book)]
    view = executing_view(book)
    if not view:
        lines.append("No active strategy is executing.")
    for row in view:
        held = row["position"]
        trade = (
            f"{held['side']} {held['qty']} {held['contract']} from {held['entry']} on {held['account']} ({held['mode']})"
            if held else "flat"
        )
        lines.append(
            f"{row['trader']} is executing {row['title']} on the {row['timeframe']} {row['contract']} chart from {'NinjaTrader' if row.get('feed') == FEED_NT else 'TradingView'}: "
            f"{trade}. {row['trades']} closed trades since {row['started']}, realized {row['realized']}."
        )
    return lines


# Controls.


def start(board, card_id: str) -> dict:
    """Hand a card to the next free trader. The floor trader takes the first, the quantitative trader the second."""
    from futuresfund.backtrader_engine import tester_range
    from futuresfund.pine_runtime import PineUnsupported, compile_pine

    with BOOK_LOCK:
        book = load()
        cards = active_strategies(book)
        card = next((row for row in cards if str(row.get("id")) == str(card_id)), None)
        if card is None:
            raise ValueError("That strategy is not on the active list.")
        slots = _slots(book)
        found = _slot(book, card["id"])
        if found is not None:
            return found
        if len(slots) >= len(TRADERS):
            raise ValueError("Two strategies are executing. Stop one before starting another.")
        text = str(card.get("text") or "")
        if "strategy(" not in text:
            raise ValueError("Paste the Pine strategy into the card first.")
        try:
            compile_pine(text)
        except PineUnsupported as exc:
            raise ValueError(f"The engine cannot run this script yet: {exc}") from exc
        contract = str(card.get("instrument") or "ES1!").upper()
        if contract not in CONTRACTS:
            raise ValueError("Choose ES1!, NQ1!, MNQ1!, or GC1! for the chart.")
        timeframe = str(card.get("timeframe") or "5m")
        if timeframe not in WIDTH:
            raise ValueError("Choose the 1m, 2m, 5m, or 15m chart.")
        root = CONTRACTS[contract]
        try:
            compile_pine(live_script(text, root))
        except PineUnsupported as exc:
            raise ValueError(f"The engine cannot run research's copy of this script yet: {exc}") from exc
        taken = {slot["trader"] for slot in slots}
        trader = next(name for name in TRADERS if name not in taken)
        feed = FEED_TV
        # Fifteen days more than the Strategy Tester's 30: started on 60 different days, NQV5 asked for the same orders
        # as a year-long run after 16 days at the median and 30.4 at the longest (measured 2026-12-24).
        since = tester_range()[0] - 15 * 86400
        since_label = datetime.fromtimestamp(since, ET).strftime("%Y-%m-%d %H:%M")
        now = time.time()
        slot = {
            "id": str(card["id"]),
            "title": _title(text) or str(card.get("title") or "Strategy"),
            "contract": contract,
            "root": root,
            "timeframe": timeframe,
            "account": str(card.get("account") or PAPER),
            "order_instrument": str(card.get("order_instrument") or "").strip() or front_month(root),
            "trader": trader,
            "feed": feed,
            "source": text,
            "since": since,
            "since_label": since_label,
            "started": _clock(now),
            "started_epoch": int(now),
            "was_locked": bool(card.get("locked")),
            "handled": [],
            "trades": 0,
            "wins": 0,
            "realized": 0.0,
            "last_bar": None,
            "note": "",
        }
        card["locked"] = True
        card["order_instrument"] = slot["order_instrument"]
        book["active_strategies"] = cards
        book["executing"] = slots + [slot]
        save(book)
    note = (
        f"{trader} is executing {slot['title']} on the {timeframe} {contract} chart, on the paper account from the desk chart. "
        "The script runs on the bars since the download and every new desk candle. "
        "A position the script is still in is taken at the latest price. A trade it already closed is not replayed."
    )
    board.post(trader, note, kind="report", channel=trader)
    board.log(trader, f"Executing {slot['title']}")
    _queue(board, slot["id"])
    return slot


def close_paper(board, slot_id: str, reason: str) -> None:
    """Close the strategy's open paper trade at the newest price, when an account takes the strategy over."""
    slot = _slot(load(), slot_id)
    if slot is None:
        return
    _key, position = _held(load(), slot_id)
    if position is None:
        return
    side = 1 if int(position.get("contracts") or 0) > 0 else -1
    last = float(position.get("last_price") or position.get("average_price") or 0)
    _exit(board, slot_id, {
        "price": last - TICK_SIZE.get(slot["root"], 0.25) * side,
        "time": time.time(),
        "signal": "Stopped",
        "fee": float(position.get("entry_fee") or 0),
        "reason": reason,
    })


def available_trader(book: dict | None = None) -> str | None:
    """The trader who is not executing a strategy. The floor trader is first when both are free."""
    taken = {slot.get("trader") for slot in _slots(book if book is not None else load())}
    return next((name for name in TRADERS if name not in taken), None)


def stop(board, card_id: str) -> dict:
    """Stop executing a card. An open paper trade is closed first."""
    from futuresfund import account_trader

    with BOOK_LOCK:
        book = load()
        slot = _slot(book, card_id)
        if slot is None:
            raise ValueError("That strategy is not executing.")
        account_trader.refuse_stop(book, slot["id"])
    close_paper(board, slot["id"], "Stopped from the active strategy page.")
    with BOOK_LOCK:
        book = load()
        account_trader.refuse_stop(book, slot["id"])   # the owner may have turned it on since
        book["executing"] = [row for row in _slots(book) if row["id"] != slot["id"]]
        for card in book.get("active_strategies") or []:
            if str(card.get("id")) == slot["id"] and not slot.get("was_locked"):
                card["locked"] = False
        save(book)
    note = f"{slot['trader']} stopped executing {slot['title']}. {slot.get('trades') or 0} closed trades, realized {round(float(slot.get('realized') or 0), 2)}."
    board.post(slot["trader"], note, kind="report", channel=slot["trader"])
    board.log(slot["trader"], f"Stopped {slot['title']}")
    return {"ok": True, "note": note}


def resume(board) -> None:
    """After the desk restarts, the traders go on executing what they were executing."""
    for slot in _slots(load()):
        text = (
            f"The desk restarted. {slot['trader']} is still executing {slot['title']} on the {slot['timeframe']} {slot['contract']} chart from {'NinjaTrader' if _feed(slot) == FEED_NT else 'TradingView'}."
        )
        board.post(slot["trader"], text, kind="report", channel=slot["trader"])
        _queue(board, slot["id"])


def on_candle(board, signal: dict) -> None:
    """Ingestion recorded a candle. Each trader whose strategy is on that contract checks the script."""
    try:
        root = root_of(str(signal.get("instrument") or ""))
    except ValueError:
        return
    for slot in _slots(load()):
        if slot.get("root") == root:
            _queue(board, slot["id"])


# The trader's work on each candle.


def _execution_series(root: str, frame: str, since: int = 0, *, feed: str = FEED_TV, instrument: str = "") -> list[dict]:
    """The chart from since on: the downloaded bars, then every closed bar made of this trader's live candles.

    Both traders add closed minutes from the desk chart. The bar still forming is left off; its minutes are what
    the script's orders are checked against. A bar is closed when its last minute, or a later one, has arrived.
    The bars of the last two hours that came from live candles are made again from them on every look, because the
    chart in memory builds its newest bar by the clock, up to a minute before the last candle of it arrives, and
    keeps it for 15 minutes. A Yahoo bar that ends after the newest live candle is left out for the same reason:
    Yahoo lists the bar still forming as one flat price. "inner" is the bar's own minutes, so the engine fills
    every bar of the run in the order it traded and does not change its mind when the chart is read again.
    """
    # The trader reads the uncut chart (research_bars.full_series): the quarantine is for research, not for trading.
    from futuresfund.research_bars import _fold, _live, full_series

    rows, last = _downloaded(root, frame, full_series, int(since or 0))
    width = WIDTH[frame]
    if feed == FEED_NT:
        live = _ninja_minutes(instrument or front_month(root), last)
        first = last + 1
    else:
        live = {int(epoch): row for epoch, row in _live(root).items()}
        _read[root] = (time.monotonic(), live)
        made = [int(row["t"]) for row in rows[-(_REMADE_SECONDS // width):] if row.get("source") == "alert"]
        first = made[0] if made else last + 1
    heard = max(live) + 60 if live else 0
    known = max(heard, next((int(row["t"]) + width for row in reversed(rows) if row.get("source") != "yahoo"), 0))
    series = []
    for row in rows:
        epoch = int(row["t"])
        if row.get("source") == "alert" and epoch >= first and any(minute in live for minute in range(epoch, epoch + width, 60)):
            continue   # a bar whose candles cannot be read now stays as it was
        if row.get("source") == "yahoo" and epoch + width > known and live:
            continue
        series.append(dict(row))
    newer = {epoch: row for epoch, row in live.items() if epoch >= first}
    have = {int(row["t"]) for row in series if int(row["t"]) >= first}
    added = []
    for epoch, row in sorted(_fold(newer, width, partial=True).items()):
        if int(epoch) < first or int(epoch) in have or int(epoch) + width > heard:
            continue
        added.append({
            "t": int(epoch),
            "o": row[0],
            "h": row[1],
            "l": row[2],
            "c": row[3],
            "v": row[4],
            "source": "ninjatrader" if feed == FEED_NT else "live",
            "inner": [(minute, *newer[minute][:4]) for minute in range(int(epoch), int(epoch) + width, 60) if minute in newer],
        })
    if added and series and int(series[-1]["t"]) > added[0]["t"]:
        return sorted([*series, *added], key=lambda row: int(row["t"]))
    return series + added


def _with_minutes(rows: list[dict], root: str, width: int) -> list[dict]:
    """The bars with the 1-minute candles each was made of ("inner"), where the desk has them and they add up to the bar."""
    from futuresfund.research_bars import _historical, _live

    kinds = {row.get("source") for row in rows}
    try:
        old = (_historical(root) or {}) if kinds & {"databento", "tradingview"} else {}
        live = _live(root) if "alert" in kinds else {}
    except (OSError, ValueError, TypeError, KeyError):
        return rows
    found = []
    for row in rows:
        epoch = int(row["t"])
        made_of = live if row.get("source") == "alert" else old
        inner = [(minute, *made_of[minute][:4]) for minute in range(epoch, epoch + width, 60) if minute in made_of]
        if inner and (inner[0][1], max(m[2] for m in inner), min(m[3] for m in inner), inner[-1][4]) == (row["o"], row["h"], row["l"], row["c"]):
            row = {**row, "inner": inner}
        found.append(row)
    return found


def _downloaded(root: str, frame: str, read_series, since: int) -> tuple[list[dict], int]:
    """The downloaded bars from since on, and the epoch of the download's last bar.

    read_series is research_bars.full_series, the uncut chart. A trading engine process keeps
    the bars for a few minutes. The live candles after the download are added on every run.
    """
    import bisect

    key = (root, frame, since)
    if _CHART_SECONDS > 0:
        kept = _charts.get(key)
        if kept is not None and time.time() - kept[0] < _CHART_SECONDS:
            return kept[1], kept[2]
    rows = read_series(root, frame)
    last = int(rows[-1]["t"]) if rows else 0
    if since:
        rows = rows[bisect.bisect_left(rows, since, key=lambda row: int(row["t"])):]
        rows = _with_minutes(rows, root, WIDTH[frame])
    if _CHART_SECONDS > 0:
        _charts.pop(key, None)
        while len(_charts) >= _RUNS_KEPT:
            _charts.pop(next(iter(_charts)))
        _charts[key] = (time.time(), rows, last)
    return rows, last


def _loss_cap(own: str | None = None) -> float:
    """The desk stop under every live trade, in dollars a contract: risk_style.LIVE_STOP_CAP, $700.

    own is the text of the strategy the owner trades on an account: it is held to the stop_dollars it
    declares, on paper and on the account alike, because the owner picks the contracts and the script's
    stop is the owner's (2026-12-24). A script that declares none keeps the desk's.

    It does not follow the research cap on the full-size chart (risk_style.STOP_CAP), because the
    traders still send full-size orders. Costs come on top of a stop, so $700 keeps a stopped trade
    inside the $750 single-trade limit.
    It is a cap (Broker.cap_loss), not a rewrite of the script's exit: a trade that never reaches it
    fills exactly as in research. It sets no target and no trail.
    """
    from futuresfund.risk_style import LIVE_STOP_CAP

    if own:
        from futuresfund.book import _named_dollars

        named = _named_dollars(own)
        if named and named[0] > 0:
            return float(named[0])
    return float(LIVE_STOP_CAP)


def live_script(source: str, root: str) -> str:
    """The script a trader runs: the copy research proved, not the card as pasted.

    Research runs script_as_run's copy: the standard session, an ATR exit converted to the dollar
    stop, the script's own exit with the open-loss backstop or the desk's risk block, and the desk's
    risk values where the script sets none. The trader runs that same copy, so a script that declares
    a $250 stop trades a $250 stop live, as its proving runs did.
    """
    key = (hashlib.sha1(source.encode("utf-8", errors="replace")).hexdigest(), root)
    copy = _copies.get(key)
    if copy is None:
        from futuresfund.backtrader_engine import script_as_run
        from futuresfund.risk_style import live_copy
        # Loaded before the switch: strategy_team builds RISK_BLOCK, research's template, when it loads.
        import futuresfund.strategy_team  # noqa: F401

        # The live values, not research's: the traders still send full-size orders (owner, 2026-11-12).
        with live_copy():
            copy = script_as_run(source, None, root)
        while len(_copies) >= _RUNS_KEPT:
            _copies.pop(next(iter(_copies)))
        _copies[key] = copy
    return copy


def script_run(source: str, root: str, frame: str, since: int, *, feed: str = FEED_TV, instrument: str = "", own_stop: bool = False) -> dict:
    """The script on the chart since the trader's start: what it did, and the newest bar it saw.

    The trader's trading engine process runs this. Everything returned is plain
    data, so it crosses back to the desk's trader thread. "minutes" are the finished
    1-minute candles after the newest finished bar and "forming" what they did to the
    script's orders. own_stop holds a trade to the script's own dollar stop in place of
    the desk's $700, for the strategy the owner trades on an account.
    """
    from futuresfund.backtrader_engine import Bar

    series = _execution_series(root, frame, int(since), feed=feed, instrument=instrument)
    rows = [row for row in series if int(row["t"]) >= int(since)]
    bars = [Bar(int(row["t"]), float(row["o"]), float(row["h"]), float(row["l"]), float(row["c"]), float(row["v"])) for row in rows]
    if not bars:
        return {"count": 0}
    last = bars[-1]
    newest = (last.epoch, last.o, last.h, last.l, last.c, last.v)
    cap = _loss_cap(source if own_stop else None)
    key = (hashlib.sha1(source.encode("utf-8", errors="replace")).hexdigest(), root, frame, int(since), feed, cap)
    # Every bar, not only the newest: a candle that came late, or a filled hole, changes a bar behind it.
    stamp = (len(bars), newest, hash(tuple((bar.epoch, bar.o, bar.h, bar.l, bar.c, bar.v) for bar in bars)))
    cached = _runs.get(key)
    if cached is None or cached[0] != stamp:
        cached = (stamp, *_finished_run(source, root, frame, rows, bars, cap))
        _runs.pop(key, None)
        while len(_runs) >= _RUNS_KEPT:
            _runs.pop(next(iter(_runs)))
        _runs[key] = cached
    _stamp, state, broker = cached
    after = last.epoch + WIDTH[frame]
    if feed == FEED_NT:
        minutes = [(epoch, *row[:4]) for epoch, row in sorted(_ninja_minutes(instrument, after).items())]
    else:
        minutes = _minutes(root, after)
    return {
        "count": len(bars), "last": newest, "state": state, "minutes": minutes, "forming": _forming(broker, minutes, WIDTH[frame]),
        "hole": _hole(root, [bar.epoch for bar in bars], [row[0] for row in minutes], WIDTH[frame]),
    }


def _hole(root: str, bars: list[int], minutes: list[int], width: int) -> list[int] | None:
    """The newest stretch of the last 36 hours of trading with no bar though the market was open, as [from, to], or None.

    The candles stop coming at times: in the 60 days to 2026-12-24 a third of the market's minutes never came live, a
    day session at a time. The script's ranges, averages and levels are worked out of these bars, so after a hole they
    are not the ones on the TradingView chart until it is filled. The hours are counted in
    bars, so that on a Monday they reach back into Friday; an open hole changed NQV5's orders for up to 29 hours.
    Less than 15 minutes is let go unless it holds the 9:30 bar: Yahoo's bars, which fill the holes, leave out midnight
    and the first two bars of a Sunday. One lost bar at any time changed no entry in 20 tries, the 9:30 bar 6 of 20.
    """
    from futuresfund.research_bars import candle_due

    if not bars:
        return None
    stamps = bars[-(36 * 3600 // width):]
    if minutes:
        stamps.append(minutes[0] - minutes[0] % width)
    for before, after in zip(reversed(stamps[:-1]), reversed(stamps[1:])):
        if after - before <= width:
            continue
        missing = [epoch for epoch in range(before + width, after, width) if candle_due(epoch, root)]
        opening = [epoch for epoch in missing if 0 <= 570 - (datetime.fromtimestamp(epoch, ET).hour * 60 + datetime.fromtimestamp(epoch, ET).minute) < width / 60]
        if len(missing) * width >= 900 or opening:
            return [missing[0], after]
    return None


def _finished_run(source: str, root: str, frame: str, rows: list[dict], bars: list, cap: float) -> tuple[dict, object]:
    """The script over the finished bars: its state as plain data, and the broker that holds its orders."""
    from futuresfund.pine_runtime import run_pine_live

    inner = {int(row["t"]): [_Candle(*minute) for minute in row["inner"]] for row in rows if row.get("inner")}
    state = run_pine_live(live_script(source, root), bars, None, root=root, timeframe=frame, loss_cap=cap, inner=inner)
    broker = state.pop("broker")
    state["pricing"] = {
        "point": broker.point,
        "commission": broker.commission,
        "commission_type": broker.commission_type,
        "tick": broker.tick,
        "slip": broker.slip,
        "on_close": broker.on_close,
    }
    state["risk"] = broker._risk
    state["cap"] = broker._cap
    return state, broker


def _forming(broker, minutes: list[tuple], width: int) -> dict | None:
    """What the bar still forming has done to the script's orders, from the 1-minute candles it has so far.

    The engine fills a copy of its broker on them (Broker.inside), so a stop or limit entry the script
    is waiting on, and the exit after it, are known a minute after they trade and are the same trades
    the engine lists once the bar has closed.
    """
    from futuresfund.backtrader_engine import Bar

    if not minutes:
        return None
    start = int(minutes[0][0]) - int(minutes[0][0]) % width
    candles = [_Candle(*row[:5]) for row in minutes if start <= int(row[0]) < start + width]
    bar = Bar(start, candles[0].o, max(row.h for row in candles), min(row.l for row in candles), candles[-1].c, 0.0)
    twin = broker.inside(bar, candles)
    return {
        "epoch": start,
        "trades": [dict(trade) for trade in twin.trades[len(broker.trades):]],
        "open": dict(twin.open_trade) if twin.open_trade else None,
        "pending": twin.pending(),
    }


def _priced(state: dict) -> dict:
    """The script's state with a broker for its commission and exit prices, as run_pine_live returns it."""
    from futuresfund.tv_broker import Broker

    pricing = state.get("pricing") or {}
    broker = Broker(
        [],
        float(pricing.get("point") or 0),
        float(pricing.get("commission") or 0),
        0,
        tick=float(pricing.get("tick") or 0.25),
        on_close=bool(pricing.get("on_close")),
        commission_type=str(pricing.get("commission_type") or "cash_per_contract"),
    )
    broker.slip = float(pricing.get("slip") or 0)
    if state.get("risk"):
        broker.arm_risk(state["risk"])
    if state.get("cap"):
        broker.cap_loss(state["cap"])
    return {**state, "broker": broker}


def evaluate(board, slot_id: str) -> list[dict]:
    """Run the script on the newest bars in the trader's trading engine, then do what it did.

    The strategy the owner trades on an account publishes its plan. While the account is on, that is all:
    the program beside TradingView trades it and nothing is booked on paper.
    """
    from futuresfund import account_trader
    from futuresfund.backtrader_engine import Bar
    from futuresfund.trading_engine import ScriptStopped, run_for_trader

    book = load()
    slot = _slot(book, slot_id)
    if slot is None:
        return []
    chosen = account_trader.trades(book, slot_id)
    root, frame = slot["root"], slot["timeframe"]
    feed = _feed(slot)
    instrument = str(slot.get("order_instrument") or "").strip() or front_month(root)
    board.set_task(slot["trader"], f"Checking {slot['title']} on the {frame} {slot['contract']} chart.", working=True)
    width = WIDTH[frame]
    try:
        run = run_for_trader(slot["trader"], slot["source"], root, frame, int(slot["since"]), feed=feed, instrument=instrument, own_stop=chosen)
    except ScriptStopped as exc:
        note = f"The script stopped on the newest bars: {exc}"
        if slot.get("note") != note:
            board.post(slot["trader"], f"{slot['title']}: {note}", kind="error", channel=slot["trader"])
        _update(slot_id, note=note)
        if chosen:
            account_trader.no_plan(slot_id, note)
        return []
    if not run.get("count"):
        if feed == FEED_NT:
            _report_feed(board, slot_id, instrument, int(slot["since"]))
        note = f"No {frame} {slot['contract']} bars since {slot.get('since_label')} yet."
        _update(slot_id, note=note)
        if chosen:
            account_trader.no_plan(slot_id, note)
        return []
    bars = [Bar(*run["last"])]
    state = {**_priced(run["state"]), "forming": run.get("forming"), "hole": run.get("hole")}
    # The minutes the engine used, so the trades below and the ones it lists come from the same candles.
    minutes = run.get("minutes")
    if minutes is None:
        minutes = _minutes(root, bars[-1].epoch + width)
    if chosen:
        account_trader.publish(slot, state, bars[-1].epoch, width, minutes)
        if state["hole"]:
            from futuresfund.yahoo_bars import fill_soon

            fill_soon(root)
    with BOOK_LOCK:
        book = load()
        slot = _slot(book, slot_id)
        if slot is None:
            return []
        _key, held = _held(book, slot_id)
        on = account_trader.is_on(book, slot_id)
        limit = _loss_limit(book, held)
    actions = [] if on else decide(slot, held, state, bars, minutes, width, loss_limit=limit)
    first = slot.get("last_bar") is None
    for action in actions:
        _apply(board, slot_id, action)
    waiting = waiting_text(state)
    note = None
    if first and not actions:
        note = _waiting_note(waiting)
        board.post(slot["trader"], f"{slot['title']}: {note}", kind="report", channel=slot["trader"])
    _update(slot_id, last_bar=bars[-1].epoch, note=note, waiting=waiting)
    if feed == FEED_NT:
        _report_feed(board, slot_id, instrument, bars[-1].epoch)
        _compare(board, slot_id)
    when = _clock(bars[-1].epoch)
    if actions:
        board.set_task(slot["trader"], f"{slot['title']}: working the {frame} {slot['contract']} chart. Last bar {when}.", working=True)
    else:
        watching = waiting or note or slot.get("note") or _waiting_note("")
        board.set_task(
            slot["trader"],
            f"{slot['title']} on the {frame} {slot['contract']} chart. Checked {_now()}. Last bar {when}. {watching}",
            working=False,
        )
    return actions


def mark_of(trade: dict) -> int:
    """The number the desk knows a trade by: its bar's time in milliseconds, plus which trade a stop or limit entry
    opened inside that bar (1 is the first), because the script can open another at the same bar's close."""
    return int(trade["entry_ms"]) + int(trade.get("inside") or 0)


def filled_at(trade: dict, width: int, on_close: bool) -> int:
    """When the trade was filled: the minute inside the bar, the bar's close, or its open, in epoch seconds."""
    if trade.get("inside"):
        return int(trade.get("entry_minute") or int(trade["entry_ms"]) // 1000)
    return int(trade["entry_ms"]) // 1000 + (width if on_close else 0)


def decide(slot: dict, held: dict | None, state: dict, bars: list, minutes: list[tuple], width: int, *, loss_limit: float | None = None) -> list[dict]:
    """What the trader does on paper after this candle.

    held is the desk's open paper trade for this strategy, or None. minutes are the
    1-minute candles (epoch, open, high, low, close) after the newest finished
    bar, and state["forming"] is what the engine says those minutes did to the
    script's waiting orders. An entry the script waits on is taken in the minute
    its price trades, at the engine's fill, so it is the trade the engine lists
    when the bar has closed. Trades filled up to slot["fresh_from"] belong to the
    account the strategy was trading, and paper does not take them over.
    """
    from futuresfund.tv_broker import bar_path, touch

    trades = state["trades"]
    engine_open = state["open"]
    pending = state["pending"]
    forming = state.get("forming") or {}
    on_close = state["on_close"]
    slip = float(state["slip"])
    broker = state.get("broker")
    handled = set(int(value) for value in slot.get("handled") or [])
    started = int(slot["started_epoch"])
    fresh_from = int(slot.get("fresh_from") or 0)
    bar_end = bars[-1].epoch + width
    last_price = float(minutes[-1][4]) if minutes else float(bars[-1].c)
    market_time = (minutes[-1][0] + 60) if minutes else bar_end
    actions: list[dict] = []

    def filled(trade: dict) -> int:
        return filled_at(trade, width, on_close)

    def passed_over(trade: dict) -> bool:
        return bool(fresh_from) and filled(trade) <= fresh_from

    def fee(price: float, qty: int) -> float:
        return float(broker.fee(price, qty)) if broker is not None else 0.0

    def ended(trade: dict) -> dict:
        """The exit the engine lists for one of its closed trades."""
        return {
            "price": float(trade["exit_price"]),
            "time": int(trade.get("exit_minute") or int(trade["exit_ms"]) // 1000),
            "signal": trade["exit_signal"],
            "fee": round(float(trade["commission"]) - float(trade["entry_fee"]), 2),
            "reason": f"The script closed the trade: {trade['exit_signal']}.",
        }

    def entered(trade: dict, orders: dict) -> dict:
        """The entry the engine lists for one of its trades, with the stop and target it holds now."""
        side = 1 if trade["size"] > 0 else -1
        price = float(trade["entry_price"])
        exit_levels = orders.get("exit") or {}
        stop = exit_levels.get("stop")
        return {
            "do": "enter",
            "entry_ms": mark_of(trade),
            "side": side,
            "qty": abs(int(trade["size"])),
            "price": price,
            "time": filled(trade),
            "signal": trade["entry_signal"],
            "fee": float(trade["entry_fee"]),
            "stop": broker.cap_stop(price, side, stop) if broker is not None else stop,
            "limit": exit_levels.get("limit"),
        }

    if held is not None:
        side = 1 if int(held["contracts"]) > 0 else -1
        qty = abs(int(held["contracts"]))
        mine = int(held.get("entry_ms") or 0)
        handled.add(mine)

        def is_mine(trade: dict | None) -> bool:
            return bool(trade) and mark_of(trade) == mine and (trade["size"] > 0) == (side > 0)

        closed = next((trade for trade in trades if is_mine(trade)), None)
        levels = (held.get("stop"), held.get("take_profit"))
        exiting = None
        walked = False   # the engine has already checked the forming bar's minutes for this trade
        if closed is not None:
            exiting = ended(closed)
        elif engine_open is not None and mark_of(engine_open) == mine:
            if pending.get("exit"):
                levels = (pending["exit"]["stop"], pending["exit"]["limit"])
        elif mine >= bar_end * 1000:
            if is_mine(forming.get("open")):
                walked = True
                order = (forming.get("pending") or {}).get("exit")
                if order:
                    levels = (order["stop"], order["limit"])
        elif engine_open is not None and (engine_open["size"] > 0) == (side > 0):
            actions.append({"do": "adopt", "entry_ms": mark_of(engine_open)})
            if pending.get("exit"):
                levels = (pending["exit"]["stop"], pending["exit"]["limit"])
        else:
            exiting = {
                "price": last_price - slip * side,
                "time": market_time,
                "signal": "Script flat",
                "fee": fee(last_price, qty),
                "reason": "On the newest bars the script holds no trade like this one, so the trader closed it.",
            }
        if broker is not None and held.get("average_price") is not None:
            # The desk stop is measured from the desk's own fill, which a late entry takes above the script's.
            levels = (broker.cap_stop(float(held["average_price"]), side, levels[0]), levels[1])
        if exiting is None and _must_be_flat(held, market_time, on_close, width):
            exiting = {
                "price": last_price - slip * side,
                "time": market_time,
                "signal": "Halt",
                "fee": fee(last_price, qty),
                "reason": "No risk is held from 4:45pm ET until the 6:00pm open.",
            }
        if exiting is None and loss_limit is not None:
            point = float(POINT_VALUE.get(slot["root"], 50))
            loss = -(last_price - float(held["average_price"])) * side * qty * point
            if loss >= loss_limit:
                exiting = {
                    "price": last_price - slip * side,
                    "time": market_time,
                    "signal": "Drawdown",
                    "fee": fee(last_price, qty),
                    "reason": f"The open loss of ${loss:,.2f} reached the account's ${loss_limit:,.0f} drawdown.",
                }
        if exiting is None and not on_close and engine_open is not None and mark_of(engine_open) == mine:
            for order in pending.get("queued") or []:
                closing = order["kind"] == "close" and order.get("id") in (None, engine_open.get("entry_id", engine_open["entry_signal"]))
                flipping = order["kind"] == "entry" and (order["side"] > 0) != (side > 0)
                if not (closing or flipping):
                    continue
                opening = next((row for row in minutes if int(row[0]) == bar_end), None)
                if opening is not None:
                    price = float(opening[1])
                    exiting = {
                        "price": price - slip * side,
                        "time": bar_end,
                        "signal": order.get("comment") or order.get("id") or "Close",
                        "fee": fee(price, qty),
                        "reason": "The script closed the trade at the next bar's open.",
                    }
                break
        if exiting is None and not walked:
            # A trade a waiting order opened inside a bar is checked from the minute after the one that filled it.
            since = int(held.get("filled") or mine // 1000) + 60 if mine % 1000 else mine // 1000 + (width if on_close else 0)
            watch_from = max(bar_end, since if mine else bar_end)
            stop, limit = levels
            for row in minutes:
                if int(row[0]) < watch_from:
                    continue
                candle = _Candle(*row)
                hit = None
                for price in bar_path(candle):
                    hit = touch(stop, limit, side, price, price == candle.o, slip)
                    if hit is not None:
                        break
                if hit is not None:
                    # The trade list's signal for the side that filled, as the engine's own list names it.
                    exit_order = pending.get("exit") or {}
                    # A trade that opened in the bar still forming is not in pending yet: the engine's own exit names it.
                    over = next((trade for trade in forming.get("trades") or [] if is_mine(trade) and round(float(trade["exit_price"]), 2) == round(hit[0], 2)), None)
                    exiting = {
                        "price": hit[0],
                        "time": int(row[0]),
                        "signal": over["exit_signal"] if over else exit_order.get("label_loss" if hit[1] == "stop" else "label_profit") or exit_order.get("label") or hit[1],
                        "fee": fee(hit[0], qty),
                        "reason": f"The {hit[1]} at {stop if hit[1] == 'stop' else limit} was reached in the {_clock(int(row[0]))} minute.",
                    }
                    break
        if exiting is None:
            # Its stop or target inside the bar it opened in, or a waiting entry on the other side that turned it round.
            over = next((trade for trade in forming.get("trades") or [] if is_mine(trade)), None)
            if over is not None:
                exiting = ended(over)
        if exiting is not None:
            exiting["do"] = "exit"
            actions.append(exiting)
            held = None
        elif levels != (held.get("stop"), held.get("take_profit")):
            actions.append({"do": "levels", "stop": levels[0], "limit": levels[1]})

    if held is not None:
        return actions
    for trade in trades:
        mark = mark_of(trade)
        if mark in handled or filled(trade) <= started or passed_over(trade):
            continue
        handled.add(mark)
        if trade.get("inside") and int(trade["exit_ms"]) >= bars[-1].epoch * 1000 and not halt_window(filled(trade)):
            # A waiting entry that filled and was closed in the bar's last minute: the desk hears of both at once.
            actions.extend([entered(trade, {}), {**ended(trade), "do": "exit"}])
            continue
        actions.append({"do": "skip", "entry_ms": mark, "reason": f"The script opened and closed a trade at {trade['entry_time']} between candles the desk received, so it was not taken."})
    if engine_open is not None and not passed_over(engine_open):
        mark = mark_of(engine_open)
        if mark not in handled:
            side = 1 if engine_open["size"] > 0 else -1
            fresh = filled(engine_open) > started
            entered_in_halt = halt_window(filled(engine_open))
            if fresh and (entered_in_halt or halt_window(market_time)):
                actions.append({"do": "skip", "entry_ms": mark, "reason": "The script entered inside the 4:45pm to 6:00pm ET window, so the trader did not take it."})
                return actions
            if not fresh and (entered_in_halt or halt_window(market_time)):
                actions.append({"do": "skip", "entry_ms": mark, "reason": "The session is closed from 4:45pm ET, so the trader does not open a trade."})
                return actions
            entry = entered(engine_open, pending)
            if not fresh:
                entry["price"] = last_price + slip * side
                entry["time"] = market_time
                if broker is not None:
                    entry["stop"] = broker.cap_stop(entry["price"], side, (pending.get("exit") or {}).get("stop"))
            actions.append(entry)
            return actions
    for trade in [*(forming.get("trades") or []), forming.get("open")]:
        # What a waiting entry did inside the bar still forming: opened, or opened and already closed.
        if not trade or not trade.get("inside") or int(trade["entry_ms"]) < bar_end * 1000:
            continue
        mark = mark_of(trade)
        if mark in handled or passed_over(trade):
            continue
        handled.add(mark)
        over = trade.get("exit_ms") is not None
        fresh = filled(trade) + 60 > started
        if halt_window(filled(trade)) or halt_window(market_time):
            actions.append({"do": "skip", "entry_ms": mark, "reason": "The script entered inside the 4:45pm to 6:00pm ET window, so the trader did not take it."})
            continue
        if not fresh and over:
            continue
        entry = entered(trade, {} if over else forming.get("pending") or {})
        if not fresh:
            entry["price"] = last_price + slip * entry["side"]
            entry["time"] = market_time
        actions.append(entry)
        if not over:
            return actions
        actions.append({**ended(trade), "do": "exit"})
    if not on_close:
        for order in pending.get("queued") or []:
            if order["kind"] != "entry":
                continue
            mark = bar_end * 1000
            if mark in handled:
                break
            if engine_open is not None and (engine_open["size"] > 0) == (order["side"] > 0):
                break
            side = 1 if order["side"] > 0 else -1
            if halt_window(bar_end) or halt_window(market_time):
                actions.append({"do": "skip", "entry_ms": mark, "reason": "The script entered inside the 4:45pm to 6:00pm ET window, so the trader did not take it."})
                break
            opening = next((row for row in minutes if int(row[0]) == bar_end), None)
            if opening is None or (fresh_from and bar_end <= fresh_from):
                break
            price = float(opening[1]) + slip * side
            stop = limit = None
            if order.get("exit") and broker is not None:
                stop, limit = broker.exit_levels(order["exit"], side, price)
            if broker is not None:
                stop = broker.cap_stop(price, side, stop)
            actions.append({
                "do": "enter",
                "entry_ms": mark,
                "side": side,
                "qty": int(order["qty"]),
                "price": price,
                "time": bar_end,
                "signal": order["id"],
                "fee": fee(price, int(order["qty"])),
                "stop": stop,
                "limit": limit,
            })
            break
    return actions


class _Candle:
    __slots__ = ("epoch", "o", "h", "l", "c")

    def __init__(self, epoch, o, h, l, c) -> None:
        self.epoch, self.o, self.h, self.l, self.c = int(epoch), float(o), float(h), float(l), float(c)


def _apply(board, slot_id: str, action: dict) -> None:
    kind = action["do"]
    if kind == "enter":
        _enter(board, slot_id, action)
    elif kind == "exit":
        _exit(board, slot_id, action)
    elif kind in {"levels", "adopt"}:
        with BOOK_LOCK:
            book = load()
            key, position = _held(book, slot_id)
            if position is None:
                return
            if kind == "levels":
                position["stop"] = action["stop"]
                position["take_profit"] = action["limit"]
            else:
                position["entry_ms"] = action["entry_ms"]
                _handle(book, slot_id, action["entry_ms"])
            save(book)
    elif kind == "skip":
        with BOOK_LOCK:
            book = load()
            _handle(book, slot_id, action["entry_ms"])
            slot = _slot(book, slot_id)
            if slot is not None:
                slot["note"] = action["reason"]
            save(book)
        slot = _slot(load(), slot_id)
        if slot is not None:
            board.post(slot["trader"], f"{slot['title']}: {action['reason']}", kind="report", channel=slot["trader"])


def _enter(board, slot_id: str, action: dict) -> None:
    """Book a paper entry at the script's price."""
    book = load()
    slot = _slot(book, slot_id)
    if slot is None:
        return
    side = int(action["side"])
    qty = int(action["qty"])
    word = "BUY" if side > 0 else "SELL"
    trader = slot["trader"]
    result = {"sent": False, "dry_run": False}
    price = round(float(action["price"]), 2)
    account = PAPER
    how = "filled on paper from the desk chart"
    root = slot["root"]
    stop, limit = action.get("stop"), action.get("limit")
    from futuresfund import account_trader

    with BOOK_LOCK:
        book = load()
        found = _slot(book, slot_id)
        # The owner may have turned the account on while this check was running: then the trade is the account's.
        if found is None or account_trader.is_on(book, slot_id):
            return
        book.setdefault("positions", {})[f"{account}|{slot['contract']}|{slot_id}"] = {
            "account": account,
            "instrument": slot["contract"],
            "yahoo": f"{root}=F",
            "contracts": side * qty,
            "average_price": price,
            "last_price": price,
            "updated": _now(),
            "strategy": slot["title"],
            "strategy_id": slot_id,
            "trader": trader,
            "mode": PAPER,
            "order_instrument": "",
            "entry_ms": int(action["entry_ms"]),
            "filled": int(action["time"]),
            "entry_time": _clock(action["time"]),
            "entry_signal": action.get("signal") or "",
            "entry_fee": round(float(action.get("fee") or 0), 2),
            "stop": stop,
            "take_profit": limit,
        }
        _handle(book, slot_id, action["entry_ms"])
        levels = _levels_text(stop, limit)
        reason = f"{slot['title']} {'long' if side > 0 else 'short'} {qty} {slot['contract']} at {price}, {how}.{levels}"
        _order(book, found, account, "entry", word, qty, price, result, reason)
        found["note"] = reason
        _refresh_paper(book, account, slot["contract"])
        save(book)
    board.post(trader, f"{trader}: {reason}", kind="report", channel=trader)
    board.log(trader, f"{word} {qty} {slot['contract']} for {slot['title']}")


def _exit(board, slot_id: str, action: dict) -> None:
    """Book the paper exit at the script's price."""
    with BOOK_LOCK:   # turning the account on closes the paper trade on another thread
        book = load()
        slot = _slot(book, slot_id)
        key, position = _held(book, slot_id)
        if slot is None or position is None:
            return
        trader = slot["trader"]
        contracts = int(position.get("contracts") or 0)
        side = 1 if contracts > 0 else -1
        qty = abs(contracts)
        word = "SELL" if side > 0 else "BUY"
        result: dict = {"sent": False, "dry_run": False}
        price = round(float(action["price"]), 2)
        how = "filled on paper from the desk chart"
        point = float(POINT_VALUE.get(slot["root"], 50))
        entry = float(position.get("average_price") or 0)
        fees = float(position.get("entry_fee") or 0) + float(action.get("fee") or 0)
        pnl = round((price - entry) * side * qty * point - fees, 2)
        account = position["account"]
        del book["positions"][key]
        state = _account_book(book, account)
        state["realized"] = round(float(state.get("realized") or 0) + pnl, 2)
        book.setdefault("trades", []).append({
            "time": _now(),
            "account": account,
            "instrument": slot["contract"],
            "side": "long" if side > 0 else "short",
            "qty": qty,
            "entry": entry,
            "exit": price,
            "pnl": pnl,
            "strategy": slot["title"],
            "trader": trader,
            "mode": PAPER,
            "entry_time": position.get("entry_time"),
            "exit_time": _clock(action["time"]),
            "exit_signal": action.get("signal") or "",
        })
        book["trades"] = book["trades"][-40:]
        found = _slot(book, slot_id)
        reason = f"{slot['title']} closed {qty} {slot['contract']} at {price}, {how}. P&L ${pnl:,.2f} after commission. {action.get('reason') or ''}".strip()
        if found is not None:
            found["trades"] = int(found.get("trades") or 0) + 1
            found["wins"] = int(found.get("wins") or 0) + (1 if pnl > 0 else 0)
            found["realized"] = round(float(found.get("realized") or 0) + pnl, 2)
            found["note"] = reason
        _order(book, slot, account, "exit", word, qty, price, result, reason)
        _refresh_paper(book, account, slot["contract"])
        save(book)
    board.post(trader, f"{trader}: {reason}", kind="report", channel=trader)
    board.log(trader, f"{word} {qty} {slot['contract']} to close {slot['title']}")


# The book.


def _slots(book: dict) -> list[dict]:
    return [row for row in book.get("executing") or [] if isinstance(row, dict) and row.get("id")]


def _slot(book: dict, slot_id) -> dict | None:
    return next((row for row in _slots(book) if row["id"] == str(slot_id)), None)


def _held(book: dict, slot_id) -> tuple[str | None, dict | None]:
    for key, position in (book.get("positions") or {}).items():
        if position.get("strategy_id") == str(slot_id) and int(position.get("contracts") or 0):
            return key, position
    return None, None


def _handle(book: dict, slot_id: str, entry_ms) -> None:
    slot = _slot(book, slot_id)
    if slot is None:
        return
    handled = [int(value) for value in slot.get("handled") or []]
    if int(entry_ms) not in handled:
        handled.append(int(entry_ms))
    slot["handled"] = handled[-_HANDLED_KEPT:]


def _update(slot_id: str, *, last_bar: int | None = None, note: str | None = None, waiting: str | None = None) -> None:
    with BOOK_LOCK:
        book = load()
        slot = _slot(book, slot_id)
        if slot is None:
            return
        if last_bar is not None:
            slot["last_bar"] = int(last_bar)
        if note is not None:
            slot["note"] = note
        if waiting is not None:
            slot["waiting"] = waiting
        save(book)


def _order(book: dict, slot: dict, account: str, kind: str, side: str, qty: int, price, result: dict, reason: str) -> None:
    book.setdefault("orders", []).append({
        "time": _now(),
        "account": account,
        "instrument": slot["contract"],
        "qty": qty,
        "rating": f"{slot['trader']} {kind}",
        "side": side,
        "price": price,
        "bar_time": None,
        "sent": bool(result.get("sent")),
        "dry_run": bool(result.get("dry_run")),
        "reason": reason,
    })
    book["orders"] = book["orders"][-40:]


def _loss_limit(book: dict, held: dict | None) -> float | None:
    if held is None:
        return None
    from futuresfund.prop_rules import active_limits

    try:
        return float(active_limits(_account_size(book, str(held.get("account") or PAPER)))["max_drawdown"])
    except (KeyError, TypeError, ValueError):
        return None


def _feed(slot: dict) -> str:
    """Strategy checks read the desk chart. They do not ask NinjaTrader for bars."""
    return FEED_TV


def _ninja_minutes(instrument: str, after: int) -> dict[int, tuple]:
    """Closed NinjaTrader 1-minute bars after one epoch. A minute that has not closed is left out."""
    from futuresfund.ninjatrader import recent_minutes

    rows, reason = recent_minutes(instrument, int(after))
    _ninja_minutes.reason = reason
    now = time.time()
    found = {}
    for row in rows:
        epoch = int(row["t"])
        if epoch <= int(after) or epoch + 60 > now:
            continue
        found[epoch] = (float(row["o"]), float(row["h"]), float(row["l"]), float(row["c"]), float(row.get("v") or 0))
    return found


_ninja_minutes.reason = ""


def _report_feed(board, slot_id: str, instrument: str, after: int) -> None:
    """Tell the quantitative trader once when NinjaTrader did not return bars."""
    _ninja_minutes(instrument, after)
    reason = getattr(_ninja_minutes, "reason", "")
    if not reason:
        return
    note = f"NinjaTrader bars were not read: {reason}"
    book = load()
    slot = _slot(book, slot_id)
    if slot is None or slot.get("feed_error") == note:
        return
    with BOOK_LOCK:
        book = load()
        found = _slot(book, slot_id)
        if found is None:
            return
        found["feed_error"] = note
        save(book)
    board.post(slot["trader"], f"{slot['title']}: {note}", kind="error", channel=slot["trader"])


def _compare(board, slot_id: str) -> None:
    """Say whether the quantitative trader's NinjaTrader trade matches the floor trader's TradingView trade."""
    book = load()
    slot = _slot(book, slot_id)
    if slot is None or _feed(slot) != FEED_NT:
        return
    twin = next((
        row for row in _slots(book)
        if _feed(row) == FEED_TV and row.get("title") == slot.get("title") and row.get("contract") == slot.get("contract") and row.get("timeframe") == slot.get("timeframe")
    ), None)
    _quant, quant_pos = _held(book, slot_id)
    floor_pos = None
    if twin is not None:
        _floor, floor_pos = _held(book, twin["id"])
    text = comparison_text(
        floor_pos,
        quant_pos,
        title=str(slot.get("title") or "the strategy"),
        contract=str(slot.get("contract") or ""),
        timeframe=str(slot.get("timeframe") or ""),
        tick=TICK_SIZE.get(slot.get("root"), 0.25),
        watching=twin is not None,
    )
    if text == slot.get("compare"):
        return
    with BOOK_LOCK:
        book = load()
        found = _slot(book, slot_id)
        if found is None:
            return
        found["compare"] = text
        save(book)
    board.post(slot["trader"], text, kind="report", channel=slot["trader"])


def comparison_text(floor, quant, *, title: str, contract: str, timeframe: str, tick: float, watching: bool) -> str:
    """One sentence on whether the two feeds are in the same trade."""
    chart = f"{title} {timeframe} {contract}".strip()
    if not watching:
        return f"The quantitative trader is checking {chart} on NinjaTrader bars. The floor trader is not running that same chart, so there is no TradingView trade to compare yet."
    if _same_trade(floor, quant, tick):
        return f"NinjaTrader and TradingView agree on {chart}: both {_open_label(quant)}."
    return (
        f"NinjaTrader and TradingView differ on {chart}. "
        f"TradingView is {_open_label(floor)}. NinjaTrader is {_open_label(quant)}."
    )


def _same_trade(floor, quant, tick: float) -> bool:
    left = int((floor or {}).get("contracts") or 0)
    right = int((quant or {}).get("contracts") or 0)
    if left == 0 and right == 0:
        return True
    if left == 0 or right == 0 or (left > 0) != (right > 0) or abs(left) != abs(right):
        return False
    try:
        return abs(float(floor["average_price"]) - float(quant["average_price"])) <= float(tick) + 1e-9
    except (TypeError, ValueError, KeyError):
        return False


def _open_label(position) -> str:
    contracts = int((position or {}).get("contracts") or 0)
    if contracts == 0:
        return "flat"
    side = "long" if contracts > 0 else "short"
    return f"{side} {abs(contracts)} from {position.get('average_price')} at {position.get('entry_time')} ET"


def _minutes(root: str, after: int) -> list[tuple]:
    """Ingestion's 1-minute candles from the epoch after on, oldest first.

    From the read _execution_series just made, else from the archive and the newest file together. The newest file
    alone is not enough: it is written over for every candle of every contract, and a look that catches it half
    written reads it as empty, which would say the forming bar has not traded while a position is open in it.
    """
    from futuresfund.research_bars import _live

    kept = _read.pop(root, None)
    candles = kept[1] if kept is not None and time.monotonic() - kept[0] < 5 else _live(root)
    return [(int(epoch), *(float(value) for value in row[:4])) for epoch, row in sorted(candles.items()) if int(epoch) >= after]


def waiting_text(state: dict) -> str:
    """The prices the script is waiting for while it is flat, in words. Empty when it waits for none."""
    if state.get("open") or (state.get("forming") or {}).get("open"):
        return ""
    parts = []
    for order in (state.get("pending") or {}).get("waiting") or []:
        price = order["stop"] if order.get("stop") is not None else order.get("limit")
        if price is not None:
            parts.append(f"{'buy' if order['side'] > 0 else 'sell'} at {float(price):,.2f}")
    return f"Waiting to {' or '.join(parts)}." if parts else ""


def _waiting_note(waiting: str) -> str:
    return waiting or "The script is flat. The trader waits for its next entry."


def _open_pnl(position: dict):
    try:
        point = float(POINT_VALUE[root_of(str(position.get("instrument") or ""))])
        return round((float(position["last_price"]) - float(position["average_price"])) * int(position["contracts"]) * point, 2)
    except (KeyError, TypeError, ValueError):
        return None


def _levels_text(stop, limit) -> str:
    parts = []
    if stop is not None:
        parts.append(f"stop {stop}")
    if limit is not None:
        parts.append(f"target {limit}")
    return f" The script's {' and '.join(parts)}." if parts else ""


def _title(source: str) -> str:
    import re

    match = re.search(r"strategy\s*\(\s*(?:title\s*=\s*)?\"([^\"]+)\"", source or "")
    return match.group(1).strip() if match else ""


def _clock(epoch) -> str:
    return datetime.fromtimestamp(float(epoch), timezone.utc).astimezone(ET).strftime("%Y-%m-%d %H:%M")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# One thread for each trader.


def _queue(board, slot_id: str) -> None:
    slot = _slot(load(), slot_id)
    if slot is None:
        return
    trader = slot["trader"]
    with _wait_lock:
        if slot_id in _waiting:
            return
        _waiting.add(slot_id)
        jobs = _queues.get(trader)
        if jobs is None:
            jobs = queue.Queue()
            _queues[trader] = jobs
            threading.Thread(
                target=_work,
                args=(board, trader, jobs),
                daemon=True,
                name=f"execution-{trader.lower().replace(' ', '-')}",
            ).start()
    jobs.put(slot_id)


def _work(board, trader: str, jobs: queue.Queue) -> None:
    """This trader's thread. A new candle wakes it, and it also checks on its own."""
    while True:
        try:
            slot_id = jobs.get(timeout=_WATCH_SECONDS)
        except queue.Empty:
            for slot in _slots(load()):
                if slot.get("trader") == trader:
                    _queue(board, slot["id"])
            continue
        with _wait_lock:
            _waiting.discard(slot_id)
        try:
            evaluate(board, slot_id)
        except Exception as exc:
            board.post(trader, f"The strategy check stopped: {exc}", kind="error", channel=trader)
        finally:
            jobs.task_done()

"""One account the owner names, traded by one active strategy, with one On/Off switch (owner, 2026-12-24).

On: a small program on this PC (desktop/trader.py) trades the order alerts that TradingView sends to /hooks/trades/ the
moment they arrive (take_alert), or, when the owner chooses so, the desk's own run of the strategy (publish). It watches the price in the
TradingView window and presses Buy or Sell there with the stop and target set, on the account the owner is signed in
to. What became of each order is read off the same window. Nothing goes through CrossTrade. The account
is one of two kinds:
- the owner's own account at Tradovate, by its name. NinjaTrader is only asked whether it sees the same trades.
- TradingView's own paper account, to see the program work without money. NinjaTrader never hears of that one.
Off: the program presses nothing and the strategy trades on paper in the desk (live_trading).

The desk runs in Docker and cannot see a Windows program, so the program asks the desk about once a second
(exchange): it sends what it sees and what happened, and gets the switch, the settings, and the plan back.
The switch, the open trade, and the closed trades are kept in the book, so a restart of either side keeps them.
What the program sees and the newest plan are kept in memory only: after a restart they are a second old.

Rules this module keeps:
- Only the owner turns it on, from the page on this computer. The public address is refused (server.py).
- The program must be running and its own checks must pass before the switch turns on.
- Neither side takes over the other's trade. After the switch moves, each starts flat with the next entry.
- A problem stops new entries and stays on the page until the owner presses Try again. An open trade is still
  seen to its exit.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta, timezone
from itertools import count
from pathlib import Path
from zoneinfo import ZoneInfo

from futuresfund import book as _book
from futuresfund.alert_watch import quiet
from futuresfund.book import BOOK_LOCK, load, save
from futuresfund.contracts import POINT_VALUE, TICK_SIZE
from futuresfund.exchange_days import short_day
from futuresfund.research_bars import candle_due

ET = ZoneInfo("America/New_York")
KEY = "account_trader"
# The contracts an account can trade for a strategy, by the root of the strategy's chart: the same price, full size or micro.
CONTRACTS = {
    "NQ": ("MNQ1!", "NQ1!"),
    "MNQ": ("MNQ1!", "NQ1!"),
    "ES": ("MES1!", "ES1!"),
    "GC": ("MGC1!", "GC1!"),
    "QO": ("QO1!",),
}
# The program is running when it was heard from in the last few seconds. It asks once a second.
ALIVE_SECONDS = 6.0
_ACCOUNT = re.compile(r'[^\s<>"\\…][^\x00-\x1f<>"\\…]{1,59}')   # as TradingView writes it, brackets and all, but not one it has cut
# TradingView's own paper account, by the name TradingView gives it. named keeps the owner's account while it is chosen.
PAPER = "Paper Trading"
_BLANK = {
    "source": "alerts", "account": "", "named": "", "paper": True, "strategy_id": "", "script": "", "contract": "", "qty": 1, "daily_loss": None,
    "on": False, "turn": 0, "turned": "", "turned_epoch": 0, "problem": "", "closing": False, "trial": 0,
    "trade": None, "trades": [], "seen": [], "practice": [],
}
# The owner's trial trade is one contract, with its stop and its target this many dollars away: ten points of NQ. On a
# micro it is a tenth of that. One the program has not made after TRIAL_SECONDS is let go.
TRIAL_DOLLARS = 200.0
TRIAL_SECONDS = 60
START = "To start it, open the folder futuresTradingFund in File Explorer and double-click Start account trader."
_TRADES_KEPT = 60
_SEEN_KEPT = 300
_PRACTICE_KEPT = 20

_LOCK = threading.Lock()
_program: dict = {"id": "", "seen": 0.0, "body": {}}
_plans: dict[str, dict] = {}
_alerts: deque[dict] = deque(maxlen=200)
_ALERTS_LOCK = threading.Lock()   # its own: the server's request loop takes it, and may not wait for anything else
_reasons: dict[str, str] = {}


# The saved settings.


def row_of(book: dict) -> dict:
    """The account's settings and trades from a book, with every key present."""
    saved = book.get(KEY)
    row = {**_BLANK, **(saved if isinstance(saved, dict) else {})}
    for key in ("trades", "seen", "practice"):
        row[key] = list(row[key] or [])
    return row


def trades(book: dict, strategy_id) -> bool:
    """True for the strategy the owner chose for the account, whether the switch is on or off."""
    chosen = row_of(book)["strategy_id"]
    return bool(chosen) and chosen == str(strategy_id)


def is_on(book: dict, strategy_id) -> bool:
    return bool(row_of(book)["on"]) and trades(book, strategy_id)


def holds(book: dict, account) -> bool:
    """True while the switch is on, or a trade is still open, for the account named."""
    row = row_of(book)
    return bool(row["on"] or row["trade"] or row["closing"]) and row["account"].lower() == str(account or "").strip().lower()


def takes_alerts(book: dict, account) -> bool:
    """May an order alert still trade this account? None may while the switch is on: only the program trades then."""
    row = row_of(book)
    return not (row["on"] or row["closing"] or holds(book, account))


def refuse_stop(book: dict, strategy_id) -> None:
    """The strategy an account is trading is not stopped underneath it."""
    if is_on(book, strategy_id):
        raise ValueError("This strategy is trading your account. Turn that off first, then stop it.")


def save_settings(body: dict) -> dict:
    """The account, the strategy, the contract, and the size, as the page sent them. Refused while the switch is on."""
    from futuresfund.config import max_qty

    paper = bool(body.get("paper"))
    named = " ".join(str(body.get("account") or "").split())
    paper = paper or named.lower() == PAPER.lower()
    if not _ACCOUNT.fullmatch(named) or named.lower() == PAPER.lower():
        if not paper:
            raise ValueError("Type the account's name as TradingView shows it.")
        named = ""
    account = PAPER if paper else named
    source = str(body.get("source") or "alerts")
    if source not in ("alerts", "desk"):
        raise ValueError("Choose where the signals come from.")
    contract = str(body.get("contract") or "").upper().strip()
    try:
        qty = int(body.get("qty"))
    except (TypeError, ValueError):
        raise ValueError("Type how many contracts to trade.") from None
    if not 1 <= qty <= max_qty():
        raise ValueError(f"The number of contracts must be 1 to {max_qty()}.")
    loss = body.get("daily_loss")
    if loss in (None, "", 0, "0"):
        loss = None
    else:
        try:
            loss = round(float(str(loss).replace("$", "").replace(",", "")), 2)
        except ValueError:
            raise ValueError("The most to lose in a day must be a number of dollars.") from None
        if not 0 < loss <= 1_000_000:
            raise ValueError("The most to lose in a day must be a number of dollars above zero.")
    with BOOK_LOCK:
        book = load()
        row = row_of(book)
        if row["on"]:
            raise ValueError("Turn it off before you change the account, the strategy, or the size.")
        card = _card(book, body.get("strategy_id"))
        if card is None:
            raise ValueError("Choose the strategy that trades the account.")
        allowed = contracts_for(card)
        if not allowed:
            raise ValueError(f"{card.get('title') or 'That strategy'} is on a contract this cannot trade yet.")
        if contract not in allowed:
            raise ValueError(f"Choose the contract to trade: {' or '.join(allowed)}.")
        if row["trade"] and (account.lower() != row["account"].lower() or contract != row["contract"]):
            raise ValueError(f"A trade is still open on {row['account']}. It has to be closed before you change the account or the contract.")
        row.update({"source": source, "account": account, "named": named or row["named"], "paper": paper, "strategy_id": str(card["id"]), "script": _script_mark(card), "contract": contract, "qty": qty, "daily_loss": loss})
        book[KEY] = row
        save(book)
    return row


def contracts_for(card: dict) -> tuple[str, ...]:
    from futuresfund.live_trading import CONTRACTS as CHARTS

    return CONTRACTS.get(CHARTS.get(str(card.get("instrument") or "").upper(), ""), ())


def _card(book: dict, card_id) -> dict | None:
    return next((
        row for row in book.get("active_strategies") or []
        if isinstance(row, dict) and str(row.get("id")) == str(card_id or "") and "strategy(" in str(row.get("text") or "")
    ), None)


def _script_mark(card: dict) -> str:
    """Tells one text of a script from another. On is for the one that was on the card when the owner pressed Save."""
    return hashlib.sha1(str(card["text"]).encode("utf-8", errors="replace")).hexdigest()[:12]


# The switch.


def turn_on(board, seen: dict | None = None) -> dict:
    """The owner's press. The strategy starts from flat: a trade it is already in is left to paper, which closes it now.

    seen is what the page showed when the owner pressed. An On for other settings, or from before a newer press, is refused."""
    from futuresfund import live_trading

    book = load()
    row = row_of(book)
    _refuse_old_press(row, seen)
    missing = not_ready(book, row)
    if missing:
        raise ValueError(missing[0])
    if live_trading._slot(book, row["strategy_id"]) is None:
        live_trading.start(board, row["strategy_id"])
    again = row["on"]
    now = time.time()
    with BOOK_LOCK:
        book = load()
        row = row_of(book)
        _refuse_old_press(row, seen)
        row.update({"on": True, "turn": int(row["turn"]) + 1, "turned": _clock(now), "turned_epoch": int(now), "problem": "", "closing": False, "trial": 0})
        book[KEY] = row
        slot = live_trading._slot(book, row["strategy_id"])
        if slot is not None:
            slot["fresh_from"] = int(now)
        save(book)
    if not again:
        live_trading.close_paper(board, row["strategy_id"], "Paper stopped: the strategy now trades the account.")
    note = f"{_title(book, row)} is trading {called(row['account'])}: {row['qty']} {row['contract']} through the TradingView window."
    _post(board, row, note)
    _log({"kind": "on", "turn": row["turn"], "account": tail(row["account"]), "contract": row["contract"], "qty": row["qty"]})
    return row


def ask_trial(board) -> dict:
    """The owner's press: one contract bought now with a stop and a target, and closed again, to see every step work."""
    with BOOK_LOCK:
        book = load()
        row = row_of(book)
        if not row["on"]:
            raise ValueError("Turn it on first. The trial goes the same way as the strategy's own trades.")
        if row["trade"]:
            raise ValueError("A trade is open. Try it when the account is flat.")
        if row["problem"]:
            raise ValueError(f"It has stopped taking trades: {row['problem']} Press Try again first.")
        if not running():
            raise ValueError("The Windows program is not running.")
        if time.time() - row["trial"] <= TRIAL_SECONDS:
            raise ValueError("A trial was asked for less than a minute ago. Watch the TradingView window.")
        left, most = loss_left(row), _trial_size(row)["dollars"]
        if left is not None and left < most:
            raise ValueError(f"The trial's stop can lose ${most:,.0f}, and today's limit leaves ${max(left, 0):,.0f}.")
        row["trial"] = int(time.time())
        book[KEY] = row
        save(book)
    _log({"kind": "trial asked", "account": tail(row["account"]), "contract": row["contract"]})
    return row


def _refuse_old_press(row: dict, seen: dict | None) -> None:
    if any((seen or {}).get(key) is not None and seen[key] != row[key] for key in ("turn", "account", "strategy_id", "contract", "qty")):
        raise ValueError("Something changed since this page last looked. Check the boxes, then press On again.")


def turn_off(board, *, close: bool = False) -> dict:
    """Paper takes over from the next entry. An open trade is closed first when close is set, else it is the owner's."""
    from futuresfund import live_trading

    now = time.time()
    with BOOK_LOCK:
        book = load()
        row = row_of(book)
        closing = bool(close)
        row.update({"on": False, "turn": int(row["turn"]) + 1, "turned": _clock(now), "turned_epoch": int(now), "closing": closing, "trial": 0})
        if closing or not row["trade"]:
            row["problem"] = ""   # what goes wrong from here on is told anew
        book[KEY] = row
        slot = live_trading._slot(book, row["strategy_id"])
        if slot is not None:
            slot["fresh_from"] = int(now)
        save(book)
    note = f"Trading {called(row['account'])} is off. {_title(book, row)} trades on the desk's own paper from its next entry."
    if closing:
        note += " The open trade is being closed." if row["trade"] else " Anything the program just opened on it is closed too."
        if not running():
            note += f" The Windows program is not running, so close it in {by_hand(row['account'])} yourself."
    elif row["trade"]:
        note += f" The open trade is yours now, and the desk does nothing more with it. {_its_stop(running())}"
    _post(board, row, note)
    _log({"kind": "off", "turn": row["turn"], "closing": closing})
    return {**row, "note": note}


def not_ready(book: dict, row: dict) -> list[str]:
    """What stops the switch from turning on, the first thing to fix first. Empty when it can."""
    from futuresfund import live_trading

    if not row["account"]:
        return ["Choose the account and save it first."]
    card = _card(book, row["strategy_id"])
    if card is None:
        return ["Choose the strategy that trades the account and save it first."]
    if row["script"] != _script_mark(card):
        return ["The script on the strategy's card has changed since you saved this. Look at the card, then press Save here again."]
    if row["contract"] not in contracts_for(card):
        return ["Choose the contract to trade and save it first."]
    if row["closing"]:
        return ["The last trade is still being closed. Wait until it is flat."]
    if row["trade"]:
        return [f"A trade is still open on {row['account']}. Close it first, so the strategy starts flat."]
    if live_trading._slot(book, row["strategy_id"]) is None and live_trading.available_trader(book) is None:
        return ["Two strategies are already running. Stop one, then turn this on."]
    if not running():
        return [f"The Windows program is not running. {START}"]
    return [str(check.get("text") or check.get("key")) for check in checks() if check.get("blocks") and not check.get("ok")]


def running(now: float | None = None) -> bool:
    with _LOCK:
        return bool(_program["id"]) and (now or time.time()) - _program["seen"] <= ALIVE_SECONDS


def checks() -> list[dict]:
    """What the program checked last: the window, the account and its position, the ticket, the price, and NinjaTrader."""
    with _LOCK:
        rows = _program["body"].get("checks")
    return [row for row in rows or [] if isinstance(row, dict)]


# The plan: what the script wants on the newest candles. The trader's thread writes it, the program reads it.


def publish(slot: dict, state: dict, bar: int, width: int, minutes: list) -> dict:
    plan = {
        **build_plan(state, bar, width, minutes),
        "strategy": slot["title"], "strategy_id": slot["id"], "root": slot["root"], "started": slot["started_epoch"],
    }
    with _LOCK:
        _plans[str(slot["id"])] = plan
        _reasons.pop(str(slot["id"]), None)
    return plan


def no_plan(slot_id: str, why: str) -> None:
    with _LOCK:
        _plans.pop(str(slot_id), None)
        _reasons[str(slot_id)] = why


def _plan_of(book: dict, strategy_id: str) -> tuple[dict | None, str]:
    """The newest plan of the strategy as it runs now, or None and why there is none. A plan from before it was stopped and
    started again can hold another script's orders."""
    from futuresfund.live_trading import _slot

    slot = _slot(book, strategy_id)
    with _LOCK:
        plan, why = _plans.get(strategy_id), _reasons.get(strategy_id, "")
    return (plan if plan and slot and plan["started"] == slot["started_epoch"] else None), why


def build_plan(state: dict, bar: int, width: int, minutes: list) -> dict:
    """The script's trade, the prices it waits for, and its newest closed trades, as plain data.

    bar is the newest finished bar and minutes the 1-minute candles after it. Stops and targets are prices,
    already worked out for the trade's own entry. A key names one entry: the bar it opens in, the script's
    order, and whether a waiting order opens it inside the bar. The program trades a key once, so an order it
    filled itself and the trade the script then lists are the same.
    """
    from futuresfund.live_trading import filled_at

    forming = state.get("forming") or {}
    now = forming if forming else state
    on_close = bool(state["on_close"])
    broker = state.get("broker")
    tick = broker.tick if broker is not None else 0.25
    pending = now.get("pending") or {}

    def exits(order: dict | None, side: int, price: float) -> dict:
        stop = limit = None
        if order and broker is not None:
            stop, limit = broker.exit_levels(order, side, price)
        elif order:
            stop, limit = order.get("stop"), order.get("limit")
        return {"stop": broker.cap_stop(price, side, stop) if broker is not None else stop, "limit": limit}

    def key(epoch: int, name: str, inside: bool) -> str:
        return f"{epoch}/{name}/{'in' if inside else 'close'}"

    def shown(trade: dict) -> dict:
        name = str(trade.get("entry_id") or trade["entry_signal"])
        return {
            "key": key(int(trade["entry_ms"]) // 1000, name, bool(trade.get("inside"))),
            "id": name,
            "signal": str(trade["entry_signal"]),
            "side": 1 if trade["size"] > 0 else -1,
            "price": float(trade["entry_price"]),
            "filled": filled_at(trade, width, on_close),
            "inside": bool(trade.get("inside")),
        }

    plan = {
        "bar": int(bar),
        "bar_end": int(bar) + width,
        "width": int(width),
        "seen_to": int(minutes[-1][0]) + 60 if minutes else int(bar) + width,
        "last": float(minutes[-1][4]) if minutes else None,
        "tick": tick,
        # Missing candles in the last 36 hours of trading, [from, to]: the program takes no new trade on such a chart.
        "hole": state.get("hole"),
        "trade": None,
        "waiting": [],
        "now": [],
        "closed": [],
    }
    trade = now.get("open")
    if trade:
        held = pending.get("exit") or {}
        plan["trade"] = {**shown(trade), "stop": held.get("stop"), "limit": held.get("limit")}
    for order in pending.get("waiting") or []:
        price = order["stop"] if order.get("stop") is not None else order.get("limit")
        if price is None:
            continue
        side = 1 if order["side"] > 0 else -1
        plan["waiting"].append({
            "key": key(plan["bar_end"], str(order["id"]), True),
            "id": str(order["id"]),
            "signal": str(order.get("comment") or order["id"]),
            "side": side,
            "kind": "stop" if order.get("stop") is not None else "limit",
            "price": float(price),
            **exits(order.get("exit"), side, float(price)),
        })
    if not on_close and not forming:
        # A script that trades at the next bar's open: what it queued is due now.
        for order in pending.get("queued") or []:
            if order["kind"] != "entry":
                plan["now"].append({"kind": "close", "id": order.get("id"), "signal": str(order.get("comment") or "Close")})
                continue
            side = 1 if order["side"] > 0 else -1
            price = plan["last"] if plan["last"] is not None else float(state.get("close") or 0)
            plan["now"].append({"kind": "entry", "key": key(plan["bar_end"], str(order["id"]), False), "id": str(order["id"]), "side": side, "price": price, **exits(order.get("exit"), side, price)})
    for done in [*state["trades"][-6:], *(forming.get("trades") or [])][-6:]:
        plan["closed"].append({
            **shown(done),
            "exit_price": float(done["exit_price"]),
            "exit_signal": str(done["exit_signal"]),
            "at": int(done.get("exit_minute") or int(done["exit_ms"]) // 1000 + (0 if done.get("exit_minute") else width)),
        })
    return plan


# TradingView's alerts (owner, 2026-12-24): the script's own order message, as TradingView posts it to /hooks/trades/. It says
# at once what the script did, so nothing waits for a candle or for the desk's own run of the script.


def take_alert(raw: str, now: float | None = None) -> bool:
    """Keep one order message for the program. False for one that cannot be read, and for the same one sent again."""
    from futuresfund.script_trades import _SIDES, _fields, _number, parse

    try:
        alert, fields = parse(raw), _fields(raw)
    except ValueError:
        return False
    now = now or time.time()

    def level(*names: str) -> float | None:
        """A price near the trade's own. CrossTrade also takes a distance in stop_loss, and that is no price."""
        values = [_number(fields.get(name)) for name in names]
        return next((value for value in values if value and alert["price"] and abs(value - alert["price"]) < 0.1 * alert["price"]), None)

    before = alert["prev_market_position"]
    said = {
        "root": alert["root"], "accounts": alert["accounts"], "side": _SIDES[alert["market_position"]],
        "prev": _SIDES[before] if before else None, "action": alert["action"], "qty": int(min(alert["qty"] or 1, 1000)) or 1, "price": alert["price"],
        "stop": level("desk_stop", "stop_loss"), "limit": level("desk_target", "take_profit"), "signal": str(fields.get("signal") or "")[:60],
    }
    with _ALERTS_LOCK:
        for old in reversed(_alerts):
            if now - old["at"] > 20:
                break
            if {key: old[key] for key in said} == said:
                return False
        newest = _alerts[-1]["n"] if _alerts else 0
        _alerts.append({**said, "n": max(newest + 1, int(now * 1000)), "at": now})
    return True


def alerts_after(number: int) -> list[dict]:
    with _ALERTS_LOCK:
        return [dict(alert) for alert in _alerts if alert["n"] > number]


# What the program and the desk tell each other.


def program_key() -> str:
    """The word the program shows the desk. It is in a file only this computer's user can read, beside the book."""
    path = Path(_book.BOOK_PATH).parent / "account_trader.key"
    try:
        word = path.read_text(encoding="utf-8").strip()
        if len(word) >= 32:
            return word
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    word = secrets.token_hex(24)
    path.write_text(word, encoding="utf-8")
    return word


def key_matches(word: str) -> bool:
    key = program_key()   # the first question ever writes the file, and the program finds its word there
    return hmac.compare_digest(str(word).encode("utf-8"), key.encode("utf-8"))


def exchange(board, body: dict) -> dict:
    """One round: the program's report in, the switch, the settings, and the plan out.

    Two copies of the program would press twice, so the desk talks to one: a second copy is told to wait
    until the first has been silent for a few seconds.
    """
    now = time.time()
    name = str(((body.get("program") or {}).get("id")) or "")
    if not name:
        return {"ok": False, "reason": "The program did not say which copy it is.", "now": now}
    with _LOCK:
        if _program["id"] and _program["id"] != name and now - _program["seen"] <= ALIVE_SECONDS:
            return {"ok": False, "reason": "Another copy of the program is already running.", "now": now}
        _program.update({"id": name, "seen": now, "body": {key: value for key, value in body.items() if key != "events"}})
    got = _book_events(board, body.get("events") or [])
    book = load()
    row = row_of(book)
    plan, why = _plan_of(book, row["strategy_id"])
    return {"ok": True, "now": now, "got": got, "settings": _for_program(book, row), "plan": plan, "why": why}


def _for_program(book: dict, row: dict) -> dict:
    """The settings the program trades by. points is the most a trade may risk, from the script's own dollar stop."""
    from futuresfund.live_trading import CONTRACTS as CHARTS, _loss_cap, _slot

    root = row["contract"].rstrip("1!") if row["contract"] else ""
    slot = _slot(book, row["strategy_id"])
    card = _card(book, row["strategy_id"])
    source = (slot or {}).get("source") or (card or {}).get("text") or ""
    chart = (slot or {}).get("root") or CHARTS.get(str((card or {}).get("instrument") or "").upper(), "")
    point = float(POINT_VALUE.get(chart, 0) or 0)
    return {
        "source": row["source"],
        "account": row["account"],
        # The name the alerts are written for. The paper account trades the alerts of the account named beside it.
        "alert_account": row["named"] if row["paper"] else row["account"],
        "strategy_id": row["strategy_id"],
        "contract": row["contract"],
        "root": root,
        "qty": int(row["qty"]),
        "point": float(POINT_VALUE.get(root, 0) or 0),
        "tick": float(TICK_SIZE.get(root, 0.25)),
        "points": _loss_cap(source) / point if source and point else None,
        "loss_left": loss_left(row),
        "on": bool(row["on"]) and bool(slot),
        "turn": int(row["turn"]),
        "turned_epoch": int(row["turned_epoch"]),
        "closing": bool(row["closing"]),
        "problem": row["problem"],
        "trial": {"at": row["trial"], "qty": 1, "ticks": trial_ticks(root)} if root and time.time() - row["trial"] <= TRIAL_SECONDS else None,
        "flat_by": flat_by(time.time()),
    }


def trial_ticks(root: str) -> int:
    from futuresfund.research_rules import is_micro

    return round(TRIAL_DOLLARS / (10 if is_micro(root) else 1) / (float(TICK_SIZE[root]) * float(POINT_VALUE[root])))


def loss_left(row: dict, now: float | None = None) -> float | None:
    """How many dollars the account may still lose today under the owner's limit. None without a limit."""
    if not row.get("daily_loss"):
        return None
    return round(float(row["daily_loss"]) + today(row, now)["pnl"], 2)


def _its_trades(row: dict) -> list[dict]:
    """The closed trades of the chosen account, oldest first. The book keeps those of an account chosen earlier too."""
    return [trade for trade in row["trades"] if str(trade.get("account")).lower() == row["account"].lower()]


def today(row: dict, now: float | None = None) -> dict:
    """The session's closed trades on the account. A session opens at 18:00 New York."""
    day = _session_day(now or time.time())
    rows = [trade for trade in _its_trades(row) if trade.get("day") == day]
    return {"day": day, "trades": len(rows), "wins": sum(1 for trade in rows if float(trade.get("pnl") or 0) > 0), "pnl": round(sum(float(trade.get("pnl") or 0) for trade in rows), 2)}


def _book_events(board, events: list) -> list[str]:
    """Write what the program did into the book, each event once however often it is sent."""
    got: list[str] = []
    for event in events:
        if not isinstance(event, dict) or not event.get("id"):
            continue
        name = str(event["id"])
        kind = str(event.get("kind") or "")
        with BOOK_LOCK:
            book = load()
            row = row_of(book)
            if name in row["seen"]:
                got.append(name)
                continue
            said = _EVENTS[kind](row, event) if kind in _EVENTS else None
            row["seen"] = [*row["seen"], name][-_SEEN_KEPT:]
            book[KEY] = row
            save(book)
        got.append(name)
        _log({key: value for key, value in event.items() if key != "account"})
        if said:
            text, mail = _without_names(said[0], row), said[1]
            _post(board, row, text, error=kind == "problem")
            if mail:
                _mail(board, f"{mail} (paper account)" if row["paper"] else mail, text)
    return got


def _entered(row: dict, event: dict):
    side = 1 if int(event.get("side") or 0) > 0 else -1
    price = round(float(event["price"]), 4)
    row["trade"] = {
        "order": str(event.get("order") or event["id"]),
        "account": str(event.get("account") or row["account"]),
        "contract": str(event.get("contract") or row["contract"]),
        "side": side,
        "qty": int(event["qty"]),
        "price": price,
        "stop": event.get("stop"),
        "limit": event.get("limit"),
        "signal": str(event.get("signal") or ""),
        "time": _clock(event["time"]),
        "epoch": float(event["time"]),
        "asked": event.get("asked"),
        "strategy_id": row["strategy_id"],
    }
    word = "Bought" if side > 0 else "Sold"
    text = f"{word} {event['qty']} {row['trade']['contract']} at {price:,.2f} on {called(row['trade']['account'])}: {row['trade']['signal']}."
    if event.get("stop") is not None:
        text += f" Stop {float(event['stop']):,.2f}."
    if event.get("limit") is not None:
        text += f" Target {float(event['limit']):,.2f}."
    return text, f"{word} {event['qty']} {row['trade']['contract']} at {price:,.2f}"


def _exited(row: dict, event: dict):
    opened = row["trade"] if row["trade"] and row["trade"].get("order") == str(event.get("order") or "") else {}
    opened = {**opened, **{key: event[key] for key in ("account", "contract", "side", "qty", "signal") if event.get(key) is not None}}
    entry = float(event["entry"] if event.get("entry") is not None else opened.get("price") or 0)
    exit_price = float(event["price"])
    side = 1 if int(opened.get("side") or 0) > 0 else -1
    qty = int(opened.get("qty") or 0)
    contract = str(opened.get("contract") or row["contract"])
    account = str(opened.get("account") or row["account"])
    root = contract.rstrip("1!")
    fee = round_trip_fee(account, root) * qty
    pnl = round((exit_price - entry) * side * qty * float(POINT_VALUE.get(root, 0) or 0) - fee, 2)
    row["trades"] = [*row["trades"], {
        "account": account,
        "contract": contract,
        "side": "long" if side > 0 else "short",
        "qty": qty,
        "entry": entry,
        "exit": exit_price,
        "pnl": pnl,
        "fees": round(fee, 2),
        "signal": str(opened.get("signal") or ""),
        "why": str(event.get("why") or ""),
        "entry_time": opened.get("time") or (_clock(event["entry_time"]) if event.get("entry_time") else ""),
        "exit_time": _clock(event["time"]),
        "day": _session_day(float(event["time"])),
    }][-_TRADES_KEPT:]
    row["trade"] = None
    row["closing"] = False
    if not row["on"]:
        row["problem"] = ""   # the account is flat again and nothing new is taken
    text = (
        f"Closed {'long' if side > 0 else 'short'} {qty} {contract} at {exit_price:,.2f} on {called(account)}: "
        f"{event.get('why') or 'flat'}. {'Made' if pnl >= 0 else 'Lost'} ${abs(pnl):,.2f}{' after fees' if fee else ' before fees'}."
    )
    return text, f"Closed {qty} {contract}: {'+' if pnl >= 0 else '-'}${abs(pnl):,.2f}"


def _problem(row: dict, event: dict):
    text = str(event.get("text") or "The account trader stopped.")
    again = row["problem"] == text   # the owner has this one in the mail already
    row["problem"] = text
    return f"The account trader stopped taking new trades. {text}", None if again else "The account trader needs you"


def _warning(row: dict, event: dict):
    """Something the owner should know that does not stop the trading."""
    return str(event["text"]), str(event.get("subject") or "Look at your account")


def _note(row: dict, event: dict):
    text = str(event.get("text") or "")
    return (text, None) if text else None


def _closed_out(row: dict, event: dict):
    """The program has nothing left to close."""
    row["closing"] = False
    if event.get("flat") and row["trade"]:
        account, row["trade"] = row["trade"]["account"], None
        return f"The Windows program no longer knows the trade that was open on {called(account)}, and the account is flat now. TradingView shows how it ended.", "Look at your account"
    return _note(row, event)


def _practised(row: dict, event: dict):
    """While the switch is off: what the program would have pressed, and at what price."""
    row["practice"] = [*row["practice"], {
        "time": _clock(event["time"]),
        "side": "buy" if int(event.get("side") or 0) > 0 else "sell",
        "signal": str(event.get("signal") or ""),
        "asked": event.get("asked"),
        "price": event.get("price"),
        "text": str(event.get("text") or ""),
    }][-_PRACTICE_KEPT:]
    return None


_EVENTS = {
    "entered": _entered,
    "exited": _exited,
    "problem": _problem,
    "warning": _warning,
    "note": _note,
    "closed_out": _closed_out,
    "practice": _practised,
}


def round_trip_fee(account: str, root: str) -> float:
    """What the account pays a contract in and out, as the owner entered it on the Live trades page. 0 when not entered."""
    from futuresfund import script_trades
    from futuresfund.research_rules import is_micro

    accounts = script_trades._load()["accounts"]
    kept = next((row for name, row in accounts.items() if name.lower() == str(account).lower() and isinstance(row, dict)), {})
    return float((kept.get("fee_micro") if is_micro(root) else kept.get("fee")) or 0)


# What the page and the desks read.


def view(book: dict | None = None, *, outside: bool = False) -> dict:
    """The panel on the active strategy page. outside is a page opened through the public address: it shows
    the switch and the trade, names accounts by their last four characters, and can change nothing."""
    from futuresfund import live_trading
    from futuresfund.config import max_qty

    book = book if book is not None else load()
    row = row_of(book)
    now = time.time()
    alive = running(now)
    with _LOCK:
        body = dict(_program["body"]) if alive else {}
        silent = round(now - _program["seen"]) if _program["id"] else None
    plan, why = _plan_of(book, row["strategy_id"])
    slot = live_trading._slot(book, row["strategy_id"])
    trade = _open_trade(row, body)
    cards = [card for card in book.get("active_strategies") or [] if isinstance(card, dict) and contracts_for(card) and "strategy(" in str(card.get("text") or "")]
    level, title, detail = _status(book, row, slot, alive, body, plan, why, trade)
    missing = [] if row["on"] else not_ready(book, row)
    shown = {
        "here": True,
        "source": row["source"],
        "account": row["account"],
        "named": row["named"],
        "paper": row["paper"],
        # What TradingView is signed in to at this moment, so the owner can take the name over instead of typing it.
        "on_screen": body.get("account") if isinstance(body.get("account"), dict) else None,
        "strategy_id": row["strategy_id"],
        "contract": row["contract"],
        "qty": row["qty"],
        "daily_loss": row["daily_loss"],
        "on": row["on"],
        "turn": row["turn"],
        "closing": row["closing"],
        "problem": row["problem"],
        "turned": row["turned"],
        "status": {"level": level, "title": title, "detail": detail},
        "program": {"running": alive, "silent": silent, "say": body.get("say") or ""},
        "checks": body.get("checks") or [],
        "price": body.get("price"),
        "trade": trade,
        "today": today(row, now),
        "loss_left": loss_left(row, now),
        "trades": _its_trades(row)[:-11:-1],
        "practice": list(reversed(row["practice"][-5:])),
        "trial": _trial_size(row),
        "strategies": [{"id": str(card["id"]), "title": card.get("title") or "Strategy", "contracts": list(contracts_for(card)), "stop_dollars": _stop_dollars(card), "timeframe": card.get("timeframe") or ""} for card in cards],
        "accounts": known_accounts(),
        "max_qty": max_qty(),
        "ready": not missing,
        "missing": missing[0] if missing else "",
    }
    return _masked(shown, row) if outside else shown


def _trial_size(row: dict) -> dict | None:
    """How far the stop and the target of a trial are, and what its stop can lose."""
    root = row["contract"].rstrip("1!")
    if not root:
        return None
    points = trial_ticks(root) * float(TICK_SIZE[root])
    return {"qty": 1, "contract": row["contract"], "points": points, "dollars": round(points * float(POINT_VALUE[root]), 2)}


def _stop_dollars(card: dict | None) -> dict:
    """What one contract loses at the script's widest stop, for each contract the strategy can trade."""
    from futuresfund.live_trading import CONTRACTS as CHARTS, _loss_cap

    if card is None or not contracts_for(card):
        return {}
    points = _loss_cap(str(card.get("text") or "")) / float(POINT_VALUE[CHARTS[str(card["instrument"]).upper()]])
    return {contract: round(points * float(POINT_VALUE[contract.rstrip("1!")]), 2) for contract in contracts_for(card)}


def _masked(shown: dict, row: dict) -> dict:
    """The panel without a whole account name in it."""
    return json.loads(_without_names(json.dumps({**shown, "here": False, "accounts": [], "on_screen": None}, ensure_ascii=False), row))


def _without_names(text: str, row: dict) -> str:
    """Words that can leave the page name an account by its last four characters, also the one TradingView is on just now."""
    with _LOCK:
        seen = _program["body"].get("account")
    names = {row["account"], row["named"], *(str(trade.get("account") or "") for trade in [row["trade"] or {}, *row["trades"]])}
    names.add(str(seen.get("name") or "") if isinstance(seen, dict) else "")
    for name in sorted(filter(None, names - {PAPER}), key=len, reverse=True):
        text = re.sub(rf"(?:account )?(?<!\w){re.escape(name)}(?!\w)", f"account ending {tail(name)}", text)
    return text


def _status(book, row, slot, alive, body, plan, why, trade) -> tuple[str, str, str]:
    """(light, headline, one line under it) for the panel."""
    name = _title(book, row) or "The strategy"
    say = str(body.get("say") or "") if body.get("turn") == row["turn"] else ""   # not what it said before the last press
    if row["closing"]:
        if row["problem"]:
            return "bad", "The trade is not closed", row["problem"]
        if alive:
            return "wait", "Closing the trade", say
        by_yourself = f" Or close the trade in {by_hand(row['account'])} yourself." if trade else ""
        return "bad", "Closing, but the Windows program is not running", f"It closes what is open as soon as it runs. {START}{by_yourself}"
    if not row["on"]:
        if trade:
            title = "Off, and a trade is still open" if alive else "Off, and a trade may still be open"
            return "bad", title, f"{row['problem']} {_its_stop(alive)} The desk does nothing more with it: close it yourself, or press Close the trade.".strip()
        if row["problem"]:
            return "bad", "Off, but look at the account", row["problem"]
        if not row["strategy_id"]:
            return "off", "Off", "Choose the account, the strategy, and the size, then save."
        return "off", "Off", f"{name} is trading on the desk's own paper." if slot else f"{name} is not started, so nothing is trading on paper yet."
    if not alive:
        watched = f" Nobody watches the open trade. {_its_stop(alive)}" if trade else ""
        return "bad", "On, but the Windows program is not running", f"{row['problem']} Nothing new is traded until it runs.{watched} {START}".strip()
    if row["problem"]:
        return "bad", "Stopped taking new trades", row["problem"]
    if trade:
        lost = str(body.get("lost") or "")
        return ("bad", "On, but the open trade cannot be followed", f"{lost} {_its_stop(alive)}") if lost else ("ok", "On, in a trade", say)
    failed = next((check for check in body.get("checks") or [] if check.get("blocks") and not check.get("ok")), None)
    if failed is not None:
        return "bad", "On, but not ready", str(failed.get("text") or "")
    now = time.time()
    alerts = row["source"] == "alerts"
    silent = "" if alerts else _no_candles(plan, now)
    if silent:
        return "bad", "On, but no candles are coming in", f"{silent} Nothing new is traded until they come."
    if not candle_due(int(now)):
        return "wait", "On, the market is closed", f"It opens {_next_open(now)} New York time, and the strategy goes on then."
    if plan is None and not alerts:
        return "wait", "On, waiting for candles", why or "The desk has not run the strategy on a new candle yet."
    if not alerts and plan["hole"]:
        return "wait", "On, waiting for missing candles", say
    left, most = loss_left(row), _stop_dollars(_card(book, row["strategy_id"])).get(row["contract"], 0) * int(row["qty"])
    if left is not None and left <= 0:
        return "wait", "On, but today's limit is reached", "The account has lost as much today as you allowed. New trades wait for the next session, which begins at 6:00pm New York time."
    if left is not None and left < most:
        return "wait", "On, but today's limit is smaller than a trade's widest stop", f"${left:,.0f} is left to lose today, and a trade may risk up to ${most:,.0f}. One with a wider stop than that is skipped. {say}".strip()
    if body.get("stopped"):
        return "wait", "On, but nothing can be traded now", say
    return "ok", "On, waiting for alerts" if alerts else "On, watching the price", say or "Waiting for the next entry."


def _its_stop(alive: bool) -> str:
    """What TradingView shows of the open trade's stop, or showed when the program last looked."""
    with _LOCK:
        trade = _program["body"].get("trade")
    working = trade.get("stop_working") if isinstance(trade, dict) else None
    return {
        (True, True): "Its stop is at the broker.",
        (False, True): "TradingView shows no stop for it.",
        (True, False): "Its stop was at the broker when the Windows program last looked.",
        (False, False): "TradingView showed no stop for it when the Windows program last looked.",
    }.get((working, alive), "It cannot be seen now whether its stop is at the broker, or whether it is still open.")


def _no_candles(plan: dict | None, now: float) -> str:
    """Says so once the market has been open for five minutes without a candle for the strategy, else ""."""
    if plan is None or not quiet(plan["seen_to"], now):
        return ""
    return f"The desk has had no candle since {_clock(plan['seen_to'])[11:16]}. Look whether the one-minute alert still runs in TradingView."


def _next_open(now: float) -> str:
    """The market always opens on the hour."""
    hour = int(now) - int(now) % 3600
    return datetime.fromtimestamp(next(at for at in count(hour, 3600) if candle_due(at)), ET).strftime("%A at %H:%M")


def _open_trade(row: dict, body: dict) -> dict | None:
    """The open trade on the account, with the program's newest price."""
    trade = row["trade"]
    if not trade:
        return None
    last = body.get("price")
    root = str(trade["contract"]).rstrip("1!")
    pnl = None
    if last is not None:
        pnl = round((float(last) - float(trade["price"])) * int(trade["side"]) * int(trade["qty"]) * float(POINT_VALUE.get(root, 0) or 0), 2)
    seen = body.get("trade") if isinstance(body.get("trade"), dict) else {}
    return {
        **{key: trade.get(key) for key in ("account", "contract", "qty", "price", "signal", "time")},
        "side": "long" if int(trade["side"]) > 0 else "short",
        "stop": seen.get("stop", trade.get("stop")),
        "limit": seen.get("limit", trade.get("limit")),
        "stop_working": seen.get("stop_working"),
        "last": last,
        "pnl": pnl,
    }


def position_row(book: dict, strategy_id) -> dict | None:
    """The account's open trade in the shape live_trading.executing_view gives a paper one, or None."""
    row = row_of(book)
    if not row["trade"] or row["strategy_id"] != str(strategy_id):
        return None
    alive = running()
    with _LOCK:
        body = dict(_program["body"]) if alive else {}   # a price from before the program went silent is not the price
    trade = _open_trade(row, body)
    return {
        "side": trade["side"],
        "qty": trade["qty"],
        "contract": trade["contract"],
        "entry": trade["price"],
        "last": trade["last"],
        "pnl": trade["pnl"],
        "stop": trade["stop"],
        "take_profit": trade["limit"],
        "entry_time": trade["time"],
        "mode": "live",
        "account": called(trade["account"]),
    }


def brief(book: dict) -> dict:
    """What the page's cards need on every refresh: which strategy is the account's, and whether the switch is on."""
    row = row_of(book)
    return {
        "on": bool(row["on"]), "strategy_id": row["strategy_id"], "contract": row["contract"], "qty": row["qty"], "problem": bool(row["problem"]),
        "open": open_line(book),
    }


def line(book: dict) -> str:
    """One sentence for the firm record and the desk chat."""
    row = row_of(book)
    if not row["on"]:
        return "New entries are booked on paper. Trading an account through the TradingView window is off."
    return (
        f"{_title(book, row)} is trading {called(row['account'])}, {row['qty']} {row['contract']}, through the TradingView window. "
        "Every other strategy books on paper."
    )


def open_line(book: dict) -> str:
    """The open trade on the account in a sentence that can leave the page, or ""."""
    trade = row_of(book)["trade"]
    if not trade:
        return ""
    levels = "".join(f" {word} {float(trade[key]):,.2f}." for word, key in (("Stop", "stop"), ("Target", "limit")) if trade.get(key) is not None)
    return f"Open trade: {'long' if int(trade['side']) > 0 else 'short'} {trade['qty']} {trade['contract']} from {float(trade['price']):,.2f} on {called(trade['account'])}.{levels}"


def report_lines(book: dict) -> list[str]:
    """What the 8:00am and 5:00pm emails say about the account. Nothing before the owner has chosen one."""
    row = row_of(book)
    if not row["account"]:
        return []
    done = today(row)
    return [
        line(book), open_line(book) or f"No trade is open on {called(row['account'])}.",
        f"Trades closed there today: {done['trades']}, of which {done['wins']} won. Together {'-' if done['pnl'] < 0 else '+'}${abs(done['pnl']):,.2f}.",
    ]


def known_accounts() -> list[str]:
    """Account names NinjaTrader and the desk already know, to choose from. Any other name can be typed."""
    from futuresfund import nt_fills, script_trades
    from futuresfund.config import prop_accounts

    names: set[str] = set(prop_accounts())
    try:
        nt_fills.fills()
        names |= {name for name in nt_fills.accounts() if name}
    except Exception:
        pass
    try:
        names |= set(script_trades._load()["accounts"])
    except Exception:
        pass
    return sorted(name for name in names if _ACCOUNT.fullmatch(name) and not re.match(r"(?i)(sim|playback|backtest|paper)", name))


def called(account: str) -> str:
    """The account in a sentence that can leave the page."""
    return "TradingView's paper account" if account == PAPER else f"the account ending {tail(account)}"


def by_hand(account: str) -> str:
    """Where the owner can close a trade on this account. NinjaTrader never sees TradingView's own paper account."""
    return "TradingView" if account == PAPER else "TradingView or NinjaTrader"


def tail(account: str) -> str:
    """The account's last four characters, for messages that leave the page."""
    return str(account or "")[-4:]


# Days and hours.


def flat_by(now: float) -> int:
    """The latest moment the program itself may hold a trade if the desk goes silent: 16:45 New York, or a few
    minutes before the early close on the exchange's short days."""
    when = datetime.fromtimestamp(now, timezone.utc).astimezone(ET)
    day = when.date()
    minutes = _last_minute(day)
    if when.hour * 60 + when.minute >= 17 * 60 or (minutes < 16 * 60 and when.hour * 60 + when.minute >= 18 * 60):
        day += timedelta(days=1)
        minutes = _last_minute(day)
    return int(datetime(day.year, day.month, day.day, minutes // 60, minutes % 60, tzinfo=ET).timestamp())


def _last_minute(day: date) -> int:
    return 12 * 60 + 56 if short_day(day) else 16 * 60 + 45


def _session_day(epoch: float) -> str:
    when = datetime.fromtimestamp(float(epoch), timezone.utc).astimezone(ET)
    if when.hour >= 18:
        when += timedelta(days=1)
    return when.date().isoformat()


def _clock(epoch) -> str:
    return datetime.fromtimestamp(float(epoch), timezone.utc).astimezone(ET).strftime("%Y-%m-%d %H:%M:%S")


# Telling people.


def _title(book: dict, row: dict) -> str:
    from futuresfund.live_trading import _slot

    slot = _slot(book, row["strategy_id"])
    card = _card(book, row["strategy_id"])
    return str((slot or {}).get("title") or (card or {}).get("title") or "")


def _post(board, row: dict, text: str, *, error: bool = False) -> None:
    board.post("Floor Trader", text, kind="error" if error else "report", channel="Floor Trader")


def _mail(board, subject: str, body: str) -> None:
    """Email the owner without holding up the program's next round."""

    def send() -> None:
        from futuresfund.mailer import send_report

        try:
            send_report(body, subject)
        except Exception as exc:
            board.post("Portfolio Manager", f"The account trader's email was not sent: {exc}", kind="error", channel="Portfolio Manager")

    threading.Thread(target=send, daemon=True, name="account-trader-email").start()


QUIET_SECONDS = 120.0
_quiet: dict = {"since": 0.0, "mailed": 0}   # mailed: 1 for a mail, 2 when it was about a position of somebody else's


def watch(board, now: float | None = None) -> str:
    """Tell the owner once when nothing can be traded or an open trade cannot be followed, and once when that is over.

    The program mails its own problems. Nothing else would say that it was closed or that the PC sleeps, nor that it runs
    and waits because TradingView is signed out, its window is minimised, or the desk's candles have stopped."""
    from futuresfund.live_trading import halt_window

    now = now or time.time()
    book = load()
    row = row_of(book)
    if not (row["on"] or row["closing"]) or halt_window(now) or not candle_due(int(now)):
        _quiet.update({"since": 0.0, "mailed": 0})
        return ""
    silent = not running(now)
    why = "The Windows program has not been heard from for two minutes." if silent else _standstill(book, row, now)
    if not why:
        text = f"The account trader works again on {called(row['account'])}." if _quiet["mailed"] and not row["problem"] else ""
        _quiet.update({"since": 0.0, "mailed": 0})
        if text:
            _post(board, row, text)
            _mail(board, "The account trader is back", text)
        return text
    with _LOCK:
        shown = _program["body"].get("account") or {}
    strange = not silent and not row["trade"] and bool(shown.get("position"))
    _quiet["since"] = _quiet["since"] or now
    if _quiet["mailed"] > strange or now - _quiet["since"] < QUIET_SECONDS:
        return ""
    _quiet["mailed"] = 1 + strange
    if row["trade"] and not silent:
        subject, text = "The open trade cannot be followed", f"A trade is open on {called(row['account'])} and cannot be followed. {why}"
    else:
        subject = "The account trader is not running" if silent else "The account trader cannot trade"
        text = f"The switch is {'on' if row['on'] else 'off'} for {called(row['account'])}{', but nothing new is traded' if row['on'] else ' and its trade is to be closed'}. {why}"
    if row["trade"]:
        text += f"{' A trade was open, and nobody closes it at the end of the day.' if silent else ''} {_its_stop(not silent)} Look at it now."
    elif strange:
        text += " Look whether it has a stop."
    text = _without_names(text, row)
    _post(board, row, text, error=True)
    _mail(board, subject, text)
    return text


def _standstill(book: dict, row: dict, now: float) -> str:
    """Why nothing new can be traded or the open trade cannot be followed although the program runs, or "". A problem has its
    own mail already."""
    with _LOCK:
        blind, lost = (str(_program["body"].get(key) or "") for key in ("blind", "lost"))
    if row["problem"] or row["trade"] or not row["on"]:
        return lost if row["trade"] and not row["problem"] else ""
    failed = next((str(check.get("text") or "") for check in checks() if check.get("blocks") and not check.get("ok")), "")
    plan, why = _plan_of(book, row["strategy_id"])
    if row["source"] == "alerts":
        return failed or blind
    if failed or blind or plan is None:
        return failed or blind or why or "The desk has not run the strategy yet."
    return "The desk's chart has missing candles. It asks Yahoo for them every five minutes." if plan["hole"] else _no_candles(plan, now)


def supervise(board) -> None:
    def loop() -> None:
        while True:
            time.sleep(30)
            try:
                watch(board)
            except Exception as exc:
                board.post("Systems Administrator", f"The account trader's watch failed: {exc}", kind="error", channel="Systems Administrator")

    threading.Thread(target=loop, daemon=True, name="account-trader-watch").start()


def _log(entry: dict) -> None:
    """Every switch, order, fill, and problem, one line each, beside the book."""
    path = Path(_book.BOOK_PATH).parent / "account_trader_log.jsonl"
    try:
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"written": _clock(time.time()), **entry}) + "\n")
    except OSError:
        pass

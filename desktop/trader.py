"""Trades one account for the desk through the TradingView window on this PC (owner, 2026-12-24).

TradingView's alert says what the strategy just did, and the desk passes it on the moment it arrives. The desk also runs the
strategy itself and says what it wants: the trade it is in, the prices it waits for, and the stop and target of each
(futuresfund/account_trader.py calls that the plan). With alerts chosen on the page, the plan only fills in a stop the alert
did not have and an exit alert that never came. This program watches the live price in the
TradingView window and presses Buy or Sell there with the stop and target set. Nothing goes through CrossTrade. It never signs in and never changes the account: it works the window the owner has signed in to.

What became of a press, the open position and its stop are read off TradingView's own account panel (tv_account.Panel),
the same way on its paper account and on the owner's. NinjaTrader is only asked whether it sees the same: it may be
closed, whatever it shows the trades go on, and it never hears of the paper account.

It presses only while the switch on the desk's page is On. While it is Off the strategy trades on paper in the desk,
and this program only notes what it would have pressed.

What keeps the account safe:
- An entry is written to disk before the button is pressed, and an entry is pressed once, whatever happens after.
- Every trade gets its stop at the broker when it opens. A trade whose stop is not working seconds later is closed.
- A trade the strategy is not in, or has left, is closed. A trade this program did not open is never touched.
- After a refusal, an unexplained silence, or a screen it cannot read, it takes no new trade until the owner looks.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import sqlite3
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, Protocol

from desktop.nt_log import Ninja
from desktop.tv_account import Order, Panel, Position

DESK = "http://127.0.0.1:8788"
# TradingView's own paper account, by the name TradingView and the desk give it.
PAPER = "Paper Trading"
HOME = Path.home() / ".futuresfund"

# An entry the script makes at a bar's close is still its entry this many seconds later.
LATE_CLOSE = 30.0
# The desk hears that a waiting order filled when the minute ends, so this counts from that minute's start.
LATE_TOUCH = 105.0
# An entry may cost this share of the way to its stop more than the script paid, or two ticks when that is more.
WORSE = 0.10
# This share of the way to its stop must still be left, or the trade is as good as stopped already.
ROOM = 0.25
# TradingView's panel shows a fill in less than a second. The owner is told after this long, and later it is given up.
FILL_WAIT, NEVER_FILLED = 15.0, 120.0
STOP_WAIT = 8.0
CLOSE_WAIT = 6.0
# A close that went out just as the stop filled can still be carried out, and then it opens the other side. The program
# watches for that for this long after the press.
CROSSES = 10.0
# TradingView can deliver the alert of an exit before the one of its entry. The entry is then over already.
SWAPPED = 5.0
# The desk's own run counts as the same trade when it entered this close to the press. When that run is out and no alert has
# said so for a while, the alert is taken for lost.
SAME_TRADE, ALERT_LOST = 90.0, 30.0
# The stop and the target of a trade that has ended go a moment after it. The owner is told when they are there this long.
TIDY = 60.0
# NinjaTrader's log was up to 23 seconds late with a fill in December 2026. Most are there in a tenth of a second.
NINJA_LATE = 30.0
# An open trade counts as out of sight when TradingView cannot be read for this long, or when no candle has come.
BLIND = 10.0
NO_CANDLE = 240.0
# A stop or target the price has reached fills at the broker and shows in TradingView a second or two later. When the price
# has been there this long without a fill, the trade is closed at the market. Sooner, both could go out.
TOUCHED = 3.0
# The price in the window has frozen when it has not changed for this long.
FROZEN = 30.0
# What a minute closed at stood in the window this many seconds around its end. The PC's clock has been 10 seconds off.
AROUND = 15.0
# The desk is gone when it has not answered for this long.
DESK_GONE = 5.0
# The name of the owner's trial trade, and how long it is held once its stop has been seen working.
TRIAL, TRIAL_SECONDS = "Trial", 20.0


class Result(NamedTuple):
    """What a press in the window came to: "pressed", "flat" (nothing to close), "passed" (the price had moved on) and "failed"
    (nothing was pressed either way, so it can be tried again), "refused" (TradingView said no), or "unsure" (it may have been
    pressed). why is a sentence for the owner."""

    kind: str
    why: str = ""


class Window(Protocol):
    """The TradingView window. desktop/tv_window.py is the real one, tests hand in a stand-in."""

    on: bool  # a trade is to be opened, closed or looked up, so panels may be opened that the owner has closed
    seen: dict | None  # the broker, the account's name and its position, as the last checks saw them on the screen

    def follow(self, contract: str, account: str) -> None: ...
    def price(self) -> float | None: ...
    def doubt(self) -> str: ...  # why the price may not be the market's of this moment, or ""
    def checks(self) -> list[dict]: ...
    def prepare(self, side: int, qty: int, stop: float, limit: float | None) -> bool: ...
    def enter(self, side: int, qty: int, stop: float, limit: float | None, still: Callable[[float | None], str]) -> Result: ...
    def holding(self) -> Position: ...
    def orders(self) -> list[Order]: ...
    def close(self, side: int, qty: int) -> Result: ...
    def keep(self, why: str) -> None: ...  # write down what was read of the window last


@dataclass
class Trade:
    """One entry of this program's, from the moment before the press to flat."""

    key: str
    id: str
    signal: str
    side: int
    qty: int
    account: str
    contract: str
    wanted: float  # the script's price
    asked: float  # the price in the window when it was pressed
    stop: float
    limit: float | None
    began: float
    turn: int
    state: str = "pressed"  # pressed, in, closing, left (the owner's now), done, failed
    script_key: str = ""  # the script's trade it stands for, which can be one bar later than the key it was pressed for
    before: list[str] = field(default_factory=list)  # the account's finished orders just before the press
    price: float = 0.0
    filled: float = 0.0  # when the fill was seen
    stop_seen: bool = False  # its stop has been seen working, and compared with the one asked for
    why: str = ""
    closing: float = 0.0
    tried: float = 0.0
    presses: int = 0
    leave: str = ""  # TradingView's alert has said that the script is out


# ---------------------------------------------------------------- what is kept on disk


class Journal:
    """Entries, events the desk has not taken yet, and small facts, so a crash can neither press twice nor forget."""

    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.lock = threading.Lock()
        for table in (
            "entries (key TEXT PRIMARY KEY, state TEXT, data TEXT, changed REAL)",
            "events (id TEXT PRIMARY KEY, data TEXT)",
            "kept (name TEXT PRIMARY KEY, value TEXT)",
        ):
            self.db.execute(f"CREATE TABLE IF NOT EXISTS {table}")

    def _run(self, text: str, values: tuple = ()) -> list[tuple]:
        with self.lock:
            return self.db.execute(text, values).fetchall()

    def start(self, trade: Trade) -> bool:
        """Write an entry down before it is pressed. False when that entry was pressed or let go before."""
        try:
            self._run("INSERT INTO entries VALUES (?, ?, ?, ?)", (trade.key, trade.state, json.dumps(asdict(trade)), trade.began))
        except sqlite3.IntegrityError:
            return False
        return True

    def put(self, trade: Trade) -> None:
        self._run("UPDATE entries SET state = ?, data = ? WHERE key = ?", (trade.state, json.dumps(asdict(trade)), trade.key))

    def pass_over(self, key: str, why: str, state: str = "passed") -> bool:
        """Mark an entry as one never to press. False when it was already dealt with."""
        try:
            self._run("INSERT INTO entries VALUES (?, ?, ?, ?)", (key, state, json.dumps({"why": why}), time.time()))
        except sqlite3.IntegrityError:
            return False
        return True

    def forget(self, key: str) -> None:
        """An entry that was certainly not pressed can be pressed later."""
        self._run("DELETE FROM entries WHERE key = ?", (key,))

    def known(self, key: str) -> bool:
        return bool(self._run("SELECT 1 FROM entries WHERE key = ?", (key,)))

    def newest(self, *states: str) -> Trade | None:
        rows = self._run(f"SELECT data FROM entries WHERE state IN ({', '.join('?' * len(states))}) ORDER BY changed DESC LIMIT 1", states)
        return Trade(**json.loads(rows[0][0])) if rows else None

    def open_trade(self) -> Trade | None:
        return self.newest("pressed", "in", "closing", "left")

    def add_event(self, event: dict) -> None:
        self._run("INSERT INTO events VALUES (?, ?)", (event["id"], json.dumps(event)))

    def events(self) -> list[dict]:
        return [json.loads(data) for (data,) in self._run("SELECT data FROM events ORDER BY rowid LIMIT 50")]

    def taken(self, names: list[str]) -> None:
        for name in names:
            self._run("DELETE FROM events WHERE id = ?", (name,))

    def keep(self, name: str, value) -> None:
        self._run("INSERT INTO kept VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value", (name, json.dumps(value)))

    def kept(self, name: str, otherwise=None):
        rows = self._run("SELECT value FROM kept WHERE name = ?", (name,))
        return json.loads(rows[0][0]) if rows else otherwise


# ---------------------------------------------------------------- the decisions


class Trader:
    """Decides, presses, and follows the trade. Everything it touches is handed in, so a replay can run it."""

    def __init__(self, window: Window, ninja: Ninja, journal: Journal, *, clock: Callable[[], float] = time.time, tell: Callable[[str], None] = print):
        self.window, self.ninja, self.journal, self.clock, self.tell = window, ninja, journal, clock, tell
        self.panel = Panel(window, clock)
        self.settings: dict = {}
        self.plan: dict | None = None
        self.no_plan = "The desk has not answered yet."
        self._seen_to = 0  # until when the desk had candles when it last ran the strategy
        self.heard = 0.0
        self.trade = journal.open_trade()
        self.problem = str(journal.kept("problem", ""))
        self._worse = False  # the problem is a trade that could not be closed
        self.turn = int(journal.kept("turn", 0))
        self.price: float | None = None
        self.price_at = 0.0
        self._compare_anew()
        self.checks: list[dict] = []
        self.say = ""
        self.stopped = ""  # why nothing can be traded just now
        self.lost = ""  # why the open trade cannot be followed just now
        self._kept = 0.0, ""  # when something last kept an entry from being pressed, and what
        self._tried = "", ""  # the entry whose press failed last, and why
        self._tidy_until = 0.0  # a trade has just ended: until then its stop and its target are looked for
        self._checked = 0.0
        self._following: tuple[str, str] = ("", "")
        self._since: dict[str, float] = {}  # when something about the account or its trade was first noticed
        self._told_flat = -1  # the press of the switch a close was last answered for
        self._rehearsed = -1  # the press of the switch the ticket was last tried out for
        self._trial_waits = ""  # why the trial the owner asked for has not been made yet
        self._told_apart = 0  # the session in which the owner was told that NinjaTrader shows something else
        self._over: dict | None = None  # the plan whose closed trades were looked through last
        self.inbox: deque[dict] = deque()  # TradingView's alerts, put here by the thread that waits for them
        self.alerted: dict | None = None  # the entry an alert asks for, until it is pressed or let go
        self._last_alert = int(journal.kept("alert") or 0) / 1000
        self._gone_early = 0, 0.0  # the side of an exit whose entry has not been heard of, and when it came
        self._unanswered = 0  # the side of a trade that ended before its exit alert came
        self._ignored: set = set()  # the kinds of alerts the owner was told are not traded, by press of the switch
        kept = journal.kept("settings")
        if self.trade and kept:
            # Started again during a trade: it is watched over and ended in time also while the desk is away.
            self.hear({"settings": kept, "plan": None, "why": self.no_plan})
            self.heard = 0.0

    # What the desk says.

    def hear(self, answer: dict) -> None:
        """The desk's newest settings and plan."""
        self.settings, self.plan = answer["settings"], answer.get("plan")
        self.no_plan, self.heard = answer.get("why") or "", self.clock()
        self._seen_to = self.plan["seen_to"] if self.plan else self._seen_to
        of = self.trade or self.settings
        account, contract = (of.account, of.contract) if self.trade else (of["account"], of["contract"])
        if account and (account, contract) != self._following:
            self._following = (account, contract)
            self.window.follow(contract, account)
            trade = self.trade
            open_now = (trade.before, trade.side * trade.qty, trade.price or None, 2 * self._tick_size) if trade else ()
            self.panel.follow(contract.rstrip("1!"), *open_now)
            if account != PAPER:
                self.ninja.follow(account, self.panel.root)
            self._compare_anew()
            self._checked = 0.0
        if int(self.settings["turn"]) != self.turn:
            # The owner pressed the switch, or Try again: what went wrong before has been looked at.
            self.turn, self.problem, self._worse = int(self.settings["turn"]), "", False
            if self.trade and self.settings["closing"]:
                self.trade.presses, self.trade.closing = min(self.trade.presses, 1), self.heard  # pressed as often again
            self.journal.keep("turn", self.turn)
            self.journal.keep("problem", "")
        settings = {**self.settings, "trial": None}
        if settings != self.journal.kept("settings"):
            self.journal.keep("settings", settings)
        self.journal.taken(answer.get("got") or [])  # not before the day's limit that counts them is known here
        self._compare()

    # The window's price against the desk's candles.

    def _compare_anew(self) -> None:
        self._prices: deque[tuple[float, float]] = deque()  # when the window's price changed, and to what
        self._agreed: deque[bool] = deque(maxlen=3)  # whether the newest candles closed at a price the window showed
        self._compared = 0  # the end of the minute that was compared last
        self._late = ""  # why the window's price is not the market's

    def _compare(self) -> None:
        """The desk's candles come from TradingView's alerts. The window has to have shown what a minute closed at when it
        ended, or it shows this market late."""
        close, at = (self.plan.get("last"), self.plan["seen_to"]) if self.plan else (None, 0)
        if close is None or at == self._compared:
            return
        stood = [price for when, price in self._prices if when < at - AROUND][-1:] + [price for when, price in self._prices if abs(when - at) <= AROUND]
        if not stood:
            return
        self._compared, slack = at, 4 * float(self.plan["tick"])
        self._agreed.append(min(stood) - slack <= close <= max(stood) + slack)
        if self._agreed.count(False) < 2:
            self._late = ""
        elif not self._agreed[-1]:
            self._late = (
                f"The TradingView window does not show the market's price. At {_clock(at)} it stood at {stood[-1]:,.2f} and the desk's candle closed at {close:,.2f}. "
                "Look there whether this market is delayed, and whether this PC's clock is right."
            )

    # One look at everything, many times a second.

    def step(self) -> None:
        now = self.clock()
        # After Off the program still looks up at what price the open trade ended, and that its stop and its target are gone.
        self.window.on = bool(self.settings.get("on") or self.settings.get("closing") or (self.trade and self.panel.gone) or self._tidy_until)
        self.panel.poll(self.trade is not None)
        if self._following[0] not in ("", PAPER):
            self.ninja.poll()
        price = self.window.price()
        if price is not None and price != self.price:
            self.price, self.price_at = price, now
        if price is None:
            self._prices.clear()
        elif not self._prices or self._prices[-1][1] != price:
            self._prices.append((now, price))
            while len(self._prices) > 1 and self._prices[1][0] < now - 240:
                self._prices.popleft()
        if not self.settings.get("account"):
            self.say = "Choose the account on the desk's page and save it."
            if now - self._checked >= 2.0:
                self._check(now)
            return
        self._read_alerts(now)
        failing = any(check["blocks"] and not check["ok"] for check in self.checks)
        if now - self._checked >= (5.0 if self.trade else 1.0 if failing else 2.0):
            self._check(now)
        if self.trade is None:
            if self.settings["closing"]:
                self._nothing_left()
            self._seek(now)
        elif self.trade.state == "pressed":
            self._await_fill(now)
        else:
            self._hold(now)

    # TradingView's alerts.

    @property
    def by_alerts(self) -> bool:
        return self.settings.get("source") == "alerts"

    def _read_alerts(self, now: float) -> None:
        """An alert says what the script holds from now on: long, short or flat. The newest entry stands until it is pressed,
        until the script is out of it again, or until it is too old."""
        while self.inbox:
            alert = self.inbox.popleft()
            self._last_alert = alert["at"]
            if self.by_alerts and self._is_meant(alert):
                self._take_alert(alert)
            self.journal.keep("alert", alert["n"])
        entry = self.alerted
        if entry and now - entry["at"] > LATE_CLOSE:
            last, kept = self._kept
            self.alerted = None
            if self.settings["on"]:
                self._let_go(entry, kept if last >= entry["at"] and kept else f"Its alert is {now - entry['at']:.0f} seconds old.")

    def _is_meant(self, alert: dict) -> bool:
        """Is this alert for the account and the contract the owner chose?"""
        wanted = self.settings.get("alert_account") or ""
        if alert["root"] != self.settings["root"]:
            other = f"It is for {alert['root']}, and {self.settings['contract']} is chosen on the desk's page."
        elif wanted and wanted.lower() not in [name.lower() for name in alert["accounts"]]:
            other = "It names another account than the one on the desk's page."
        else:
            return True
        if self.settings["on"] and (self.turn, other) not in self._ignored:
            self._ignored.add((self.turn, other))
            self._event("note", text=f"A TradingView alert was not traded. {other}")
        return False

    def _take_alert(self, alert: dict) -> None:
        side, before, at = alert["side"], alert["prev"], alert["at"]
        trade = self.trade if self.trade and self.trade.key.startswith("alert/") and self.trade.state != "left" else None
        if trade and side == trade.side:
            return  # it says again what is held already
        if trade and (side or before in (None, trade.side)):
            trade.leave = trade.leave or "TradingView alert"
            self.journal.put(trade)
        if not side:
            if self.alerted and before in (None, self.alerted["side"]):
                entry, self.alerted = self.alerted, None
                if self.settings["on"]:
                    self._let_go(entry, "The script was out again before it could be pressed.")
            elif not trade and before:
                if before == self._unanswered:
                    self._unanswered = 0
                else:
                    self._gone_early = before, at
            return
        early, self._gone_early = self._gone_early, (0, 0.0)
        # Its number is the desk's own clock, as is the time of the switch.
        if alert["n"] / 1000 <= self.settings["turned_epoch"] or self.clock() - at > 300 or before == side or (early[0] == side and at - early[1] < SWAPPED):
            return  # from before the switch, more of a trade that is not held here, or over already
        self.alerted = {
            "key": f"alert/{alert['n']}", "id": "Alert", "signal": alert.get("signal") or f"Alert to {'buy' if side > 0 else 'sell'}", "side": side, "at": at,
            "price": alert["price"] or self.price or 0.0, "qty": alert["qty"], "stop": alert["stop"], "limit": alert["limit"],
        }

    def _with_stop(self, entry: dict) -> dict:
        """TradingView's message has no stop unless the script writes one in it. The desk's own run often knows it: an order that
        waited for this price, or the trade itself. Without either the stop goes as far as the script ever risks, a little less
        so that the price may still move. The trade is closed sooner once the desk's run has shown the script's own stop."""
        if entry["stop"] is not None:
            return entry
        side, near = entry["side"], 8 * self._tick_size
        plan = self.plan or {"trade": None, "waiting": []}
        its = plan["trade"]
        orders = [its] if its and abs(its["filled"] - entry["at"]) < SAME_TRADE else []
        for order in [*orders, *plan["waiting"]]:
            if order["side"] == side and order["stop"] is not None and abs(order["price"] - entry["price"]) <= near:
                return {**entry, "stop": order["stop"], "limit": order["limit"]}
        most = self.settings.get("points")
        return {**entry, "stop": _tick(self.price - (most - near) * side, self._tick_size, side)} if most and most > 2 * near else entry

    def _miss_alert(self, now: float) -> None:
        """The desk's own run is in a trade and TradingView has sent nothing: its alert is off, or it goes somewhere else."""
        its = self.plan["trade"] if self.plan else None
        if not its or its["filled"] <= self.settings["turned_epoch"] or not ALERT_LOST < now - its["filled"] - 60 * its["inside"] < 900:
            return
        if abs(self._last_alert - its["filled"]) > SAME_TRADE + 60 * its["inside"] and self.journal.pass_over(its["key"], "no alert came"):
            self._event("warning", subject="TradingView sent no alert", text=(
                f"The desk's own run took {its['signal']} at {its['price']:,.2f}, and no alert came for it, so nothing was traded. "
                "Look whether the strategy's alert in TradingView is on and has this desk's address."
            ))

    def _alert_due(self, on: bool) -> dict | None:
        """The entry an alert asks for, with its stop and target at this price, or None."""
        entry = self.alerted
        if entry is None or self.price is None or self.journal.known(entry["key"] if on else f"practice/{entry['key']}"):
            return None
        fit, why = self._fit(self._with_stop(entry), self.price)
        if fit is None:
            self._kept = self.clock(), why
            self.say = f"{entry['signal']} at {entry['price']:,.2f} is not pressed yet. {why}"
        return fit

    def _nothing_left(self) -> None:
        """The owner asked for a close and this program holds no trade: tell the desk once, so the switch works again."""
        held = self.panel.position
        if held is None or self._told_flat == self.turn:
            return
        self._told_flat = self.turn
        if held:
            self._fail(f"The account holds {self._called(held)} that this program did not open. Close it yourself.")
        self._event("closed_out", flat=not held)

    def _tidy(self, now: float) -> None:
        """A trade has ended. Were its stop or its target still working, it would open a new one some day. While the switch is
        on, that keeps the next trade away; when it is off, nobody else would notice."""
        if self.panel.position is not None:
            self._tidy_until = 0.0  # Panel has seen the account flat and no order left
        elif now > self._tidy_until and not self.settings["on"]:
            self._tidy_until = 0.0
            self._fail(self.panel.left or f"The trade is over, and it cannot be seen whether its stop and its target are gone. {self.panel.problem} Look at the orders in TradingView.")

    def _called(self, position: int) -> str:
        return f"{abs(position)} {self.panel.root} {'long' if position > 0 else 'short'}" if position else "none"

    # Entries.

    def _seek(self, now: float) -> None:
        on = bool(self.settings["on"])
        if self._tidy_until:
            self._tidy(now)
        if on and self._try_out(now):
            return
        self.stopped = self._unseen(now) or (self._unfit(now) if on else "") if self.by_alerts else self._blind(now) or (self._not_now(now) if on else "")
        if self.stopped:
            self._kept = now, self.stopped
            self.say = self.stopped if on else f"Off, nothing is pressed. {self.stopped}"
            return
        row = self._alert_due(on) if self.by_alerts else self._due(now, on)
        if row is not None:
            if on:
                self._enter(now, row, min(int(row["qty"] or 1), int(self.settings["qty"])) if self.by_alerts else None)
            else:
                self._practise(now, row)
            return
        if self.by_alerts and on:
            self._miss_alert(now)
            if self.alerted:
                return
        waiting = sorted(self.plan["waiting"] if self.plan else [], key=lambda order: abs(order["price"] - self.price))
        words, whys = [], []
        for order in waiting:
            word, (fits, why) = f"{'buy' if order['side'] > 0 else 'sell'} at {order['price']:,.2f}", self._fit(order, order["price"])
            words.append(word) if fits else whys.append(f"The script's next entry, to {word}, will not be taken. {why}")
        if self.by_alerts:
            last = f" The last one came at {_clock(self._last_alert)}." if self._last_alert else ""
            self.say = f"{'' if on else 'Off, nothing is pressed. '}Waiting for TradingView's next alert.{last}"
        elif on and whys and not words:
            self.say = self.stopped = whys[0]
        else:
            self.say = ("" if on else "Off, nothing is pressed. ") + (f"Waiting to {' or '.join(words)}." if words else "Waiting for the script's next entry.")
        if not on:
            return
        next_one = waiting[0] if waiting and not self.journal.known(waiting[0]["key"]) else None
        fit = self._fit(next_one, next_one["price"])[0] if next_one else None
        if fit:
            self.window.prepare(fit["side"], int(self.settings["qty"]), fit["stop"], fit["limit"])
        elif self._rehearsed != self.turn:
            # A ticket that cannot be set has to be known before a trade is due, so it is tried out once.
            tick = self._tick_size
            points = self.settings.get("points") or 100 * tick
            if self.window.prepare(1, int(self.settings["qty"]), _tick(self.price - points, tick, 1), _tick(self.price + 2 * points, tick, 1)):
                self._rehearsed = self.turn

    def _try_out(self, now: float) -> bool:
        """The owner's trial: a small trade made now and closed again, so that every step is seen to work. True while
        it is the trial's turn."""
        trial = self.settings.get("trial")
        if not trial or self.journal.known(f"trial/{trial['at']}"):
            if self._trial_waits and not trial:
                self._event("note", text=f"The trial was not made. {self._trial_waits}")
            self._trial_waits = ""
            return False
        self._trial_waits = self._unseen(now) or self._unfit(now)
        if self._trial_waits:
            self.say = f"The trial waits. {self._trial_waits}"
            return True
        away = trial["ticks"] * float(self.settings["tick"])
        self._enter(now, {"key": f"trial/{trial['at']}", "id": TRIAL, "signal": TRIAL, "side": 1, "price": self.price, "stop": self.price - away, "limit": self.price + away}, int(trial["qty"]))
        if self.trade is None and not self.problem:
            self._trial_waits = self._kept[1]  # nothing was pressed, and it is tried again
        return True

    def _blind(self, now: float) -> str:
        """What this program cannot see: the strategy's plan or the price. "" when it sees both."""
        plan = self.plan
        if now - self.heard <= DESK_GONE:
            if plan is None or plan["strategy_id"] != self.settings["strategy_id"]:
                return self.no_plan or "The desk has not run the strategy on a new candle yet."
            if now > plan["bar_end"] + plan["width"] + 60:
                return f"The desk has no candle since {_clock(plan['bar_end'])}."
        return self._unseen(now)

    def _unseen(self, now: float) -> str:
        """Why the desk or the price cannot be trusted at this moment, or ""."""
        if now - self.heard > DESK_GONE:
            return f"The desk has not answered for {now - self.heard:.0f} seconds." if self.heard else "The desk has not answered yet."
        if self.price is None:
            return "There is no price in the TradingView window."
        if now - self.price_at > FROZEN:
            return f"The price in the TradingView window has not moved for {now - self.price_at:.0f} seconds. If the chart there goes on, reload its tab."
        return ""

    def _not_now(self, now: float) -> str:
        """Why no new trade of the strategy may be taken now, or "" when one may."""
        unfit, hole = self._unfit(now), self.plan.get("hole")
        if not unfit and not any(self._agreed):
            return "The price in the window is first compared with the desk's next candle."
        if unfit or not hole:
            return unfit
        first, last = (datetime.fromtimestamp(epoch) for epoch in hole)
        return (
            f"The desk's chart has no candles from {first:%a %H:%M} to {last:%a %H:%M}. New trades wait until they are filled in: "
            "the desk asks Yahoo for them every five minutes."
        )

    def _unfit(self, now: float) -> str:
        """Why nothing at all may be opened now, or ""."""
        if self.problem or self.settings["problem"]:
            return self.problem or self.settings["problem"]
        if now >= self.settings["flat_by"] - 60:
            return "Too close to the end of the session for a new trade."
        failed = next((check for check in self.checks if check["blocks"] and not check["ok"]), None)
        if failed is not None or not self.checks:
            return failed["text"] if failed else "Checking the TradingView window."
        return self._not_flat()

    def _not_flat(self) -> str:
        """Why the account is not free for a new trade, or ""."""
        position = self.panel.position
        if position is None:
            return self.panel.problem or self.panel.left or "Reading the account's position in TradingView."
        return f"The account already holds {self._called(position)} that this program did not open." if position else ""

    def _due(self, now: float, on: bool) -> dict | None:
        """The entry to press now, with its final stop and target, or None."""
        plan, since = self.plan, int(self.settings["turned_epoch"])
        end = plan["bar_end"] + plan["width"]
        rows: list[tuple[dict, float]] = []
        if plan["trade"] and plan["trade"]["filled"] > since:
            rows.append((plan["trade"], plan["trade"]["filled"] + (LATE_TOUCH if plan["trade"]["inside"] else LATE_CLOSE)))
        if plan["bar_end"] > since:
            rows += [(row, plan["bar_end"] + LATE_CLOSE) for row in plan["now"] if row["kind"] == "entry"]
        if now < end:
            rows += [(order, end + LATE_TOUCH) for order in plan["waiting"] if _touched(order, self.price) and not self._over_already(order, plan["bar_end"])]
        for row, latest in rows:
            if self.journal.known(row["key"] if on else f"practice/{row['key']}"):
                continue
            fit, why = self._fit(row, self.price)
            if fit is not None and now <= latest:
                return fit
            if now > latest and on:
                since, (last, kept) = row.get("filled", plan["bar_end"]), self._kept
                self._let_go(row, " ".join(dict.fromkeys(filter(None, (kept if last >= since else "", why)))) or f"The desk heard of it {now - since:.0f} seconds late.")
        if on and plan is not self._over:
            self._over = plan
            for row in plan["closed"]:
                if row["filled"] > since and not self.journal.known(row["key"]) and not self._took(row):
                    self._let_go(row, "It was over before this program heard of it.")
        return None

    def _took(self, row: dict) -> bool:
        """Was this the last trade of this program? The price in the window can touch an order a little before the desk's
        candles do, and the script then lists the trade under its next bar."""
        last = self.journal.newest("done")
        return bool(
            last and (last.id, last.side) == (row["id"], row["side"]) and abs(row["filled"] - last.began) < self.plan["width"]
            and last.script_key not in [done["key"] for done in self.plan["closed"]]
        )

    def _over_already(self, order: dict, since: float) -> bool:
        """Has the price been at this waiting order since then, and after that at its stop or its target? Then the script's
        trade is over, though the desk only says so with its next candle."""
        side, touched = order["side"], False
        for when, price in self._prices:
            touched = touched or (when >= since and _touched(order, price))
            if touched and ((order["stop"] is not None and (price - order["stop"]) * side <= 0) or (order["limit"] is not None and (price - order["limit"]) * side >= 0)):
                return True
        return False

    def _fit(self, row: dict, price: float, most_worse: float = WORSE) -> tuple[dict | None, str]:
        """The entry with the stop and target it would get at this price, or None and why it is not worth taking."""
        settings, tick, side = self.settings, self._tick_size, int(row["side"])
        wanted, stop, limit = float(row["price"]), row["stop"], row["limit"]
        if stop is None or (wanted - stop) * side <= 0:
            return None, "The script gave it no stop."
        room = (wanted - stop) * side
        worse = (price - wanted) * side
        if worse > max(2 * tick, most_worse * room):
            return None, f"The price was {worse:,.2f} points past {wanted:,.2f}."
        if (price - stop) * side < max(4 * tick, ROOM * room):
            return None, "The price had almost reached its stop."
        if limit is not None and (limit - price) * side < 2 * tick:
            return None, "The price had already reached its target."
        # The most a trade may risk counts from the price it is likely to get, two ticks past the script's.
        fill = max(price * side, wanted * side + 2 * tick) * side
        most = settings.get("points")
        if most and (fill - stop) * side > most:
            stop = _tick(fill - most * side, tick, side)
        risk = (price - stop) * side * float(settings["point"]) * int(settings["qty"])
        left = settings.get("loss_left")
        if left is not None and any(event["kind"] == "exited" for event in self.journal.events()):
            return None, "The last trade is not counted against today's limit yet."
        if left is not None and risk > left:
            return None, f"Its stop could lose ${risk:,.0f} and today's limit leaves ${max(left, 0):,.0f}."
        return {**row, "stop": stop, "limit": limit}, ""

    def _still(self, row: dict, price: float | None) -> str:
        """Why the entry is not worth it any more at the price just before the press, or "". The price may have gone as far
        again while the ticket was being set: without that, trades were missed that were good a second before."""
        if price is None:
            return "There is no price in the TradingView window."
        if row["id"] == TRIAL:
            return ""
        fit, why = self._fit(row, price, 2 * WORSE)
        if fit and (fit["stop"] - row["stop"]) * row["side"] > 4 * self._tick_size:
            return "The price moved while the order ticket was being set, and the stop was too far away for it."
        return why

    def _let_go(self, row: dict, why: str) -> None:
        if self.journal.pass_over(row["key"], why):
            text = f"Not taken: {row.get('signal') or row['id']} at {row['price']:,.2f}. {why}"
            if row["key"] == self._tried[0]:
                self._event("warning", subject="A trade was missed", text=text)  # the program tried, and could not
            else:
                self._event("note", text=text)

    def _practise(self, now: float, row: dict) -> None:
        """The switch is off: note what would have been pressed, once an entry."""
        if self.journal.pass_over(f"practice/{row['key']}", "", "practice"):
            self._event("practice", side=row["side"], signal=row.get("signal") or row["id"], asked=row["price"], price=self.price)

    def _enter(self, now: float, row: dict, qty: int | None = None) -> None:
        trade = Trade(
            key=row["key"], id=row["id"], signal=row.get("signal") or row["id"], side=int(row["side"]), qty=qty or int(self.settings["qty"]),
            account=self.settings["account"], contract=self.settings["contract"], wanted=float(row["price"]), asked=float(self.price),
            stop=row["stop"], limit=row["limit"], began=now, turn=self.turn, script_key=row["key"], before=sorted(self.panel.old or ()),
        )
        if not self.journal.start(trade):
            return
        self.trade = trade
        result = _guarded(lambda: self.window.enter(trade.side, trade.qty, trade.stop, trade.limit, lambda price: self._still(row, price)))
        word = "Buy" if trade.side > 0 else "Sell"
        if result.kind in ("passed", "failed"):
            # Nothing was pressed, so the entry stands for as long as its time and the price allow.
            self.trade = None
            self.journal.forget(trade.key)
            self.say = f"{trade.signal} is not pressed yet. {result.why}"
            self._kept = self.clock(), result.why
            if result.kind == "failed":
                self._checked = 0.0
                if self._tried != (trade.key, result.why):
                    self._tried = trade.key, result.why
                    self.tell(self.say)
            return
        self.alerted = None
        if result.kind == "refused":
            self._drop("failed", result.why)
            self._fail(f"{trade.signal}: nothing was ordered. {result.why}")
            return
        self.tell(f"Pressed {word} {trade.qty} {trade.contract} for {trade.signal}: script {trade.wanted:,.2f}, window {trade.asked:,.2f}, {self.clock() - now:.2f} s to press. {result.why}".rstrip())
        trade.why = result.why
        self.say = f"Pressed {word}. Waiting for TradingView to show the fill."

    def _await_fill(self, now: float) -> None:
        """The button was pressed. What the account shows says what became of it."""
        trade, held = self.trade, self.panel.held
        came = held.qty * trade.side if held else 0
        entries = [order for order in self.panel.news if order.side == trade.side and order.kind == "Market"]
        filled = next((order for order in entries if order.filled), None)
        refused = next((order for order in entries if order.status == "rejected"), None)
        if came >= trade.qty or (came > 0 and now - trade.began > 10):
            self._came(now, min(came, trade.qty), held.price)
        elif filled is not None and self._exits():
            self._came(now, min(filled.filled, trade.qty), filled.price)  # and it is closed again already
        elif refused is not None:
            reason = refused.reason or trade.why or "Its list of orders says so, without a reason."
            self._drop("failed", reason)
            self._fail(f"The order for {trade.signal} was refused. {reason}")
        elif now - trade.began > FILL_WAIT:
            self._fail(f"The order for {trade.signal} was pressed at {_clock(trade.began)} and TradingView shows no fill. {trade.why} Look at the account there.".replace("  ", " "))
            if now - trade.began > NEVER_FILLED and self.panel.position == 0:
                self._drop("failed", "TradingView never showed a fill")
        else:
            self.say = f"Waiting for TradingView to show the fill ({now - trade.began:.0f} s)."

    def _came(self, now: float, qty: int, price: float | None) -> None:
        """The trade is open."""
        trade = self.trade
        trade.state, trade.qty, trade.price, trade.filled, trade.why = "in", qty, price or trade.asked, now, ""
        self._since.clear()
        self.journal.put(trade)
        self.window.keep(f"In: {trade.signal}")
        self._event(
            "entered", order=trade.key, account=trade.account, contract=trade.contract, side=trade.side, qty=trade.qty,
            price=trade.price, stop=trade.stop, limit=trade.limit, signal=trade.signal, asked=trade.asked, at=trade.filled,
        )
        self._hold(now)

    # The open trade.

    def _hold(self, now: float) -> None:
        trade, held = self.trade, self.panel.position
        if held == 0:
            if self._can_cross(now):
                self.say = "The trade is over. Its close may still be on the way, so this waits a few seconds."
            else:
                self._finished(now)
            return
        if self.panel.unseen and self.panel.gone:
            self.say = "The open trade ended while this program was not running. Looking up at what price."
            return
        if trade.presses and trade.state == "closing" and held == -trade.side * trade.qty:
            # Its stop filled while the close was on its way, so the close opened the other side, without a stop.
            if self._since.setdefault("turned", now) == now:
                self._fail(f"The stop of {trade.signal} filled just as the trade was closed, and the close opened a trade the other way. That is closed too. Compare the result with TradingView.")
                self._close(now, trade.why)
            else:
                self._close_again(now)
            return
        # A target can fill in parts. What is left is still this program's trade. While TradingView cannot be read the trade
        # is still followed by the price: a close looks at what is there before it presses.
        ours = held is None or 0 < held * trade.side <= trade.qty
        if ours:
            self._since.pop("odd", None)
        elif trade.state != "left":
            if not self._for_a_while("odd", now, 3.0):
                return  # an order that fills in pieces passes through other sizes
            if self._sent_twice(held):
                trade.qty, trade.price = abs(held), self.panel.held.price or trade.price
                self._fail(f"The order for {trade.signal} reached the broker twice, as it can when the connection is lost for a moment. Both were closed.")
                self._close(now, "The order went out twice")
                return
            trade.state = "left"
            self.journal.put(trade)
            self._fail(f"The account now holds {held:+d} {self.panel.root}, not the {trade.side * trade.qty:+d} this program opened. It leaves the position to you.")
        blind = self._out_of_sight(now) if trade.state != "left" else ""
        if not blind:
            self._since.pop("blind", None)
        # The desk mails it when it lasts. It stops nothing: before the next trade the account has to be seen flat.
        self.lost = blind if blind and self._for_a_while("blind", now, BLIND) else ""
        settings = self.settings
        if not settings["on"] and not settings["closing"] and (trade.state == "in" or (trade.state == "closing" and now - trade.tried >= CLOSE_WAIT)):
            trade.state, trade.presses = "left", 0
            self.journal.put(trade)
            stop = self.panel.held.stop if self.panel.held else None
            self._event("note", text=f"The open trade is yours now. {f'Its stop is at {stop:,.2f} at the broker.' if stop else 'Look at its stop in TradingView.'}")
        if trade.state == "left" and not (settings["closing"] and ours):
            if settings["closing"]:
                self._fail(f"The account holds {self._called(held)}, and this program opened {trade.qty}. It closes nothing that it did not open, so close it yourself now.", worse=True)
            self.say = "The open trade is yours. This program only waits for it to close."
            return
        if trade.state == "closing":
            self._close_again(now)
            return
        why = self._reason_to_close(now)
        if why:
            self._close(now, why)

    def _can_cross(self, now: float) -> bool:
        """Did something else, its stop or its target, end the trade after Close was pressed? Some brokers close with an order
        the other way, and until that shows among the finished orders it can still open a trade that nothing protects."""
        trade = self.trade
        settled = any(order.kind == "Market" and order.side == -trade.side for order in self.panel.news)
        return trade.presses > 0 and not settled and now - trade.tried < CROSSES

    def _out_of_sight(self, now: float) -> str:
        """What keeps this program from seeing its trade to the end the strategy gives it, or ""."""
        if self.panel.position is None:
            return f"TradingView cannot be read. {self.panel.problem}".strip()
        if self.panel.held.stop is None and self.panel.problem:
            return f"TradingView does not show its stop. {self.panel.problem}"
        if now - self.price_at > FROZEN:
            return "The price in the TradingView window does not move."
        if self.trade.key.startswith("alert/"):
            return "The desk does not answer, so an alert to close cannot come through." if now - self.heard > AROUND else self._late
        if self.trade.id != TRIAL and now - max(self._seen_to, self.trade.filled) > NO_CANDLE:
            why = (
                "The desk does not answer." if now - self.heard > DESK_GONE
                else f"The desk has had no candle since {_clock(self._seen_to)}. Look whether the one-minute alert still runs in TradingView." if self.plan
                else f"The desk does not run the strategy. {self.no_plan}".rstrip(" .") + "."
            )
            return f"{why} So nobody sees when the script closes this trade."
        return self._late

    def _sent_twice(self, held: int) -> bool:
        """TradingView repeats an order whose answer was lost. Then the account holds, seconds after the press, two of it."""
        trade = self.trade
        if held != 2 * trade.side * trade.qty or self._since["odd"] - trade.began > 20:
            return False
        return [order.filled for order in self.panel.fills() if order.side == trade.side] == [trade.qty] * 2

    def _reason_to_close(self, now: float) -> str:
        """Why the open trade must be closed now, or ""."""
        trade, settings = self.trade, self.settings
        if settings["closing"]:
            return "Closed from the desk's page"
        if now >= settings["flat_by"]:
            return "Out before the end of the session"
        held = self.panel.held
        stop = held.stop if held else None
        if held and stop is None and not self.panel.problem and now - trade.filled > STOP_WAIT:
            self._fail("The trade has no working stop at the broker, so it is being closed.")
            return "No stop at the broker"
        if stop is not None and not trade.stop_seen:
            trade.stop_seen = True
            self.journal.put(trade)
            if abs(stop - trade.stop) > 2 * self._tick_size:
                self._fail(f"The stop at the broker is at {stop:,.2f}, not at the {trade.stop:,.2f} this program asked for. Look at it in TradingView.")
        where, row = self._script(now) if trade.id != TRIAL else ("trial", None)
        if where == "out":
            return row["exit_signal"] or "The script closed it"
        if where == "not":
            return "The script is not in this trade"
        if where == "trial" and trade.stop_seen and now - trade.filled >= TRIAL_SECONDS:
            return "End of the trial"
        words = f"{'Long' if trade.side > 0 else 'Short'} {trade.qty} {trade.contract} from {trade.price:,.2f}."
        self.say = f"{words} " + (
            f"Stop {stop:,.2f} is working at the broker." if stop is not None
            else "Waiting to see its stop at the broker." if held
            else f"TradingView cannot be read at this moment. {self.panel.problem}"
        )
        why = self._level_reached(now, stop if stop is not None else trade.stop, row)
        return "" if why and self.window.doubt() else why

    def _script(self, now: float) -> tuple[str, dict | None]:
        """Where the script is with this trade: "in" it, "out" of it, "not" in it at all, or "unknown" so far."""
        trade, plan = self.trade, self.plan
        if trade.leave:
            return "out", {"exit_signal": trade.leave}
        if plan is None:
            return "unknown", None
        if trade.key.startswith("alert/"):
            return self._own_run(now)
        its = plan["trade"]
        if its and its["key"] == trade.script_key:
            # A script that trades at the next bar's open has asked for its close already.
            leaving = next((row for row in plan["now"] if row["kind"] == "close" and row["id"] in (None, trade.id)), None)
            return ("out", {"exit_signal": leaving["signal"]}) if leaving else ("in", its)
        done = next((row for row in plan["closed"] if row["key"] == trade.script_key), None)
        if done is not None:
            return "out", done
        if plan["seen_to"] < trade.filled - trade.filled % 60 + 120:
            return "unknown", None  # the desk has not seen the minute of this fill, or only just
        if its and its["id"] == trade.id and its["side"] == trade.side:
            # The window's price touched the order a little before the desk's candles did.
            self.journal.pass_over(its["key"], f"the trade pressed as {trade.key}", "same")
            trade.script_key = its["key"]
            self.journal.put(trade)
            return "in", its
        if any(order["id"] == trade.id and order["side"] == trade.side for order in plan["waiting"]):
            return "unknown", None  # the script still wants to enter at that price
        return "not", None

    def _own_run(self, now: float) -> tuple[str, dict | None]:
        """What the desk's own run of the script says about a trade that an alert opened. It gives the script's stop and target,
        and it stands in for an exit alert that never came. It never says that the script is not in the trade: TradingView
        has said that it is."""
        trade, plan = self.trade, self.plan

        def same(row: dict | None) -> bool:
            return bool(row) and row["side"] == trade.side and abs(row["filled"] - trade.began) < SAME_TRADE

        if same(plan["trade"]):
            self._since.pop("lost alert", None)
            return "in", plan["trade"]
        done = next((row for row in reversed(plan["closed"]) if same(row)), None)
        return ("out", {"exit_signal": f"{done['exit_signal']}, no alert came"}) if done and self._for_a_while("lost alert", now, ALERT_LOST) else ("unknown", None)

    def _level_reached(self, now: float, stop: float, row: dict | None) -> str:
        """The trade's stop or target, where the broker's own orders are not at it or did not fill."""
        trade, price, side, tick = self.trade, self.price, self.trade.side, self._tick_size
        if price is None or now - self.price_at > FROZEN or self._late:
            return ""
        script_stop, target = (row["stop"], row["limit"]) if row else (None, trade.limit)
        moved = script_stop is not None and (script_stop - trade.stop) * side > tick / 2
        wanted = script_stop if moved else trade.stop
        if (wanted - stop) * side > tick / 2 and (price - wanted) * side <= 0:
            return "Stop, where the script moved it" if moved else "Stop"
        if self._stays("stop", now, (price - stop) * side <= -2 * tick):
            return "Stop passed without a fill"
        reached = target is not None and (price - target) * side >= 0
        if reached and (trade.limit is None or (trade.limit - target) * side > tick / 2):
            return "Target"  # the broker has none there
        if self._stays("target", now, reached or (trade.limit is not None and (price - trade.limit) * side >= 0)):
            return "Target"
        return ""

    def _stays(self, level: str, now: float, there: bool) -> bool:
        """Has the price been at this level, without leaving it, for longer than the broker's own order needs?"""
        if not there:
            self._since.pop(level, None)
        return there and self._for_a_while(level, now, TOUCHED)

    @property
    def _tick_size(self) -> float:
        return float(self.settings["tick"])

    def _for_a_while(self, name: str, now: float, seconds: float) -> bool:
        """True once this many seconds have passed since it was first noticed."""
        return now - self._since.setdefault(name, now) >= seconds

    def _close(self, now: float, why: str) -> None:
        trade = self.trade
        if trade.state != "closing":
            trade.state, trade.why, trade.closing = "closing", why, now
        trade.tried = now
        self.journal.put(trade)
        self.say = f"Closing: {trade.why}."
        side = trade.side if (self.panel.position or 0) * trade.side >= 0 else -trade.side
        result = _guarded(lambda: self.window.close(side, trade.qty))
        self.panel.look_now()
        self.tell(f"Close {trade.qty} {trade.contract} ({trade.why}): {result.kind} {result.why}".rstrip())
        if result.kind in ("failed", "refused"):
            self._fail(f"The trade could not be closed ({trade.why}). {result.why} Close it yourself now.", worse=True)
        if result.kind in ("pressed", "refused", "unsure"):
            trade.presses += 1

    def _close_again(self, now: float) -> None:
        """A close was pressed and the position is still there."""
        trade = self.trade
        self.say = f"Closing: {trade.why}."
        if now - trade.tried < CLOSE_WAIT:
            return
        if trade.presses < 5:
            self._close(now, trade.why)
        elif now - trade.closing > 60:
            self._fail(f"The trade is still open a minute after it was closed ({trade.why}). Look at the account and close it yourself.", worse=True)

    def _exits(self) -> list[Order]:
        """The orders that closed the trade, the last one first. The other way round when it ended while this program was not
        running: the owner may have traded on."""
        exits = [order for order in self.panel.news if order.side == -self.trade.side and order.filled and order.price]
        return exits if self.panel.unseen else exits[::-1]

    def _finished(self, now: float) -> None:
        """The account is flat: tell the desk how the trade ended, from the account's own orders."""
        trade, exits = self.trade, self._exits()
        left, paid = trade.qty, 0.0
        for order in exits:
            taken = min(left, order.filled)
            paid, left = paid + taken * order.price, left - taken
        if left < trade.qty:
            price = paid / (trade.qty - left)
            why = {"Stop": "Stop", "Limit": "Target"}.get(exits[0].kind) or trade.why or "Closed by hand"
        else:
            price, why = float(self.price or trade.price), f"{trade.why or 'Closed'}, exit price not seen in TradingView"
            if not self.panel.problem:
                self._fail(f"TradingView shows no {self.panel.root} position any more, and no order that closed it. Look whether the trade is still open.", worse=True)
        self._event(
            "exited", order=trade.key, account=trade.account, contract=trade.contract, side=trade.side, qty=trade.qty, entry=trade.price,
            price=round(price, 4), why=why, signal=trade.signal, entry_time=trade.filled, at=now,
        )
        if self._worse and left < trade.qty:
            self.problem, self._worse = "", False   # "Close it yourself now" is not true any more
            self._fail(f"The trade could not be closed at first, and it is closed now. Look at the account in TradingView{', then press Try again' if self.settings['on'] else ''}.")
        self._unanswered = trade.side if trade.key.startswith("alert/") and not trade.leave else 0
        self.window.keep(f"Out: {why}")
        self._drop("done", why)
        self._tidy_until = now + TIDY

    def _drop(self, state: str, why: str) -> None:
        self.trade.state, self.trade.why = state, why
        self.journal.put(self.trade)
        self.trade = None
        self._checked = 0.0

    # What the owner is told.

    def _check(self, now: float) -> None:
        self._checked = now
        rows = [dict(row) for row in self.window.checks()]
        if self.settings.get("account"):
            if self.trade is not None:
                trouble, fine = self.panel.problem, "The open trade is followed in TradingView's panel."
            elif self.panel.position is None and not self.window.on:
                trouble, fine = "", "Whether the account is flat is read once this is on."
            else:
                trouble, fine = self._not_flat(), "The account is flat."
            rows.append({"key": "position", "ok": not trouble, "blocks": True, "text": trouble or fine})
            trouble = self._late or ("" if self._prices else "There is no price in the TradingView window.")
            fine = "The window's price agrees with the desk's candles." if any(self._agreed) else "The window's price is compared with the desk's next candle."
            rows.append({"key": "price", "ok": not trouble, "blocks": True, "text": trouble or fine})
            if self._following[0] not in ("", PAPER):
                rows.append(self._second_look(now))
        self.checks = rows

    def _second_look(self, now: float) -> dict:
        """NinjaTrader shows the same account. It only checks: the trades go on whatever it shows. When that is something
        else for longer than its log is ever late, the owner hears of it, once a session."""
        trouble, theirs, ours = self.ninja.problem(), self.ninja.position, self.panel.position
        if trouble or None in (theirs, ours) or theirs == ours:
            self._since.pop("apart", None)
            stop = self.ninja.stop(theirs) if theirs and not trouble else None
            text = (
                f"{trouble} It only checks the trades, so they go on without it." if trouble
                else "NinjaTrader is being asked what the account holds." if theirs is None
                else f"NinjaTrader shows {self._called(theirs)} on the account{f', its stop at {stop:,.2f}' if stop else ''}." if theirs
                else "NinjaTrader shows the account flat."
            )
            return {"key": "ninjatrader", "ok": not trouble, "blocks": False, "text": text}
        apart = self._for_a_while("apart", now, NINJA_LATE)
        text = f"NinjaTrader shows {self._called(theirs)} on the account and TradingView shows {self._called(ours)}."
        if apart and self.settings["on"] and self._told_apart != self.settings["flat_by"]:
            self._told_apart = self.settings["flat_by"]
            self._event("warning", text=f"{text} Look at the account. The strategy goes on trading by what TradingView shows.")
        return {"key": "ninjatrader", "ok": not apart, "blocks": False, "text": text}

    def _event(self, kind: str, **more) -> None:
        event = {"id": uuid.uuid4().hex, "kind": kind, "time": more.pop("at", None) or self.clock(), **more}
        self.journal.add_event(event)
        if more.get("text"):
            self.tell(more["text"])

    def _fail(self, text: str, worse: bool = False) -> None:
        """Take no new trade until the owner has looked. The first problem stays; it is the one that explains the rest. Only a
        trade that could not be closed is worse than any of them."""
        if self.problem and (self._worse or not worse):
            return
        self.problem = self.say = text
        self._worse = worse
        self.journal.keep("problem", text)
        self._event("problem", text=text)
        self.window.keep(text)

    def report(self) -> dict:
        """What the desk's page shows, once a second. The other thread asks for it, so each thing is looked at once."""
        trade, held = self.trade, self.panel.held
        shown = None
        if trade is not None and trade.state != "pressed":
            stop = held.stop if held else None
            shown = {"stop": stop if stop is not None else trade.stop, "limit": trade.limit, "stop_working": stop is not None if held else None}
        return {
            "checks": self.checks, "price": self.price, "say": self.say, "turn": self.turn, "trade": shown, "account": self.window.seen,
            "stopped": bool(self.stopped) and trade is None, "lost": self.lost if trade is not None else "",
            "blind": self._unseen(self.clock()) if self.settings.get("account") else "",
        }


def _touched(order: dict, price: float) -> bool:
    """Has the price reached a waiting order? A stop is reached from its near side, a limit from its far side."""
    past = (price - order["price"]) * order["side"]
    return past >= 0 if order["kind"] == "stop" else past <= 0


def _tick(price: float, tick: float, side: int) -> float:
    """A stop rounded to a price the market trades, toward the entry, so rounding never adds risk."""
    steps = price / tick
    return round((-(-steps // 1) if side > 0 else steps // 1) * tick, 6)


def _guarded(press: Callable[[], Result]) -> Result:
    """A press that ended in an error may still have reached the broker."""
    try:
        return press()
    except Exception as exc:
        traceback.print_exc()
        return Result("unsure", f"{type(exc).__name__}: {exc}")


def _clock(epoch: float) -> str:
    return datetime.fromtimestamp(epoch).strftime("%H:%M:%S")


# ---------------------------------------------------------------- the desk


class Desk:
    """Asks the desk about once a second, on its own thread, so a slow answer never holds up the price."""

    def __init__(self, journal: Journal, report: Callable[[], dict], url: str = DESK, home: Path = HOME):
        self.journal, self.report, self.url, self.home = journal, report, url, home
        self.name = uuid.uuid4().hex
        self.latest: dict | None = None
        self.trouble = "The desk has not answered yet."
        self.beat = time.time()  # the price loop's last sign of life

    def ask(self) -> None:
        body = {"program": {"id": self.name}, **self.report(), "events": self.journal.events()}
        silent = time.time() - self.beat
        if silent > 5:
            body["checks"] = [{"key": "window", "ok": False, "blocks": True, "text": f"The TradingView window has not answered for {silent:.0f} seconds."}]
        try:
            key = (self.home / "account_trader.key").read_text(encoding="utf-8").strip()
        except OSError:
            key = ""
        request = urllib.request.Request(
            f"{self.url}/api/account-trader/exchange", json.dumps(body).encode("utf-8"),
            {"Content-Type": "application/json", "X-Trader-Key": key},
        )
        try:
            with urllib.request.urlopen(request, timeout=8) as answer:
                said = json.load(answer)
        except urllib.error.HTTPError as exc:
            # The desk writes the key file when it is first asked, so the first try can be refused.
            self.trouble = f"The desk refused this program ({exc.code})."
            return
        except (OSError, ValueError) as exc:
            self.trouble = f"The desk does not answer: {exc}"
            return
        if not said.get("ok"):
            self.trouble = str(said.get("reason") or "The desk refused this program.")
            return
        self.trouble, self.latest = "", said

    def run(self) -> None:
        while True:
            try:
                self.ask()
            except Exception:
                traceback.print_exc()
            time.sleep(self._pause())

    def listen(self, inbox: deque) -> None:
        """Waits at the desk for TradingView's next alert. The desk answers the moment one arrives."""
        after = int(self.journal.kept("alert") or (time.time() - LATE_CLOSE) * 1000)
        while True:
            try:
                key = (self.home / "account_trader.key").read_text(encoding="utf-8").strip()
                request = urllib.request.Request(
                    f"{self.url}/api/account-trader/alerts", json.dumps({"after": after}).encode("utf-8"),
                    {"Content-Type": "application/json", "X-Trader-Key": key},
                )
                with urllib.request.urlopen(request, timeout=30) as answer:
                    said = json.load(answer)
                    for alert in said["alerts"]:
                        # How old it is by the desk's clock, put on this one: the two can be seconds apart.
                        inbox.append({**alert, "at": time.time() - max(0.0, said["now"] - alert["at"])})
                        after = max(after, alert["n"])
            except (OSError, ValueError, KeyError):
                time.sleep(1)  # the other thread tells what is wrong with the desk

    def _pause(self) -> float:
        """A second, and less just after a bar ends, when the script's next orders are on their way."""
        plan = (self.latest or {}).get("plan")
        after = time.time() - (plan["bar_end"] + plan["width"]) if plan else -1
        return 0.4 if 0 <= after < 25 or self.journal.events() else 1.0


# ---------------------------------------------------------------- the program


def _only_copy() -> bool:
    """False when this program is already running on this PC."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW(None, False, "futures-desk-account-trader")
    return ctypes.get_last_error() != 183


def _ignore_clicks() -> None:
    """A click into a console window holds a program at its next line of text until a key is pressed. Switch that off."""
    kernel = ctypes.WinDLL("kernel32")
    kernel.GetStdHandle.restype = ctypes.c_void_p
    keyboard, mode = ctypes.c_void_p(kernel.GetStdHandle(-10)), ctypes.c_ulong()
    if kernel.GetConsoleMode(keyboard, ctypes.byref(mode)):
        kernel.SetConsoleMode(keyboard, (mode.value | 0x80) & ~0x40)


def _stay_awake(on: bool) -> None:
    """Keep the PC and the screen awake while the account is being traded."""
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x1 | 0x2 if on else 0))


def main() -> int:
    options = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    options.add_argument("--watch", action="store_true", help="look only: never press a button, whatever the switch says")
    options.add_argument("--desk", default=DESK)
    chosen = options.parse_args()
    if not _only_copy():
        print("The account trader is already running in another window.")
        return 3
    _ignore_clicks()

    from desktop.tv_window import TradingView

    def tell(text: str) -> None:
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {text}"
        print(line, flush=True)
        with (HOME / "account_trader_program.log").open("a", encoding="utf-8") as log:
            log.write(line + "\n")

    HOME.mkdir(parents=True, exist_ok=True)
    journal = Journal(HOME / "account_trader.sqlite")
    trader = Trader(TradingView(presses=not chosen.watch), Ninja(), journal, tell=tell)
    desk = Desk(journal, trader.report, chosen.desk)
    threading.Thread(target=desk.run, daemon=True, name="desk").start()
    threading.Thread(target=desk.listen, args=(trader.inbox,), daemon=True, name="alerts").start()
    tell("Started, watching only." if chosen.watch else "Started. It trades only while the switch on the desk's page is on.")
    heard, said, awake = None, "", None
    while True:
        desk.beat = time.time()
        try:
            if desk.latest is not heard:
                heard = desk.latest
                trader.hear(heard)
            trader.step()
        except Exception as exc:
            traceback.print_exc()
            trader._fail(f"The program met an error: {type(exc).__name__}: {exc}")
            time.sleep(1)
        on = bool(trader.settings.get("on"))
        if on != awake:
            _stay_awake(on)
            awake = on
        shown = trader.say if heard else desk.trouble
        if shown != said:
            said = shown
            print(f"{datetime.now():%H:%M:%S}  {shown}", flush=True)
            ctypes.windll.kernel32.SetConsoleTitleW(f"Account trader: {'ON' if on else 'off'}")
        time.sleep(0.02)


if __name__ == "__main__":
    sys.exit(main())

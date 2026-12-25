"""The TradingView window on this PC: its price, its order ticket, and its positions (owner, 2026-12-24).

The names and the order of the ticket's parts come from TradingView's own page code of 2026-12-23. The order ticket is
filled in as the owner would fill it: Market, the contracts, the stop loss and the take profit as prices. Then it is
read back whole, and only a ticket that says exactly what was wanted is sent, with one press. Anything else on the
screen sends nothing and becomes a sentence for the owner.

The Buy and Sell buttons on the chart itself are never used: with One-click trading they order at once, without a stop.
"""

from __future__ import annotations

import ctypes
import re
import time
from collections import deque
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property, partial
from itertools import dropwhile
from pathlib import Path
from typing import Any

from desktop.trader import HOME, PAPER, Result
from desktop.tv_account import (
    COMPETITION, TABS, Closed, Loading, Order, Position, Trouble, account_name, first_text, inside, is_new, is_paper, read_orders, read_positions, root_of, same_account, tabs,
)
from desktop.uia import AppWindow, Control, Part, Unconfirmed, WindowError, number, plain, windows

PROGRAM = "TradingView.exe"
WAITS, SENT = "Start creating order", "Order sent"
SEND_AGAIN = ("Send", "Send Order")  # TradingView shows the order once more first, when that is switched on
CLOSE_QUESTIONS = ("Close position", "Close this position?")
DELAYED_QUESTION = "Send order without real-time data?"
DELAYED = "TradingView shows delayed prices for this market, so nothing is sent. Connecting a live Tradovate account there once brings real-time prices for a week."
LATE_BROKER = (
    "TradingView gets this broker's own prices late and checks the stop and the target against them, so it can refuse an order that is right. "
    "Real-time data at the broker cures that."
)
LOOK_ONLY = "The Windows program was started to look only. Start it without --watch to trade."
NOT_CONNECTED = "TradingView is not connected to a broker. Click Trade at the top of the chart in TradingView and connect the account."
NO_BUTTONS = (
    "The Sell and Buy buttons on the chart are not showing. Switch on Buy/sell buttons in the chart's settings, under Trading: "
    "this program reads the price there when TradingView leaves it standing still in the window's title."
)
TWO_CHARTS = (
    "The TradingView window shows more than one chart. Choose a layout with one: this program reads the price at that chart's "
    "Sell and Buy buttons when TradingView leaves it standing still in the window's title."
)
MAY_BE_OLD = "The price in the title of the TradingView window can be old: it has not just moved, and the buttons on the chart do not say the same."
# The title stands still when it has not changed for this many seconds.
STANDS = 5.0
# The last price is near the bid and the ask when it is within this share of it. That is 3 points on NQ.
NEAR = 1e-4

_SEND = re.compile(r"(Buy|Sell) (\S+) (\S+) (MARKET|@ .+)")
_EXIT = re.compile(r"(Take profit|Stop loss)(?: ([^.]{1,20}))?")
# The quantity can also be money or a share of the balance: USD, USD margin, % balance, Risk USD, Risk % balance.
_NOT_CONTRACTS = re.compile(r"%|margin|Risk|[Cc]urrency|^(USD|EUR|GBP|JPY|CHF|CAD|AUD|NZD|HKD|SGD|INR|BRL|MXN|ZAR|SEK|NOK|DKK|PLN|CNH|KRW|TRY)$")
# The button at the bottom of the chart that opens and closes the account panel. The broker's name is written on it.
_ACCOUNT_BUTTON = re.compile(r"(Open|Collapse) account manager")
# The bid and the ask on the chart's own Sell and Buy buttons.
_OFFERS = "sell-buy-button-price-"


# ---------------------------------------------------------------- what the screen says


@dataclass(frozen=True)
class Exit:
    """The take profit or the stop loss in the ticket."""

    switch: Control
    unit: str  # what its number means: price, ticks, ...
    field: Control

    @property
    def price(self) -> float | None:
        """Its price, or None while it is switched off."""
        return number(self.field.value) if self.switch.on else None


@dataclass(frozen=True)
class Ticket:
    """The order ticket as it stood when it was read. A part that is not there is None."""

    sell: Control | None
    buy: Control | None
    market: Control | None
    quantity: Control | None
    exits: Control | None
    target: Exit | None
    stop: Exit | None
    send: Control | None  # None while an order is on its way
    levels: bool  # several exits, which the paper account can have, stand in place of the two
    warnings: str

    @property
    def side(self) -> int:
        return 1 if self.buy and "active" in self.buy.words else -1 if self.sell and "active" in self.sell.words else 0

    @property
    def waits(self) -> bool:
        """After an order, and after a change of the chart, the ticket rests until one of its parts is used."""
        return self.send is not None and self.send.name in (WAITS, SENT)

    @property
    def trouble(self) -> str:
        """Why no trade could be set in this ticket, or ""."""
        if self.levels:
            return "The order ticket has exit levels. Delete them there: this program sets one stop loss and one take profit."
        parts = {"Sell": self.sell, "Buy": self.buy, "Market": self.market, "quantity": self.quantity}
        missing = [name for name, part in parts.items() if part is None]
        if missing:
            return f"The order ticket looks different from the one this program knows. It has no {', '.join(missing)}. {self.warnings}".strip()
        if _NOT_CONTRACTS.search(self.quantity.name):
            return (
                f"In the order ticket, click “{self.quantity.name}” above the quantity and choose Units. If it changes back, switch off "
                "“SL enables quantity in risk” in the ticket's own settings."
            )
        if self.market.selected and self.exits is None:
            return "TradingView offers no Exits for a market order on this account, so a trade could not get its stop."
        for name, part in (("Stop loss", self.stop), ("Take profit", self.target)):
            if part is not None and part.unit != "price":
                return f"In the order ticket, click “{plain(f'{name} {part.unit}')}” and choose Price."
        return ""

    def differs(self, root: str, side: int, qty: int, stop: float, limit: float | None) -> str:
        """What the ticket says that is not this order, or ""."""
        word = "Buy" if side > 0 else "Sell"
        says = _SEND.fullmatch(self.send.name) if self.send else None
        if not says or says[1] != word or number(says[2]) != qty or root_of(says[3]) != root or says[4] != "MARKET":
            return f"Its button says “{self.send.name if self.send else ''}”, not {word} {qty} {root} MARKET."
        if self.side != side or not self.market.selected or number(self.quantity.value) != qty:
            return f"It is not set to {word} {qty} at the market."
        for name, part, price in (("stop loss", self.stop, stop), ("take profit", self.target, limit)):
            shown = part.price if part else None
            if shown != price or (price is not None and part.unit != "price"):
                return f"Its {name} is {'off' if shown is None else f'{shown:,.2f}'}, not {'off' if price is None else f'{price:,.2f}'}."
        return ""


def read_ticket(rows: list[Control]) -> Ticket:
    """The ticket's parts out of everything inside it, top to bottom. The two exit prices have no name of their own, so
    each is the first field after its label, and its switch the last switch before the label."""
    def first(role: str, test: Callable[[Control], bool]) -> Control | None:
        return next((row for row in rows if row.role == role and test(row)), None)

    exits: dict[str, Exit] = {}
    for place, row in enumerate(rows):
        label = _EXIT.fullmatch(row.name) if row.role in ("button", "text") else None
        if label and label[1] not in exits:
            switch = next((other for other in reversed(rows[:place]) if other.on is not None), None)
            field = next((other for other in rows[place + 1:] if other.role == "edit"), None)
            if switch and field:
                exits[label[1]] = Exit(switch, label[2] or "", field)
    return Ticket(
        sell=first("button", lambda row: "sell" in row.words),
        buy=first("button", lambda row: "buy" in row.words),
        # A tab that does not fit is drawn a second time out of sight.
        market=first("tab", lambda row: row.id == "Market" and not row.hidden) or first("tab", lambda row: row.id == "Market"),
        quantity=first("edit", lambda row: row.id == "quantity-field"),
        exits=first("button", lambda row: row.name.startswith("Exits")),
        target=exits.get("Take profit"),
        stop=exits.get("Stop loss"),
        send=next((row for row in reversed(rows) if row.role == "button" and (_SEND.fullmatch(row.name) or row.name in (WAITS, SENT, *SEND_AGAIN))), None),
        levels=first("text", lambda row: row.name == "Protected size") is not None,
        warnings=" ".join(dict.fromkeys(row.name for row in rows if row.role == "text" and row.name.endswith("."))),
    )


class LastPrice:
    """The market's last price. It stands in the window's title and follows every trade there. But TradingView can leave it
    standing still for hours while the chart goes on (seen on 2026-12-24). The chart's own Sell and Buy buttons say the bid
    and the ask. Once they have moved away from a title that stands, that title is old, and the price is kept between them.
    While they stay near it, there may just have been no trade.

    An old title counts again when it moves in small steps and agrees with the buttons. A single change is not enough: when
    another tab comes to the front, the title can jump to a price that is as old. While the title is old and the buttons
    cannot be read, there is no price.

    With a broker those buttons say the broker's own prices, which can be minutes late. There they count only after they
    have agreed with a title that moved, and again after the broker was away: until then they were TradingView's own."""

    def __init__(self, same: bool):
        self.same = same  # the buttons and the title have the same source, as with the paper account
        self.price: float | None = None
        self._title: float | None = None
        self._moved = 0.0  # when the title last moved in a small step
        self._old = False  # the buttons have shown that it is old
        self._first: Offer | None = None  # what they said first since it changed
        self._read = 0.0  # when they were read last
        self._next = 0.0  # when to look at them again, should the title stand until then
        self._compare = 0.0  # when to compare them with the next move of the title
        self._agreed: deque[bool] = deque(maxlen=40)

    @property
    def buttons_count(self) -> bool:
        """Late prices agree by chance now and then, so a few comparisons are not enough."""
        return self.same or (sum(list(self._agreed)[-6:]) >= 4 and sum(self._agreed) >= 0.7 * len(self._agreed))

    def broker_away(self) -> None:
        self._agreed.clear()

    def alive(self, now: float) -> bool:
        """The title moves, so the buttons cannot know better."""
        return not self._old and now < self._moved + 1.0

    def see(self, title: float | None, now: float, offer: Callable[[], Offer | None]) -> float | None:
        """The price now. offer looks at the buttons, and is only asked when that can change something."""
        if title is None:  # another tab is in front
            return None
        moves = False
        if title != self._title:
            moves = now < self._moved + STANDS
            self._moved = now if small_step(self._title, title) else 0.0
            self._title, self._first, self._next = title, None, now if self._old else now + STANDS
            if not self._old:
                self.price = title
                if not self.same and now >= self._compare:
                    self._compare = now + STANDS
                    if said := offer():
                        self._agreed.append(near(title, said))
        if now >= self._next:
            said = offer()
            if moves and (said is None or not self.buttons_count or near(title, said)):
                self._old, self.price = False, title
            elif said:
                self._read, self._first = now, self._first or said
                self._old = self._old or (self.buttons_count and said != self._first and not near(title, said))
                if self._old:
                    self.price = between(self.price, said)
            self._next = now + (1.0 if said is None else 0.1 if self._old else 0.25)
        return None if self._old and not (self.buttons_count and now < self._read + STANDS) else self.price


Offer = tuple[float, float]  # the bid and the ask


def between(price: float, offer: Offer) -> float:
    return min(max(price, offer[0]), offer[1])


def near(price: float, offer: Offer) -> bool:
    return abs(price - between(price, offer)) <= NEAR * price


def small_step(before: float | None, price: float) -> bool:
    """Did the price move from there as a live one does? Nobody knows how old the first price is, or one after a jump."""
    return before is not None and near(price, (before, before))


def title_price(title: str) -> float | None:
    """'NQ1! ▲ 28,184.00 +0.15% / QO!' is 28184.0."""
    return next((price for word in plain(title).split(" ")[1:3] if (price := number(word)) is not None), None)


@dataclass(frozen=True)
class Screen:
    """What one look at the window gave, each part with everything inside it. A part that is not there is empty."""

    bar: list[Control]  # below the chart; the broker's name is on its button for the account panel
    account: list[Control]  # the account panel, or a list of brokers while there is no broker
    panel: list[Control]  # beside the chart, with the order ticket or the DOM
    trade: list[Control]  # the button above the chart that opens it
    question: list[Control]  # about closing a position
    over: list[Control] = field(default_factory=list)  # what lies over the page, read only after a press

    @cached_property
    def _button(self) -> tuple[Control | None, list[Control]]:
        place = next((place for place, row in enumerate(self.bar) if row.role == "button" and _ACCOUNT_BUTTON.fullmatch(row.name)), None)
        return (None, []) if place is None else (self.bar[place], inside(self.bar, place))

    @property
    def broker(self) -> str:
        """The broker TradingView is connected to, or "". The name counts only beside the green light, which goes out
        when the connection is lost."""
        parts = self._button[1]
        return first_text(parts) if any({"indicator", "green"} <= row.words for row in parts) else ""

    @property
    def account_shows(self) -> bool:
        return any(row.id == TABS for row in self.account) or is_new(self.account)

    @property
    def account_opener(self) -> Control | None:
        """The button that brings up the account panel, or None when pressing it would close the panel."""
        button = self._button[0]
        return button if button and button.name.startswith("Open") else None

    @cached_property
    def ticket(self) -> Ticket | None:
        place = next((place for place, row in enumerate(self.panel) if row.role == "group" and row.name == "Order ticket"), None)
        return None if place is None else read_ticket([row for row in inside(self.panel, place) if not row.inner])

    @property
    def delayed(self) -> bool:
        """Does the paper account get its prices late? With a broker this button is about the broker's own prices."""
        return self.broker == PAPER and any(row.role == "button" and row.name == "Delayed data" for row in self.panel)

    @property
    def late_broker(self) -> bool:
        """Do the broker's own prices come late? The chart's need not, and the button to send can be off because of it."""
        return self.broker not in ("", PAPER) and any(row.role == "button" and row.name == "Delayed data" for row in self.panel)

    @property
    def changing_contract(self) -> bool:
        """In the last minutes before a change of the contract the chart can show the next one while orders go to the old one."""
        return any("process of switching the contract" in row.name for row in self.panel)

    @property
    def do_not_send(self) -> Control | None:
        """The Cancel under the question whether to send on delayed prices. For Windows that question is no window."""
        asked = dropwhile(lambda row: row.name != DELAYED_QUESTION, self.over)
        return next((row for row in asked if row.role == "button" and row.name == "Cancel"), None)

    @property
    def refusals(self) -> list[str]:
        """What the notices in the corner say about orders and closes that were not taken. They stay until somebody uses the
        window. While TradingView works on its paper account, a window says so in their place."""
        found = [f"TradingView says: {row.name}." for row in self.over if row.role == "text" and row.name.endswith("maintenance")][:1]
        for place, row in enumerate(self.over):
            texts = [part.name for part in inside(self.over, place) if part.role == "text"] if row.role == "listitem" else []
            title, *reason = [*dropwhile(lambda text: not re.search("rejected|Failed to|Cannot", text), texts), ""]
            if title:
                found.append(f"{title}: {' '.join(reason)}".strip())
        return found

    @property
    def ticket_opener(self) -> Control | None:
        """What brings up the order ticket: the Trade button while the panel is closed, Order while its DOM shows."""
        if self.panel and "hidden" not in self.panel[0].words:
            return next((row for row in self.panel if row.role == "radio" and row.name == "Order"), None)
        return next(iter(self.trade), None)


_PARTS = (
    ("toolbar", None, "footer-chart-panel"), ("group", "Account manager", None), ("group", "Trading panel", None), ("button", "Trade", None),
    *(("window", name, None) for name in CLOSE_QUESTIONS),
)
# Where TradingView puts its other questions, and its notices.
_OVER = ("group", None, "overlap-manager-root")


# ---------------------------------------------------------------- the window


class TradingView:
    """What desktop/trader.py sees and does. presses=False looks only, whatever the switch says."""

    def __init__(self, presses: bool = True, program: str = PROGRAM, home: Path = HOME):
        self.presses, self.program, self.home = presses, program, home
        self.contract = self.account = self.root = ""
        self.app: AppWindow | None = None
        self.on = False  # a trade is to be opened, closed or looked up: only then are panels opened that the owner has closed
        self.seen: dict | None = None  # the broker, the account's name and its position, as last seen
        self._pressing = False  # an order or a close is under way, and that goes before the owner's work in the window
        self._notices: list[str] = []  # the refusals that were on the screen before the press
        self._late_broker = False  # the broker's own prices came late when the ticket was looked at last
        self._last = LastPrice(same=True)
        self._asked = False  # TradingView's question about closing the position, open or on its way, came from this program
        self._views: dict[str, list[Control]] = {}  # what was read last, for keep()
        self._next_look = 0.0
        self._set_to: tuple | None = None  # the order the ticket was last set to, and until when that is taken as true
        self._set_until = self._next_try = 0.0
        self._misses = 0  # how often in a row the ticket could not be set
        self._trouble: tuple[tuple, str] | None = None  # the order it could not be set to, and why

    def follow(self, contract: str, account: str) -> None:
        self.contract, self.account, self.root = contract, account, contract.rstrip("1!")
        self.app, self._next_look, self._set_to, self.seen = None, 0.0, None, None
        self._misses, self._trouble, self._asked = 0, None, False
        self._late_broker, self._last = False, LastPrice(same=account == PAPER)

    def price(self) -> float | None:
        """The last price. The window's title follows the chart within a quarter of a second."""
        if self.app is None or not self._shows(self.app.title):
            self.app = None
            if time.monotonic() < self._next_look:
                return None
            self._next_look = time.monotonic() + 1.0
            self._look()
        if self._late_broker:
            self._last.broker_away()
        return self._last.see(title_price(self.app.title) if self.app else None, time.monotonic(), self._offer)

    def _offer(self) -> Offer | None:
        """The bid and the ask on the chart's own buttons, which are only read. None while they do not say them, or say those
        of another chart in the window, or a broker's late ones."""
        try:
            if self._late_broker or not (self.app.wake() or (self.app.texts(_OFFERS) and self.app.wake())):
                return None
            time.sleep(0.03)
            bid, ask = sorted(map(number, self.app.texts(_OFFERS)))
            last = title_price(self.app.title)
        except (WindowError, TypeError, ValueError):
            return None
        return (bid, ask) if last and 0.95 * last < bid and ask < 1.05 * last else None

    def doubt(self) -> str:
        """Why the price may not be the market's of this moment, or "". A title that has just moved is right. Any other can be
        old, and then the chart's own buttons have to say about the same."""
        if self._last.alive(time.monotonic()):
            return ""
        offer = self._offer() if self.app and self._last.buttons_count else None
        return "" if offer and near(self._last.price, offer) else MAY_BE_OLD

    def checks(self) -> list[dict]:
        """What has to be right before a trade, each with a sentence for the owner."""
        self.seen = None
        rows = [] if self.presses else [_check("watch", LOOK_ONLY)]
        if not self.contract:
            return rows
        trouble = self._look()
        rows.append(_check("window", trouble, f"TradingView shows {self.contract}."))
        if trouble:
            return rows
        try:
            screen = self._screen()
        except WindowError as exc:
            return [*rows, _check("account", str(exc))]
        for key, look, fine in (("account", self._on_account, "TradingView is on this account."), ("ticket", self._with_ticket, "The order ticket is open and can be set.")):
            try:
                screen = look(screen)
                rows.append(_check(key, "", fine))
                if key == "ticket":
                    self._late_broker = screen.late_broker
                    if self._late_broker:
                        rows[-1] = _note(key, LATE_BROKER)
            except Closed as exc:
                rows.append(_check(key, str(exc) if self.on else "", str(exc)))  # it does not keep the switch from being turned on
            except WindowError as exc:
                rows.append(_check(key, str(exc)))
        if self.app and (shown := len(self.app.texts(_OFFERS))) != 2:
            rows.append(_note("buttons", TWO_CHARTS if shown > 2 else NO_BUTTONS))
        return rows

    def prepare(self, side: int, qty: int, stop: float, limit: float | None) -> bool:
        """Set the ticket ahead of time, so that only one press is left. True once it says exactly this order."""
        order, now = (side, qty, stop, limit), time.monotonic()
        if order == self._set_to and now < self._set_until:
            return True
        if now < self._next_try or not self._may_press():
            return False
        self._set_to = None
        try:
            self._set(*order)
        except WindowError:
            return False
        self._set_to, self._set_until = order, time.monotonic() + 10
        return True

    def enter(self, side: int, qty: int, stop: float, limit: float | None, still: Callable[[float | None], str]) -> Result:
        """Send one market order with its stop and target. Setting the ticket can take seconds, so still is asked just before
        the press: it says why the price at that moment is not worth the trade any more, or ""."""
        if not self.presses:
            return Result("refused", LOOK_ONLY)
        self._set_to, self._pressing, pressed, order = None, True, False, (side, qty, stop, limit)
        try:
            window = self._window()
            ticket = self._set(*order)
            if self.seen["position"] is None:  # another tab is showing, or the table is just being drawn
                self.holding()
                ticket = self._set(*order)
            if not ticket.send.enabled:
                raise Trouble(" ".join(filter(None, ("Its button is switched off.", ticket.warnings, self._late_broker and LATE_BROKER))))
            if self._window() is not window:
                raise Trouble(f"The {self.contract} chart moved to another window.")
            held = self.seen["position"]
            if held != 0:
                raise Trouble("TradingView does not show what the account holds." if held is None else f"TradingView shows {held:+d} {self.root} on the account already.")
            looked, price = time.monotonic(), self.price()
            passed = still(price if self.app is window else None) or self.doubt()
            if passed:
                return Result("passed", passed)
            pressed = True
            window.act(ticket.send, by=looked + 0.3)  # when the window stands still for a moment, the price is an old one after it
            return self._sent()
        except WindowError as exc:
            return Result("unsure" if pressed and isinstance(exc, Unconfirmed) else "failed", str(exc))
        finally:
            self._pressing = False

    def holding(self) -> Position:
        """What the account to trade holds in this market. Brings up the tab that says so."""
        held = self._read("positions", read_positions)
        self.seen["position"] = held.qty
        return held

    def orders(self) -> list[Order]:
        """The orders in this market that TradingView lists, finished ones too. The paper account keeps those in a tab of
        their own. Afterwards the positions show again."""
        found, there = {}, tabs(self._on_account(self._screen()).account)
        try:
            for tab in ("orders", "history"):
                if tab in there:
                    found |= {order.id: order for order in self._read(tab, lambda *seen, tab=tab: read_orders(seen[0], tab, *seen[1:]))}
        finally:
            self.holding()
        return list(found.values())

    def _read(self, tab: str, read: Callable[[list[Control], str, bool], Any]) -> Any:
        """Bring up a tab of the account panel and read its table, which can take a moment to load."""
        screen, end = self._on_tab(self._on_account(self._screen()), tab), time.monotonic() + 2
        while True:
            self._views[tab], late = screen.account, time.monotonic() > end
            try:
                return read(screen.account, self.root, late)
            except Loading:
                if late:
                    raise
            time.sleep(0.1)
            screen = self._screen()

    def close(self, side: int, qty: int) -> Result:
        """Close the position on the screen, when it is this side and no more than this many contracts. TradingView can ask
        about it seconds after the press, so the next try answers the question of the last one. When the owner has asked for
        the same close, or this program did before it was started again, the answer is yes as well."""
        if not self.presses:
            return Result("failed", LOOK_ONLY)
        self._pressing = True
        try:
            if self._look() and self.app and self.app.minimised:
                self.app.restore()
                time.sleep(0.3)
            end = None
            while True:
                try:
                    return self._press_close(side, qty) or self._closed(side)
                except Unconfirmed:
                    raise
                except WindowError:  # its stop can fill at this very moment: then its line goes while it is read or pressed
                    end = end or time.monotonic() + 2.0
                    if time.monotonic() > end:
                        raise
        except Unconfirmed as exc:
            return Result("unsure", str(exc))
        except WindowError as exc:
            return Result("failed", str(exc))
        finally:
            self._pressing = False

    def _press_close(self, side: int, qty: int) -> Result | None:
        """Press Close, unless there is nothing to close or TradingView is at it. A WindowError here means that nothing was
        pressed, unless it is Unconfirmed."""
        read = partial(read_positions, low=True)
        self._read("positions", read)  # brings up its tab and waits for the table
        screen = self._screen(0.03, _OVER)
        held, self._notices = read(screen.account, self.root), screen.refusals
        if not held.qty:
            self._asked = False
            return Result("flat")
        if held.qty * side <= 0 or abs(held.qty) > qty or held.close is None:
            raise Trouble(f"TradingView shows {held.qty:+d} {self.root} and this program holds {side * qty:+d}.")
        about = _asks_about(screen)
        if screen.question and about != {self.root} and (about or not self._asked):
            raise Trouble("TradingView is already asking about closing another position.")
        if not screen.question:
            if not held.close.enabled:
                return Result("unsure", "TradingView is still busy with closing the position.")
            self._asked = True
            self.app.act(held.close)
        return None

    # Looking.

    def _shows(self, title: str) -> bool:
        return title.startswith(f"{self.contract} ")

    def _look(self) -> str:
        """Find the window with the chart. Returns why it cannot be used, or ""."""
        found = windows(self.program, self._shows)
        usable = [window for window in found if not window.minimised]
        if self.app is None or self.app.handle not in [window.handle for window in usable or found]:
            self.app = next(iter(usable or found), None)
        if self.app is None:
            return f"Show the {self.contract} chart in TradingView on this PC. Its tab has to be the one in front, so give it a window of its own."
        if not usable:
            return f"The TradingView window with {self.contract} is minimised. Open it again. Other windows may cover it."
        return "" if len(usable) == 1 else f"{self.contract} is showing in {len(usable)} TradingView windows. Keep it in one."

    def _window(self) -> AppWindow:
        trouble = self._look()
        if trouble:
            raise Trouble(trouble)
        return self.app

    def _screen(self, pause: float = 0.03, *more: Part) -> Screen:
        """One look, a moment after the page was asked to bring what Windows reads up to date."""
        if self.app is None:
            raise Trouble(self._look() or "Looking for the TradingView window.")
        if self.app.wake() or (any(self.app.read(*_PARTS)) and self.app.wake()):
            time.sleep(pause)
        bar, account, panel, trade, close, close_this, *over = self.app.read(*_PARTS, *more)
        self._views |= {"bar": bar, "account": account, "panel": panel, "question": close or close_this, **({"over": over[0]} if over else {})}
        return Screen(bar, account, panel, trade, close or close_this, *over)

    def keep(self, why: str) -> None:
        """Write down what was read of the window last, for whoever has to find out what happened there."""
        path = self.home / "account_trader_screens.txt"
        try:
            if path.exists() and path.stat().st_size > 8_000_000:
                path.replace(path.with_suffix(".old.txt"))
            with path.open("a", encoding="utf-8") as out:
                print(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S}  {why}\n{self.app.title if self.app else 'no window'}", file=out)
                for part, rows in self._views.items():
                    print(f"--- {part}", *(f"{'  ' * row.depth}{row!r}" for row in rows), sep="\n", file=out)
        except (OSError, WindowError):
            pass

    # Bringing up what the owner has closed.

    def _may_press(self, quiet: float = 30.0) -> bool:
        """While the owner works in this very window, a changed ticket would take the keyboard away from them."""
        return self.presses and not (self.app and self.app.in_front and _idle_seconds() < quiet)

    def _bring_up(self, screen: Screen, there: Callable[[Screen], object], opener: Callable[[Screen], Control | None], what: str, quiet: float = 30.0, hint: str = "") -> Screen:
        """Open a panel or a tab as the owner would, pressing each button once, when nobody has touched the window for so
        many seconds."""
        end, pressed = time.monotonic() + 3, set()
        while not there(screen):
            if not (self._pressing or (self.on and self._may_press(quiet))):
                raise Closed(f"{what} is not showing. {f'Leave that window alone for {quiet:.0f} seconds, or open it yourself.' if self.on else 'The program opens it once this is on.'}")
            button = opener(screen)
            if button and button.name not in pressed:
                pressed.add(button.name)
                self.app.act(button, "Invoke" if button.selected is None else "SelectionItem")
            elif time.monotonic() > end:
                raise Trouble(f"{what} did not open. Open it in TradingView yourself. {hint}".strip())
            time.sleep(0.05)
            screen = self._screen()
        return screen

    def _on_account(self, screen: Screen) -> Screen:
        """A look with the account panel in it, on the account to trade."""
        broker = screen.broker
        self.seen = {"broker": broker, "name": "", "position": None} if broker else None
        if broker in ("", PAPER):
            self._last.broker_away()
        if not broker:
            raise Trouble(NOT_CONNECTED)
        if (broker == PAPER) != (self.account == PAPER):
            if broker != PAPER and screen.account_shows:
                self.seen["name"] = account_name(screen.account)  # the desk's page offers to take it over
            other = "its Paper Trading account" if broker == PAPER else broker
            raise Trouble(f"TradingView is on {other}. Sign in to {'Paper Trading' if self.account == PAPER else self.account} there, or change the account on the desk's page.")
        screen = self._bring_up(screen, lambda now: now.account_shows, lambda now: now.account_opener, f"The {broker} panel at the bottom of the chart")
        if self.account == PAPER and not is_paper(screen.account):
            raise Trouble("TradingView says Paper Trading below the chart, but the panel there is not the one of its paper account. Nothing is sent.")
        self.seen["name"] = name = account_name(screen.account)
        if any(row.role == "button" and row.name in COMPETITION for row in screen.account):
            raise Trouble("TradingView is on an account of a competition, and no program may trade there. Choose your own paper account in the list at the bottom of TradingView.")
        if self.account != PAPER and not same_account(name, self.account):
            raise Trouble(f"TradingView is on the account {name}. Choose {self.account} in the list at the bottom of TradingView." if name else "TradingView does not show which account it is on.")
        try:
            self.seen["position"] = read_positions(screen.account, self.root).qty
        except Trouble:
            pass  # another tab is showing
        return screen

    def _on_tab(self, screen: Screen, tab: str) -> Screen:
        """A look with this tab of the account panel showing. An account that has never traded has no tabs yet."""
        def button(now: Screen) -> Control | None:
            found = tabs(now.account).get(tab)
            if found and "fake" in found.words:  # one that does not fit does nothing
                raise Trouble(f"The panel at the bottom of the chart has no room for its tab {tab.capitalize()}. Make the TradingView window wider.")
            return found

        def showing(now: Screen) -> bool:
            return is_new(now.account) or bool((found := button(now)) and found.selected)

        if showing(screen):
            return screen
        # The owner who only watches a trade must not keep the program from reading how it ended.
        self._bring_up(screen, showing, button, f"The tab {tab.capitalize()} in the panel at the bottom of the chart", quiet=3.0)
        time.sleep(0.25)  # its table still has the lines of the last visit: TradingView draws one every tenth of a second
        return self._screen()

    def _with_ticket(self, screen: Screen) -> Screen:
        """A look with an order ticket in it that can be set. One that could not be is tried again here, until it can."""
        if self._trouble and self.on and not self.prepare(*self._trouble[0]):
            raise Trouble(self._trouble[1])
        screen = self._opened(screen)
        if screen.ticket.trouble:
            raise Trouble(screen.ticket.trouble)
        return screen

    def _opened(self, screen: Screen) -> Screen:
        """A look with the order ticket in it, at a moment when an order may be sent."""
        screen = self._bring_up(
            screen, lambda now: now.ticket, lambda now: now.ticket_opener, "The order ticket", hint="When it is a window of its own, press Dock to right in it.",
        )
        if screen.delayed:
            raise Trouble(DELAYED)
        if screen.changing_contract:
            raise Trouble("TradingView is changing to the next contract at this moment. Nothing is sent until that is over.")
        return screen

    # Setting the ticket.

    def _ticket(self, pause: float = 0.03) -> Ticket:
        self._window()
        ticket = self._screen(pause).ticket
        if ticket is None:
            raise Trouble("The order ticket was closed.")
        return ticket

    def _set(self, side: int, qty: int, stop: float, limit: float | None) -> Ticket:
        """Make the ticket say this order, and return it as read back from a page that answers at this moment. The page can be
        busy for a moment, so the owner is told only after three failures in a row."""
        order = (side, qty, stop, limit)
        try:
            ticket = self._answering()
            if ticket.trouble or ticket.differs(self.root, *order):
                self._fill(ticket, *order)
                ticket = self._answering()
            wrong = ticket.trouble or ticket.differs(self.root, *order)
            if wrong:
                raise Trouble(wrong)
        except WindowError as exc:
            self._misses, self._next_try = self._misses + 1, time.monotonic() + 2
            if self._misses >= 3:
                self._trouble = order, f"The order ticket could not be set. {exc}"
            raise
        self._misses, self._trouble = 0, None
        return ticket

    def _fill(self, ticket: Ticket, side: int, qty: int, stop: float, limit: float | None) -> None:
        """Set what differs, one part after the other."""
        if ticket.levels:
            raise Trouble(ticket.trouble)
        window, word = self._window(), "Buy" if side > 0 else "Sell"
        if ticket.send is None or ticket.send.name == SENT:
            ticket = self._until(lambda now: now.send is not None and now.send.name != SENT, "get ready after the last order", 5)
        # The side comes first: choosing it wakes a resting ticket, and it would move prices that were typed before.
        if ticket.side != side or ticket.waits:
            window.act(ticket.buy if side > 0 else ticket.sell)
            ticket = self._until(lambda now: now.side == side and not now.waits, f"turn to {word}")
        if not ticket.market.selected:
            window.act(ticket.market, "SelectionItem")
            ticket = self._until(lambda now: now.market is not None and now.market.selected, "turn to Market")
        if ticket.exits is not None and ticket.stop is None:
            window.act(ticket.exits, "ExpandCollapse")
            ticket = self._until(lambda now: now.stop is not None, "open its Exits")
        if ticket.trouble:
            raise Trouble(ticket.trouble)
        if number(ticket.quantity.value) != qty:
            window.put(ticket.quantity, str(qty))
            ticket = self._until(lambda now: now.quantity is not None and number(now.quantity.value) == qty, f"take {qty} contracts")
        ticket = self._set_exit(ticket, "target", limit)
        self._set_exit(ticket, "stop", stop)

    def _answering(self) -> Ticket:
        """The ticket at this moment, on the account to trade, from a page that is proven to be alive."""
        self._window()
        screen = self._opened(self._on_account(self._screen(0)))
        field_ = screen.ticket.quantity
        if field_ and field_.value and not self.app.answers(field_):
            raise Trouble("TradingView is open but does not answer.")
        self._window()
        screen = self._on_account(self._screen(0, _OVER))
        if screen.do_not_send:  # it can come seconds after a press, and the order from then must not go out now
            self.app.act(screen.do_not_send)
            raise Trouble(DELAYED)
        if screen.ticket is None or screen.delayed:
            raise Trouble(DELAYED if screen.delayed else "The order ticket was closed.")
        self._notices, self._late_broker = screen.refusals, screen.late_broker
        return screen.ticket

    def _set_exit(self, ticket: Ticket, which: str, price: float | None) -> Ticket:
        part: Exit | None = getattr(ticket, which)
        name = "take profit" if which == "target" else "stop loss"
        if part is None:
            if price is None:
                return ticket
            raise Trouble(f"It has no {name}.")
        if part.switch.on != (price is not None):
            self.app.act(part.switch, "Toggle")
            ticket = self._until(lambda now: _is(now, which, lambda new: new.switch.on == (price is not None) and new.field.read_only == (price is None)), f"switch the {name}")
        if price is not None and getattr(ticket, which).price != price:
            # Only digits and one point are taken. A comma would leave the old price in place without a word.
            self.app.put(getattr(ticket, which).field, f"{price:.6f}".rstrip("0").rstrip("."))
            ticket = self._until(lambda now: _is(now, which, lambda new: new.price == price), f"take {price:,.2f} as its {name}")
        return ticket

    def _until(self, test: Callable[[Ticket], object], what: str, seconds: float = 2.0) -> Ticket:
        """Read the ticket until it passes the test."""
        end = time.monotonic() + seconds
        while True:
            ticket = self._ticket(0.005)
            if test(ticket):
                return ticket
            if time.monotonic() > end:
                raise Trouble(f"The order ticket did not {what}. {ticket.warnings}".strip())

    # After a press.

    def _refusal(self, screen: Screen) -> str:
        """What a notice that was not there before the press says, or ""."""
        return next((text for text in screen.refusals if text not in self._notices), "")

    def _sent(self) -> Result:
        """Follow the ticket until the order has left it. A press is never repeated: the account says what became of it.
        The ticket also rests after an order that was refused, but only one that was taken makes it say "Order sent"."""
        end, rests, left, confirmed = time.monotonic() + 3, None, False, False
        while time.monotonic() < end:
            try:
                self._window()
                screen = self._screen(0.01, _OVER)
            except WindowError:
                continue
            ticket = screen.ticket
            try:
                if screen.do_not_send:
                    self.app.act(screen.do_not_send)
                    return Result("refused", DELAYED)
                if ticket is None:
                    continue
                if ticket.send is None or not ticket.send.enabled:
                    left = True
                elif ticket.send.name == SENT:
                    return Result("pressed")
                elif ticket.waits:
                    rests = rests or time.monotonic()
                    refusal = self._refusal(screen)
                    if refusal or time.monotonic() - rests > 0.5:  # the notice can come a moment after the ticket
                        return Result("unsure", f"TradingView did not say that it took the order. {refusal}".strip())
                elif ticket.send.name in SEND_AGAIN and not confirmed:
                    confirmed = True
                    self.app.act(ticket.send)
            except WindowError as exc:
                return Result("unsure", str(exc))
        return Result("pressed") if left else Result("unsure", "The button was pressed and the ticket did not change.")

    def _closed(self, side: int) -> Result:
        """Follow a close until the position is gone, and say yes when TradingView asks. Its stop can fill meanwhile. Then
        TradingView refuses the yes, although nothing is left to close. Or the broker carries the close out as well, and that
        opens the other side without a stop: so this returns at once when it sees that, and when it is flat only a second later."""
        end, confirmed, refusal, flat = time.monotonic() + 3, False, "", 0.0
        while time.monotonic() < end:
            try:
                screen = self._screen(0.03, _OVER)
                refusal = refusal or self._refusal(screen)
                answers = {row.name: row for row in screen.question if row.role == "button" and _asks_about(screen) <= {self.root}}
                try:
                    held = read_positions(screen.account, self.root, low=True).qty
                except WindowError:  # its table is just being drawn
                    held = None
                if held is None or held * side > 0:
                    flat = 0.0 if held else flat
                    if "Confirm" in answers and not confirmed:
                        self.app.act(answers["Confirm"])  # a WindowError here means that nothing was pressed, and the next look tries again
                        confirmed = True
                    elif held and refusal:
                        self._asked = False
                        return Result("refused", refusal)
                    continue
                flat = flat or time.monotonic()
                if held or refusal or time.monotonic() > flat + 1.0:
                    if "Discard" in answers:
                        self.app.act(answers["Discard"])
                    self._asked = False
                    return Result("pressed")
            except Unconfirmed as exc:
                return Result("unsure", str(exc))
            except WindowError:
                continue
        if refusal and not flat:
            return Result("refused", refusal)
        return Result("pressed") if confirmed or flat else Result("unsure", "Close was pressed and TradingView still shows the position.")


def _asks_about(screen: Screen) -> set[str]:
    """The contracts that TradingView's question about closing a position names."""
    return {root for row in screen.question if row.role == "text" and (root := root_of(row.name))}


def _is(ticket: Ticket, which: str, test: Callable[[Exit], object]) -> bool:
    part = getattr(ticket, which)
    return part is not None and bool(test(part))


def _check(key: str, trouble: str, fine: str = "") -> dict:
    return {"key": key, "ok": not trouble, "blocks": True, "text": trouble or fine}


def _note(key: str, text: str) -> dict:
    """Something to put right that keeps no trade from being made."""
    return {"key": key, "ok": False, "blocks": False, "text": text}


class _LastInput(ctypes.Structure):
    _fields_ = [("size", wintypes.UINT), ("time", wintypes.DWORD)]


def _idle_seconds() -> float:
    """How long nobody has touched the mouse or the keyboard."""
    last = _LastInput(ctypes.sizeof(_LastInput))
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last))
    return ((ctypes.windll.kernel32.GetTickCount() - last.time) & 0xFFFFFFFF) / 1000

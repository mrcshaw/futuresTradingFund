"""What the account panel at the bottom of the TradingView window says, and how a trade is followed by it (owner, 2026-12-24).

TradingView draws the panel the same way for its own paper account and for a broker such as Tradovate. Its tables are read
by the ids of their columns, which stay the same whatever a column is called and wherever the owner drags it. What cannot
be read becomes a sentence for the owner. It is never taken for an account without a position.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from itertools import takewhile

from desktop.uia import Control, WindowError, number, plain

TABS = "id_account-manager-tabs"
# A paper account shows this in place of its tabs until it has traded for the first time.
NEW_ACCOUNT = "Make a trade to get started"
# TradingView lets no program trade in its competitions. Such an account has one of these buttons beside its name.
COMPETITION = {"Open competition page", "Learn more about the competition"}
# The balance history and the activity log. No broker's panel has these two tabs, only the paper account's.
_PAPER_TABS = {"account-history", "trading-journal"}

# What a list of orders has to show. The owner can switch columns off, and Status goes while the list shows one kind only.
_ORDER_COLUMNS = {"side", "type", "qty", "stopPrice", "avgPrice", "status", "id"}
# Stands behind the name of a tab whose list shows one kind of orders only.
_ONE_KIND = re.compile(r" (Working|Inactive|Filled|Cancelled|Rejected)( \d+)?$")
# The number behind the chosen tab. TradingView counts the lines apart from the table, which shows a hundred of them on a page.
_COUNT = re.compile(r" (\d+)$")
_PAGE = 100
_CONTRACT = re.compile(r"(?<![A-Z0-9])([A-Z0-9]{1,4}?)(?:[FGHJKMNQUVXZ](?:20)?\d{1,2}(?![\d!])|1!)")


class Trouble(WindowError):
    """The screen is not as it has to be. Nothing was sent, and the text is for the owner."""


class Closed(Trouble):
    """A panel is closed or covered. The program opens it by itself, once the switch is on and nobody works in the window."""


class Loading(Trouble):
    """The table does not show what the account holds, or not yet."""


# ---------------------------------------------------------------- what the panel says


@dataclass(frozen=True)
class Position:
    """What the account holds in one market. More than its size is known only when it is one line."""

    qty: int = 0  # below zero when short
    price: float | None = None  # what was paid on average
    stop: float | None = None  # None: it has none, or the table does not say
    close: Control | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class Order:
    """One line of the Orders tab or of the order history."""

    id: str
    side: int
    kind: str  # Market, Limit or Stop
    qty: int
    status: str  # working, inactive, placing, filled, cancelled or rejected
    filled: int = 0  # how many of its contracts: some may be, before the rest is cancelled
    price: float | None = None  # what it was filled at
    stop: float | None = None
    reason: str = ""  # why it was refused, when the list says so

    @property
    def finished(self) -> bool:
        return self.status not in ("working", "inactive", "placing")


def inside(rows: list[Control], place: int) -> list[Control]:
    """Everything inside a control."""
    return list(takewhile(lambda row: row.depth > rows[place].depth, rows[place + 1:]))


def first_text(rows: list[Control]) -> str:
    return next((row.name for row in rows if row.role == "text" and row.name), "")


def tabs(rows: list[Control]) -> dict[str, Control]:
    """The panel's tabs by their ids."""
    return {row.id: row for row in rows if row.role == "tab" and row.id}


def is_new(rows: list[Control]) -> bool:
    return any(row.role == "text" and row.name == NEW_ACCOUNT for row in rows) and not any(row.id == TABS for row in rows)


def is_paper(rows: list[Control]) -> bool:
    """Is this panel the paper account's own? It does not go by the name below the chart."""
    return is_new(rows) or _PAPER_TABS <= set(tabs(rows))


def account_name(rows: list[Control]) -> str:
    """The account the panel is on: the first text in the first button above the tabs that has text. Its balance is the next."""
    above = rows[: next((place for place, row in enumerate(rows) if row.id == TABS or row.name == NEW_ACCOUNT), 0)]
    return next((text for place, row in enumerate(above) if row.role == "button" and (text := first_text(inside(above, place)))), "")


def same_account(shown: str, account: str) -> bool:
    """TradingView cuts a name after 25 letters and puts … behind it."""
    shown, account = shown.casefold(), account.casefold()
    return len(shown) > 20 and account.startswith(shown[:-1].rstrip()) if shown.endswith("…") else shown == account


def root_of(symbol: str) -> str | None:
    """'NQH7', 'CME_MINI:NQH2027' and 'NQ1!' are NQ."""
    found = _CONTRACT.search(symbol.upper())
    return found[1] if found else None


def read_positions(rows: list[Control], root: str, late: bool = False, low: bool = False) -> Position:
    """What the account holds of this root's contracts."""
    found = []
    for line in _lines_of(rows, "positions", root, late, low):
        qty = _signed(line)
        if qty is None:
            raise Trouble(f"The size of the {root} position cannot be read in TradingView.")
        close = next((part for cell in line.values() for part in cell if part.role == "button" and part.name == "Close"), None)
        found.append(Position(qty, number(_text(line, "avgPrice")), number(_text(line, "stopLoss")), close))
    return found[0] if len(found) == 1 else Position(sum(line.qty for line in found))


def read_orders(rows: list[Control], tab: str, root: str, late: bool = False) -> list[Order]:
    """The orders for this root's contracts in one of the two lists of orders."""
    found = []
    for line in _lines_of(rows, tab, root, late):
        qty, filled, status = number(_text(line, "qty")) or 0, number(_text(line, "filledQty")), _text(line, "status").lower().replace("canceled", "cancelled")
        found.append(Order(
            id=_text(line, "id"), side=1 if _text(line, "side").lower() == "buy" else -1, kind=_kind(_text(line, "type")), qty=round(qty), status=status,
            filled=round(filled if filled is not None else qty if status == "filled" else 0), price=number(_text(line, "avgPrice")), stop=number(_text(line, "stopPrice")),
            # The sign at the end of the line has it, or the cell around the sign.
            reason=next((part.name for part in line.get("settings", []) if part.name), "") if status == "rejected" else "",
        ))
    return found


def _kind(word: str) -> str:
    """A stop reads Stop Loss, and Stop after TradingView was started again. A target reads Take Profit, and then Limit."""
    return "Limit" if word.lower() in ("limit", "take profit") else "Market" if word.lower() == "market" else "Stop"


def _signed(line: dict[str, list[Control]]) -> int | None:
    side, qty = _text(line, "side").lower(), number(_text(line, "qty"))
    if side in ("long", "buy", "short", "sell") and qty is not None:
        return round(abs(qty) if side in ("long", "buy") else -abs(qty))
    both = number(_text(line, "longQty")), number(_text(line, "shortQty"))
    return round(both[0] - abs(both[1])) if None not in both else None


def _lines_of(rows: list[Control], tab: str, root: str, late: bool, low: bool = False) -> list[dict[str, list[Control]]]:
    found = []
    for line in read_table(rows, tab, late, low):
        # Until the logo has loaded, the first letter of the symbol stands before it.
        symbol = max((part.name for part in line["symbol"] if part.role == "text"), key=len, default=line["symbol"][0].name)
        contract = root_of(symbol)
        if contract is None and tab == "positions":
            raise Trouble(f"TradingView shows a position in “{symbol}”, which this program does not know.")
        if contract == root:
            found.append(line)
    return found


def read_table(rows: list[Control], tab: str, late: bool = False, low: bool = False) -> list[dict[str, list[Control]]]:
    """The lines of the table in the chosen tab: each cell with everything inside it, by the id of its column.

    TradingView draws a table only while it is in view, and a moment after its tab was chosen: until then it has the lines
    of the last visit, or says that there is nothing to show. Its lines count when they are as many as the tab says.
    late: a list of orders was waited for long enough and is taken as it is. A position never is.
    low: a trade is to be closed, so a table out of view will do as well. The number behind the tab goes on counting there.
    """
    if is_new(rows):
        return []
    chosen = tabs(rows).get(tab)
    if chosen is None or not chosen.selected:
        raise Closed(f"The tab {tab} in the panel at the bottom of TradingView is not showing.")
    leaves_out = Trouble(
        f"The list under {plain(chosen.name)} at the bottom of TradingView leaves something out. Click that tab, choose All, and switch every column on with the "
        "button at the right end of the column titles."
    )
    if tab != "positions" and _ONE_KIND.search(chosen.name):
        raise leaves_out  # it can say that there is nothing to show while the order that closed the trade is of another kind
    start = next((place for place, row in enumerate(rows) if row.role in ("grid", "table")), None)
    table = inside(rows, start) if start is not None else []
    lines, counted = _cells(table), _COUNT.search(plain(chosen.name))
    if lines and all(row.hidden for row in table if row.role == "cell"):
        if low and not counted:
            return []
        if not low:
            raise Loading("The panel at the bottom of TradingView is so low that its table is out of view. Drag its upper edge higher.")
    differs = Loading(f"TradingView's tab says {plain(chosen.name)}, and the table below it shows something else.")
    if len(lines) == 1 and len(lines[0]) == 1 and first_text(lines[0][0]):
        if counted:
            raise differs
        return []  # it says that there is nothing to show
    titles = [cell[0].id for cell in lines[0]] if lines else []
    # Only orders have a type. One in the positions means that the page is just changing from one tab to the other.
    if "symbol" not in titles or len(lines) < 2 or (tab == "positions" and "type" in titles):
        raise Loading("The table at the bottom of TradingView is still loading.")
    if any(len(line) != len(titles) for line in lines):
        raise Trouble("The table at the bottom of TradingView is drawn for a small window. Make the TradingView window wider.")
    if tab != "positions" and not _ORDER_COLUMNS <= set(titles):
        raise leaves_out
    if len(lines) - 1 != min(int(counted[1]) if counted else 0, _PAGE) and (tab == "positions" or not late):
        raise differs
    return [dict(zip(titles, line)) for line in lines[1:]]


def _cells(rows: list[Control]) -> list[list[list[Control]]]:
    """A table's rows, each a list of cells, each a cell with everything inside it."""
    top = min((row.depth for row in rows if row.role == "cell"), default=0)
    lines: list[list[list[Control]]] = []
    for row in rows:
        if row.role == "cell" and row.depth == top:
            lines.append([])
        elif row.role == "cell" and lines and row.depth == top + 1:
            lines[-1].append([row])
        elif lines and lines[-1]:
            lines[-1][-1].append(row)
    return lines


def _text(line: dict[str, list[Control]], column: str) -> str:
    cell = line.get(column)
    return (cell[0].name or " ".join(part.name for part in cell[1:] if part.role == "text")) if cell else ""


# ---------------------------------------------------------------- following a trade


class Panel:
    """Follows the account by what TradingView shows of it: what it holds, the stop that protects it, and the orders that
    were finished since the last trade began."""

    def __init__(self, window, clock: Callable[[], float] = time.time):
        self.window, self.clock = window, clock
        self.follow("")

    def follow(self, root: str, old: Iterable[str] | None = None, was: int = 0, paid: float | None = None, near: float = 0.0) -> None:
        """Follow this market. For a trade that was open when this program was last stopped, old are the orders from before it,
        was is what it held, and paid is what it cost. A position within near of that price can be the same."""
        self.root = root
        self.held: Position | None = None  # None: not known at this moment
        # The numbers of the orders that were finished before the trade. None: the list has to be read before a trade.
        self.old = set(old) if old is not None else None
        self.news: list[Order] = []  # the orders that were finished since, the newest last
        self.left = ""  # what is still working on the account while it is flat
        self._trouble = self._list_trouble = ""  # why the position, and why the list of orders, could not be read
        self._name = ""  # the account that old belongs to: there can be several paper accounts
        self._looked = self._listed = 0.0
        self._wait = 2.0  # until the lists are read again before a trade
        self._began: float | None = None  # when this trade began
        self._gone: float | None = None  # when its position was first missing
        self._open = old is not None  # it has shown its position, or may have before this program was started again
        self._was = was  # what the trade held when it was last seen
        self._paid, self._near = paid, near  # paid: until the trade has been seen again

    @property
    def unseen(self) -> bool:
        """Has the open trade not been seen since this program was started again?"""
        return self._paid is not None

    @property
    def position(self) -> int | None:
        """The contracts the account holds, below zero when short. None when they are not known."""
        return self.held.qty if self.held else None

    @property
    def problem(self) -> str:
        """Why the account cannot be followed at this moment, or ""."""
        return self._trouble or self._list_trouble

    @property
    def gone(self) -> bool:
        """Has the open trade's position disappeared, and is it not settled yet at what price?"""
        return self._gone is not None

    def look_now(self) -> None:
        """Something was pressed: the next poll looks, however short ago the last look was."""
        self._looked = 0.0

    def poll(self, in_a_trade: bool) -> None:
        """Between trades the program's checks of the window tell the position. In a trade it is read about once a second."""
        now = self.clock()
        if not self.root:
            return
        if in_a_trade:
            self._began = now if self._began is None else self._began
            if now - self._looked >= (1.0 if self._open else 0.5):
                self._looked = now
                self._look(now)
            return
        if self._began is not None:
            self.follow(self.root)  # the trade is over
        seen = self.window.seen or {}
        shown = seen.get("position")
        self.held = Position(shown) if shown is not None else None
        if self.old is not None and self._name != seen.get("name", self._name):
            self.old = None
        if shown or not self.window.on:
            # The owner may be trading by hand, and those orders are not this program's.
            self.old, self.left, self._trouble, self._list_trouble = None, "", "", ""
        elif shown is None or self.old is None or self.left:
            self.held = None
            if now - self._looked >= self._wait:
                self._looked = now
                self._get_ready()

    def _get_ready(self) -> None:
        """Before a trade: bring the positions up, and learn which orders are already there."""
        try:
            held, self._trouble = self.window.holding(), ""
        except WindowError as exc:
            self._trouble = str(exc)
            return
        orders = self._list()
        if orders is None or held.qty:
            return
        self.old, self._name = {order.id for order in orders if order.finished}, self.window.seen["name"]
        self.left = next((
            f"An order to {'buy' if order.side > 0 else 'sell'} {order.qty} {self.root} is still working on the account. Cancel it in TradingView."
            for order in orders if not order.finished
        ), "")
        # The stop and target of a closed trade go a moment after it. An order of the owner's can stay for days.
        self._wait = min(1.5 * self._wait, 30.0) if self.left else 2.0
        if not self.left:
            self.held = held

    def _look(self, now: float) -> None:
        """How the open trade is going."""
        try:
            held, self._trouble = self.window.holding(), ""
        except WindowError as exc:
            self.held, self._trouble = None, str(exc)
            return
        name = self.window.seen["name"]
        self._name = self._name or name
        if name != self._name:
            self.held, self._trouble = None, f"TradingView is on the account {name}, and the open trade is on {self._name}. Choose that one at the bottom of TradingView."
        elif held.qty and not self._another(held, now):
            if not self._open:
                self._open, self._listed = True, now  # its stop is given a moment to show
            self._gone, self._was, self._paid = None, held.qty, None
            self.held = held if held.stop is not None else replace(held, stop=self._stop_of(held, now))
        elif self._open:
            self._gone = self._gone or now
            # The table can be empty for a moment. The order that closed the trade settles it, and so do ten seconds without one.
            if self._read_news(now) or now - self._gone >= 10:
                self.held = Position()
        else:
            if now - self._began >= 3 and now - self._listed >= 3:
                self._read_news(now)  # it was refused, or it is closed again already
            self.held = held

    def _another(self, held: Position, now: float) -> bool:
        """Did the trade end while this program was not running, and is this position one the owner has opened since?"""
        if self._paid is None:
            return False
        self._read_news(now)
        closed = sum(order.filled for order in self.news if order.side * self._was < 0)
        return closed >= abs(self._was) or (held.price is not None and abs(held.price - self._paid) > self._near)

    def _stop_of(self, held: Position, now: float) -> float | None:
        """The table has no column for the stop, or writes "1 level". Then the working order itself is looked for."""
        before = self.held.stop if self.held else None
        if now - self._listed < (30 if before else 2):
            return before
        orders = self._list(now)
        if orders is None:
            return before
        # One that the broker lists as inactive waits for something and protects nothing yet.
        prices = [order.stop for order in orders if order.status == "working" and order.kind == "Stop" and order.side * held.qty < 0 and order.stop]
        return (max(prices) if held.qty > 0 else min(prices)) if prices else None

    def _read_news(self, now: float) -> bool:
        """Learn which orders were finished since the trade began. True when one of them closed it."""
        orders = self._list(now)
        if orders is not None:
            news = [order for order in orders if order.finished and order.id not in (self.old or ())]
            self.news = sorted(news, key=lambda order: int(re.sub(r"\D", "", order.id) or 0))
        return any(order.filled and order.side * self._was < 0 for order in self.news)

    def fills(self) -> list[Order]:
        """The orders that filled since the trade began, read at this moment."""
        self._read_news(self.clock())
        return [order for order in self.news if order.filled]

    def _list(self, now: float | None = None) -> list[Order] | None:
        """The orders TradingView lists, or None when they cannot be read."""
        self._listed, self._list_trouble = self.clock() if now is None else now, ""
        try:
            return self.window.orders()
        except WindowError as exc:
            self._list_trouble = str(exc)
            return None

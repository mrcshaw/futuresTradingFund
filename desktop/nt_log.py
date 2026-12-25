"""Follow one trading account through NinjaTrader 8's own files. Read only: nothing here writes to NinjaTrader.

Everything is under Documents\\NinjaTrader 8:
  log\\log.YYYYMMDD.NNNNN.txt      one line per order state, fill, position and connection change (the main source)
  db\\NinjaTrader.sqlite           every fill with the position after it, and every order's last state
  trace\\trace.YYYYMMDD.NNNNN.txt  which connection carries which account

Checked on 24 December 2026 against every log from 3 December: all 3,483 lines parse, and all 384 fills and 1,188
order lines agree with the database.

Contracts are named the way futuresfund.nt_fills names them, "NQ 03-27". The log says "NQ MAR27".
"""

from __future__ import annotations

import ctypes
import re
import shutil
import sqlite3
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, TypedDict

FOLDER = Path.home() / "Documents" / "NinjaTrader 8"

# ---------------------------------------------------------------- contract names

_MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
_CODES = "FGHJKMNQUVXZ"
_WORD = re.compile(r"^(\S+) (" + "|".join(_MONTHS) + r")(\d\d)$")
_NUMERIC = re.compile(r"^(\S+) (\d\d)-(\d\d)$")
_EXCHANGE = re.compile(r"^([A-Z0-9]{1,4}?)([" + _CODES + r"])(\d{4}|\d\d?)$")


def contract(name: str, today: datetime | None = None) -> str:
    """One name for a contract. NinjaTrader can show NQ MAR27, NQ 03-27 or NQH7 (Settings, symbology display style),
    and TradingView shows NQH2027. All become "NQ 03-27". Anything else, such as NQ1! or a share, is left alone."""
    plain = name.strip().rsplit(":", 1)[-1]
    if found := _WORD.match(plain):
        return f"{found[1]} {_MONTHS.index(found[2]) + 1:02d}-{found[3]}"
    if _NUMERIC.match(plain):
        return plain
    if found := _EXCHANGE.match(plain):
        year = found[3]
        if len(year) == 1:  # NQH7: the year ending in 7 that is nearest from last year on
            first = (today or datetime.now()).year - 1
            year = str(next(y for y in range(first, first + 10) if y % 10 == int(year)))
        return f"{found[1]} {_CODES.index(found[2]) + 1:02d}-{year[-2:]}"
    return plain


# ---------------------------------------------------------------- one line of the log


class Order(TypedDict):
    """One order changed state. An order placed outside NinjaTrader never shows Submitted; its first line can be Filled."""

    kind: Literal["order"]
    time: datetime
    account: str
    order: str
    name: str  # "" outside NinjaTrader and for CrossTrade, " Copied" (leading space) for the copier, "Close" for a flatten
    state: str
    instrument: str
    contract: str
    side: Literal["buy", "sell"]
    qty: int
    type: str  # Market, Limit, Stop Market
    limit: float  # 0 when it has none
    stop: float  # 0 when it has none
    tif: str
    oco: str
    filled: int
    fill_price: float  # the average so far
    error: str  # No error, Order rejected, Panic
    reason: str


class Fill(TypedDict):
    """One execution. A fill in pieces prints one line for each piece, with that piece's own quantity."""

    kind: Literal["fill"]
    time: datetime  # when NinjaTrader wrote it, by this PC's clock
    exchange_time: datetime  # the exchange's clock, cut to the second
    account: str
    id: str
    order: str
    instrument: str
    contract: str
    side: Literal["buy", "sell"]
    qty: int
    price: float


class Position(TypedDict):
    """The account's position in one contract right after a fill, signed: -2 is short two, 0 is flat."""

    kind: Literal["position"]
    time: datetime
    account: str
    instrument: str
    contract: str
    position: int
    average: float


class Link(TypedDict):
    """A connection changed. The order feed is what fills and positions arrive on."""

    kind: Literal["link"]
    time: datetime
    connection: str
    order_feed: str  # Connecting, Connected, Connection lost, Disconnecting, Disconnected
    price_feed: str


class LinkFailed(TypedDict):
    kind: Literal["link failed"]
    time: datetime
    connection: str
    reason: str


class Alert(TypedDict):
    """The pop-up text that follows a rejection. It names the account, but neither the order nor the contract."""

    kind: Literal["alert"]
    time: datetime
    account: str
    reason: str
    affected: str


class Unconfirmed(TypedDict):
    """An order NinjaTrader sent and never saw accepted. It names no account, and no Order line follows it."""

    kind: Literal["unconfirmed"]
    time: datetime
    order: str
    reason: str


class Flatten(TypedDict):
    kind: Literal["flatten"]
    time: datetime
    account: str


class Started(TypedDict):
    kind: Literal["started"]
    time: datetime
    version: str


class Other(TypedDict):
    """A well-formed line that says nothing about orders. severity: 0 alert, 1 information, 2 warning, 3 error."""

    kind: Literal["other"]
    time: datetime
    severity: int
    category: int
    text: str


class Unclear(TypedDict):
    """A line that cannot be read, or an order, fill or position line of an unknown form. Ask the database instead."""

    kind: Literal["unclear"]
    time: datetime | None
    text: str


Event = (
    Order | Fill | Position | Link | LinkFailed | Alert | Unconfirmed | Flatten | Started | Other | Unclear
)

# Time, severity, category, text. The time is NinjaTrader's own time zone setting, today the same as this PC's.
_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d:\d{3})\|(\d+)\|(\d+)\|(.*)$", re.S)
_ORDER = re.compile(
    r"^Order='(?P<order>[^'/]*)/(?P<account>[^']*)' Name='(?P<name>.*?)' New state='(?P<state>[^']*)' "
    r"Instrument='(?P<instrument>[^']*)' Action='(?P<action>[^']*)' Limit price=(?P<limit>\S+) "
    r"Stop price=(?P<stop>\S+) Quantity=(?P<qty>\d+) Type='(?P<type>[^']*)' Time in force=(?P<tif>.*?) "
    r"Oco='(?P<oco>[^']*)' Filled=(?P<filled>\d+) Fill price=(?P<fill_price>\S+) "
    r"Error='(?P<error>[^']*)' Native error='(?P<reason>.*)'$",
    re.S,
)
_FILL = re.compile(
    r"^Execution='(?P<id>[^']*)' Instrument='(?P<instrument>[^']*)' Account='(?P<account>[^']*)' "
    r"Exchange=(?P<exchange>.*?) Price=(?P<price>\S+) Quantity=(?P<qty>\d+) Market position=(?P<side>Long|Short) "
    r"Operation=(?P<operation>\S+) Order='(?P<order>[^']*)' Time='(?P<at>[^']*)'$"
)
_POSITION = re.compile(
    r"^Instrument='(?P<instrument>[^']*)' Account='(?P<account>[^']*)' Average price=(?P<average>\S+) "
    r"Quantity=(?P<qty>\d+) Market position=(?P<side>Long|Short|Flat) Operation=(?P<operation>\S+)$"
)
_LINK = re.compile(r"^(?P<connection>.+?): Primary connection=(?P<order_feed>[^,]+), Price feed=(?P<price_feed>.+)$")
_LINK_FAILED = re.compile(r"^(?P<connection>.+?): (?P<reason>.+ \((?:Panic|Logon failed)\))$", re.S)
_ALERT = re.compile(r"^(?P<account>[^,\s]+), (?P<reason>.+?) affected Order: (?P<affected>.+)$", re.S)
_UNCONFIRMED = re.compile(
    r"^The submission outcome for order '(?P<order>[^']*)' could not be confirmed by the server\. .*?"
    r"\((?P<reason>[^()]*)\)$",
    re.S,
)
_FLATTEN = re.compile(r"^Flatten account='(?P<account>[^']*)'$")
_STARTED = re.compile(r"^Session Break \(Version (?P<version>[^)]*)\)$")

# Fills, orders and positions. A line in these categories that no pattern reads must never be ignored.
_ORDER_CATEGORIES = {8, 32, 64}
_HARMLESS = re.compile(r"^Order entry hot keys (?:disabled|enabled)$")


def _moment(text: str) -> datetime:
    return datetime(
        int(text[0:4]), int(text[5:7]), int(text[8:10]), int(text[11:13]), int(text[14:16]), int(text[17:19]),
        int(text[20:23]) * 1000,
    )


def _exchange_time(text: str) -> datetime:
    """12/24/2026 01:47:52 in log.*.txt, 12/24/2026 1:47 AM (no seconds) in the log.*.en.txt copy."""
    for form in ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y %I:%M %p"):
        try:
            return datetime.strptime(text, form)
        except ValueError:
            continue
    raise ValueError(f"unknown time {text!r}")


def parse_line(line: str) -> Event | None:
    """What one line of the log says, or None when it is not a line of the log (such as half a line)."""
    head = _LINE.match(line.rstrip("\r\n"))
    if not head:
        return None
    when, severity, category, text = _moment(head[1]), int(head[2]), int(head[3]), head[4]
    try:
        event = _read(when, text)
    except ValueError:
        event = None
    if event is not None:
        return event
    if category in _ORDER_CATEGORIES and not _HARMLESS.match(text):
        return {"kind": "unclear", "time": when, "text": text}
    return {"kind": "other", "time": when, "severity": severity, "category": category, "text": text}


def _read(when: datetime, text: str) -> Event | None:
    if found := _ORDER.match(text):
        return {
            "kind": "order",
            "time": when,
            "account": found["account"],
            "order": found["order"],
            "name": found["name"],
            "state": found["state"],
            "instrument": found["instrument"],
            "contract": contract(found["instrument"], when),
            # Buy, Buy to cover, Sell, Sell short
            "side": "buy" if found["action"].startswith("Buy") else "sell",
            "qty": int(found["qty"]),
            "type": found["type"],
            "limit": float(found["limit"]),
            "stop": float(found["stop"]),
            "tif": found["tif"],
            "oco": found["oco"],
            "filled": int(found["filled"]),
            "fill_price": float(found["fill_price"]),
            "error": found["error"],
            "reason": found["reason"],
        }
    if found := _FILL.match(text):
        return {
            "kind": "fill",
            "time": when,
            "exchange_time": _exchange_time(found["at"]),
            "account": found["account"],
            "id": found["id"],
            "order": found["order"],
            "instrument": found["instrument"],
            "contract": contract(found["instrument"], when),
            "side": "buy" if found["side"] == "Long" else "sell",
            "qty": int(found["qty"]),
            "price": float(found["price"]),
        }
    if found := _POSITION.match(text):
        sign = {"Long": 1, "Short": -1, "Flat": 0}[found["side"]]
        return {
            "kind": "position",
            "time": when,
            "account": found["account"],
            "instrument": found["instrument"],
            "contract": contract(found["instrument"], when),
            "position": sign * int(found["qty"]),
            "average": float(found["average"]),
        }
    if found := _LINK.match(text):
        return {"kind": "link", "time": when, **found.groupdict()}
    if found := _UNCONFIRMED.match(text):
        return {"kind": "unconfirmed", "time": when, **found.groupdict()}
    if found := _ALERT.match(text):
        return {"kind": "alert", "time": when, **found.groupdict()}
    if found := _LINK_FAILED.match(text):
        return {"kind": "link failed", "time": when, **found.groupdict()}
    if found := _FLATTEN.match(text):
        return {"kind": "flatten", "time": when, "account": found["account"]}
    if found := _STARTED.match(text):
        return {"kind": "started", "time": when, "version": found["version"]}
    return None


def parse_lines(lines: Iterable[str]) -> list[Event]:
    """Every event in some whole lines. A line without a time belongs to the message above it: a broker's text can
    hold a line break (none did in the logs of December 2026)."""
    events: list[Event] = []
    message = ""
    for line in lines:
        if not line.strip():
            continue
        event = parse_line(line)
        if event is None and events and events[-1]["kind"] in ("unclear", "other"):
            message += "\n" + line
            events[-1] = parse_line(message) or {"kind": "unclear", "time": None, "text": message}
            continue
        message = line
        events.append(event or {"kind": "unclear", "time": None, "text": line})
    return events


# ---------------------------------------------------------------- following the log as it grows

# Never log.*.en.txt: it repeats every line, so reading both would count each fill twice.
_LOG_NAME = re.compile(r"^log\.(\d{8}\.\d{5})\.txt$")


class LogTail:
    """New events in the order NinjaTrader wrote them, across midnight and restarts.

    NinjaTrader starts a file at the first line after midnight (not at midnight) and at every restart, and never goes
    back to an older one. The file is opened only for each read, so NinjaTrader can still delete or rename it.

    It starts after the last line already written, and `place` is where reading has got to. While `error` is set nothing
    is being followed.
    """

    def __init__(self, folder: Path | None = None):
        self.folder = Path(folder or FOLDER / "log")
        self.place: tuple[str, int] | None = None
        self.error: str | None = None
        try:
            self.place = self._end()
        except OSError as exc:
            self.error = str(exc)

    def _files(self) -> list[str]:
        """The logs' names, oldest first. The date and number sort as text."""
        return sorted(path.name for path in self.folder.iterdir() if _LOG_NAME.match(path.name))

    def _end(self) -> tuple[str, int]:
        files = self._files()
        if not files:
            return "", 0  # before any file, so the first one to appear is read from its first line
        return files[-1], (self.folder / files[-1]).read_bytes().rfind(b"\n") + 1

    def poll(self) -> list[Event]:
        """The events since the last call. When a file cannot be read, `error` says why and the next call tries again."""
        events: list[Event] = []
        try:
            if self.place is None:
                self.place = self._end()
            files = self._files()  # listed before reading: once a newer file exists the older one is complete
            while True:
                name, offset = self.place
                newer = [other for other in files if other > name]
                if name in files:
                    events += self._read_from(name, offset, complete=bool(newer))
                if not newer:
                    break
                self.place = (newer[0], 0)
            self.error = None
        except OSError as exc:
            self.error = str(exc)
        return events

    def _read_from(self, name: str, offset: int, complete: bool) -> list[Event]:
        events: list[Event] = []
        path = self.folder / name
        if path.stat().st_size < offset:
            events.append({"kind": "unclear", "time": None, "text": f"{name} is shorter than it was"})
            offset = 0
        with path.open("rb") as file:
            file.seek(offset)
            data = file.read()
        if not complete:
            data = data[: data.rfind(b"\n") + 1]  # leave a half-written last line for the next call
        self.place = (name, offset + len(data))
        return events + parse_lines(data.decode("utf-8", "replace").split("\n"))


# ---------------------------------------------------------------- one account, from the events

PROTECTING = {"Accepted", "Working", "Change submitted", "Partially filled"}
HELD = {"Suspended", "Trigger pending"}  # at the broker, waiting for the entry to fill: protects nothing yet
FINISHED = {"Filled", "Cancelled", "Rejected"}


class Account:
    """One account's position and orders as the log tells them.

    `unsure` is set when the log may have missed something: NinjaTrader restarted, the order feed came back, or a line
    could not be read. The log never repeats what happened meanwhile. Compare with current_position() and
    open_orders(), then clear it.
    """

    def __init__(self, name: str, connection: str | None = None):
        self.name = name
        self.connection = connection  # as account_links() names it; needed to follow the order feed
        self.order_feed: str | None = None
        self.positions: dict[str, int] = {}
        self.orders: dict[str, Order] = {}
        self.unsure = False

    def apply(self, event: Event) -> bool:
        """Take in one event. True when it concerned this account. The same event twice changes nothing."""
        kind = event["kind"]
        if kind in ("started", "unclear"):
            self.unsure = True
            return True
        if kind == "link":
            if event["connection"] != self.connection:
                return False
            if event["order_feed"] == "Connected" and self.order_feed not in (None, "Connected"):
                self.unsure = True
            self.order_feed = event["order_feed"]
            return True
        if event.get("account") != self.name:
            return False
        if kind == "order":
            self.orders[event["order"]] = event
        elif kind == "position":
            self.positions[event["contract"]] = event["position"]
        return True


# ---------------------------------------------------------------- the database

_EPOCH = datetime(1, 1, 1, tzinfo=timezone.utc)
_STATES = {
    0: "Accepted", 1: "Cancelled", 2: "Filled", 3: "Initialized", 4: "Partially filled", 5: "Cancel submitted",
    6: "Change submitted", 7: "Submitted", 9: "Rejected", 10: "Working", 11: "Cancel pending", 12: "Change pending",
    13: "Suspended",
}  # fmt: skip
_TYPES = {0: "Limit", 1: "Market", 4: "Stop Market"}


@contextmanager
def database(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """A private copy of NinjaTrader's database. A query on the original could hold a lock while NinjaTrader writes.

    NinjaTrader keeps a -journal file beside the database only during a write, so a copy made with none there and with
    the file unchanged is whole. A -wal file, which it does not use today, would hold the newest fills.
    """
    source = Path(path or FOLDER / "db" / "NinjaTrader.sqlite")
    journal, wal = Path(f"{source}-journal"), Path(f"{source}-wal")
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "nt.sqlite"
        for _ in range(40):
            before = source.stat()
            shutil.copyfile(source, copy)
            if wal.exists():
                shutil.copyfile(wal, f"{copy}-wal")
            after = source.stat()
            if not journal.exists() and (before.st_mtime_ns, before.st_size) == (after.st_mtime_ns, after.st_size):
                break
            time.sleep(0.025)
        else:
            raise OSError(f"{source} kept changing while it was copied")
        db = sqlite3.connect(copy)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()


def _when(ticks: int) -> datetime:
    return _EPOCH + timedelta(microseconds=int(ticks) // 10)


_CONTRACT = (
    "JOIN Accounts a ON a.Id = x.Account JOIN Instruments i ON i.Id = x.Instrument "
    "JOIN MasterInstruments m ON m.Id = i.MasterInstrument "
)


def _named(root: str, expiry: int | None) -> str:
    when = _when(expiry or 0)
    return f"{root} {when:%m-%y}" if when.year > 1900 else root


def positions_now(account: str, path: Path | None = None) -> dict[str, dict]:
    """The account's position in each contract after its last fill in the database: position, time (UTC) and price."""
    with database(path) as db:
        rows = db.execute(
            "SELECT x.Position, x.Time, x.Price, m.Name AS Root, i.Expiry FROM Executions x "
            + _CONTRACT
            + "WHERE a.Name = ? AND m.InstrumentType = 0 ORDER BY x.Time, x.Id",
            (account,),
        ).fetchall()
    return {
        _named(row["Root"], row["Expiry"]): {
            "position": int(row["Position"]), "time": _when(row["Time"]), "price": float(row["Price"])
        }
        for row in rows
    }


def open_orders(account: str, path: Path | None = None) -> list[dict]:
    """The account's orders the database does not show as finished: what may still be working at start-up.

    Left out are orders NinjaTrader sent and never saw accepted, which keep its own 32-character id. They stay
    unfinished in the database for good, and all 33 of December 2026 had been refused ("Access is denied").
    """
    with database(path) as db:
        rows = db.execute(
            "SELECT x.OrderId, x.Name, x.OrderState, x.OrderType, x.OrderAction, x.Quantity, x.Filled, x.LimitPrice, "
            "x.StopPrice, m.Name AS Root, i.Expiry FROM Orders x "
            + _CONTRACT
            + "WHERE a.Name = ? AND x.OrderState NOT IN (1, 2, 9) ORDER BY x.Id",
            (account,),
        ).fetchall()
    return [
        {
            "order": row["OrderId"],
            "name": row["Name"],
            "state": _STATES.get(row["OrderState"], f"state {row['OrderState']}"),
            "contract": _named(row["Root"], row["Expiry"]),
            "side": "buy" if row["OrderAction"] in (0, 1) else "sell",
            "qty": int(row["Quantity"]),
            "filled": int(row["Filled"]),
            "type": _TYPES.get(row["OrderType"], f"type {row['OrderType']}"),
            "limit": float(row["LimitPrice"]),
            "stop": float(row["StopPrice"]),
        }
        for row in rows
        if len(row["OrderId"]) != 32
    ]


# ---------------------------------------------------------------- is it running, and which accounts are up


class _Process(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_ulong), ("usage", ctypes.c_ulong), ("pid", ctypes.c_ulong), ("heap", ctypes.c_size_t),
        ("module", ctypes.c_ulong), ("threads", ctypes.c_ulong), ("parent", ctypes.c_ulong), ("priority", ctypes.c_long),
        ("flags", ctypes.c_ulong), ("name", ctypes.c_wchar * 260),
    ]


def ninjatrader_started() -> datetime | None:
    """When the running NinjaTrader was started, or None when it is not running. A few milliseconds: it asks Windows
    for the list of processes and opens only NinjaTrader's own (asking psutil for every process took four seconds)."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel.OpenProcess.restype = ctypes.c_void_p
    snapshot = ctypes.c_void_p(kernel.CreateToolhelp32Snapshot(2, 0))
    entry = _Process(size=ctypes.sizeof(_Process))
    found = None
    more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
    while more:
        if entry.name.lower() == "ninjatrader.exe":
            found = entry.pid
            break
        more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    kernel.CloseHandle(snapshot)
    process = ctypes.c_void_p(kernel.OpenProcess(0x1000, False, found)) if found else None
    if not process:
        return None
    times = [ctypes.c_ulonglong() for _ in range(4)]  # made, ended, kernel, user: 100 ns since 1601
    read = kernel.GetProcessTimes(process, *(ctypes.byref(value) for value in times))
    kernel.CloseHandle(process)
    return datetime.fromtimestamp(times[0].value / 1e7 - 11_644_473_600) if read else None


_ACCOUNT_LINK = re.compile(
    rb"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d:\d{3}) \(([^)]*)\) Cbi\.Account\.OnConnectionStatus: "
    rb"account='([^']*)' .*?status=(\w+)",
    re.M,
)


def account_links(since: datetime, folder: Path | None = None) -> dict[str, dict]:
    """The accounts NinjaTrader has connected since a moment (its start): connection, status and time of each.

    This is how to check an account the owner types in. The database keeps every account ever used, so finding a name
    there does not mean it can still trade. Status is Connecting, Connected, ConnectionLost, Disconnecting or
    Disconnected, one word here where the log writes "Connection lost".
    """
    links: dict[str, dict] = {}
    for path in sorted(Path(folder or FOLDER / "trace").glob("trace.*.txt")):
        if path.name[6:14] < f"{since:%Y%m%d}":
            continue
        for when, connection, account, status in _ACCOUNT_LINK.findall(path.read_bytes()):
            at = _moment(when.decode())
            if at >= since:
                links[account.decode()] = {"connection": connection.decode(), "status": status.decode(), "time": at}
    return links


# ---------------------------------------------------------------- one account in one market


class Ninja:
    """One account and one market, such as MNQ, as NinjaTrader shows them now: a second look at the trades that are made in
    the TradingView window.

    The log is followed line by line. The database gives the position at the start, and again whenever the log may
    have missed something. `position` is None while it is not known.
    """

    def __init__(
        self,
        folder: Path | None = None,
        started: Callable[[], datetime | None] = ninjatrader_started,
        clock: Callable[[], float] = time.time,
    ):
        self.folder = Path(folder or FOLDER)
        self.tail = LogTail(self.folder / "log")
        self.started = started
        self.clock = clock
        self.account = Account("")
        self.root = ""
        self.links: dict[str, dict] = {}
        self.running: datetime | None = None
        self._unsure_since: float | None = None
        self._looked = 0.0
        self._looking: threading.Thread | None = None

    def follow(self, name: str, root: str) -> None:
        """Follow this account in this market. The name is taken in any case, as the owner typed it."""
        self.root = root
        self._look()
        name = next((known for known in self.links if known.lower() == name.lower()), name)
        self.account = Account(name, (self.links.get(name) or {}).get("connection"))
        self.account.order_feed = "Connected" if (self.links.get(name) or {}).get("status") == "Connected" else None
        self.account.unsure = True
        self._unsure_since = 0.0
        self.poll()

    def poll(self) -> None:
        """Take in what the log says since the last call. Cheap enough to call many times a second."""
        if not self.account.name:
            return  # what is in the log now is read once it is known whose it is
        if self.clock() - self._looked > 15 and not (self._looking and self._looking.is_alive()):
            # The connection lists are megabytes, so they are read beside the loop that watches the price.
            self._looked = self.clock()
            self._looking = threading.Thread(target=self._look, daemon=True, name="ninjatrader-links")
            self._looking.start()
        for event in self.tail.poll():
            if event["kind"] in ("link", "started"):
                self._looked = 0.0
            self.account.apply(event)
        if not self.account.unsure:
            return
        if self._unsure_since is None:
            self._unsure_since = self.clock()
        if self.clock() - self._unsure_since < 1.0:
            return  # what NinjaTrader is writing now reaches its database a moment later
        try:
            self._read_database()
        except (OSError, sqlite3.Error):
            self._unsure_since = self.clock()

    def _read_database(self) -> None:
        name, path = self.account.name, self.folder / "db" / "NinjaTrader.sqlite"
        self.account.positions = {held: row["position"] for held, row in positions_now(name, path).items()}
        still = {row["order"]: row for row in open_orders(name, path)}
        for order in self.account.orders.values():
            if order["state"] not in FINISHED and order["order"] not in still:
                order["state"] = "Cancelled"  # finished while nobody was looking
        for order, row in still.items():
            if order not in self.account.orders:
                self.account.orders[order] = {**row, "kind": "order", "account": name, "fill_price": 0.0, "error": "", "reason": ""}  # type: ignore[typeddict-item]
        self.account.unsure = False
        self._unsure_since = None

    def _look(self) -> None:
        """Is NinjaTrader running, and which accounts has it connected?"""
        self._looked = self.clock()
        running = self.started()
        try:
            links = account_links(running, self.folder / "trace") if running else {}
        except OSError:
            links = {}
        self.running, self.links = running, links
        mine = links.get(self.account.name)
        if mine is not None and self.account.connection is None:
            # The account connected after it was chosen.
            self.account.connection = mine["connection"]
            self.account.order_feed = "Connected" if mine["status"] == "Connected" else None
            self.account.unsure = True

    def _mine(self, held: str) -> bool:
        return held.split(" ")[0] == self.root

    @property
    def position(self) -> int | None:
        """The account's contracts in this market, signed: -2 is short two, 0 is flat."""
        if self.account.unsure or not self.account.name:
            return None
        return sum(size for held, size in self.account.positions.items() if self._mine(held))

    def working(self) -> list[Order]:
        """The orders now at the broker in this market, those still waiting for their entry included."""
        return [
            order for order in self.account.orders.values()
            if self._mine(order["contract"]) and order["state"] not in FINISHED and order["state"] != "Initialized"
        ]

    def stop(self, side: int) -> float | None:
        """The price of the stop now protecting a position on this side (1 long, -1 short), or None."""
        against = "sell" if side > 0 else "buy"
        prices = [
            order["stop"] for order in self.working()
            if order["side"] == against and order["type"].startswith("Stop") and order["state"] in PROTECTING
        ]
        return (max(prices) if side > 0 else min(prices)) if prices else None

    @property
    def connected(self) -> bool:
        """True while fills and orders of this account can reach the log."""
        return self.running is not None and self.account.order_feed == "Connected"

    def problem(self) -> str:
        """Why the account cannot be followed, or "" when it can."""
        if self.tail.error:
            return f"NinjaTrader's log cannot be read: {self.tail.error}"
        if self.running is None:
            return "NinjaTrader is not running."
        if self.account.name not in self.links:
            known = ", ".join(sorted(self.links)) or "none"
            return f"NinjaTrader has not connected an account named {self.account.name}. Connected accounts: {known}."
        if not self.connected:
            return f"NinjaTrader's connection for {self.account.name} is down."
        return ""

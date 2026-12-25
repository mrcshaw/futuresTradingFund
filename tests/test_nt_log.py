"""NinjaTrader's log, database, and connection list, as the Windows program reads them (desktop/nt_log.py).

nt_log_lines.txt holds real lines with made-up names. Set NT_LOGS to a folder of NinjaTrader logs to check as well that
every line in it is understood. That is worth doing after a NinjaTrader update: a changed line goes unnoticed otherwise.
"""

import os
import sqlite3
import tempfile
import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from desktop import nt_log
from desktop.nt_log import Account, LogTail, Ninja, contract, parse_line, parse_lines

TRADED = "DEMO0000000001"
START = "NinjaTrader starts and two connections come up"
MARKET = "a market order from TradingView fills: its only order line is Filled"
STOP = "a limit entry with a stop attached, then closed by hand"
MOVED = "a stop is moved"
PIECES = "an order in pieces"
REVERSED = "short two becomes long two in one order"
REFUSED = "the broker refuses an order from TradingView"
COPY_REFUSED = "the broker refuses a copy"
FLATTENED = "an account is flattened inside NinjaTrader"
UNCONFIRMED = "orders NinjaTrader never saw accepted"
DROPPED = "the order feed drops for a moment"
GIVEN_UP = "a connection is given up"


def scenes() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for line in Path(__file__).with_name("nt_log_lines.txt").read_text(encoding="ascii").splitlines():
        if line.startswith("## "):
            found[line[3:]] = current = []
        elif line and not line.startswith("#"):
            current.append(line)
    return found


SCENES = scenes()


class LineTests(unittest.TestCase):
    def test_every_line_is_understood(self):
        kinds = Counter(parse_line(line)["kind"] for lines in SCENES.values() for line in lines)
        self.assertEqual(kinds, {
            "order": 30, "fill": 8, "position": 8, "link": 13, "link failed": 1, "alert": 2, "unconfirmed": 2, "flatten": 1, "started": 1, "other": 7,
        })

    def test_an_order_a_fill_and_a_position(self):
        order, fill, position = map(parse_line, SCENES[MARKET])
        self.assertEqual(order, {
            "kind": "order", "time": datetime(2026, 12, 14, 3, 4, 17, 352000), "account": TRADED, "order": "900000000001", "name": "", "state": "Filled",
            "instrument": "ES DEC26", "contract": "ES 12-26", "side": "sell", "qty": 1, "type": "Market", "limit": 0.0, "stop": 0.0, "tif": "DAY", "oco": "",
            "filled": 1, "fill_price": 7132.75, "error": "No error", "reason": "",
        })
        self.assertEqual(fill, {
            "kind": "fill", "time": datetime(2026, 12, 14, 3, 4, 17, 356000), "exchange_time": datetime(2026, 12, 14, 3, 4, 18), "account": TRADED,
            "id": "900000000001_1", "order": "900000000001", "instrument": "ES DEC26", "contract": "ES 12-26", "side": "sell", "qty": 1, "price": 7132.75,
        })
        self.assertEqual(position, {
            "kind": "position", "time": datetime(2026, 12, 14, 3, 4, 17, 358000), "account": TRADED, "instrument": "ES DEC26", "contract": "ES 12-26",
            "position": -1, "average": 7132.75,
        })

    def test_a_refused_tradingview_order_is_one_line_and_an_alert(self):
        order, alert = map(parse_line, SCENES[REFUSED])
        self.assertEqual((order["state"], order["error"], order["filled"]), ("Rejected", "Panic", 0))
        self.assertTrue(order["reason"].startswith("Your account is currently set to liquidation only"))
        self.assertEqual((alert["account"], alert["reason"], alert["affected"]), ("DEMO0000000002", order["reason"], "Sell 1 Market"))

    def test_connections(self):
        first, *_, last = map(parse_line, SCENES[GIVEN_UP])
        self.assertEqual((first["connection"], first["order_feed"], first["price_feed"]), ("Firm A", "Connection lost", "Connected"))
        self.assertEqual((last["order_feed"], last["price_feed"]), ("Disconnected", "Disconnected"))
        failed = parse_line(SCENES[GIVEN_UP][2])
        self.assertEqual((failed["kind"], failed["connection"]), ("link failed", "Firm A"))

    def test_an_order_never_confirmed(self):
        event = parse_line(SCENES[UNCONFIRMED][0])
        self.assertEqual((event["order"], event["reason"]), (f"{5:032x}", "Access is denied"))

    def test_an_order_line_of_an_unknown_form_is_never_passed_over(self):
        for line in (SCENES[MARKET][0].replace("Quantity=1", "Quantity=one"), SCENES[MARKET][1].replace("12/14/2026 03:04:18", "14.12.2026 03:04:18")):
            self.assertEqual(parse_line(line)["kind"], "unclear")

    def test_half_a_line_is_not_a_line(self):
        self.assertIsNone(parse_line(SCENES[MARKET][0][:20]))
        self.assertIsNone(parse_line(""))

    def test_a_message_holding_a_line_break_is_read_whole(self):
        before, after = SCENES[REFUSED][0].split(" Please ")
        events = parse_lines([before, "Please " + after, SCENES[REFUSED][1]])
        self.assertEqual([event["kind"] for event in events], ["order", "alert"])
        self.assertIn("auto unlocking.\nPlease contact", events[0]["reason"])

    def test_every_way_of_writing_a_contract(self):
        today = datetime(2026, 12, 24)
        for name in ("NQ MAR27", "NQ 03-27", "NQH7", "NQH27", "NQH2027", "CME_MINI:NQH2027"):
            self.assertEqual(contract(name, today), "NQ 03-27", name)
        self.assertEqual((contract("M2KZ6", today), contract("GC FEB27", today)), ("M2K 12-26", "GC 02-27"))
        self.assertEqual((contract("NQ1!"), contract("AAPL")), ("NQ1!", "AAPL"))

    @unittest.skipUnless(os.environ.get("NT_LOGS"), "set NT_LOGS to a folder of logs")
    def test_every_line_of_real_logs(self):
        kinds = Counter()
        for path in Path(os.environ["NT_LOGS"]).glob("log.*.txt"):
            for event in parse_lines(path.read_bytes().decode("utf-8").split("\n")):
                kinds[event["kind"]] += 1
                self.assertNotEqual(event["kind"], "unclear", path.name)
        self.assertGreater(kinds["order"], 0)


class Folder(unittest.TestCase):
    """A NinjaTrader folder with a log, a connection list, and a database."""

    today = "log.20261224.00000.txt"

    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for name in ("log", "trace", "db"):
            (self.folder / name).mkdir()

    def write(self, name, *lines, end="\r\n"):
        with (self.folder / "log" / name).open("ab") as file:
            file.write("".join(line + end for line in lines).encode())

    def connect(self, account, status="Connected", connection="Firm A", when="2026-12-24 09:00:00:000"):
        with (self.folder / "trace" / f"trace.{when[:10].replace('-', '')}.00000.txt").open("a", newline="") as file:
            file.write(f"{when} ({connection}) Cbi.Account.OnConnectionStatus: account='{account}' fcm='' status={status} previousStatus=Connecting message=''\r\n")

    def database(self, fills=(), orders=()):
        """fills: (account, contract, position, hour). orders: (account, order, state, type, action, qty, stop)."""
        def ticks(*when):
            return int((datetime(*when, tzinfo=timezone.utc) - datetime(1, 1, 1, tzinfo=timezone.utc)) / timedelta(microseconds=1)) * 10

        path = self.folder / "db" / "NinjaTrader.sqlite"
        path.unlink(missing_ok=True)
        db = sqlite3.connect(path)
        db.executescript("""
            CREATE TABLE Accounts (Id INTEGER, Name TEXT);
            CREATE TABLE MasterInstruments (Id INTEGER, Name TEXT, InstrumentType INTEGER);
            CREATE TABLE Instruments (Id INTEGER, MasterInstrument INTEGER, Expiry INTEGER);
            CREATE TABLE Executions (Id INTEGER, Account INTEGER, Instrument INTEGER, ExecutionId TEXT, Price REAL, Position INTEGER, Time INTEGER);
            CREATE TABLE Orders (Id INTEGER, Account INTEGER, Instrument INTEGER, OrderId TEXT, Name TEXT, OrderState INTEGER, OrderType INTEGER,
                OrderAction INTEGER, Quantity INTEGER, Filled INTEGER, LimitPrice REAL, StopPrice REAL);
            INSERT INTO Accounts VALUES (1, 'DEMO0000000001'), (2, 'DEMO0000000002');
            INSERT INTO MasterInstruments VALUES (1, 'NQ', 0), (2, 'NQ', 1), (3, 'MES', 0);
        """)
        # NQ for December and March, a share that is also called NQ, and MES for March.
        db.executemany("INSERT INTO Instruments VALUES (?, ?, ?)", [(1, 1, ticks(2026, 12, 1)), (2, 1, ticks(2027, 3, 1)), (3, 2, None), (4, 3, ticks(2027, 3, 1))])
        db.executemany("INSERT INTO Executions VALUES (?, ?, ?, ?, 25000.0, ?, ?)", [
            (row, account, held, f"{row}_1", position, ticks(2026, 12, 24, hour)) for row, (account, held, position, hour) in enumerate(fills, 1)
        ])
        db.executemany("INSERT INTO Orders VALUES (?, ?, 2, ?, '', ?, ?, ?, ?, 0, 0, ?)", [(row, *order) for row, order in enumerate(orders, 1)])
        db.commit()
        db.close()
        return path


class FollowingTests(Folder):
    def tail(self):
        return LogTail(self.folder / "log")

    def kinds(self, tail):
        return [event["kind"] for event in tail.poll()]

    def test_only_what_is_new_and_each_line_once(self):
        order, fill, position = SCENES[MARKET]
        self.write(self.today, order)
        tail = self.tail()
        self.assertEqual(self.kinds(tail), [])
        self.write(self.today, fill, position)
        self.assertEqual((self.kinds(tail), self.kinds(tail), tail.error), (["fill", "position"], [], None))

    def test_a_half_written_line_waits_until_it_is_whole(self):
        order = SCENES[MARKET][0]
        self.write(self.today, order)
        tail = self.tail()
        self.write(self.today, order[:150], end="")
        self.assertEqual(self.kinds(tail), [])
        self.write(self.today, order[150:], end="")
        self.assertEqual(self.kinds(tail), [])
        self.write(self.today, "")
        self.assertEqual(self.kinds(tail), ["order"])

    def test_across_midnight_and_a_restart(self):
        order, fill, position = SCENES[MARKET]
        self.write("log.20261223.00001.txt", SCENES[START][0])
        tail = self.tail()
        self.write("log.20261223.00001.txt", order)   # written after the last look, before midnight
        self.write("log.20261224.00000.txt", fill)
        self.write("log.20261224.00000.en.txt", fill)   # the copy NinjaTrader keeps beside each log
        self.write("log.20261224.00001.txt", SCENES[START][0], position)
        self.assertEqual((self.kinds(tail), self.kinds(tail)), (["order", "fill", "started", "position"], []))

    def test_a_folder_that_cannot_be_read_is_reported_and_no_history_is_replayed(self):
        (self.folder / "log").rmdir()
        tail = self.tail()
        self.assertEqual((self.kinds(tail), bool(tail.error)), ([], True))
        (self.folder / "log").mkdir()
        self.write(self.today, SCENES[MARKET][0])
        self.assertEqual((self.kinds(tail), tail.error), ([], None))

    def test_a_log_that_got_shorter_is_read_again_and_reported(self):
        self.write(self.today, *SCENES[MARKET])
        tail = self.tail()
        (self.folder / "log" / self.today).write_bytes(SCENES[MARKET][0].encode() + b"\r\n")
        self.assertEqual(self.kinds(tail), ["unclear", "order"])


class AccountTests(unittest.TestCase):
    def follow(self, scene, name=TRADED, connection=None):
        account = Account(name, connection)
        for event in parse_lines(scene):
            account.apply(event)
        return account

    def test_a_moved_stop_keeps_its_order_and_takes_the_new_price(self):
        (order,) = self.follow(SCENES[MOVED]).orders.values()
        self.assertEqual((order["state"], order["stop"]), ("Working", 7105.0))

    def test_an_order_filled_in_pieces_and_the_same_lines_twice(self):
        for scene in (SCENES[PIECES], SCENES[PIECES] * 2):
            self.assertEqual(self.follow(scene).positions, {"ES 03-27": -4})

    def test_a_reversal_and_a_flatten(self):
        self.assertEqual(self.follow(SCENES[REVERSED]).positions, {"ES 03-27": 2})
        account = self.follow(SCENES[FLATTENED], "DEMO0000000004")
        self.assertEqual((account.positions, {order["state"] for order in account.orders.values()}), ({"ES 12-26": 0}, {"Cancelled", "Filled"}))

    def test_only_a_drop_of_its_own_connection_makes_it_unsure(self):
        traded, other = self.follow(SCENES[DROPPED], connection="Firm A"), self.follow(SCENES[DROPPED], "DEMO0000000003", "Firm B")
        self.assertEqual((traded.order_feed, traded.unsure, other.order_feed, other.unsure), ("Connected", True, None, False))
        self.assertTrue(self.follow(SCENES[START], "DEMO0000000003", "Firm B").unsure)


class DatabaseTests(Folder):
    def test_the_position_after_the_last_fill_of_each_contract(self):
        path = self.database([(1, 2, -2, 15), (1, 2, 1, 13), (1, 2, 0, 14), (1, 1, 5, 12), (1, 3, 9, 16)])
        found = nt_log.positions_now(TRADED, path)
        self.assertEqual({name: row["position"] for name, row in found.items()}, {"NQ 03-27": -2, "NQ 12-26": 5})
        self.assertEqual(nt_log.positions_now("DEMO0000000002", path), {})

    def test_the_orders_that_may_still_be_working(self):
        path = self.database(orders=[
            (1, "900000000001", 2, 1, 2, 2, 0),   # filled
            (1, "900000000002", 10, 4, 1, 2, 25050.25),   # its stop, working
            (1, f"{7:032x}", 3, 1, 0, 2, 0),   # sent, never seen accepted
            (2, "900000000003", 10, 0, 0, 2, 0),   # another account
        ])
        (order,) = nt_log.open_orders(TRADED, path)
        self.assertEqual((order["order"], order["state"], order["side"], order["type"], order["stop"]), ("900000000002", "Working", "buy", "Stop Market", 25050.25))

    def test_a_database_being_written_is_not_read_and_never_touched(self):
        path = self.database([(1, 2, -2, 15)])
        before = (path.stat().st_mtime_ns, path.read_bytes())
        nt_log.positions_now(TRADED, path)
        self.assertEqual((before, [file.name for file in path.parent.iterdir()]), ((path.stat().st_mtime_ns, path.read_bytes()), ["NinjaTrader.sqlite"]))
        Path(f"{path}-journal").touch()
        with self.assertRaises(OSError):
            nt_log.positions_now(TRADED, path)


class NinjaTests(Folder):
    """One account in one market, from all three files together."""

    def setUp(self):
        super().setUp()
        self.now = 1_800_000_000.0
        self.running = datetime(2026, 12, 23, 10, 57)
        self.connect("OLDACCOUNT1", when="2026-12-22 09:00:00:000")
        self.connect(TRADED)
        self.database()
        self.write(self.today)

    def follow(self, account=TRADED, root="MES"):
        ninja = Ninja(self.folder, started=lambda: self.running, clock=lambda: self.now)
        ninja.follow(account, root)
        return ninja

    def test_the_stop_protects_only_once_it_is_working(self):
        ninja, seen = self.follow(), []
        for line in SCENES[STOP]:
            self.write(self.today, line)
            ninja.poll()
            if not seen or seen[-1] != (ninja.position, ninja.stop(-1)):
                seen.append((ninja.position, ninja.stop(-1)))
        # In the market with no working stop for a moment, then protected, then closed by hand: the stop goes first.
        self.assertEqual(seen, [(0, None), (-1, None), (-1, 7089.25), (-1, None), (0, None)])

    def test_the_account_is_found_as_the_owner_typed_it(self):
        self.assertEqual((self.follow(TRADED.lower()).account.name, self.follow(TRADED.lower()).problem()), (TRADED, ""))
        self.assertIn("NinjaTrader has not connected an account named OLDACCOUNT1", self.follow("OLDACCOUNT1").problem())
        self.assertIn(f"Connected accounts: {TRADED}.", self.follow("typo").problem())
        self.running = None
        self.assertEqual(self.follow().problem(), "NinjaTrader is not running.")

    def test_after_a_drop_the_database_says_what_was_missed(self):
        ninja = self.follow(root="NQ")
        self.assertEqual((ninja.position, ninja.working()), (0, []))
        self.write(self.today, *SCENES[DROPPED][:3])
        ninja.poll()
        self.assertIn("connection for DEMO0000000001 is down", ninja.problem())
        self.database([(1, 2, 2, 15)], [(1, "900000000002", 10, 4, 2, 2, 24950.0)])
        self.write(self.today, SCENES[DROPPED][3])
        ninja.poll()
        self.assertIsNone(ninja.position)
        self.now += 1.5
        ninja.poll()
        self.assertEqual((ninja.position, ninja.stop(1), ninja.problem()), (2, 24950.0, ""))

    def test_an_account_that_connects_later_is_picked_up(self):
        ninja = self.follow("DEMO0000000002", "NQ")
        self.assertIn("has not connected", ninja.problem())
        self.database([(2, 2, -1, 15)])
        self.connect("DEMO0000000002", connection="Firm B", when="2026-12-24 09:30:00:000")
        ninja._look()
        ninja.poll()
        self.now += 1.5
        ninja.poll()
        self.assertEqual((ninja.position, ninja.problem()), (-1, ""))


if __name__ == "__main__":
    unittest.main()

"""NinjaTrader's fills become the Live trades page's trades (owner, 2026-12-13)."""

import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from futuresfund import nt_fills


def ticks(moment: datetime) -> int:
    return int((moment - datetime(1, 1, 1, tzinfo=timezone.utc)).total_seconds() * 1_000_000) * 10


T0 = datetime(2026, 12, 10, 1, 26, 53, tzinfo=timezone.utc)


def make_db(path: Path, fills: list[tuple]) -> None:
    """A database with NinjaTrader's table layout. fills: (account id, minutes after T0, price, qty, side, position, instrument id)."""
    db = sqlite3.connect(path)
    db.executescript(
        "CREATE TABLE Accounts (Id INTEGER, Name TEXT);"
        "CREATE TABLE MasterInstruments (Id INTEGER, Name TEXT, PointValue REAL, TickSize REAL);"
        "CREATE TABLE Instruments (Id INTEGER, MasterInstrument INTEGER, Expiry INTEGER);"
        "CREATE TABLE Executions (Id INTEGER PRIMARY KEY, Account INTEGER, Time INTEGER, Price REAL, Quantity INTEGER,"
        " MarketPosition INTEGER, Position INTEGER, Commission REAL, ExecutionId TEXT, Instrument INTEGER);"
    )
    db.execute("INSERT INTO Accounts VALUES (1, 'ACCT-ONE'), (2, 'ACCT-TWO')")
    db.execute("INSERT INTO MasterInstruments VALUES (10, 'ES', 50, 0.25), (11, 'MES', 5, 0.25)")
    expiry = ticks(datetime(2027, 3, 1, tzinfo=timezone.utc))
    db.execute("INSERT INTO Instruments VALUES (100, 10, ?), (101, 11, ?)", (expiry, expiry))
    for number, (account, minutes, price, qty, side, position, instrument) in enumerate(fills):
        db.execute(
            "INSERT INTO Executions (Account, Time, Price, Quantity, MarketPosition, Position, Commission, ExecutionId, Instrument)"
            " VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)",
            (account, ticks(T0 + timedelta(minutes=minutes)), price, qty, side, position, f"x{number}", instrument),
        )
    db.commit()
    db.close()


class ReadTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / "NinjaTrader.sqlite"
        nt_fills._cache.update({"stamp": None, "fills": [], "accounts": {}, "read_at": None, "error": None})

    def tearDown(self):
        self.folder.cleanup()

    def test_time_is_utc_and_sides_follow_market_position(self):
        make_db(self.path, [(1, 0, 7234.75, 1, 1, -1, 100), (1, 2, 7230.25, 1, 0, 0, 100)])
        rows = nt_fills.fills(self.path)
        self.assertEqual(rows[0]["time"], T0.replace(microsecond=0))
        self.assertEqual([row["side"] for row in rows], ["sell", "buy"])
        self.assertEqual(rows[0]["instrument"], "ES 03-27")
        self.assertEqual(rows[0]["account"], "ACCT-ONE")
        self.assertEqual(nt_fills.accounts(), {"ACCT-ONE", "ACCT-TWO"})

    def test_missing_database_says_so(self):
        self.assertEqual(nt_fills.fills(Path(self.folder.name) / "none.sqlite"), [])
        self.assertIn("not found", nt_fills.status()["error"])

    def test_unchanged_file_is_not_read_again(self):
        make_db(self.path, [(1, 0, 7234.75, 1, 1, -1, 100)])
        nt_fills.fills(self.path)
        with mock.patch.object(nt_fills, "_read", side_effect=AssertionError("read again")):
            self.assertEqual(len(nt_fills.fills(self.path)), 1)


def fill(minutes, price, qty, side, position, account="A", root="ES", point=50.0):
    return {
        "account": account, "root": root, "instrument": f"{root} 03-27", "time": T0 + timedelta(minutes=minutes),
        "price": price, "qty": qty, "side": side, "position": position, "commission": 0.0, "point": point,
        "tick": 0.25, "id": str(minutes),
    }


class RoundTripTests(unittest.TestCase):
    def test_short_then_cover(self):
        trades, positions = nt_fills.round_trips([fill(0, 7234.75, 1, "sell", -1), fill(2, 7230.25, 1, "buy", 0)])
        self.assertEqual(positions, [])
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["side"], "short")
        self.assertEqual(trades[0]["pnl"], 225.0)
        self.assertEqual(trades[0]["source"], "NinjaTrader")

    def test_add_averages_and_partial_close(self):
        trades, positions = nt_fills.round_trips([
            fill(0, 100.0, 1, "buy", 1), fill(1, 102.0, 1, "buy", 2), fill(2, 105.0, 1, "sell", 1),
        ])
        self.assertEqual(trades[0]["qty"], 1)
        self.assertEqual(trades[0]["entry"], 101.0)
        self.assertEqual(trades[0]["pnl"], 200.0)
        self.assertEqual(positions[0]["size"], 1.0)
        self.assertEqual(positions[0]["entry"], 101.0)

    def test_reversal_closes_and_opens(self):
        trades, positions = nt_fills.round_trips([fill(0, 100.0, 1, "buy", 1), fill(1, 99.0, 3, "sell", -2)])
        self.assertEqual(trades[0]["pnl"], -50.0)
        self.assertEqual(positions[0]["size"], -2.0)
        self.assertEqual(positions[0]["entry"], 99.0)

    def test_accounts_and_contracts_kept_apart(self):
        trades, positions = nt_fills.round_trips([
            fill(0, 100.0, 1, "buy", 1, account="A"), fill(0, 100.0, 2, "buy", 2, account="B", root="MES", point=5.0),
            fill(1, 101.0, 1, "sell", 0, account="A"),
        ])
        self.assertEqual([(t["account"], t["pnl"]) for t in trades], [("A", 50.0)])
        self.assertEqual([(p["account"], p["root"], p["size"]) for p in positions], [("B", "MES", 2.0)])

    def test_session_day_rolls_at_six(self):
        self.assertEqual(nt_fills.session_day(datetime(2026, 12, 9, 23, 30, tzinfo=timezone.utc)), "2026-12-10")
        self.assertEqual(nt_fills.session_day(datetime(2026, 12, 9, 20, 0, tzinfo=timezone.utc)), "2026-12-09")


class PageTests(unittest.TestCase):
    def test_page_uses_fills_for_known_accounts_and_alert_names_the_strategy(self):
        from futuresfund import script_trades

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "NinjaTrader.sqlite"
            make_db(path, [(1, 0, 7234.75, 1, 1, -1, 100), (1, 2, 7230.25, 1, 0, 0, 100)])
            nt_fills._cache.update({"stamp": None, "fills": [], "accounts": {}, "read_at": None, "error": None})
            data = {
                "positions": {"ACCT-ONE|ES": {"account": "ACCT-ONE", "root": "ES", "size": 1, "entry": 1.0}},
                "trades": [{"account": "OTHER", "root": "ES", "closed": "2026-12-01T00:00:00+00:00"}],
                "events": [{"time": (T0 + timedelta(seconds=20)).isoformat(), "accounts": ["ACCT-ONE"],
                            "instrument": "ESH2027", "strategy": "ES squeeze"}],
            }
            with mock.patch.dict(os.environ, {"FUTURES_NT_DB": str(path)}):
                feed = script_trades._from_ninjatrader(data)
        self.assertTrue(feed["used"])
        self.assertEqual(feed["accounts_from_fills"], ["ACCT-ONE"])
        self.assertEqual(data["positions"], {})
        self.assertEqual([t["account"] for t in data["trades"]], ["OTHER", "ACCT-ONE"])
        self.assertEqual(data["trades"][1]["strategy"], "ES squeeze")


if __name__ == "__main__":
    unittest.main()

"""The 8:00am and 5:00pm emails carry the live accounts the owner trades on TradingView (owner, 2026-11-16)."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import live_report, script_trades

ET = ZoneInfo("America/New_York")
# Monday 2026-11-16, 5:05pm ET: the 5:00pm meeting.
EVENING = datetime(2026, 11, 16, 17, 5, tzinfo=ET).astimezone(timezone.utc)

ALERT = (
    "key=NOT-A-REAL-KEY;command=place;account=PAAPEX4415870000007;instrument=MNQZ2026;action={action};qty=2;"
    "market_position={position};prev_market_position={previous};strategy=AIO Toolkit;price={price};"
)


def opened(price):
    return ALERT.format(action="buy", position="long", previous="flat", price=price)


def closed(price):
    return ALERT.format(action="sell", position="flat", previous="long", price=price)


class PreviousMeetingTests(unittest.TestCase):
    def test_the_window_starts_at_the_meeting_before_this_one(self):
        self.assertEqual(live_report.previous_meeting(EVENING), datetime(2026, 11, 16, 8, 0, tzinfo=ET))
        morning = datetime(2026, 11, 16, 8, 3, tzinfo=ET)
        # Monday 8:00am follows Sunday's 5:00pm meeting.
        self.assertEqual(live_report.previous_meeting(morning), datetime(2026, 11, 15, 17, 0, tzinfo=ET))
        sunday = datetime(2026, 11, 15, 17, 2, tzinfo=ET)
        # Saturday has no meeting, so Sunday 5:00pm reaches back to Friday 5:00pm.
        self.assertEqual(live_report.previous_meeting(sunday), datetime(2026, 11, 13, 17, 0, tzinfo=ET))


class SectionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "script_trades.json"
        for patch in (
            mock.patch.object(script_trades, "PATH", self.path),
            mock.patch.object(script_trades, "latest_price", lambda root: (20000.0, EVENING.isoformat())),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        script_trades.add_account("PAAPEX4415870000007", 50000.0, "AIO Toolkit (MNQ)")

    def test_no_trade_alert_yet_says_so_and_gives_the_tracking_address(self):
        text = live_report.section(now=EVENING, hook_line="TradingView trade tracking (sends no orders): https://x/hooks/trades/t")
        self.assertIn("No trade alert has reached the desk's tracking address yet", text)
        self.assertIn("/hooks/trades/", text)
        self.assertIn("PAAPEX4415870000007 (AIO Toolkit (MNQ))", text)
        self.assertIn("balance entered $50,000.00", text)
        self.assertIn("No open position.", text)

    def test_trades_since_the_last_meeting_and_the_strategy_record(self):
        morning = datetime(2026, 11, 16, 8, 0, tzinfo=ET).astimezone(timezone.utc)
        # One trade before the 8:00am meeting and three after it; the last three all lose.
        prices = [(20000, 20010), (20000, 19990), (20000, 19995), (20000, 19980)]
        for index, (entry, leave) in enumerate(prices):
            start = morning + timedelta(hours=-2 if index == 0 else index)
            script_trades.record(opened(entry), start)
            script_trades.record(closed(leave), start + timedelta(minutes=10))
        script_trades.record(opened(20000), EVENING - timedelta(minutes=1))
        text = live_report.section(now=EVENING)
        self.assertNotIn("No trade alert has reached", text)
        self.assertIn("Closed since the last meeting (Mon 11-16 08:00 AM ET): 3 trades, -$140.00.", text)
        self.assertIn("long 2 MNQZ2026 20,000 to 19,980, -$80.00.", text)
        self.assertIn("AIO Toolkit: 4 trades, -$100.00, 25% won", text)
        self.assertIn("expectancy -$25.00 a trade (-0.54R, 1R = the average loss)", text)
        self.assertIn("It has lost its last 3 trades in a row.", text)
        self.assertIn("Open: AIO Toolkit long 2 MNQZ2026 from 20,000", text)
        self.assertNotIn("NOT-A-REAL-KEY", text)

    def test_a_strategy_whose_recent_trades_turned_is_flagged(self):
        rows = []
        start = datetime(2026, 11, 1, tzinfo=timezone.utc)
        for index in range(30):
            pnl = 100.0 if index < 20 and index % 4 else (-50.0 if index < 20 else (-80.0 if index % 3 else 40.0))
            when = start + timedelta(hours=index)
            rows.append({"account": "A", "root": "MNQ", "strategy": "S", "side": "long", "qty": 1, "pnl": pnl,
                         "closed": when.isoformat(), "day": when.date().isoformat()})
        notes = live_report.changes(rows)
        self.assertTrue(any("last 10 trades won" in note for note in notes), notes)
        self.assertTrue(any("average -$" in note for note in notes), notes)
        steady = [dict(row, pnl=100.0 if index % 4 else -50.0) for index, row in enumerate(rows)]
        self.assertEqual(live_report.changes(steady), ["Its last 10 trades are in line with its earlier live trades."])
        self.assertTrue(live_report.changes(rows[:5])[-1].startswith("5 live trades so far"))


class EmailTests(unittest.TestCase):
    def test_the_meeting_email_ends_with_the_live_accounts_word_for_word(self):
        from futuresfund import mailer

        sent = {}

        def send(body, subject="Futures desk report"):
            sent["body"] = body
            return {"sent": False, "reason": "not sent in a test"}

        with mock.patch.object(mailer, "write_report", lambda facts: "The model's report."), \
                mock.patch.object(mailer, "send_report", send), \
                mock.patch("futuresfund.live_report.section", lambda: "LIVE ACCOUNTS\nPAAPEX4415870000007 today +$120.00."), \
                mock.patch("futuresfund.book.load", lambda: {}), \
                mock.patch("futuresfund.lab.load_report", lambda: {}):
            mailer.deliver_report()
        self.assertEqual(sent["body"], "The model's report.\n\nLIVE ACCOUNTS\nPAAPEX4415870000007 today +$120.00.")


if __name__ == "__main__":
    unittest.main()

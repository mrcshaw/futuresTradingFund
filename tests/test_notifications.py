"""The Notifications page's emails (owner, 2026-11-27)."""

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from futuresfund import book, notifications as nt


def trade(day: str, pnl: float) -> dict:
    return {"in": f"{day} 09:40", "out": f"{day} 10:10", "pnl": pnl}


class NotificationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.sent = []
        for patch in (mock.patch.object(book, "BOOK_PATH", Path(folder.name) / "futures_fund.json"),
                      mock.patch("futuresfund.mailer.report_recipients", return_value=["owner@example.com"]),
                      mock.patch("futuresfund.mailer.send_to", side_effect=lambda to, body, subject: self.sent.append((list(to), subject, body)) or {"sent": True})):
            patch.start()
            self.addCleanup(patch.stop)
        nt._CACHE.clear()

    def test_each_kind_has_its_own_addresses(self):
        self.assertEqual(nt.settings(), {"library": ["owner@example.com"], "perfect_five": ["owner@example.com"]})
        nt.set_recipients("library", "owner@example.com\nsecond@example.com, second@example.com")
        self.assertEqual(nt.settings()["library"], ["owner@example.com", "second@example.com"])
        self.assertEqual(nt.settings()["perfect_five"], ["owner@example.com"])
        with self.assertRaises(ValueError):
            nt.set_recipients("library", "not an address")
        with self.assertRaises(ValueError):
            nt.set_recipients("nothing", "a@example.com")

    def test_new_library_strategies_are_emailed_once(self):
        old = {"id": "a", "script": "Old one", "contract": "NQ1!", "timeframe": "5m", "_list": "Strategy library"}
        self.assertEqual(nt.check_library([old]), [])        # the first check only remembers the library
        self.assertEqual(self.sent, [])
        new = {"id": "b", "script": "Delta Volume Breakout", "contract": "ES1!", "timeframe": "2m", "net_profit": 120000,
               "max_drawdown": 20000, "trades": 140, "win_rate": 45, "_list": "Strategy library"}
        nt.set_recipients("library", ["owner@example.com", "second@example.com"])
        self.assertEqual([row["id"] for row in nt.check_library([old, new])], ["b"])
        to, subject, body = self.sent[0]
        self.assertEqual(to, ["owner@example.com", "second@example.com"])
        self.assertIn("Delta Volume Breakout", subject)
        self.assertIn("ES1! 2m", body)
        self.assertEqual(nt.check_library([old, new]), [])
        self.assertEqual(nt.check_library([]), [])           # a read that came back empty changes nothing
        self.assertEqual(len(self.sent), 1)

    def test_five_days_every_trade_won(self):
        days = ["2026-11-19", "2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25"]
        perfect = [trade("2026-11-18", -50)] + [trade(d, 100) for d in days] + [trade("2026-11-25", 40)]
        four = [trade(d, 100) for d in days[1:]] + [trade(days[0], -10)]
        self.assertEqual(nt.winning_streak(perfect)["days"], 5)
        self.assertEqual(nt.winning_streak(perfect)["trades"], 6)
        self.assertIsNone(nt.winning_streak(four))
        pool = [{"key": "k1", "title": "Night Shift", "root": "YM", "timeframe": "5m", "source": "Strategy library"},
                {"key": "k2", "title": "Loser", "root": "NQ", "timeframe": "2m", "source": "Strategy library"}]
        store = {"k1": {"through": "2026-11-25 16:00", "trades": perfect},
                 "k2": {"through": "2026-11-25 16:00", "trades": four}}
        found = nt.perfect_runs(store, pool, today=date(2026, 11, 27))
        self.assertEqual([(row["key"], row["variant"]) for row in found], [("k1", "as written")])
        self.assertEqual(nt.check_perfect(found)[0]["key"], "k1")
        _to, subject, body = self.sent[0]
        self.assertIn("Night Shift YM 5m", subject)
        self.assertIn("YM 5m", body)
        self.assertEqual(nt.check_perfect(found), [])         # once per streak
        self.assertEqual(nt.perfect_runs(store, pool, today=date(2026, 12, 15)), [])   # old bars are not news

    def test_the_page_view(self):
        shown = nt.view()
        self.assertEqual([kind["key"] for kind in shown["kinds"]], ["library", "perfect_five"])
        self.assertTrue(all(kind["emails"] == ["owner@example.com"] for kind in shown["kinds"]))
        self.assertEqual(json.loads(json.dumps(shown))["sent"], [])


if __name__ == "__main__":
    unittest.main()

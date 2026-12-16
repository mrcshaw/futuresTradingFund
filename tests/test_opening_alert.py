"""An opening-range strategy that wins 70% or more is mailed, once at 70% and once at 75% (owner, 2026-12-15)."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import opening_alert

OPENING = "or_minutes = input.int(15)\nor_last_hr = input.int(11)\nor_last_mn = input.int(0)\nvar float or_high = na\nvar float or_low = na\n"


def run(win, trades=40, profit=1200.0):
    return {"win_rate": win, "trades": trades, "net_profit": profit, "max_drawdown": 400.0, "profit_factor": 1.8, "params": {"or_minutes": 15}}


class OpeningAlertTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(opening_alert, "state_path", lambda: Path(self.tmp.name) / "opening_alerts.json"),
                        mock.patch("futuresfund.strategy.pine_text", lambda name: OPENING if name.startswith("Open") else "x = 1\n")]
        for patch in self.patches:
            patch.start()
        self.sent = []

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.tmp.cleanup()

    def check(self, row, file="Open Range Test.txt", root="NQ", timeframe="5m"):
        return opening_alert.check(row, file=file, root=root, timeframe=timeframe, stage_days=90,
                                   send=lambda body, subject: self.sent.append(subject))

    def test_mailed_once_at_70_and_once_at_75(self):
        self.assertIsNone(self.check(run(69.9)))
        self.assertEqual(self.check(run(71.0)), "alert")
        self.assertIsNone(self.check(run(72.0)))
        self.assertEqual(self.check(run(76.0)), "goal")
        self.assertIsNone(self.check(run(80.0)))
        self.assertEqual(len(self.sent), 2)
        self.assertIn("won over 70%", self.sent[0])
        self.assertIn("75% goal", self.sent[1])
        # Another chart is its own alert.
        self.assertEqual(self.check(run(71.0), timeframe="15m"), "alert")

    def test_not_mailed_for_other_scripts_few_trades_or_a_loss(self):
        self.assertIsNone(self.check(run(90.0), file="Delta Breakout.txt"))
        self.assertIsNone(self.check(run(90.0, trades=10)))
        self.assertIsNone(self.check(run(90.0, profit=-50.0)))
        self.assertEqual(self.sent, [])

    def test_two_to_one_at_half_won_is_the_goal(self):
        row = dict(run(52.0), params={"stop_dollars": 500, "tp_dollars": 1000})
        self.assertEqual(self.check(row), "two to one")
        self.assertIn("2.0 to 1 with 52% won", self.sent[-1])
        self.assertIsNone(self.check(row))                                            # once
        self.assertIsNone(self.check(dict(run(52.0), params={"stop_dollars": 500, "tp_dollars": 900}), timeframe="1h"))
        self.assertIsNone(self.check(dict(run(48.0), params={"stop_dollars": 500, "tp_dollars": 1000}), timeframe="1h"))

    def test_the_owners_own_opening_script_counts(self):
        self.assertEqual(self.check(run(72.0), file="Final NQ Open ROC + Band Re-entry Any Chart.txt"), "alert")


if __name__ == "__main__":
    unittest.main()

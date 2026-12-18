"""A window strategy that wins 70% or more is mailed, once at 70% and once at 75% (owner, 2026-12-15), and one that
meets the creation team's goal (a 2-to-1 bracket under the stop ceiling, the one-shot shape kept, 43% won) once more."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import opening_alert

# A script with the window skeleton's names (creation_focus.has_core).
WINDOW = (
    'w1_start = input.int(930, "Window 1 start (HHMM, New York)", minval=0, maxval=2359, step=5)\n'
    'w1_minutes = input.int(60, "Window 1 length (minutes)", minval=5, maxval=720, step=15)\n'
    'w2_start = input.int(1800, "Window 2 start (HHMM, New York)", minval=0, maxval=2359, step=5)\n'
    'w2_minutes = input.int(360, "Window 2 length (minutes, 0 = no window 2)", minval=0, maxval=900, step=15)\n'
    'flat_at = input.int(1600, "Flat by (HHMM)", minval=1600, maxval=1655, step=5)\n'
    'stop_dollars = input.int(500, "Stop ($), window 1", minval=10, maxval=1000, step=10)\n'
    'w2_stop_dollars = input.int(500, "Stop ($), window 2", minval=10, maxval=1000, step=10)\n'
    'target_mult = input.float(2.0, "Target multiple", minval=2.0, maxval=3.0, step=0.5)\n'
    'strategy.entry("W1", strategy.long)\nstrategy.entry("W1R", strategy.long)\n'
)
SHAPE = {"windows": [[570, 630], [1080, 1440]], "declared": True, "max_per_day": 3, "max_per_window": 2,
         "retries_after_win": 0, "outside_window": 0, "days": 240}


def run(win, trades=40, profit=1200.0, **params):
    return {"win_rate": win, "trades": trades, "net_profit": profit, "max_drawdown": 400.0, "profit_factor": 1.8,
            "params": params or {"w1_start": 930}}


class OpeningAlertTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(opening_alert, "state_path", lambda: Path(self.tmp.name) / "opening_alerts.json"),
                        mock.patch("futuresfund.strategy.pine_text", lambda name: WINDOW if name.startswith("Window") else "x = 1\n")]
        for patch in self.patches:
            patch.start()
        self.sent = []

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.tmp.cleanup()

    def check(self, row, file="Window Test.txt", root="NQ", timeframe="5m"):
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

    def test_two_to_one_at_43_percent_won_is_the_goal(self):
        bracket = {"stop_dollars": 500, "target_mult": 2.0, "w2_stop_dollars": 500}
        row = dict(run(44.0, **bracket), shape=dict(SHAPE))
        self.assertEqual(self.check(row), "two to one")
        self.assertIn("2.0 to 1 with 44% won", self.sent[-1])
        self.assertIn("Window strategy:", self.sent[-1])
        self.assertIsNone(self.check(row))                                            # once
        self.assertIsNone(self.check(run(42.0, **bracket), timeframe="1h"))           # under GOAL_WIN
        self.assertIsNone(self.check(run(52.0, stop_dollars=500, target_mult=1.5), timeframe="1h"))
        # An older script's dollar pair counts the same way.
        self.assertEqual(self.check(run(52.0, stop_dollars=500, tp_dollars=1000), timeframe="15m"), "two to one")
        self.assertIsNone(self.check(run(52.0, stop_dollars=500, tp_dollars=900), timeframe="2m"))

    def test_a_stop_above_the_ceiling_or_a_broken_shape_is_not_the_goal(self):
        self.assertIsNone(self.check(run(52.0, stop_dollars=1500, target_mult=2.0)))
        self.assertIsNone(self.check(run(52.0, stop_dollars=500, w2_stop_dollars=1200, target_mult=2.0), timeframe="15m"))
        # A micro chart's ceiling is a tenth.
        self.assertIsNone(self.check(run(52.0, stop_dollars=150, target_mult=2.0), root="MNQ"))
        self.assertEqual(self.check(run(52.0, stop_dollars=100, target_mult=2.0), root="MNQ", timeframe="1h"), "two to one")
        for broken in ({"max_per_window": 3}, {"max_per_day": 4}, {"retries_after_win": 1}, {"outside_window": 2},
                       {"windows": [[570, 630], [700, 760], [1080, 1440]]}):
            with self.subTest(broken=broken):
                row = dict(run(52.0, stop_dollars=500, target_mult=2.0), shape={**SHAPE, **broken})
                self.assertIsNone(self.check(row, timeframe="3m"))
        # The 70% alert does not read the shape.
        row = dict(run(71.0, stop_dollars=500, target_mult=2.0), shape={**SHAPE, "max_per_day": 5})
        self.assertEqual(self.check(row, timeframe="4m"), "alert")

    def test_the_owners_own_scripts_count_by_name(self):
        self.assertEqual(self.check(run(72.0), file="Final NQ Open ROC + Band Re-entry Any Chart.txt"), "alert")
        self.assertEqual(self.check(run(72.0), file="Final NQ Open + Evening Pull 2 to 1 Combined.txt"), "alert")
        # The learningStrategies copy the engines run, under the name learn.py passes (path.name), with no window inputs.
        self.assertEqual(self.check(run(72.0), file="Broad market NQ Open + Evening Pull 2 to 1.txt"), "alert")
        self.assertEqual(self.check(run(72.0), file="Broad market NQ Open + Evening Pull 2 to 1.txt", timeframe="15m"), "alert")
        # The same scripts under strategy_picks' chart suffix count by their stem.
        self.assertEqual(self.check(run(72.0), file="Broad market NQ Open + Evening Pull 2 to 1 Combined 5m.pine"), "alert")
        self.assertEqual(self.check(run(72.0), file="Final NQ Open + Evening Pull 2 to 1 Combined 5m.pine"), "alert")
        self.assertIsNone(self.check(run(72.0), file="Broad Delta Breakout 5m.pine"))


if __name__ == "__main__":
    unittest.main()

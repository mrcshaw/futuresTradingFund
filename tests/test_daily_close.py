"""The desk is flat from 16:00 to 18:00 New York, whatever session a script sets for itself (owner, 2026-11-12)."""

from __future__ import annotations

import shutil
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from futuresfund.strategy_team import DAILY_CLOSE_MARKER, add_daily_close, prepare_backtest

LATE = '''//@version=5
strategy("Late", overlay=true, process_orders_on_close=true, commission_value=0, slippage=0)
h = hour(time, "America/New_York")
in_session = h >= 16 or h < 4
if in_session and strategy.position_size == 0
    strategy.entry("Long", strategy.long)
if h == 18 and minute(time, "America/New_York") == 30
    strategy.close_all(comment="script exit")
'''


class DailyCloseTextTests(unittest.TestCase):
    def test_it_is_added_once_after_everything_else(self):
        once = add_daily_close(LATE)
        self.assertTrue(once.startswith(LATE.rstrip()))
        self.assertEqual(add_daily_close(once), once)
        self.assertEqual(once.count(DAILY_CLOSE_MARKER), 1)
        self.assertIn('strategy.close_all(comment="Desk close 16:00", immediately=true)', once)

    def test_a_script_with_no_orders_is_left_alone(self):
        study = '//@version=5\nindicator("A")\nplot(close)\n'
        self.assertEqual(add_daily_close(study), study)

    def test_every_run_copy_has_it(self):
        self.assertIn(DAILY_CLOSE_MARKER, prepare_backtest(LATE, "ES"))


@unittest.skipUnless(shutil.which("node"), "PineTS needs node")
class DailyCloseRunTests(unittest.TestCase):
    def test_a_session_past_16_does_not_hold_a_trade_through_the_close(self):
        from futuresfund.backtrader_engine import Bar
        from futuresfund.pinets_engine import run_pinets

        ny = ZoneInfo("America/New_York")
        times = [(15, 0), (15, 15), (15, 30), (15, 45), (16, 0), (16, 15), (16, 30), (16, 45), (18, 0), (18, 15), (18, 30), (18, 45)]
        rows = [Bar(int(datetime(2026, 11, 12, hour, minute, tzinfo=ny).timestamp()), 100, 100.5, 99.5, 100 + index * 0.25, 10)
                for index, (hour, minute) in enumerate(times)]
        written = run_pinets(LATE, rows, "15m", "ES")
        self.assertEqual([(t["entry_time"], t["exit_time"]) for t in written], [("2026-11-12 16:00", "2026-11-12 18:30")])
        closed = run_pinets(add_daily_close(LATE), rows, "15m", "ES")
        # No entry from 16:00 to 18:00; the first trade opens when the market opens again.
        self.assertEqual([t["entry_time"] for t in closed], ["2026-11-12 18:00"])


if __name__ == "__main__":
    unittest.main()

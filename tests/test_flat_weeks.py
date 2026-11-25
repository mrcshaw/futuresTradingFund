"""A week with no trades is flat, not a losing week (owner, 2026-11-12): at most 45 percent of weeks may lose."""

from __future__ import annotations

import unittest

from futuresfund import objective


def weekly(up_share, down_share=None, weeks=52):
    found = {"weeks": weeks, "weeks_up": round(up_share * weeks / 100), "up_share": up_share, "worst_week": -900.0, "top_share": 40.0}
    if down_share is not None:
        found.update({"weeks_down": round(down_share * weeks / 100), "down_share": down_share})
    return {"weekly": found}


class FlatWeekTests(unittest.TestCase):
    def test_a_strategy_that_sits_out_weeks_is_not_failed_for_them(self):
        # 46 percent of weeks up, 20 percent down, the rest without a trade: 80 percent did not lose.
        self.assertNotIn("weeks_up", objective.weekly_misses(weekly(46.0, 20.0)))

    def test_too_many_losing_weeks_still_fail(self):
        self.assertIn("weeks_up", objective.weekly_misses(weekly(50.0, 46.0)))
        self.assertEqual(objective.weekly_misses(weekly(50.0, 46.0))["weeks_up"], 54.0)

    def test_the_steady_flag_keeps_the_same_45_percent_limit(self):
        # The steady track is gone (owner, 2026-11-12): steady=True is accepted and judged by the one 45 percent rule.
        self.assertNotIn("weeks_up", objective.weekly_misses(weekly(45.0, 41.0), steady=True))
        self.assertNotIn("weeks_up", objective.weekly_misses(weekly(45.0, 45.0), steady=True))
        self.assertIn("weeks_up", objective.weekly_misses(weekly(45.0, 46.0), steady=True))
        self.assertEqual(objective.weekly_misses(weekly(45.0, 46.0), steady=True), objective.weekly_misses(weekly(45.0, 46.0)))

    def test_a_result_kept_before_losing_weeks_were_counted_uses_its_winning_weeks(self):
        self.assertIn("weeks_up", objective.weekly_misses(weekly(48.0)))
        self.assertNotIn("weeks_up", objective.weekly_misses(weekly(56.0)))

    def test_weekly_results_count_losing_weeks_only(self):
        from datetime import datetime, timedelta, timezone

        start = datetime(2026, 1, 5, 15, tzinfo=timezone.utc)
        epochs = [int((start + timedelta(days=d)).timestamp()) for d in range(0, 70) if (start + timedelta(days=d)).weekday() < 5]
        exit_day = lambda d: (start + timedelta(days=d)).strftime("%Y-%m-%d %H:%M")
        trades = [{"pnl": 500.0, "exit_time": exit_day(0)}, {"pnl": -300.0, "exit_time": exit_day(7)}]
        found = objective.weekly_results(trades, epochs)
        self.assertEqual(found["weeks_up"], 1)
        self.assertEqual(found["weeks_down"], 1)
        self.assertLess(found["down_share"], 50.0)
        self.assertGreater(objective.not_losing_share(found), 80.0)
        self.assertGreaterEqual(objective.weekly_rank_key({"weekly": found}), 80.0)


if __name__ == "__main__":
    unittest.main()

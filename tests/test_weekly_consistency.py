"""Consistency: a year is filed only when at least 60 percent of the months it covers made money (owner, 2026-11-13;
2026-11-12 it was every month, replacing the rule that no more than 45 percent of its weeks lost money). The weeks,
the best weeks' share and the worst week are recorded and are not rules; the search orders results by profit."""

import unittest
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import objective

NY = ZoneInfo("America/New_York")


def _sessions(count):
    """Bar times at 10:00 New York on count weekdays from Monday 2026-01-05."""
    day = datetime(2026, 1, 5, 10, 0, tzinfo=NY)
    stamps = []
    while len(stamps) < count:
        if day.weekday() < 5:
            stamps.append(int(day.timestamp()))
        day += timedelta(days=1)
    return stamps


def _trade(epoch, pnl):
    when = datetime.fromtimestamp(epoch, NY).strftime("%Y-%m-%d %H:%M")
    return {"entry_time": when, "exit_time": when, "pnl": pnl}


def _year(weekly_pnls):
    """One trade on the first session of each week."""
    epochs = _sessions(5 * len(weekly_pnls))
    trades = [_trade(epochs[5 * week], pnl) for week, pnl in enumerate(weekly_pnls) if pnl]
    return trades, epochs


def _row(weekly, **extra):
    row = {"net_profit": 30000.0, "max_drawdown": 3000.0, "trades": 200, "win_rate": 55.0, "profit_factor": 1.5, "biggest_loser": -500.0, "biggest_winner": 900.0, "days": 260}
    row.update(extra)
    row["weekly"] = weekly
    return row


class WeeklyResultsTests(unittest.TestCase):
    def test_weeks_are_five_sessions_and_a_week_without_trades_is_not_up(self):
        trades, epochs = _year([500, -200, 0, 300])
        weekly = objective.weekly_results(trades, epochs)
        self.assertEqual(weekly["weeks"], 4)
        self.assertEqual(weekly["weeks_up"], 2)
        self.assertEqual(weekly["up_share"], 50.0)
        self.assertEqual(weekly["worst_week"], -200.0)
        self.assertEqual(weekly["best_week"], 500.0)
        self.assertEqual(weekly["median_week"], 150.0)
        self.assertEqual(weekly["top_share"], round(100 * 800 / 600, 1))
        # The four weeks are 20 sessions of January: one month, its profit the sum of the weeks.
        self.assertEqual(weekly["by_month"], {"2026-01": 600.0})

    def test_a_trade_after_6pm_counts_on_the_next_session(self):
        epochs = _sessions(10)
        sunday = (datetime.fromtimestamp(epochs[5], NY) - timedelta(days=1)).replace(hour=18, minute=30)
        weekly = objective.weekly_results([{"exit_time": sunday.strftime("%Y-%m-%d %H:%M"), "pnl": 100.0}], epochs)
        # Sunday 18:30 is the next trading day: Monday of the second week.
        self.assertEqual(weekly["weeks_up"], 1)
        self.assertEqual(weekly["best_week"], 100.0)

    def test_a_partial_last_week_is_left_out(self):
        epochs = _sessions(12)
        weekly = objective.weekly_results([_trade(epochs[11], 900.0)], epochs)
        self.assertEqual(weekly["weeks"], 2)
        self.assertEqual(weekly["weeks_up"], 0)

    def test_no_profit_means_no_share_for_the_best_weeks(self):
        trades, epochs = _year([-100, -100])
        self.assertIsNone(objective.weekly_results(trades, epochs)["top_share"])


class WeeklyFilingTests(unittest.TestCase):
    def setUp(self):
        self.limits = {"use_drawdown": False, "use_trades": False, "use_profit": False, "use_factor": False, "use_win_rate": False}

    def _misses(self, row):
        return objective.acceptance_misses(row, limits=self.limits)

    def test_a_steady_year_files(self):
        weekly = {"weeks": 51, "weeks_up": 34, "up_share": 66.7, "worst_week": -1500.0, "median_week": 600.0, "top_share": 40.0}
        missed = self._misses(_row(weekly))
        for name in ("weeks_up", "best_weeks", "worst_week"):
            self.assertNotIn(name, missed)

    def test_the_losing_months_are_checked_and_named_and_the_dropped_rules_are_not(self):
        months = {f"2026-{month:02d}": 2500.0 for month in range(1, 13)}
        months.update({"2026-02": -400.0, "2026-03": -100.0, "2026-05": -50.0, "2026-07": 0.0, "2026-09": -20.0})
        weekly = {"weeks": 51, "weeks_up": 25, "up_share": 49.0, "worst_week": -3100.0, "median_week": -10.0, "top_share": 82.5,
                  "by_month": months}
        row = _row(weekly)
        missed = self._misses(row)
        # A flat month made no money, so it counts with the losing ones: 7 of 12 made money, 58.3 percent.
        self.assertEqual(missed.get("months_up"), 58.3)
        # The weekly share, the best five weeks' share and the worst week are no longer rules.
        self.assertNotIn("weeks_up", missed)
        self.assertNotIn("best_weeks", missed)
        self.assertNotIn("worst_week", missed)
        lines = objective._weekly_lines(missed, row)
        self.assertEqual(len(lines), 1)
        self.assertIn("makes money in at least 60 percent of its months", lines[0])
        self.assertIn("lost money in 5 of 12 months (2026-02, 2026-03, 2026-05, 2026-07, 2026-09)", lines[0])
        with mock.patch("futuresfund.book.strategy_acceptance", return_value=self.limits):
            self.assertEqual(objective.acceptance_summary(row), "months that made money")
        # Every month up files, and a result measured before months were recorded passes.
        self.assertNotIn("months_up", self._misses(_row({**weekly, "by_month": {key: 100.0 for key in months}})))
        self.assertNotIn("months_up", self._misses(_row({key: value for key, value in weekly.items() if key != "by_month"})))

    def test_eight_of_twelve_months_up_files_and_seven_does_not(self):
        base = {"weeks": 51, "weeks_up": 30, "up_share": 58.8, "worst_week": -1500.0, "median_week": 200.0, "top_share": 40.0}
        eight = {f"2026-{month:02d}": (300.0 if month <= 8 else -100.0) for month in range(1, 13)}
        self.assertNotIn("months_up", self._misses(_row({**base, "by_month": eight})))
        self.assertEqual(objective.monthly_misses(_row({**base, "by_month": eight})), {})
        seven = {**eight, "2026-08": -100.0}
        self.assertEqual(objective.monthly_misses(_row({**base, "by_month": seven})), {"months_up": 58.3})
        self.assertEqual(self._misses(_row({**base, "by_month": seven})).get("months_up"), 58.3)
        # Exactly 60 percent sits on the edge and passes: 3 of 5 months.
        five = {"2026-01": 100.0, "2026-02": 100.0, "2026-03": 100.0, "2026-04": -100.0, "2026-05": -100.0}
        self.assertEqual(objective.monthly_misses(_row({**base, "by_month": five})), {})

    def test_the_rule_sits_on_the_edge(self):
        weekly = {"weeks": 51, "weeks_up": 28, "up_share": 55.0, "worst_week": -2500.0, "median_week": 100.0, "top_share": 70.0}
        self.assertFalse(objective.weekly_misses(_row(weekly)))
        self.assertEqual(objective.weekly_misses(_row({**weekly, "up_share": 54.9})), {"weeks_up": 54.9})

    def test_a_short_run_and_an_old_result_are_not_judged_on_weeks(self):
        short = {"weeks": 6, "weeks_up": 1, "up_share": 16.7, "worst_week": -4000.0, "median_week": -100.0, "top_share": None}
        self.assertFalse(objective.weekly_misses(_row(short)))
        self.assertFalse(objective.weekly_misses(_row(None)))

    def test_a_stage_is_not_held_to_the_weekly_rules(self):
        weekly = {"weeks": 51, "weeks_up": 10, "up_share": 19.6, "worst_week": -4000.0, "median_week": -100.0, "top_share": 99.0}
        missed = objective.acceptance_misses(_row({**weekly, "by_month": {"2026-01": -900.0}}), days=90, limits=self.limits)
        self.assertNotIn("weeks_up", missed)
        self.assertNotIn("months_up", missed)

    def test_the_acceptance_line_names_the_monthly_rule(self):
        text = objective.weekly_rule_text()
        self.assertIn("On the year, at least 60 percent of the months must make money.", text)
        self.assertNotIn("45 percent", text)
        self.assertNotIn("best 5 weeks", text)
        self.assertNotIn("$2,500", text)


class WeeklyRankTests(unittest.TestCase):
    def test_the_weeks_and_the_win_rate_do_not_order_the_search(self):
        steady = _row({"weeks": 51, "weeks_up": 36, "up_share": 70.6, "worst_week": -900.0, "median_week": 500.0, "top_share": 35.0}, win_rate=50.0)
        lumpy = _row({"weeks": 51, "weeks_up": 26, "up_share": 51.0, "worst_week": -900.0, "median_week": 0.0, "top_share": 80.0}, win_rate=65.0)
        with mock.patch("futuresfund.book.strategy_acceptance", return_value={}):
            # The search order is the profit: the same profit ranks the same, whatever the weeks and the win rate.
            self.assertEqual(objective.research_rank(steady), objective.research_rank(lumpy))
            self.assertGreater(objective.research_rank({**lumpy, "net_profit": 31000.0}), objective.research_rank(steady))

    def test_weeks_compare_in_five_point_steps_so_the_win_rate_still_decides_close_calls(self):
        self.assertEqual(objective.weekly_rank_key(_row({"weeks": 51, "up_share": 61.0})), 60.0)
        self.assertEqual(objective.weekly_rank_key(_row({"weeks": 51, "up_share": 64.9})), 60.0)
        self.assertEqual(objective.weekly_rank_key(_row({"weeks": 51, "up_share": 65.0})), 65.0)

    def test_a_run_under_four_weeks_or_without_weeks_ranks_on_the_win_rate(self):
        self.assertEqual(objective.weekly_rank_key(_row({"weeks": 2, "up_share": 100.0})), -1.0)
        self.assertEqual(objective.weekly_rank_key(_row(None)), -1.0)


class EngineWeeklyTests(unittest.TestCase):
    def test_a_backtest_records_its_weeks(self):
        import math
        import tempfile
        from pathlib import Path

        from futuresfund import book
        from futuresfund.backtrader_engine import Bar, execute_script

        # An empty book in a temp folder, so the desk's saved boxes are not read when the run is sized.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(book, "BOOK_PATH", Path(folder.name) / "book.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        start =int(datetime(2026, 1, 5, 9, 30, tzinfo=NY).timestamp())
        rows = []
        for k in range(600):
            price = 5000 + math.sin(k / 5) * 8
            rows.append({"t": start + k * 900, "o": price, "h": price + 1, "l": price - 1, "c": 5000 + math.sin(k / 4.3) * 8, "v": 10})
        source = (
            '//@version=6\nstrategy("Weekly", overlay=true, commission_value=0, slippage=0)\n'
            'if ta.crossover(close, ta.sma(close, 5))\n    strategy.entry("L", strategy.long)\n'
            'if ta.crossunder(close, ta.sma(close, 5))\n    strategy.close("L")\n'
        )
        measured = execute_script(source, rows, "15m", None, "ES", "weekly", 0, full=True)
        weekly = measured.get("weekly")
        self.assertTrue(weekly and weekly["weeks"] >= 1, measured.get("error"))
        self.assertLessEqual(weekly["weeks_up"], weekly["weeks"])


if __name__ == "__main__":
    unittest.main()

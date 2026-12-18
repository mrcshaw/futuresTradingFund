import unittest
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import session_reach
from futuresfund.research_rules import chart_root, exit_cap, hold_reward

NY = ZoneInfo("America/New_York")


def _days(ranges, start=datetime(2026, 9, 1, 9, 0, tzinfo=NY)):
    """One hourly pair of bars a day whose high-to-low is the given points."""
    rows = []
    for index, points in enumerate(ranges):
        moment = start + timedelta(days=index)
        rows.append({"t": moment.timestamp(), "h": 100.0 + points, "l": 100.0})
        rows.append({"t": (moment + timedelta(hours=1)).timestamp(), "h": 100.0, "l": 100.0})
    return rows


class MeasureTests(unittest.TestCase):
    def test_median_day_range_in_dollars_rounded_down(self):
        rows = _days([1.0] * 10 + [2.0] * 11 + [9.0] * 5)
        # 26 days, median 2 points; SI is $5,000 a point.
        self.assertEqual(session_reach.measure(rows, 5000.0), 10000.0)
        self.assertEqual(session_reach.measure(rows, 33.0), 50.0)

    def test_evening_bars_join_the_next_trading_day_and_the_close_hours_are_left_out(self):
        start = datetime(2026, 9, 1, 19, 0, tzinfo=NY)
        rows = []
        for index in range(25):
            evening = start + timedelta(days=index)
            rows.append({"t": evening.timestamp(), "h": 101.0, "l": 100.0})
            rows.append({"t": (evening + timedelta(hours=14)).timestamp(), "h": 102.0, "l": 101.0})
            # 16:00 to 18:00 is flat for the desk: a spike there does not count.
            rows.append({"t": (evening + timedelta(hours=21)).timestamp(), "h": 150.0, "l": 100.0})
        self.assertEqual(session_reach.measure(rows, 100.0), 200.0)

    def test_too_few_days_gives_no_cap(self):
        self.assertIsNone(session_reach.measure(_days([2.0] * 5), 5000.0))


class CapTests(unittest.TestCase):
    def test_the_search_never_tries_a_take_profit_past_the_session_reach(self):
        with mock.patch("futuresfund.session_reach.session_reach", return_value=7500.0), chart_root("SI"):
            # The pair rule holds first: a $1,000 stop (the cap) takes at most a $3,000 take profit, inside the reach.
            plan = hold_reward({"stop_dollars": 2000.0, "tp_dollars": 43000.0})
            self.assertEqual((plan["stop_dollars"], plan["tp_dollars"]), (1000.0, 3000.0))
            self.assertEqual(exit_cap("tp_dollars"), 3000.0)
        with mock.patch("futuresfund.session_reach.session_reach", return_value=1200.0), chart_root("SI"):
            # A pair past the reach: the multiple comes down first, 3.0 to 2.0.
            self.assertEqual(hold_reward({"stop_dollars": 500.0, "tp_dollars": 1500.0}), {"stop_dollars": 500.0, "tp_dollars": 1000.0})
            self.assertEqual(exit_cap("tp_dollars"), 1200.0)

    def test_the_stop_comes_down_when_even_two_to_one_is_past_the_reach(self):
        with mock.patch("futuresfund.session_reach.session_reach", return_value=1000.0), chart_root("YM"):
            plan = hold_reward({"stop_dollars": 1500.0, "tp_dollars": 4000.0})
        # The highest rung whose 2.0 pair the session can reach: $500 with a $1,000 take profit.
        self.assertEqual((plan["stop_dollars"], plan["tp_dollars"]), (500.0, 1000.0))
        self.assertGreater(plan["tp_dollars"], plan["stop_dollars"])

    def test_no_chart_reads_no_reach(self):
        with mock.patch("futuresfund.session_reach.session_reach", return_value=7500.0) as reach:
            plan = hold_reward({"stop_dollars": 2000.0, "tp_dollars": 43000.0})
        self.assertEqual((plan["stop_dollars"], plan["tp_dollars"]), (1000.0, 3000.0))
        reach.assert_not_called()


if __name__ == "__main__":
    unittest.main()

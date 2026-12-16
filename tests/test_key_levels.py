"""Key 1-hour support and resistance for the desk chart: the nearest unbroken level on each side."""

import unittest
from unittest import mock

from futuresfund import chart_view
from futuresfund.key_levels import atr_series, nearest_levels, swing_levels


def bar(high, low, close=None, *, forming=False, t=None):
    close = (high + low) / 2 if close is None else close
    return {"t": t, "o": close, "h": float(high), "l": float(low), "c": float(close), "forming": forming}


def flat(count, mid=100.0, half=1.0):
    """Quiet bars two points tall: an ATR of 2."""
    return [bar(mid + half, mid - half) for _ in range(count)]


def peak(top, bottom, mid=100.0):
    """A rally to `top` and a fall to `bottom`, one bar each side of the swing high."""
    return [bar(mid + 2, mid), bar(top - 2, mid + 1), bar(top, top - 3), bar(top - 2, bottom + 2),
            bar(bottom + 3, bottom), bar(mid + 1, mid - 1)]


def trough(bottom, top, mid=100.0):
    return [bar(mid, mid - 2), bar(mid - 1, bottom + 2), bar(bottom + 3, bottom), bar(top - 2, bottom + 2),
            bar(top, top - 3), bar(mid + 1, mid - 1)]


class AtrTest(unittest.TestCase):
    def test_atr_waits_for_its_length_then_smooths(self):
        values = atr_series(flat(20), 14)
        self.assertIsNone(values[12])
        self.assertAlmostEqual(values[13], 2.0)
        self.assertAlmostEqual(values[-1], 2.0)


class SwingTest(unittest.TestCase):
    def test_a_hard_turn_is_a_key_level(self):
        bars = flat(20) + peak(110, 96) + flat(10)
        levels = swing_levels(bars)
        highs = [level for level in levels if level["kind"] == "resistance"]
        self.assertEqual([level["price"] for level in highs], [110.0])
        self.assertGreaterEqual(highs[0]["reaction"], 2.0)
        self.assertIsNone(highs[0]["broken_at"])

    def test_a_small_wiggle_is_not(self):
        bars = flat(20) + [bar(101.5, 99.5), bar(102, 100), bar(101.5, 99.5)] + flat(10)
        self.assertEqual(swing_levels(bars), [])

    def test_a_close_through_breaks_the_level(self):
        bars = flat(20) + peak(110, 96) + flat(5) + [bar(112, 108, close=111)] + flat(5, mid=111)
        high = [level for level in swing_levels(bars) if level["kind"] == "resistance" and level["price"] == 110.0]
        self.assertEqual(len(high), 1)
        self.assertIsNotNone(high[0]["broken_at"])

    def test_a_wick_through_without_a_close_does_not(self):
        bars = flat(20) + peak(110, 96) + flat(5) + [bar(111, 100, close=101)] + flat(5)
        high = [level for level in swing_levels(bars) if level["price"] == 110.0]
        self.assertEqual(len(high), 1)
        self.assertIsNone(high[0]["broken_at"])

    def test_the_forming_bar_is_left_out(self):
        bars = flat(20) + peak(110, 96) + flat(5) + [bar(112, 108, close=111, forming=True)]
        high = [level for level in swing_levels(bars) if level["price"] == 110.0]
        self.assertIsNone(high[0]["broken_at"])


class NearestTest(unittest.TestCase):
    def test_nearest_above_and_below(self):
        bars = (flat(20) + peak(120, 96) + flat(10) + peak(110, 96) + flat(10)
                + trough(80, 104) + flat(10) + trough(90, 104) + flat(10))
        found = nearest_levels(bars, 100.0)
        self.assertEqual(found["resistance"]["price"], 110.0)
        self.assertEqual(found["support"]["price"], 90.0)
        self.assertEqual(found["timeframe"], "1h")

    def test_a_broken_level_hands_over_to_the_next_one(self):
        bars = (flat(20) + peak(120, 96) + flat(10) + peak(110, 96) + flat(10)
                + [bar(113, 109, close=112)] + flat(10, mid=114))
        found = nearest_levels(bars, 114.0)
        self.assertEqual(found["resistance"]["price"], 120.0)

    def test_broken_support_hands_over_to_the_next_one(self):
        bars = (flat(20) + trough(80, 104) + flat(10) + trough(90, 104) + flat(10)
                + [bar(91, 87, close=88)] + flat(10, mid=86))
        found = nearest_levels(bars, 86.0)
        self.assertEqual(found["support"]["price"], 80.0)

    def test_the_chart_price_picks_the_side(self):
        """A 5-minute close above resistance before the hour closes moves the line to the next level up."""
        bars = flat(20) + peak(120, 96) + flat(10) + peak(110, 96) + flat(10)
        self.assertEqual(nearest_levels(bars, 100.0)["resistance"]["price"], 110.0)
        found = nearest_levels(bars, 111.0)
        self.assertEqual(found["resistance"]["price"], 120.0)
        self.assertIsNone(found["support"])

    def test_no_level_on_a_side_is_none(self):
        found = nearest_levels(flat(40), 100.0)
        self.assertIsNone(found["resistance"])
        self.assertIsNone(found["support"])

    def test_without_a_price_the_last_close_is_used(self):
        bars = flat(20) + peak(110, 96) + flat(10)
        self.assertEqual(nearest_levels(bars)["price"], 100.0)
        self.assertEqual(nearest_levels([])["resistance"], None)


class ChartPayloadTest(unittest.TestCase):
    def setUp(self):
        chart_view._RESEARCH.clear()
        chart_view._ARCHIVE.clear()
        chart_view._HISTORY.clear()
        chart_view._HOURLY.clear()

    def test_the_chart_carries_the_hourly_levels_on_any_timeframe(self):
        hourly = flat(20) + peak(110, 96) + flat(10) + trough(90, 104) + flat(10)
        rows = [{"t": 1793577000 + 3600 * index, "o": item["o"], "h": item["h"], "l": item["l"], "c": item["c"],
                 "v": 10.0} for index, item in enumerate(hourly)]
        five = [{"t": 1793577000 + 300 * index, "o": 100.0, "h": 101.0, "l": 99.0, "c": 100.0, "v": 1.0}
                for index in range(30)]

        def series(root, frame, include_live=True):
            return rows if frame == "1h" else five

        with mock.patch("futuresfund.research_bars.research_series", side_effect=series), \
             mock.patch("futuresfund.chart_feed.live_bars", return_value=[]), \
             mock.patch("futuresfund.chart_feed.archived_bars", return_value=[]):
            payload = chart_view.chart_payload("YM1!", "5m", 100)
        levels = payload["levels"]
        self.assertEqual(levels["resistance"]["price"], 110.0)
        self.assertEqual(levels["support"]["price"], 90.0)
        self.assertIn("et", levels["resistance"])


if __name__ == "__main__":
    unittest.main()

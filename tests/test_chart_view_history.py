"""Every instrument with a chartData folder draws on the desk chart, not only ES, gold and Nasdaq (owner, 2026-11-14)."""

import unittest
from unittest import mock

from futuresfund import chart_view


class ResearchHistoryTest(unittest.TestCase):
    def setUp(self):
        chart_view._RESEARCH.clear()
        chart_view._ARCHIVE.clear()
        chart_view._HISTORY.clear()
        chart_view._HOURLY.clear()

    def test_ym_draws_from_the_research_bars(self):
        rows = [{"t": 1793577000 + 300 * index, "o": 52000.0 + index, "h": 52010.0 + index, "l": 51990.0 + index,
                 "c": 52005.0 + index, "v": 10.0, "source": "databento"} for index in range(5)]
        chart_view._RESEARCH.clear()
        with mock.patch("futuresfund.research_bars.research_series", return_value=rows) as series, \
             mock.patch("futuresfund.chart_feed.live_bars", return_value=[]),              mock.patch("futuresfund.chart_feed.archived_bars", return_value=[]):
            payload = chart_view.chart_payload("YM1!", "5m", 100)
        series.assert_any_call("YM", "5m", include_live=False)  # the 1-hour key levels read "1h" too
        self.assertEqual(len(payload["candles"]), 5)
        self.assertEqual(payload["candles"][-1]["c"], 52009.0)
        self.assertTrue(payload["candles"][0]["t"].endswith("+00:00"))
        self.assertEqual(payload["note"], "")

    def test_no_bars_says_where_the_file_goes(self):
        chart_view._RESEARCH.clear()
        with mock.patch("futuresfund.research_bars.research_series", return_value=[]), \
             mock.patch("futuresfund.chart_feed.live_bars", return_value=[]),              mock.patch("futuresfund.chart_feed.archived_bars", return_value=[]):
            payload = chart_view.chart_payload("YM1!", "5m", 100)
        self.assertIn("chartData/ym", payload["note"])

    def test_archived_alert_candles_draw_after_the_download(self):
        """YM's alerts from Nov 3 were only in the archive: the live file keeps the newest 20,000 candles of
        every instrument together, and the other charts had pushed YM out of it."""
        rows = [{"t": 1793577000, "o": 52000.0, "h": 52010.0, "l": 51990.0, "c": 52005.0, "v": 10.0}]
        start = 1793577000 * 1000 + 3 * 86400 * 1000
        archived = [{"root": "YM", "timeframe": "1m", "epoch": start + 60000 * index,
                     "t": f"2026-11-03T13:{21 + index:02d}:00", "o": 51500.0, "h": 51510.0, "l": 51490.0,
                     "c": 51500.0 + index, "v": 5} for index in range(10)]
        live = [dict(archived[-1], c=51600.0)]
        chart_view._RESEARCH.clear()
        chart_view._ARCHIVE.clear()
        with mock.patch("futuresfund.research_bars.research_series", return_value=rows),              mock.patch("futuresfund.chart_feed.live_bars", return_value=live),              mock.patch("futuresfund.chart_feed.archived_bars", return_value=archived):
            payload = chart_view.chart_payload("YM1!", "5m", 100)
        self.assertGreater(len(payload["candles"]), 2)
        self.assertEqual(payload["candles"][0]["c"], 52005.0)
        self.assertEqual(payload["candles"][-1]["c"], 51600.0)  # the live file wins over the archive

    def test_the_last_price_comes_from_the_archive_when_the_live_file_has_none(self):
        from futuresfund import script_trades

        archived = [{"root": "YM", "timeframe": "1m", "epoch": 1794000000000, "c": 51515.0}]
        with mock.patch("futuresfund.chart_feed.live_bars", return_value=[]),              mock.patch("futuresfund.chart_feed.archived_bars", return_value=archived):
            price, stamp = script_trades.latest_price("YM")
        self.assertEqual(price, 51515.0)
        self.assertTrue(stamp.startswith("2026-11-"))


if __name__ == "__main__":
    unittest.main()

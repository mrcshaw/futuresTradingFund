"""Backtests use the TradingView export and the alert candles."""

import unittest
from unittest import mock


class HistoricalFileTests(unittest.TestCase):
    def test_the_continuous_series_rolls_the_session_after_volume_leads(self):
        from datetime import date

        from futuresfund.historical_bars import roll_calendar

        first = date(2025, 11, 24)
        switch = date(2025, 11, 25)
        later = date(2025, 11, 26)
        chosen = roll_calendar({first: "GCZ5", switch: "GCG6", later: "GCG6"})
        self.assertEqual(chosen[first], "GCZ5")
        self.assertEqual(chosen[switch], "GCZ5")
        self.assertEqual(chosen[later], "GCG6")

    def test_an_outright_symbol_names_its_product_and_a_spread_uses_the_first_leg(self):
        from futuresfund.historical_bars import expiry_key, product_of

        self.assertEqual(product_of("ESH2"), "ES")
        self.assertEqual(product_of("GCG6"), "GC")
        self.assertEqual(product_of("NQH2-NQM2"), "NQ")
        self.assertLess(expiry_key("ESH2"), expiry_key("ESM2"))

    def test_a_fixed_point_price_is_scaled_and_a_decimal_price_is_kept(self):
        from futuresfund.historical_bars import _price

        self.assertEqual(_price("4348.250000000"), 4348.25)
        self.assertEqual(_price("4348250000000"), 4348.25)


class ResearchBarTests(unittest.TestCase):
    def test_a_chart_uses_the_tradingview_export_and_not_another_feed(self):
        from futuresfund import research_bars

        export_bar = {1_700_000_000: (5000.0, 5002.0, 4998.0, 5001.25, 40.0)}

        def export(root, timeframe, width):
            if timeframe == "5m":
                return dict(export_bar)
            return {}

        with mock.patch.object(research_bars, "_historical", return_value=None), mock.patch.object(
            research_bars, "_export", side_effect=export
        ), mock.patch.object(research_bars, "_live", return_value={}):
            series = research_bars.research_series("ES", "5m")
        self.assertEqual(len(series), 1)
        self.assertEqual(series[0]["c"], 5001.25)
        self.assertEqual(series[0]["source"], "tradingview")
        self.assertFalse(hasattr(research_bars, "yahoo_bars"))

    def test_alert_candles_fill_a_bar_the_export_does_not_have(self):
        from futuresfund import research_bars

        start = 1_700_000_100
        live = {start + index * 60: (10.0, 11.0, 9.0, 10.5, 1.0) for index in range(5)}

        def export(root, timeframe, width):
            return {}

        with mock.patch.object(research_bars, "_historical", return_value=None), mock.patch.object(
            research_bars, "_export", side_effect=export
        ), mock.patch.object(research_bars, "_live", return_value=live):
            series = research_bars.research_series("ES", "5m")
        self.assertEqual(len(series), 1)
        self.assertEqual(series[0]["o"], 10.0)
        self.assertEqual(series[0]["c"], 10.5)
        self.assertEqual(series[0]["source"], "tradingview")
        self.assertEqual(series[0]["v"], 5.0)

    def test_a_tradingview_bar_replaces_the_front_month_bar(self):
        from futuresfund import research_bars

        historical = {1_700_000_000: (1.0, 2.0, 0.5, 1.5, 9.0)}
        exported = {1_700_000_000: (10.0, 11.0, 9.0, 10.5, 4.0)}

        with mock.patch.object(research_bars, "_historical", return_value=historical), mock.patch.object(
            research_bars, "_export", return_value=exported
        ):
            series = research_bars.research_series("NQ", "1m", include_live=False)
        self.assertEqual(series[0]["o"], 10.0)
        self.assertEqual(series[0]["c"], 10.5)
        self.assertEqual(series[0]["source"], "tradingview")

    def test_a_backtest_check_can_ignore_alert_candles(self):
        from futuresfund import research_bars

        start = 1_700_000_100
        live = {start + index * 60: (10.0, 11.0, 9.0, 10.5, 1.0) for index in range(5)}

        with mock.patch.object(research_bars, "_historical", return_value=None), mock.patch.object(
            research_bars, "_export", return_value={}
        ), mock.patch.object(research_bars, "_live", return_value=live):
            series = research_bars.research_series("ES", "5m", include_live=False)
        self.assertEqual(series, [])


class AlertsAfterTheDownloadTests(unittest.TestCase):
    """The Databento download stops on the day it was taken. The alert candles carry the chart on from there."""

    def setUp(self):
        from futuresfund import research_bars

        self.bars = research_bars
        research_bars._SERIES.clear()
        research_bars._LIVE_TAIL.clear()

    def tearDown(self):
        self.bars._SERIES.clear()
        self.bars._LIVE_TAIL.clear()

    def _series(self, historical, live, include_live=True):
        with mock.patch.object(self.bars, "_historical", return_value=historical), mock.patch.object(
            self.bars, "_export", return_value={}
        ), mock.patch.object(self.bars, "_live", return_value=live), mock.patch.object(
            self.bars, "_sources", return_value=()
        ):
            return self.bars.research_series("ES", "5m", include_live=include_live)

    def test_alert_candles_after_the_download_are_added(self):
        last = 1_700_000_100  # a 5-minute bar start
        historical = {last + index * 60: (1.0, 2.0, 0.5, 1.5, 9.0) for index in range(5)}
        later = last + 300 * 10
        live = {later + index * 60: (10.0, 11.0, 9.0, 10.5, 1.0) for index in range(5)}
        series = self._series(historical, live)
        self.assertEqual([bar["source"] for bar in series], ["databento", "alert"])
        self.assertEqual(series[-1]["t"], later)
        self.assertEqual(series[-1]["v"], 5.0)

    def test_an_alert_minute_inside_the_download_does_not_replace_it(self):
        last = 1_700_000_100
        historical = {last + index * 60: (1.0, 2.0, 0.5, 1.5, 9.0) for index in range(5)}
        live = {last + index * 60: (10.0, 11.0, 9.0, 10.5, 1.0) for index in range(5)}
        series = self._series(historical, live)
        self.assertEqual(len(series), 1)
        self.assertEqual(series[0]["source"], "databento")
        self.assertEqual(series[0]["o"], 1.0)

    def test_a_tradingview_check_leaves_the_alert_candles_out(self):
        last = 1_700_000_100
        historical = {last + index * 60: (1.0, 2.0, 0.5, 1.5, 9.0) for index in range(5)}
        live = {last + 3000 + index * 60: (10.0, 11.0, 9.0, 10.5, 1.0) for index in range(5)}
        series = self._series(historical, live, include_live=False)
        self.assertEqual([bar["source"] for bar in series], ["databento"])

    def test_the_bar_still_forming_is_left_out(self):
        import time

        now = int(time.time())
        forming = now - now % 300
        historical = {forming - 3000 + index * 60: (1.0, 2.0, 0.5, 1.5, 9.0) for index in range(5)}
        live = {forming: (10.0, 11.0, 9.0, 10.5, 1.0)}
        series = self._series(historical, live)
        self.assertEqual([bar["source"] for bar in series], ["databento"])


class AlertFeedHoleTests(unittest.TestCase):
    """Research stops the alert candles at a hole in the alert feed, so no backtest trade fills across it."""

    def setUp(self):
        from futuresfund import research_bars

        self.bars = research_bars
        research_bars._SERIES.clear()
        research_bars._LIVE_TAIL.clear()

    def tearDown(self):
        self.bars._SERIES.clear()
        self.bars._LIVE_TAIL.clear()

    @staticmethod
    def _at(day, hour, minute=0):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        return int(datetime(2026, 11, day, hour, minute, tzinfo=ZoneInfo("America/New_York")).timestamp())

    @staticmethod
    def _minutes(start, count, price=10.0):
        return {start + index * 60: (price, price + 1, price - 1, price, 1.0) for index in range(count)}

    def _series(self, historical, live, until_hole):
        with mock.patch.object(self.bars, "_historical", return_value=historical), mock.patch.object(
            self.bars, "_export", return_value={}
        ), mock.patch.object(self.bars, "_live", return_value=live), mock.patch.object(
            self.bars, "_sources", return_value=()
        ):
            self.bars._LIVE_TAIL.clear()
            return self.bars.research_series("ES", "5m", until_hole=until_hole)

    def test_research_stops_at_a_hole_and_live_trading_keeps_every_candle(self):
        # Tuesday: the download ends at 10:05, alerts run to 10:30, then nothing until 14:00.
        historical = self._minutes(self._at(3, 10), 5, 1.0)
        live = {**self._minutes(self._at(3, 10, 5), 25), **self._minutes(self._at(3, 14), 10, 20.0)}
        research = self._series(historical, live, until_hole=True)
        self.assertEqual(research[-1]["t"], self._at(3, 10, 25))
        self.assertEqual(len(research), 6)
        trading = self._series(historical, live, until_hole=False)
        self.assertEqual(trading[-1]["t"], self._at(3, 14, 5))

    def test_a_hole_between_the_download_and_the_first_alert_adds_no_alert_candle(self):
        historical = self._minutes(self._at(3, 10), 5, 1.0)
        live = self._minutes(self._at(3, 11), 10)  # 55 open minutes with no candle
        research = self._series(historical, live, until_hole=True)
        self.assertEqual([bar["source"] for bar in research], ["databento"])

    def test_the_daily_halt_and_the_weekend_are_not_holes(self):
        # 16:50 to 18:10 misses 20 open minutes around the 17:00 halt; Friday 16:55 to Sunday 18:05 misses 10.
        self.assertFalse(self.bars._is_hole(self._at(5, 16, 50), self._at(5, 18, 10)))
        self.assertFalse(self.bars._is_hole(self._at(6, 16, 55), self._at(8, 18, 5)))
        # 16:40 to 18:20 misses 40 open minutes, so it is a hole.
        self.assertTrue(self.bars._is_hole(self._at(5, 16, 40), self._at(5, 18, 20)))

    def test_a_closure_that_ends_at_the_session_open_is_not_a_hole(self):
        # A holiday's early close at 13:00 and the 18:00 reopen: nothing fills while the exchange is shut.
        historical = self._minutes(self._at(3, 12), 5, 1.0)
        live = {**self._minutes(self._at(3, 12, 5), 55), **self._minutes(self._at(3, 18), 10, 20.0)}
        research = self._series(historical, live, until_hole=True)
        self.assertEqual(research[-1]["t"], self._at(3, 18, 5))

    def test_a_chart_without_a_download_stops_its_alert_minutes_at_a_hole(self):
        exported = self._minutes(self._at(3, 10), 5, 1.0)
        live = {**self._minutes(self._at(3, 10, 5), 10), **self._minutes(self._at(3, 14), 10, 20.0)}

        def export(root, timeframe, width):
            return dict(exported) if timeframe == "1m" else {}

        with mock.patch.object(self.bars, "_historical", return_value=None), mock.patch.object(
            self.bars, "_export", side_effect=export
        ), mock.patch.object(self.bars, "_live", return_value=live), mock.patch.object(
            self.bars, "_sources", return_value=()
        ):
            research = self.bars.research_series("M2K", "5m", until_hole=True)
            trading = self.bars.research_series("M2K", "5m")
        self.assertEqual([bar["t"] for bar in research], [self._at(3, 10), self._at(3, 10, 5), self._at(3, 10, 10)])
        self.assertEqual(trading[-1]["t"], self._at(3, 14, 5))

    def test_a_study_loads_its_bars_up_to_the_first_hole(self):
        from futuresfund import learn

        calls = []
        with mock.patch("futuresfund.research_bars.research_series", lambda root, name, **kwargs: calls.append(kwargs) or []):
            learn._load_frames("ES", timeframes=("5m",))
        self.assertEqual(calls, [{"include_live": learn.USE_ALERT_BARS, "until_hole": True}])


class HourFromFifteenMinuteExportTests(unittest.TestCase):
    """The 1-hour chart (owner, 2026-11-15) has no TradingView export, so its hours come from the 15-minute export."""

    def test_an_hour_is_its_four_quarter_hours_and_a_partial_hour_is_left_to_the_download(self):
        from futuresfund import research_bars

        hour = 1_793_000_000 - 1_793_000_000 % 3600
        quarters = {
            hour: (10.0, 12.0, 9.0, 11.0, 5.0),
            hour + 900: (11.0, 15.0, 10.5, 14.0, 6.0),
            hour + 1800: (14.0, 14.5, 8.0, 9.0, 7.0),
            hour + 2700: (9.0, 10.0, 8.5, 9.5, 8.0),
            hour + 3600: (9.5, 9.75, 9.25, 9.5, 1.0),   # the next hour has only one quarter
        }

        def export(root, timeframe, width):
            return dict(quarters) if timeframe == "15m" else {}

        with mock.patch.object(research_bars, "_export", export):
            folded = research_bars._export_or_folded("ES", "1h", 3600)
            self.assertEqual(folded, {hour: (10.0, 15.0, 8.0, 9.5, 26.0)})
            # A chart with an export of its own keeps it, and the 15-minute chart is not folded.
            self.assertEqual(research_bars._export_or_folded("ES", "15m", 900), quarters)

    def test_the_hour_series_is_rebuilt_when_a_15_minute_export_changes(self):
        from pathlib import Path

        from futuresfund import research_bars

        export = Path(research_bars.__file__)
        with mock.patch("futuresfund.charts.chart_exports", return_value={"15m": [export]}),                 mock.patch("futuresfund.historical_bars.outright_files", return_value=[]),                 mock.patch("futuresfund.historical_bars.cache_path", return_value=Path("missing.dbn")):
            # The 15-minute export is in the 1-hour series' stamp, so a new export rebuilds the hours.
            self.assertEqual([item[0] for item in research_bars._sources("ES", "1h")], [str(export)])
            self.assertEqual([item[0] for item in research_bars._sources("ES", "5m")], [])

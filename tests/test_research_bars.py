"""Backtests use the TradingView export and the alert candles."""

import unittest
from contextlib import contextmanager
from unittest import mock


def _ny(year, month, day, hour, minute=0):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return int(datetime(year, month, day, hour, minute, tzinfo=ZoneInfo("America/New_York")).timestamp())


@contextmanager
def _own_bars(bars, historical, live, export=None):
    """A synthetic chart in place of every store research_bars reads: the download, the exports, the alert minutes and
    the Yahoo fill (chartData/<root>/yahoo_5m.json exists in the main checkout and would otherwise fold into the series)."""
    with mock.patch.object(bars, "_historical", return_value=historical), mock.patch.object(
        bars, "_export", side_effect=export if export is not None else (lambda root, timeframe, width: {})
    ), mock.patch.object(bars, "_live", return_value=live), mock.patch.object(
        bars, "_sources", return_value=()
    ), mock.patch.object(
        bars, "_with_yahoo", side_effect=lambda root, width, rows, after=None, before=None: rows
    ), mock.patch.object(bars, "_yahoo_minutes", side_effect=lambda root, after, before: set()):
        yield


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


class QuarantineTests(unittest.TestCase):
    """Research never sees a bar older than RESEARCH_DAYS before the newest bar (owner, 2026-12-17); full_series is the uncut read."""

    DAY = 86400

    def setUp(self):
        from futuresfund import research_bars

        self.bars = research_bars
        research_bars._SERIES.clear()
        research_bars._LIVE_TAIL.clear()

    def tearDown(self):
        self.bars._SERIES.clear()
        self.bars._LIVE_TAIL.clear()

    @staticmethod
    def _at(year, month, day, hour, minute=0):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        return int(datetime(year, month, day, hour, minute, tzinfo=ZoneInfo("America/New_York")).timestamp())

    def _daily(self, newest, days):
        """One traded minute a day at the same hour for `days` days ending at newest: one 5-minute bar a day."""
        return {newest - index * self.DAY: (1.0, 2.0, 0.5, 1.5, 9.0) for index in range(days)}

    def _read(self, reader, historical, live, **kwargs):
        with _own_bars(self.bars, historical, live):
            return reader("ES", "5m", **kwargs)

    def test_research_drops_bars_older_than_a_year_and_keeps_the_alert_tail(self):
        newest = self._at(2026, 12, 17, 10)
        historical = self._daily(newest, 700)
        live = {newest + 1500 + index * 60: (10.0, 11.0, 9.0, 10.5, 1.0) for index in range(5)}
        research = self._read(self.bars.research_series, historical, live)
        full = self._read(self.bars.full_series, historical, live)
        self.assertEqual(len(full), 701)
        self.assertEqual(full[0]["t"], newest - 699 * self.DAY)
        self.assertEqual(research[-1], full[-1])
        self.assertEqual(research[-1]["source"], "alert")
        cut = research[-1]["t"] - self.bars.RESEARCH_DAYS * self.DAY
        self.assertTrue(all(bar["t"] >= cut for bar in research))
        self.assertEqual(research[0]["t"], min(bar["t"] for bar in full if bar["t"] >= cut))
        self.assertEqual(len(research), 366)
        self.assertEqual(research, full[-366:])

    def test_the_cut_is_counted_from_the_newest_bar_so_a_stalled_feed_keeps_a_full_year(self):
        newest = self._at(2025, 6, 2, 10)   # the download stopped long ago and no alert candle followed
        research = self._read(self.bars.research_series, self._daily(newest, 700), {})
        self.assertEqual(research[-1]["t"], newest)
        self.assertEqual(research[0]["t"], newest - self.bars.RESEARCH_DAYS * self.DAY)
        self.assertEqual(len(research), self.bars.RESEARCH_DAYS + 1)

    def test_a_chart_shorter_than_a_year_is_returned_whole_and_an_empty_chart_stays_empty(self):
        newest = self._at(2026, 12, 17, 10)
        research = self._read(self.bars.research_series, self._daily(newest, 100), {})
        full = self._read(self.bars.full_series, self._daily(newest, 100), {})
        self.assertEqual(research, full)
        self.assertEqual(len(research), 100)
        self.bars._SERIES.clear()   # the cache holds the chart above; the empty chart is read afresh
        self.assertEqual(self._read(self.bars.research_series, None, {}), [])
        self.assertIsNone(self._read(self.bars.quarantine_cut, None, {}))
        self.assertEqual(self._read(self.bars.full_periods, None, {}), [])

    def test_the_cache_keeps_the_whole_series_so_both_reads_share_it(self):
        newest = self._at(2026, 12, 17, 10)
        research = self._read(self.bars.research_series, self._daily(newest, 700), {}, include_live=False)
        self.assertEqual(len(research), 366)
        self.assertEqual(len(self.bars._SERIES[("ES", "5m")][1]), 700)
        # The second read comes from the cache: the file reader is not asked again, and the whole series is there.
        with mock.patch.object(self.bars, "_historical", side_effect=AssertionError("the cache should serve this")), mock.patch.object(
            self.bars, "_sources", return_value=()
        ):
            full = self.bars.full_series("ES", "5m", include_live=False)
            again = self.bars.research_series("ES", "5m", include_live=False)
        self.assertEqual(len(full), 700)
        self.assertEqual(again, research)

    def test_the_cut_and_the_three_periods_follow_the_newest_bar(self):
        newest = self._at(2026, 12, 17, 10)
        historical = self._daily(newest, 1200)
        live = {newest + 1500 + index * 60: (10.0, 11.0, 9.0, 10.5, 1.0) for index in range(5)}
        tail = newest + 1500
        cut = self._read(self.bars.quarantine_cut, historical, live)
        self.assertEqual(cut, tail - self.bars.RESEARCH_DAYS * self.DAY)
        periods = self._read(self.bars.full_periods, historical, live)
        year = 365 * self.DAY
        self.assertEqual(periods, [
            ("the year before", cut - year, cut),
            ("two years before", cut - 2 * year, cut - year),
            ("the older years", newest - 1199 * self.DAY, cut - 2 * year),
        ])
        # A series already in hand is measured without reading the chart again.
        rows = [{"t": cut - 3 * year}, {"t": tail}]
        self.assertEqual(self.bars.quarantine_cut("ES", "5m", rows=rows), cut)
        self.assertEqual(self.bars.full_periods("ES", "5m", rows=rows)[2], ("the older years", cut - 3 * year, cut - 2 * year))
        # A chart younger than two years before the cut has an empty older-years period, never an inverted one.
        young = [{"t": cut - year - self.DAY}, {"t": tail}]
        self.assertEqual(self.bars.full_periods("ES", "5m", rows=young)[2], ("the older years", cut - 2 * year, cut - 2 * year))

    def test_the_cut_is_the_same_on_a_chart_without_a_download(self):
        newest = self._at(2026, 12, 17, 10)
        exported = {newest - index * self.DAY: (1.0, 2.0, 0.5, 1.5, 9.0) for index in range(500)}

        def export(root, timeframe, width):
            return dict(exported) if timeframe == "5m" else {}

        with _own_bars(self.bars, None, {}, export=export):
            research = self.bars.research_series("M2K", "5m")
            full = self.bars.full_series("M2K", "5m")
        self.assertEqual(len(full), 500)
        self.assertEqual(len(research), 366)
        self.assertEqual(research[0]["t"], newest - self.bars.RESEARCH_DAYS * self.DAY)


class DaySessionHoleTests(unittest.TestCase):
    """day_session_holes counts the weekday day sessions with no bar, telling a holiday closure from a data hole."""

    @staticmethod
    def _at(year, month, day, hour, minute=0):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        return int(datetime(year, month, day, hour, minute, tzinfo=ZoneInfo("America/New_York")).timestamp())

    def _globex(self, start, weeks=2, skip=lambda epoch: False):
        """5-minute bars on CME Globex hours from a Sunday 18:00, leaving out the stretch `skip` names."""
        from futuresfund import research_bars

        out = []
        epoch = self._at(*start, 18)
        end = epoch + weeks * 7 * 86400
        while epoch < end:
            if research_bars._market_open(epoch) and not skip(epoch):
                out.append({"t": epoch, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 1.0})
            epoch += 300
        return out

    def test_a_continuous_chart_has_no_hole_and_a_partial_day_is_not_a_missing_session(self):
        from futuresfund.research_bars import day_session_holes

        self.assertEqual(day_session_holes(self._globex((2026, 11, 1)), "NQ"), 0)
        partial = lambda epoch: self._at(2026, 11, 4, 10) <= epoch < self._at(2026, 11, 4, 14)  # noqa: E731
        self.assertEqual(day_session_holes(self._globex((2026, 11, 1), skip=partial), "NQ"), 0)
        self.assertEqual(day_session_holes([], "NQ"), 0)

    def test_one_missing_weekday_whose_gap_ends_at_the_reopen_is_a_closure_and_otherwise_a_hole(self):
        from futuresfund.research_bars import day_session_holes

        # Wednesday missing, bars back at 18:00 Wednesday: Christmas, New Year's Day.
        closure = lambda epoch: self._at(2026, 11, 3, 17) <= epoch < self._at(2026, 11, 4, 18)  # noqa: E731
        self.assertEqual(day_session_holes(self._globex((2026, 11, 1), skip=closure), "NQ"), 0)
        # Friday missing, bars back Sunday 18:00: Good Friday.
        friday = lambda epoch: self._at(2026, 11, 5, 17) <= epoch < self._at(2026, 11, 8, 18)  # noqa: E731
        self.assertEqual(day_session_holes(self._globex((2026, 11, 1), skip=friday), "NQ"), 0)
        # Wednesday missing and the feed back at 18:05: a hole.
        hole = lambda epoch: self._at(2026, 11, 3, 17) <= epoch < self._at(2026, 11, 4, 18, 5)  # noqa: E731
        self.assertEqual(day_session_holes(self._globex((2026, 11, 1), skip=hole), "NQ"), 1)

    def test_two_or_more_missing_weekdays_are_a_hole_whatever_ends_them(self):
        from futuresfund.research_bars import day_session_holes

        two = lambda epoch: self._at(2026, 11, 3, 17) <= epoch < self._at(2026, 11, 5, 18)  # noqa: E731
        self.assertEqual(day_session_holes(self._globex((2026, 11, 1), skip=two), "NQ"), 2)
        # The NQ hole of 2026-10-23 to 2026-11-10: 13 day sessions, the feed back at the 18:00 open.
        long = lambda epoch: self._at(2026, 10, 22, 17) <= epoch < self._at(2026, 11, 10, 18)  # noqa: E731
        self.assertEqual(day_session_holes(self._globex((2026, 10, 18), weeks=5, skip=long), "NQ"), 13)

    def test_engine_bars_and_plain_epochs_count_the_same_and_a_day_session_market_uses_its_own_hours(self):
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo

        from futuresfund.research_bars import day_session_holes

        class Bar:
            def __init__(self, epoch):
                self.epoch = epoch

        hole = lambda epoch: self._at(2026, 11, 3, 17) <= epoch < self._at(2026, 11, 4, 18, 5)  # noqa: E731
        rows = self._globex((2026, 11, 1), skip=hole)
        self.assertEqual(day_session_holes([Bar(row["t"]) for row in rows], "NQ"), 1)
        self.assertEqual(day_session_holes([row["t"] for row in reversed(rows)], "NQ"), 1)

        def cattle(skip=()):
            # Live cattle trades 09:30 to 14:05 New York on weekdays only.
            out = []
            for offset in range(14):
                day = datetime(2026, 11, 2, tzinfo=ZoneInfo("America/New_York")) + timedelta(days=offset)
                if day.weekday() >= 5 or day.day in skip:
                    continue
                epoch = self._at(day.year, day.month, day.day, 9, 30)
                while epoch < self._at(day.year, day.month, day.day, 14, 5):
                    out.append({"t": epoch})
                    epoch += 300
            return out

        self.assertEqual(day_session_holes(cattle(), "LE"), 0)
        self.assertEqual(day_session_holes(cattle(skip=(4,)), "LE"), 0)       # one day shut, back at its 09:30 open
        self.assertEqual(day_session_holes(cattle(skip=(4, 5)), "LE"), 2)


class ExemptCallerTests(unittest.TestCase):
    """The four readers outside research take the uncut chart; the request.security lead stays on the cut one."""

    def test_live_trading_reads_the_uncut_chart(self):
        from futuresfund import live_trading

        rows = [{"t": 1000 + 300 * index, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 1.0, "source": "databento"} for index in range(3)]
        live_trading._charts.clear()
        with mock.patch("futuresfund.research_bars.full_series", return_value=rows) as full, \
             mock.patch("futuresfund.research_bars.research_series", side_effect=AssertionError("the trader must not take the cut series")), \
             mock.patch("futuresfund.research_bars._live", return_value={}):
            series = live_trading._execution_series("ES", "5m")
        full.assert_called_once_with("ES", "5m")
        self.assertEqual([row["t"] for row in series], [1000, 1300, 1600])

    def test_the_chart_page_reads_the_uncut_chart(self):
        from futuresfund import chart_view

        rows = [{"t": 1793577000 + 300 * index, "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5, "v": 1.0, "source": "databento"} for index in range(4)]
        chart_view._RESEARCH.clear()
        try:
            with mock.patch("futuresfund.research_bars.full_series", return_value=rows) as full, \
                 mock.patch("futuresfund.research_bars.research_series", side_effect=AssertionError("the page must not take the cut series")):
                candles = chart_view._research_history("YM", "5m")
        finally:
            chart_view._RESEARCH.clear()
        full.assert_called_once_with("YM", "5m", include_live=False)
        self.assertEqual(len(candles), 4)

    def test_the_tradingview_check_reads_the_uncut_chart_and_the_security_lead_stays_cut(self):
        import inspect

        from futuresfund import pinets_engine, tv_checks

        check = inspect.getsource(tv_checks.check_export)
        self.assertIn("full_series(root, timeframe, include_live=False)", check)
        self.assertNotIn("research_series(", check)
        lead = inspect.getsource(pinets_engine._lead_for)
        self.assertIn("research_series(root, timeframe, include_live=False)", lead)
        self.assertNotIn("full_series", lead)


class SecurityLeadTests(unittest.TestCase):
    """The request.security lead (pinets_engine._lead_for) never hands a research engine a bar older than the run's own
    cut, RESEARCH_DAYS before the window's newest bar. The series it reads leaves the alert tail out, so its own cut sits
    RESEARCH_DAYS before the download's last bar, months before the engine's when the download is old."""

    DAY = 86400
    # The download ends this many days before the alert tail: the desk on 2026-12-18 (Databento to 2026-10-02).
    TAIL_DAYS = 76
    # Weekday exchange closures inside the synthetic years, so the cut year holds 259 sessions, under RESEARCH_SESSIONS.
    CLOSED = {(2025, 12, 25), (2026, 1, 1), (2026, 4, 3), (2026, 12, 25)}

    def setUp(self):
        from futuresfund import pinets_engine, research_bars

        self.bars = research_bars
        self.engine = pinets_engine
        research_bars._SERIES.clear()
        research_bars._LIVE_TAIL.clear()
        pinets_engine._leads.clear()
        self._chart(self.TAIL_DAYS)

    def tearDown(self):
        self.bars._SERIES.clear()
        self.bars._LIVE_TAIL.clear()
        self.engine._leads.clear()

    def _chart(self, tail_days):
        """A download of 700 days ending tail_days before the alert tail, which runs to 2026-12-17 10:00 New York."""
        newest = _ny(2026, 12, 17, 10)
        self.historical = self._weekday_minutes(newest - tail_days * self.DAY, 700)
        self.live = {epoch: row for epoch, row in self._weekday_minutes(newest, tail_days).items() if epoch > max(self.historical)}
        self.bars._SERIES.clear()
        self.bars._LIVE_TAIL.clear()

    def _weekday_minutes(self, newest, days):
        """One traded minute at 10:00 New York on each weekday of the `days` days ending at newest, closures left out."""
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo

        zone = ZoneInfo("America/New_York")
        end = datetime.fromtimestamp(newest, zone)
        found = {}
        for back in range(days):
            day = (end - timedelta(days=back)).date()
            if day.weekday() < 5 and (day.year, day.month, day.day) not in self.CLOSED:
                found[int(datetime(day.year, day.month, day.day, 10, tzinfo=zone).timestamp())] = (1.0, 2.0, 0.5, 1.5, 9.0)
        return found

    def _research(self):
        with _own_bars(self.bars, self.historical, self.live):
            return self.bars.research_series("ES", "5m")

    def _lead(self, window, key):
        from futuresfund.backtrader_engine import Bar

        bars = [Bar(row["t"], row["o"], row["h"], row["l"], row["c"], row["v"]) for row in window]
        with _own_bars(self.bars, self.historical, self.live):
            return self.engine._lead_for(bars, "ES", "5m", key)

    @staticmethod
    def _epochs(lead):
        return [item["openTime"] // 1000 for item in lead]

    def test_the_year_run_gets_no_lead_and_a_stage_keeps_its_lead_inside_the_year(self):
        from futuresfund.backtrader_engine import research_window

        rows = self._research()
        newest = rows[-1]["t"]
        cut = newest - self.bars.RESEARCH_DAYS * self.DAY
        self.assertEqual(newest, max(self.live))                 # the chart's newest bar is the alert tail's
        self.assertEqual(rows[0]["t"], cut)                      # research's year starts at the cut
        self.assertEqual(len(rows), 259)
        year = research_window(rows)
        self.assertEqual(year, rows)                             # the year run is the whole cut series
        self.assertEqual(self._lead(year, "year"), [])
        # A 5-session stage, its warm-up bars included, keeps the LEAD_DAYS of bars before it, all inside the year.
        # The lead series has never held the alert tail (include_live=False), so the download ends 20 days before
        # the tail here; with the 76-day download above a stage inside the tail has no lead bars to keep.
        self._chart(20)
        rows = self._research()
        self.assertEqual(rows[-1]["t"], newest)
        stage = rows[-12:]
        lead = self._lead(stage, "stage")
        before = [epoch for epoch in sorted(self.historical) if stage[0]["t"] - self.engine.LEAD_DAYS * self.DAY <= epoch < stage[0]["t"]]
        self.assertGreater(len(before), 30)
        self.assertEqual(self._epochs(lead), before)
        self.assertGreaterEqual(min(before), cut)

    def test_a_window_near_the_cut_gets_only_the_bars_from_the_cut(self):
        rows = self._research()
        cut = rows[-1]["t"] - self.bars.RESEARCH_DAYS * self.DAY
        lead = self._lead(rows[20:], "near")
        self.assertEqual(self._epochs(lead), [row["t"] for row in rows[:20]])
        self.assertGreaterEqual(min(self._epochs(lead)), cut)

    def test_the_cache_tells_windows_apart_by_their_own_cut(self):
        rows = self._research()
        whole = self._lead(rows[20:], "shared")
        self.assertEqual(len(whole), 20)
        # The same first bar and the same key, but a window that ends earlier has an earlier cut of its own.
        shorter = self._lead(rows[20:60], "shared")
        own_cut = rows[59]["t"] - self.bars.RESEARCH_DAYS * self.DAY
        self.assertGreater(len(shorter), len(whole))
        self.assertEqual(shorter[-1]["openTime"], rows[19]["t"] * 1000)
        self.assertGreaterEqual(min(self._epochs(shorter)), max(own_cut, rows[20]["t"] - self.engine.LEAD_DAYS * self.DAY))

    def test_the_bound_reads_research_days_when_it_is_called(self):
        rows = self._research()
        # The knob at 300 days: a window starting five bars after that cut gets those five bars and nothing older,
        # though the lead series holds sixty days of bars before it.
        own_cut = rows[-1]["t"] - 300 * self.DAY
        start = next(index for index, row in enumerate(rows) if row["t"] >= own_cut) + 5
        saved = self.bars.RESEARCH_DAYS
        try:
            self.bars.RESEARCH_DAYS = 300
            lead = self._lead(rows[start:], "knob")
        finally:
            self.bars.RESEARCH_DAYS = saved
        self.assertEqual(self._epochs(lead), [row["t"] for row in rows[start - 5:start]])
        self.assertGreaterEqual(min(self._epochs(lead)), own_cut)


class WorkerKnobTests(unittest.TestCase):
    """The RESEARCH_DAYS knob reaches the worker processes: every job payload carries it and a worker applies it
    before the run, so the lead a worker builds takes the cut the desk is on."""

    ROWS = [{"t": 1_700_000_000 + 300 * index, "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5, "v": 1.0} for index in range(6)]

    def test_every_job_payload_carries_the_research_days(self):
        from futuresfund import engine_workers, research_bars

        desk = engine_workers.EngineDesk()
        saved = research_bars.RESEARCH_DAYS
        try:
            job = {"id": 1, "op": "run", "bars": list(self.ROWS), "timeframe": "5m", "instrument": "ES", "source": "x"}
            self.assertEqual(desk._payload(0, dict(job))["research_days"], saved)
            research_bars.RESEARCH_DAYS = 180
            payload = desk._payload(0, dict(job))
            self.assertEqual(payload["research_days"], 180)
            self.assertEqual(payload["bars_key"][2], len(self.ROWS))           # the rest of the payload is as before
            self.assertEqual(desk._payload(2, {"id": 2, "op": "hold", "seconds": 0})["research_days"], 180)
        finally:
            research_bars.RESEARCH_DAYS = saved

    def test_a_worker_sets_research_days_from_the_payload_before_the_run(self):
        import queue
        import threading
        import types

        from futuresfund import engine_workers, research_bars

        seen = []

        def execute(source, bars, timeframe, inputs, instrument, label, index, full=False, sessions=None):
            seen.append((research_bars.RESEARCH_DAYS, len(bars), instrument))
            return {"net_profit": 1.0, "logs": ["DONE"]}

        inbound, outbound = queue.Queue(), queue.Queue()
        stop = types.SimpleNamespace(value=0)
        saved = research_bars.RESEARCH_DAYS
        worker = threading.Thread(target=engine_workers._engine_process, args=(1, inbound, outbound, stop), daemon=True)
        with mock.patch("futuresfund.backtrader_engine.execute_script", side_effect=execute):
            worker.start()
            try:
                inbound.put({"id": 7, "op": "run", "bars": engine_workers._pack(self.ROWS), "bars_key": ("5m", "ES", 6),
                             "source": "strategy('x')", "timeframe": "5m", "instrument": "ES", "slot": 1, "research_days": 180})
                reply = outbound.get(timeout=15)
            finally:
                stop.value = 1
                worker.join(timeout=5)
                research_bars.RESEARCH_DAYS = saved
        self.assertTrue(reply.get("ok"), reply)
        self.assertEqual(reply["result"]["net_profit"], 1.0)
        self.assertEqual(seen, [(180, 6, "ES")])


class ImportGraphTests(unittest.TestCase):
    """No research module reads a bar older than RESEARCH_DAYS: full_series has exactly five callers, and only
    research_bars reads the raw bar stores (the Databento files, the Yahoo fill, the exports and the alert minutes)."""

    EXEMPT = {"live_trading", "tv_checks", "chart_view", "full_data_test", "older_years"}

    @staticmethod
    def _modules():
        from pathlib import Path

        from futuresfund import research_bars

        folder = Path(research_bars.__file__).resolve().parent
        return {path.stem: path.read_text(encoding="utf-8", errors="replace") for path in folder.glob("*.py")}

    def test_only_the_exempt_callers_read_full_series(self):
        import re

        full, research = set(), set()
        for name, text in self._modules().items():
            if name == "research_bars":
                continue
            if re.search(r"\bfull_series\b", text):
                full.add(name)
            if re.search(r"\bresearch_series\b", text):
                research.add(name)
        self.assertEqual(full, self.EXEMPT)
        # The research readers the quarantine map names are on the cut series and nowhere near the uncut one.
        for name in ("learn", "library", "pinets_engine", "strategy_team", "weekly_blend", "objective"):
            self.assertIn(name, research, name)
            self.assertNotIn(name, full, name)
        self.assertFalse(research & full - self.EXEMPT)

    def test_only_research_bars_reads_the_raw_bar_stores(self):
        import re

        readers = {
            r"\b(load_minutes|load_outright)\s*\(": {"research_bars", "historical_bars"},
            r"\byahoo_bars\.(stored|folded)\s*\(": {"research_bars"},
            r"from futuresfund\.yahoo_bars import[^\n]*\b(stored|folded)\b": set(),
            r"from futuresfund\.historical_bars import[^\n]*\b(load_minutes|load_outright)\b": {"research_bars"},
            r"from futuresfund\.research_bars import[^\n]*\b_export\b": {"tv_checks"},
            r"from futuresfund\.research_bars import[^\n]*\b_live\b": {"live_trading"},
        }
        modules = self._modules()
        for pattern, allowed in readers.items():
            found = {name for name, text in modules.items() if re.search(pattern, text)}
            self.assertTrue(found <= allowed, f"{pattern}: {sorted(found - allowed)} read the raw bars")

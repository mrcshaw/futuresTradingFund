"""The Pine runtime against TradingView's rules and against TradingView's own trade lists."""

import unittest
from pathlib import Path

from futuresfund.backtrader_engine import Bar
from futuresfund.pine_runtime import PineUnsupported, run_pine

ROOT = Path(__file__).resolve().parents[1]
HEADER = (
    '//@version=5\n'
    'strategy("Rule check", overlay=true, initial_capital=25000, default_qty_type=strategy.fixed, default_qty_value=1,\n'
    '  commission_type=strategy.commission.cash_per_contract, commission_value=5.50, slippage=1, pyramiding=0,\n'
    '  process_orders_on_close={close})\n'
)


def _bars(closes, start=1_788_307_200, width=120):
    bars = []
    for k, close in enumerate(closes):
        open_ = closes[k - 1] if k else close
        bars.append(Bar(start + k * width, open_, max(open_, close) + 0.5, min(open_, close) - 0.5, close, 10))
    return bars


class PineRuleTests(unittest.TestCase):
    def run_script(self, body, closes, on_close=True):
        source = HEADER.format(close="true" if on_close else "false") + body
        return run_pine(source, _bars(closes), {}, root="ES", timeframe="2m")

    def test_macd_signal_and_histogram_can_be_read(self):
        body = (
            "hist = ta.macd(close, 12, 26, 9).hist\n"
            "signal = ta.macd(close, 12, 26, 9).signal\n"
            "if bar_index > 40 and hist > 0 and signal < hist\n"
            "    strategy.entry(\"Long\", strategy.long)\n"
        )
        closes = [100 + (k % 9) * 0.25 for k in range(80)]
        self.run_script(body, closes)

    def test_an_order_on_close_fills_at_that_close_plus_a_tick(self):
        body = 'if bar_index == 2\n    strategy.entry("Long", strategy.long)\n    strategy.exit("XL", "Long", limit=close + 2)\n'
        trades = self.run_script(body, [100, 100.25, 100.5, 101, 102, 103])
        self.assertEqual(trades[0]["entry_price"], 100.75)
        self.assertEqual(trades[0]["exit_price"], 102.5)
        self.assertEqual(trades[0]["exit_signal"], "XL")
        self.assertEqual(trades[0]["pnl"], round((102.5 - 100.75) * 50 - 11, 2))

    def test_a_close_on_the_entry_bar_does_not_flatten_the_new_trade(self):
        body = (
            'if bar_index == 2\n'
            '    strategy.entry("Long", strategy.long)\n'
            '    strategy.close("Long", comment="Same")\n'
            'if bar_index == 5\n'
            '    strategy.close("Long", comment="Later")\n'
        )
        trades = self.run_script(body, [100, 100.25, 100.5, 101, 102, 103, 104])
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["exit_signal"], "Later")
        self.assertNotEqual(trades[0]["entry_price"], trades[0]["exit_price"])

    def test_a_one_bar_stop_is_not_yet_a_closed_position_on_that_bar(self):
        body = (
            'var bool in_trade = false\n'
            'if strategy.position_size == 0 and strategy.position_size[1] != 0\n'
            '    in_trade := false\n'
            'if not in_trade and (bar_index == 2 or bar_index == 6)\n'
            '    in_trade := true\n'
            '    strategy.entry("Long", strategy.long)\n'
            '    strategy.exit("XL", "Long", stop=close - 1)\n'
        )
        stopped = self.run_script(body, [100, 100, 100, 98, 98, 98, 100, 97])
        self.assertEqual(len(stopped), 1)
        self.assertEqual(stopped[0]["exit_signal"], "XL")
        held = self.run_script(body, [100, 100, 100, 100, 98, 98, 100, 97])
        self.assertEqual(len(held), 2)
        self.assertEqual([trade["exit_signal"] for trade in held], ["XL", "XL"])

    def test_a_rewritten_stop_replaces_the_old_one(self):
        body = (
            'if bar_index == 1\n'
            '    strategy.entry("Long", strategy.long)\n'
            'strategy.exit("XL", "Long", stop=close - 10)\n'
        )
        trades = self.run_script(body, [100, 100, 95, 84])
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["exit_signal"], "XL")
        self.assertEqual(trades[0]["exit_price"], 84.75)

    def test_without_orders_on_close_the_order_fills_at_the_next_open(self):
        body = 'if bar_index == 2\n    strategy.entry("Long", strategy.long)\nif bar_index == 4\n    strategy.close("Long", comment="Done")\n'
        trades = self.run_script(body, [100, 100.25, 100.5, 101, 102, 103], on_close=False)
        self.assertEqual(trades[0]["entry_price"], 100.75)
        self.assertEqual(trades[0]["entry_time"], _bars([0] * 6)[3].when.strftime("%Y-%m-%d %H:%M"))
        self.assertEqual(trades[0]["exit_price"], 101.75)
        self.assertEqual(trades[0]["exit_signal"], "Done")

    def test_a_stop_is_rounded_to_the_tick_and_fills_a_tick_beyond(self):
        body = 'if bar_index == 1\n    strategy.entry("Short", strategy.short)\n    strategy.exit("XS", "Short", stop=close + 1.13)\n'
        trades = self.run_script(body, [100, 100, 100.5, 101.5, 102])
        self.assertEqual(trades[0]["entry_price"], 99.75)
        self.assertEqual(trades[0]["exit_price"], 101.5)

    def test_an_open_trade_stop_is_moved_to_the_next_tick_away_from_the_fill(self):
        body = (
            'if bar_index == 1\n'
            '    strategy.entry("Long", strategy.long)\n'
            'if strategy.position_size > 0\n'
            '    strategy.exit("XL", "Long", stop=strategy.position_avg_price - 1.10)\n'
        )
        trades = self.run_script(body, [100, 100, 100, 98, 97], on_close=False)
        self.assertEqual(trades[0]["entry_price"], 100.25)
        self.assertEqual(trades[0]["exit_price"], 98.75)

    def test_a_session_day_changes_at_18_00_new_york_and_not_on_every_bar(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from futuresfund.pine_runtime import run_pine_live

        et = ZoneInfo("America/New_York")
        stamps = [
            int(datetime(2026, 10, 7, hour, minute, tzinfo=et).timestamp())
            for hour, minute in ((16, 0), (16, 15), (18, 0), (18, 15))
        ]
        bars = [Bar(stamp, 100, 101, 99, 100, 10) for stamp in stamps]
        body = (
            'var int days = 0\n'
            'if ta.change(time("D")) != 0\n'
            '    days += 1\n'
            'if days == 1 and bar_index == 2\n'
            '    strategy.entry("Long", strategy.long)\n'
            'if days == 2\n'
            '    strategy.close_all(comment="Next day")\n'
        )
        state = run_pine_live(HEADER.format(close="true") + body, bars, {}, root="ES", timeframe="15m")
        self.assertEqual(state["trades"], [])
        self.assertIsNotNone(state["open"])
        self.assertEqual(state["open"]["entry_signal"], "Long")

    def test_an_overnight_session_uses_the_day_it_ends(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from futuresfund.pine_lib import isna
        from futuresfund.pine_runtime import Runtime

        et = ZoneInfo("America/New_York")
        # 1800-1700:12345 is Sunday through Thursday. Thursday evening would
        # start Friday, and Friday is not in the list, so Friday stays shut.
        moments = (
            (datetime(2026, 10, 4, 12, 0, tzinfo=et), True),
            (datetime(2026, 10, 4, 18, 0, tzinfo=et), True),
            (datetime(2026, 10, 5, 16, 59, tzinfo=et), True),
            (datetime(2026, 10, 5, 17, 0, tzinfo=et), False),
            (datetime(2026, 10, 5, 18, 0, tzinfo=et), True),
            (datetime(2026, 10, 8, 16, 30, tzinfo=et), True),
            (datetime(2026, 10, 8, 18, 0, tzinfo=et), False),
            (datetime(2026, 10, 9, 10, 0, tzinfo=et), False),
            (datetime(2026, 10, 9, 16, 0, tzinfo=et), False),
            (datetime(2026, 10, 9, 17, 0, tzinfo=et), False),
            (datetime(2026, 10, 9, 18, 0, tzinfo=et), False),
            (datetime(2026, 10, 10, 12, 0, tzinfo=et), False),
        )
        bars = [Bar(int(moment.timestamp()), 100, 101, 99, 100, 10) for moment, _open in moments]
        runtime = Runtime(bars, {}, {}, root="ES", timeframe="1m")
        for index, (_moment, open_) in enumerate(moments):
            stamp = runtime.session_time(index, "1800-1700:12345", "America/New_York")
            self.assertEqual(not isna(stamp), open_)

    def test_history_var_and_a_loop_that_counts_down(self):
        body = (
            'var int count = 0\n'
            'count += 1\n'
            'int total = 0\n'
            'for k = 3 to 1\n'
            '    total += k\n'
            'if count == 3 and close[1] == 101 and total == 6 and not (close[50] > 0)\n'
            '    strategy.entry("Long", strategy.long)\n'
            'if count == 4\n'
            '    strategy.close_all(comment="Out")\n'
        )
        trades = self.run_script(body, [100, 101, 102, 103, 104])
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["entry_price"], 102.25)
        self.assertEqual(trades[0]["exit_signal"], "Out")

    def test_if_and_switch_values_and_a_function_that_returns_two_values(self):
        body = (
            'pair(x) =>\n'
            '    if x > 1\n'
            '        [x, x * 2]\n'
            '    else\n'
            '        [0, 0]\n'
            '[a, b] = pair(bar_index)\n'
            'side = switch\n'
            '    a == 2 => "long"\n'
            '    => "none"\n'
            'level = if b == 4\n'
            '    close\n'
            'else\n'
            '    na\n'
            'if side == "long" and not na(level)\n'
            '    strategy.entry("Long", strategy.long)\n'
            '    strategy.exit("XL", "Long", limit=level + 1)\n'
        )
        trades = self.run_script(body, [100, 100, 100, 100.5, 101.5, 102])
        self.assertEqual(trades[0]["entry_price"], 100.25)
        self.assertEqual(trades[0]["exit_price"], 101.0)

    def test_a_trade_without_a_session_close_stays_open_past_1645(self):
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo

        et = ZoneInfo("America/New_York")
        start = datetime(2026, 10, 7, 10, 0, tzinfo=et)
        stamps = [int((start + timedelta(minutes=5 * i)).timestamp()) for i in range(24 * 12)]
        bars = [Bar(stamp, 4400, 4402, 4398, 4401, 10) for stamp in stamps]
        source = (
            "//@version=5\n"
            "strategy(\"Hold\", overlay=true, process_orders_on_close=true)\n"
            "if bar_index == 0\n"
            "    strategy.entry(\"Long\", strategy.long)\n"
        )
        trades = run_pine(source, bars, {}, root="ES", timeframe="5m")
        self.assertEqual(trades, [])

    def test_a_tied_high_is_still_the_pivot_tradingview_reports(self):
        import math

        from futuresfund.pine_lib import _pivot

        state = type("State", (), {"vals": []})()
        bars = type("Bars", (), {"H": [10.0, 12.0, 12.0, 11.0], "L": [9.0, 8.0, 8.0, 7.0]})()
        found = [_pivot(state, i, bars, (1, 1), True) for i in range(4)]
        self.assertTrue(math.isnan(found[0]))
        self.assertTrue(math.isnan(found[2]))
        self.assertEqual(found[3], 12.0)
        strict = type("State", (), {"vals": []})()
        higher = type("Bars", (), {"H": [10.0, 12.0, 13.0], "L": [1.0, 1.0, 1.0]})()
        self.assertTrue(all(math.isnan(value) for value in (_pivot(strict, i, higher, (1, 1), True) for i in range(3))))

    def test_an_indicator_is_not_a_strategy(self):
        with self.assertRaises(PineUnsupported):
            run_pine('//@version=5\nindicator("x")\nplot(close)\n', _bars([1, 2, 3]), {})

    def test_a_valuewhen_on_the_right_of_and_still_sees_every_bar(self):
        # The left side is true on the last bars only. valuewhen must still have
        # recorded every earlier close, or the previous value is missing.
        body = (
            "ready = close == 5 and ta.valuewhen(bar_index >= 0, close, 1) == 4\n"
            "if ready\n"
            "    strategy.entry(\"Long\", strategy.long)\n"
            "if bar_index == 6\n"
            "    strategy.close_all(comment=\"Out\")\n"
        )
        trades = self.run_script(body, [1, 2, 3, 4, 5, 5, 5])
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["entry_price"], 5.25)


class TradingViewExportTests(unittest.TestCase):
    """The same script on the same bars gives TradingView's trades."""

    def _export(self, name: str) -> Path:
        # Not every export the owner checked is in the repository (the BOS one stayed in the owner's downloads),
        # so a missing file is a skip with its name, not an error.
        path = ROOT / name
        if not path.is_file():
            self.skipTest(f"the TradingView export {name} is not in this checkout")
        return path

    def test_bos_breakout_evening_matches_the_strategy_tester(self):
        from futuresfund.tv_checks import check_export

        report = check_export(self._export("BOS_Breakout_Evening_ES_2min_CME_MINI_ES1!_2026-10-02_48b4d.csv"))
        self.assertEqual(report["expected"], 31)
        self.assertGreaterEqual(report["matched"], 29)
        same = report["identical_from"]
        self.assertLessEqual(same["from"], "2026-09-14 19:52")
        self.assertEqual(same["engine"], same["tradingview"])
        self.assertEqual(report["tradingview"]["net_profit"], 8409.0)
        self.assertEqual(report["tradingview"]["max_drawdown"], 2729.0)
        self.assertEqual(report["tradingview"]["win_rate"], 67.74)
        self.assertEqual(report["tradingview"]["profit_factor"], 2.035)

    def test_poc_confluence_matches_the_strategy_tester(self):
        from futuresfund.tv_checks import check_export

        report = check_export(self._export("POC_Confluence_CME_MINI_ES1!_2026-10-02_ea063.csv"))
        self.assertEqual(report["expected"], 105)
        self.assertGreaterEqual(report["matched"], 97)
        self.assertFalse(any(trade["entry_time"] == "2026-09-07 06:45" for trade in report["missed"]))
        self.assertFalse(any(trade["entry_time"] == "2026-09-07 06:45" for trade in report["extras"]))
        same = report["identical_from"]
        self.assertEqual(same["from"], "2026-10-01 00:30")
        self.assertEqual(same["engine"], same["tradingview"])


class DmiTests(unittest.TestCase):
    def test_dmi_matches_tradingviews_formula(self):
        """ta.dmi against TradingView's published formula, written out independently with plain lists."""
        import math
        from types import SimpleNamespace
        from futuresfund import pine_lib as L

        highs, lows, closes = [], [], []
        for k in range(120):
            mid = 100 + 3 * math.sin(k / 7.0) + k * 0.05
            highs.append(mid + 1 + (k % 3) * 0.25)
            lows.append(mid - 1 - (k % 4) * 0.25)
            closes.append(mid + ((k % 5) - 2) * 0.2)
        rt = SimpleNamespace(H=highs, L=lows, C=closes)
        site = L.Site()
        got = [L.TA["dmi"](site, i, rt, 14, 14) for i in range(len(closes))]

        def rma(values, n):
            out, prev, seed = [], None, []
            for v in values:
                if v is None:
                    out.append(prev)
                    continue
                if prev is None:
                    seed.append(v)
                    prev = sum(seed) / n if len(seed) >= n else None
                else:
                    prev = (v + (n - 1) * prev) / n
                out.append(prev)
            return out

        tr = [None] + [max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])) for i in range(1, 120)]
        up = [None] + [highs[i] - highs[i - 1] for i in range(1, 120)]
        down = [None] + [lows[i - 1] - lows[i] for i in range(1, 120)]
        plus_dm = [None if u is None else (u if u > d and u > 0 else 0.0) for u, d in zip(up, down)]
        minus_dm = [None if d is None else (d if d > u and d > 0 else 0.0) for u, d in zip(up, down)]
        trur, p, m = rma(tr, 14), rma(plus_dm, 14), rma(minus_dm, 14)
        plus = [None if a is None or not t else 100 * a / t for a, t in zip(p, trur)]
        minus = [None if a is None or not t else 100 * a / t for a, t in zip(m, trur)]
        ratio = [None if a is None or b is None else abs(a - b) / ((a + b) or 1) for a, b in zip(plus, minus)]
        adx = [None if v is None else 100 * v for v in rma(ratio, 14)]
        for i in (30, 40, 80, 119):
            self.assertAlmostEqual(got[i][0], plus[i], places=9)
            self.assertAlmostEqual(got[i][1], minus[i], places=9)
            self.assertAlmostEqual(got[i][2], adx[i], places=9)
        self.assertIsNone(adx[20])
        self.assertTrue(math.isnan(got[20][2]))

    def test_dmi_compiles_in_a_strategy(self):
        from futuresfund.pine_runtime import compile_pine
        compile_pine('//@version=5\nstrategy("D")\n[p, m, a] = ta.dmi(14, 14)\nif a > 20 and p > m\n    strategy.entry("L", strategy.long)\n')


class TimeTextTests(unittest.TestCase):
    """str.format_time and history on time_close (owner, 2026-12-17: the Final and the combined NQ scripts use both,
    and the desk's gate refused them)."""

    def run_script(self, body, closes, on_close=True):
        source = HEADER.format(close="true" if on_close else "false") + body
        return run_pine(source, _bars(closes), {}, root="ES", timeframe="2m")

    # _bars starts at 2026-09-01 20:00 New York (19:00 Chicago), two minutes a bar. Each entry gets an exit a point up,
    # which the rising closes reach on the next bar, because run_pine returns closed trades only.
    def test_format_time_writes_the_bar_clock_in_the_zone_given(self):
        body = 'if str.format_time(time, "HH:mm", "America/New_York") == "20:10"\n    strategy.entry("L", strategy.long)\n    strategy.exit("X", "L", limit=close + 1)\n'
        trades = self.run_script(body, [100 + k for k in range(12)])
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["entry_price"], 105.25)

    def test_format_time_without_a_zone_uses_the_charts_own(self):
        body = 'if str.format_time(time, "HH:mm") == "19:10"\n    strategy.entry("L", strategy.long)\n    strategy.exit("X", "L", limit=close + 1)\n'
        trades = self.run_script(body, [100 + k for k in range(12)])
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["entry_price"], 105.25)

    def test_format_time_named_arguments_and_the_default_format(self):
        body = (
            'string when = str.format_time(time, format="yyyy-MM-dd\'T\'HH:mm:ssZ", timezone="America/New_York")\n'
            'if when == "2026-09-01T20:04:00-0400" and str.format_time(time, timezone="UTC") == "2026-09-02T00:04:00+0000"\n'
            '    strategy.entry("L", strategy.long)\n'
            '    strategy.exit("X", "L", limit=close + 1)\n'
        )
        trades = self.run_script(body, [100 + k for k in range(12)])
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["entry_price"], 102.25)

    def test_format_time_pieces(self):
        from futuresfund import pine_lib as L

        stamp = 1_788_307_200_000
        self.assertEqual(L.s_format_time(stamp, "EEE d MMM yyyy h:mm a", "America/New_York"), "Tue 1 Sep 2026 8:00 PM")
        self.assertEqual(L.s_format_time(stamp, "yy/M/d HH:mm:ss", "America/Chicago"), "26/9/1 19:00:00")
        self.assertEqual(L.s_format_time(float("nan"), "HH:mm", "UTC"), "")

    def test_history_on_time_close_is_the_earlier_bars_close(self):
        body = 'if bar_index == 4 and time_close[1] == time and time_close[2] == time - 120000\n    strategy.entry("L", strategy.long)\n    strategy.exit("X", "L", limit=close + 1)\n'
        trades = self.run_script(body, [100 + k for k in range(12)])
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["entry_price"], 104.25)
        body = 'if bar_index == 4 and time_close[1] != time\n    strategy.entry("L", strategy.long)\n    strategy.exit("X", "L", limit=close + 1)\n'
        self.assertEqual(self.run_script(body, [100 + k for k in range(12)]), [])

    def test_the_owners_opening_scripts_pass_the_gate(self):
        from futuresfund.pine_runtime import supported

        folder = ROOT / "strategy_picks" / "NQ"
        names = [
            "Final NQ Open ROC+Band Re-entry Any Chart bar-close guard 5m.pine",
            "Final NQ Open + Evening Pull 2 to 1 Combined 5m.pine",
            "Broad market NQ Open + Evening Pull 2 to 1 Combined 5m.pine",
        ]
        present = [name for name in names if (folder / name).is_file()]
        if not present:
            self.skipTest("the owner's scripts are not in this checkout")
        for name in present:
            with self.subTest(name):
                self.assertTrue(supported((folder / name).read_text(encoding="utf-8")), name)


class StopEntryTests(unittest.TestCase):
    """The runtime's broker takes stop and limit entries the way TradingView fills them.

    The first three scripts are the PineTS CostTests scripts of tests/test_tv_match.py, verbatim and on the
    same bars, so both engines are held to the same numbers: an entry the market is already past fills at
    the next open; on the bar a stop or limit entry fills part-way through, only the rest of the bar can
    reach that trade's stop or target; an entry filled at the open keeps the whole bar.
    """

    START = 1_788_307_200

    ENTRY_PAST = (
        '//@version=5\n'
        'strategy("Entry past", overlay=true, process_orders_on_close=true, default_qty_type=strategy.fixed, default_qty_value=1)\n'
        'if bar_index == 1\n'
        '    strategy.entry("E", {side}, {kind}={price})\n'
        'if bar_index == 3\n'
        '    strategy.close_all(comment="Done")\n'
    )

    ENTRY_BAR = (
        '//@version=5\n'
        'strategy("Entry bar", overlay=true, process_orders_on_close=true, default_qty_type=strategy.fixed, default_qty_value=1{extra})\n'
        'if bar_index == 1\n'
        '    strategy.entry("E", {side}, {kind}={price})\n'
        '    strategy.exit("X", "E", stop={stop}, limit={limit})\n'
        'if bar_index == 4\n'
        '    strategy.close_all(comment="Done")\n'
    )

    PLAIN = (
        '//@version=5\n'
        'strategy("Waiting", overlay=true, process_orders_on_close=true, default_qty_type=strategy.fixed, default_qty_value=1)\n'
    )

    def _bar(self, k, o, h, l, c):
        return Bar(self.START + 300 * k, o, h, l, c, 10)

    def _flat(self, k, close=100):
        return self._bar(k, close, close + 1, close - 1, close)

    def _times(self, bars):
        return [bar.when.strftime("%Y-%m-%d %H:%M") for bar in bars]

    def _run(self, source, bars):
        return run_pine(source, bars, {}, root="ES", timeframe="5m")

    def _entry_past(self, side, kind, price):
        # The order goes in at bar 1's close of 100; bar 2 opens at 102 and trades 95 to 108.
        bars = [self._flat(0), self._flat(1), self._bar(2, 102, 108, 95, 104), self._bar(3, 104, 105, 103, 104), self._bar(4, 104, 105, 103, 104)]
        trades = self._run(self.ENTRY_PAST.format(side=side, kind=kind, price=price), bars)
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["entry_time"], self._times(bars)[2])
        return trades[0]["entry_price"]

    def test_an_entry_stop_the_market_is_already_past_fills_at_the_next_open(self):
        self.assertEqual(self._entry_past("strategy.long", "stop", 97), 102)
        self.assertEqual(self._entry_past("strategy.short", "stop", 106), 102)
        # A stop the open has not reached still fills at the stop.
        self.assertEqual(self._entry_past("strategy.long", "stop", 106), 106)
        self.assertEqual(self._entry_past("strategy.short", "stop", 97), 97)

    def test_an_entry_limit_the_market_is_already_past_fills_at_the_next_open(self):
        self.assertEqual(self._entry_past("strategy.long", "limit", 106), 102)
        self.assertEqual(self._entry_past("strategy.short", "limit", 97), 102)
        self.assertEqual(self._entry_past("strategy.long", "limit", 97), 97)

    def _entry_bar(self, side, kind, price, stop, limit, entry_bar, extra=""):
        # The entry and its stop and target go in at bar 1's close of 100. Bar 2 is the bar the entry fills in.
        # Bars 3 to 5 sit at bar 2's close, and a trade still open is closed on bar 4's close.
        last = entry_bar[3]
        bars = [self._flat(0), self._flat(1), self._bar(2, *entry_bar)]
        bars += [self._bar(3 + k, last, last + 0.5, last - 0.5, last) for k in range(3)]
        source = self.ENTRY_BAR.format(side=side, kind=kind, price=price, stop=stop, limit=limit, extra=extra)
        trades = self._run(source, bars)
        self.assertEqual(len(trades), 1)
        times = self._times(bars)
        self.assertEqual(trades[0]["entry_time"], times[2])
        return trades[0], times

    def test_a_stop_entry_is_not_stopped_by_prices_from_before_it_filled(self):
        trade, times = self._entry_bar("strategy.long", "stop", 104, 101, 110, (100.5, 105, 100, 104.5))
        self.assertEqual(trade["entry_price"], 104)
        self.assertEqual((trade["exit_time"], trade["exit_price"]), (times[4], 104.5))
        trade, times = self._entry_bar("strategy.long", "stop", 104, 101, 110, (100.5, 105, 100, 104.5), extra=", slippage=1")
        self.assertEqual(trade["entry_price"], 104.25)
        self.assertEqual(trade["exit_time"], times[4])
        trade, times = self._entry_bar("strategy.short", "stop", 96, 99, 90, (99.5, 100, 95, 95.5))
        self.assertEqual((trade["exit_time"], trade["exit_price"]), (times[4], 95.5))

    def test_a_stop_entry_that_comes_back_through_its_stop_is_stopped_at_the_stop(self):
        trade, times = self._entry_bar("strategy.long", "stop", 104, 101, 110, (100.5, 105, 100, 100.8))
        self.assertEqual((trade["exit_time"], trade["exit_price"]), (times[2], 101))
        trade, times = self._entry_bar("strategy.long", "stop", 104, 101, 110, (103, 105, 100, 102))
        self.assertEqual((trade["exit_time"], trade["exit_price"]), (times[2], 101))
        trade, times = self._entry_bar("strategy.short", "stop", 96, 99, 90, (99.5, 105, 95, 104))
        self.assertEqual((trade["exit_time"], trade["exit_price"]), (times[2], 99))

    def test_a_stop_entry_takes_its_target_on_the_move_that_filled_it(self):
        trade, times = self._entry_bar("strategy.long", "stop", 104, 101, 110, (100.5, 111, 100, 110.5))
        self.assertEqual((trade["exit_time"], trade["exit_price"]), (times[2], 110))
        self.assertEqual(trade["pnl"], 300.0)

    def test_a_limit_entry_does_not_take_a_target_reached_before_it_filled(self):
        trade, times = self._entry_bar("strategy.long", "limit", 97, 94, 103, (100, 103.5, 96, 98))
        self.assertEqual(trade["entry_price"], 97)
        self.assertEqual((trade["exit_time"], trade["exit_price"]), (times[4], 98))
        trade, times = self._entry_bar("strategy.long", "limit", 97, 94, 103, (100, 104, 96, 98))
        self.assertEqual((trade["exit_time"], trade["exit_price"]), (times[2], 103))
        trade, times = self._entry_bar("strategy.long", "limit", 97, 94, 103, (100, 104, 93, 98))
        self.assertEqual((trade["exit_time"], trade["exit_price"]), (times[2], 94))

    def test_an_entry_at_the_open_still_reads_the_whole_bar(self):
        source = (
            '//@version=5\n'
            'strategy("At the open", overlay=true, default_qty_type=strategy.fixed, default_qty_value=1, slippage=1)\n'
            'if bar_index == 1\n'
            '    strategy.entry("E", strategy.long)\n'
            '    strategy.exit("X", "E", stop=99, limit=110)\n'
        )
        bars = [self._bar(0, 100, 101, 99.5, 100), self._bar(1, 100, 101, 99.5, 100), self._bar(2, 100, 101, 97, 100.5), self._bar(3, 100.5, 101, 100, 100.5)]
        trades = self._run(source, bars)
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["entry_price"], 100.25)
        self.assertEqual((trades[0]["exit_time"], trades[0]["exit_price"]), (self._times(bars)[2], 98.75))

    def test_a_stop_entry_is_not_filled_on_the_bar_that_placed_it(self):
        # Bar 1 itself trades through 100.5 after the order goes in at its close; TradingView looks at it from bar 2.
        body = 'if bar_index == 1\n    strategy.entry("E", strategy.long, stop=100.5)\nif bar_index == 3\n    strategy.close_all(comment="Done")\n'
        bars = [self._flat(0), self._bar(1, 100, 102, 99, 100), self._bar(2, 100, 102, 99, 100), self._flat(3)]
        trades = self._run(self.PLAIN + body, bars)
        self.assertEqual(len(trades), 1)
        self.assertEqual((trades[0]["entry_time"], trades[0]["entry_price"]), (self._times(bars)[2], 100.5))

    def test_a_waiting_order_survives_bars_that_do_not_reach_it(self):
        body = 'if bar_index == 1\n    strategy.entry("E", strategy.long, stop=104)\nif bar_index == 6\n    strategy.close_all(comment="Done")\n'
        bars = [self._flat(0), self._flat(1), self._bar(2, 100, 103, 99, 100), self._bar(3, 100, 103, 99, 100), self._bar(4, 100, 105, 99, 100), self._flat(5), self._flat(6)]
        trades = self._run(self.PLAIN + body, bars)
        self.assertEqual(len(trades), 1)
        self.assertEqual((trades[0]["entry_time"], trades[0]["entry_price"]), (self._times(bars)[4], 104))

    def test_a_re_placed_order_moves_and_a_market_entry_with_its_id_drops_it(self):
        moved = (
            'if bar_index == 1\n    strategy.entry("E", strategy.long, stop=110)\n'
            'if bar_index == 2\n    strategy.entry("E", strategy.long, stop=104)\n'
            'if bar_index == 5\n    strategy.close_all(comment="Done")\n'
        )
        bars = [self._flat(0), self._flat(1), self._flat(2), self._bar(3, 100, 105, 95, 100), self._flat(4), self._flat(5)]
        trades = self._run(self.PLAIN + moved, bars)
        self.assertEqual(len(trades), 1)
        self.assertEqual((trades[0]["entry_time"], trades[0]["entry_price"]), (self._times(bars)[3], 104))
        dropped = (
            'if bar_index == 1\n    strategy.entry("E", strategy.short, stop=96)\n'
            'if bar_index == 2\n    strategy.entry("E", strategy.long)\n'
            'if bar_index == 5\n    strategy.close_all(comment="Done")\n'
        )
        trades = self._run(self.PLAIN + dropped, bars)
        self.assertEqual(len(trades), 1)
        # The market order filled at bar 2's close. Bar 3 reached 96, but the sell stop with the same id was
        # gone, so nothing reversed the long before the close at bar 5.
        self.assertEqual((trades[0]["side"], trades[0]["entry_time"], trades[0]["entry_price"]), ("long", self._times(bars)[2], 100))
        self.assertEqual((trades[0]["exit_time"], trades[0]["exit_signal"]), (self._times(bars)[5], "Done"))

    def test_cancel_and_cancel_all_drop_a_waiting_order(self):
        from futuresfund.pine_runtime import run_pine_live

        bars = [self._flat(0), self._flat(1), self._flat(2), self._bar(3, 100, 105, 99, 100), self._flat(4)]
        for call in ('strategy.cancel("E")', "strategy.cancel_all()"):
            body = f'if bar_index == 1\n    strategy.entry("E", strategy.long, stop=104)\nif bar_index == 2\n    {call}\n'
            state = run_pine_live(self.PLAIN + body, bars, {}, root="ES", timeframe="5m")
            self.assertEqual(state["trades"], [], call)
            self.assertIsNone(state["open"], call)
            self.assertEqual(state["pending"]["waiting"], [], call)

    def test_two_waiting_orders_on_one_bar_fill_the_first_on_the_path(self):
        from futuresfund.pine_runtime import run_pine_live

        body = (
            'if bar_index == 1\n'
            '    strategy.entry("PL", strategy.long, stop=104)\n'
            '    strategy.entry("PS", strategy.short, stop=96)\n'
            'if bar_index == 4\n'
            '    strategy.close_all(comment="Done")\n'
        )
        # An open halfway between the high and the low goes to the low first, so the sell stop is reached first.
        bars = [self._flat(0), self._flat(1), self._bar(2, 100, 105, 95, 100), self._flat(3), self._flat(4)]
        state = run_pine_live(self.PLAIN + body, bars, {}, root="ES", timeframe="5m")
        self.assertEqual(len(state["trades"]), 1)
        self.assertEqual((state["trades"][0]["side"], state["trades"][0]["entry_price"], state["trades"][0]["entry_time"]), ("short", 96, self._times(bars)[2]))
        self.assertEqual([order["id"] for order in state["pending"]["waiting"]], ["PL"])
        # Nearer the high: the buy stop is reached first and the sell stop keeps waiting.
        bars[2] = self._bar(2, 100, 105, 94, 100)
        state = run_pine_live(self.PLAIN + body, bars, {}, root="ES", timeframe="5m")
        self.assertEqual((state["trades"][0]["side"], state["trades"][0]["entry_price"]), ("long", 104))
        self.assertEqual([order["id"] for order in state["pending"]["waiting"]], ["PS"])

    def test_an_exit_placed_before_the_fill_applies_from_the_fill_bar(self):
        body = (
            'if bar_index == 1\n'
            '    strategy.entry("E", strategy.long, stop=104)\n'
            '    strategy.exit("X", "E", stop=101, limit=110)\n'
            'if bar_index == 6\n'
            '    strategy.close_all(comment="Done")\n'
        )
        # Bar 3 fills the entry and runs on to 112 after it, so the target placed two bars earlier is taken there.
        bars = [self._flat(0), self._flat(1), self._bar(2, 100, 103, 99, 100), self._bar(3, 100.5, 112, 100, 111), self._flat(4, 111), self._flat(5, 111), self._flat(6, 111)]
        trades = self._run(self.PLAIN + body, bars)
        self.assertEqual(len(trades), 1)
        self.assertEqual((trades[0]["entry_time"], trades[0]["entry_price"]), (self._times(bars)[3], 104))
        self.assertEqual((trades[0]["exit_time"], trades[0]["exit_price"], trades[0]["exit_signal"]), (self._times(bars)[3], 110, "X"))

    def test_the_script_sees_a_trade_filled_and_closed_inside_the_bar(self):
        # A stop entry filled and taken to its target in one bar: on that bar the script already counts the closed
        # trade and holds no position, so a rule like "one trade an evening" places nothing more.
        body = (
            'if bar_index == 1\n'
            '    strategy.entry("E", strategy.long, stop=104)\n'
            '    strategy.exit("X", "E", stop=101, limit=110)\n'
            'if bar_index == 2 and strategy.position_size == 0 and strategy.closedtrades == 0\n'
            '    strategy.entry("Second", strategy.long)\n'
            'if bar_index == 5\n'
            '    strategy.close_all(comment="Done")\n'
        )
        bars = [self._flat(0), self._flat(1), self._bar(2, 100.5, 111, 100, 110.5), self._flat(3, 110.5), self._flat(4, 110.5), self._flat(5, 110.5)]
        trades = self._run(self.PLAIN + body, bars)
        self.assertEqual(len(trades), 1)
        self.assertEqual((trades[0]["entry_price"], trades[0]["exit_price"]), (104, 110))

    def test_a_one_bar_stop_after_a_stop_entry_leaves_position_size_1_non_zero(self):
        # Filled at 19:00 and stopped at 19:05, as the owner's list shows (NQ Evening Pull 2 to 1, 2026-01-28):
        # on the exit bar the script sees position_size 0 and position_size[1] not 0.
        body = (
            'var int seen = 0\n'
            'if bar_index == 1\n'
            '    strategy.entry("E", strategy.long, stop=104)\n'
            '    strategy.exit("X", "E", stop=101, limit=120)\n'
            'if strategy.position_size == 0 and strategy.position_size[1] != 0\n'
            '    seen += 1\n'
            'if bar_index == 6 and seen == 1\n'
            '    strategy.entry("Again", strategy.long)\n'
            'if bar_index == 8\n'
            '    strategy.close_all(comment="Done")\n'
        )
        bars = [self._flat(0), self._flat(1), self._bar(2, 100.5, 105, 100, 104.5), self._bar(3, 104.5, 104.75, 100.5, 101.5)]
        bars += [self._flat(k, 101.5) for k in range(4, 9)]
        trades = self._run(self.PLAIN + body, bars)
        self.assertEqual(len(trades), 2)
        times = self._times(bars)
        self.assertEqual((trades[0]["entry_time"], trades[0]["exit_time"], trades[0]["exit_price"]), (times[2], times[3], 101))
        self.assertEqual((trades[1]["entry_signal"], trades[1]["entry_time"]), ("Again", times[6]))

    def test_comments_are_the_trade_list_signals_and_the_ids_stay_the_order_ids(self):
        body = (
            'if bar_index == 1\n'
            '    strategy.entry("PL", strategy.long, stop=104, comment="Pull to the day high")\n'
            '    strategy.exit("XPL", "PL", stop=101, limit=110, comment_profit="Target", comment_loss="Stop")\n'
            'if strategy.position_size > 0 and strategy.opentrades.entry_id(0) == "PL" and bar_index == 3\n'
            '    strategy.close("PL", comment="Seen PL")\n'
            'if strategy.closedtrades == 1 and strategy.closedtrades.entry_id(0) == "PL" and strategy.closedtrades.exit_id(0) == "{exit_id}" and strategy.closedtrades.exit_comment(0) == "{comment}" and bar_index == 5\n'
            '    strategy.entry("Again", strategy.long)\n'
            'if bar_index == 7\n'
            '    strategy.close_all(comment="Done")\n'
        )
        # The trade stays open: strategy.close finds it by the id PL, and the list shows the entry comment.
        bars = [self._flat(0), self._flat(1), self._bar(2, 100.5, 105, 100, 104.5)] + [self._flat(k, 104.5) for k in range(3, 8)]
        trades = self._run(self.PLAIN + body.format(exit_id="PL", comment="Seen PL"), bars)
        self.assertEqual(len(trades), 2)
        self.assertEqual((trades[0]["entry_signal"], trades[0]["entry_id"], trades[0]["exit_signal"]), ("Pull to the day high", "PL", "Seen PL"))
        self.assertEqual(trades[1]["entry_signal"], "Again")
        # The target: the list shows "Target", the script still reads the exit id XPL.
        bars[2] = self._bar(2, 100.5, 111, 100, 110.5)
        bars[3:] = [self._flat(k, 110.5) for k in range(3, 8)]
        trades = self._run(self.PLAIN + body.format(exit_id="XPL", comment="Target"), bars)
        self.assertEqual(len(trades), 2)
        self.assertEqual((trades[0]["exit_signal"], trades[0]["exit_id"], trades[0]["exit_price"]), ("Target", "XPL", 110))
        # The stop: "Stop".
        bars[2] = self._bar(2, 100.5, 105, 100, 100.8)
        bars[3:] = [self._flat(k, 100.8) for k in range(3, 8)]
        trades = self._run(self.PLAIN + body.format(exit_id="XPL", comment="Stop"), bars)
        self.assertEqual(len(trades), 2)
        self.assertEqual((trades[0]["exit_signal"], trades[0]["exit_id"], trades[0]["exit_price"]), ("Stop", "XPL", 101))

    def test_the_waiting_orders_are_reported_to_live_callers(self):
        from futuresfund.pine_runtime import run_pine_live

        body = 'if bar_index >= 1\n    strategy.entry("E", strategy.long, stop=110)\n    strategy.exit("X", "E", stop=100, limit=120)\n'
        bars = [self._flat(k) for k in range(5)]
        state = run_pine_live(self.PLAIN + body, bars, {}, root="ES", timeframe="5m")
        self.assertEqual(state["trades"], [])
        self.assertEqual(state["pending"]["queued"], [])
        waiting = state["pending"]["waiting"]
        self.assertEqual(len(waiting), 1)
        self.assertEqual((waiting[0]["id"], waiting[0]["side"], waiting[0]["qty"], waiting[0]["stop"], waiting[0]["limit"]), ("E", 1, 1, 110.0, None))
        self.assertEqual((waiting[0]["exit"]["stop"], waiting[0]["exit"]["limit"]), (100.0, 120.0))

    def test_round_tick_lands_on_the_tick_for_every_tick_size(self):
        # On a tick that is not a power of two the product used to drift an ulp a third of the time.
        from futuresfund.tv_broker import round_tick

        for tick in (0.25, 0.1, 0.01, 0.005, 0.001, 0.0005, 0.025):
            for k in range(10_000, 60_000, 7):
                price = round(k * tick, 10)
                self.assertEqual(round_tick(price, tick), price, (tick, price))
        # Nearest tick, ties up, as before.
        self.assertEqual((round_tick(104.1), round_tick(104.125), round_tick(1500.14, 0.1), round_tick(1500.15, 0.1)), (104.0, 104.25, 1500.1, 1500.2))

    def test_a_gold_stop_entry_touched_to_the_tick_fills(self):
        # GC's tick is 0.1. A buy stop at 1500.1 was stored as 1500.1000000000001, so a bar whose high is
        # exactly 1500.1 never reached it, and the script's own math.round_to_mintick made the same number.
        from futuresfund.tv_broker import Broker

        gold = [self._bar(k, o, h, l, c) for k, (o, h, l, c) in enumerate([
            (1499.5, 1499.9, 1499.0, 1499.5), (1499.5, 1500.1, 1499.2, 1499.8), (1499.8, 1500.1, 1499.4, 1499.6), (1499.6, 1500.0, 1499.0, 1499.3),
        ])]
        broker = Broker(gold, 100, 0, 0, tick=0.1)
        broker.start_bar(0)
        broker.entry("E", 1, stop=1500.1)
        broker.end_bar(0)
        broker.start_bar(1)
        self.assertEqual(broker.position, 1)
        self.assertEqual(broker.open_trade["entry_price"], 1500.1)
        body = (
            'if bar_index == 0\n'
            '    strategy.entry("E", strategy.long, stop=math.round_to_mintick(1500.1))\n'
            'if bar_index == 3\n'
            '    strategy.close_all(comment="Done")\n'
        )
        trades = run_pine(self.PLAIN + body, gold, {}, root="GC", timeframe="5m")
        self.assertEqual(len(trades), 1)
        self.assertEqual((trades[0]["entry_time"], trades[0]["entry_price"]), (self._times(gold)[1], 1500.1))

    def test_an_off_tick_entry_level_is_rounded_in_the_orders_direction(self):
        # PineTS fills at the first tick that satisfies the order, never across its level: a buy stop and a
        # sell limit up, a sell stop and a buy limit down. The nearest tick put a long stop below its own trigger.
        from futuresfund.pine_runtime import run_pine_live

        self.assertEqual(self._entry_past("strategy.long", "stop", 104.05), 104.25)
        self.assertEqual(self._entry_past("strategy.short", "stop", 95.9), 95.75)
        self.assertEqual(self._entry_past("strategy.long", "limit", 97.2), 97.0)
        self.assertEqual(self._entry_past("strategy.short", "limit", 103.1), 103.25)
        # An on-tick level stays where the script put it.
        self.assertEqual(self._entry_past("strategy.long", "stop", 104.25), 104.25)
        self.assertEqual(self._entry_past("strategy.short", "limit", 103.25), 103.25)
        # The slippage tick is added to the rounded stop.
        trade, _times = self._entry_bar("strategy.long", "stop", 104.05, 90, 120, (100.5, 105, 100, 104.5), extra=", slippage=1")
        self.assertEqual(trade["entry_price"], 104.5)
        # The waiting order already holds the rounded level.
        body = 'if bar_index == 1\n    strategy.entry("E", strategy.long, stop=104.05)\n    strategy.entry("S", strategy.short, limit=103.1)\n'
        state = run_pine_live(self.PLAIN + body, [self._flat(k) for k in range(4)], {}, root="ES", timeframe="5m")
        self.assertEqual({order["id"]: (order["stop"], order["limit"]) for order in state["pending"]["waiting"]}, {"E": (104.25, None), "S": (None, 103.25)})

    def test_the_pending_exit_names_the_stop_and_target_labels_beside_its_own(self):
        # The live trader's exit signal reads the side that filled, as the engine's trade list names it.
        from futuresfund.pine_runtime import run_pine_live

        body = (
            'if bar_index == 1\n'
            '    strategy.entry("PL", strategy.long)\n'
            '    strategy.exit("XPL", "PL", stop=90, limit=120, comment_profit="Target", comment_loss="Stop")\n'
        )
        bars = [self._flat(k) for k in range(4)]
        state = run_pine_live(self.PLAIN + body, bars, {}, root="ES", timeframe="5m")
        self.assertEqual(state["pending"]["exit"], {"stop": 90.0, "limit": 120.0, "label": "XPL", "label_loss": "Stop", "label_profit": "Target"})
        # The desk's loss cap under the script's stop is the Risk exit; the target keeps its label.
        state = run_pine_live(self.PLAIN + body, bars, {}, root="ES", timeframe="5m", loss_cap=250)
        self.assertEqual(state["pending"]["exit"], {"stop": 95.0, "limit": 120.0, "label": "Risk", "label_loss": "Risk", "label_profit": "Target"})

    def test_a_stop_limit_entry_is_still_unsupported(self):
        body = 'if bar_index == 1\n    strategy.entry("E", strategy.long, stop=104, limit=103)\n'
        with self.assertRaises(PineUnsupported):
            self._run(self.PLAIN + body, [self._flat(k) for k in range(4)])

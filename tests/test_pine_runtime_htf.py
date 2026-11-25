"""The desk's own Pine runtime (live trading) reads function-local history and request.security on any expression.

Before 2026-11-09 it refused both, so the owner's EMA VWMA Cross with the Technical Rating confluence could not be
researched: the desk researches only scripts its live runtime can also trade. The runtime now runs the script again
on the requested timeframe's bars, built on the CME session clock like PineTS (pinets_run.mjs).
"""

import math
import unittest
from unittest import mock

from futuresfund import pinets_engine
from futuresfund.backtrader_engine import Bar
from futuresfund.pine_runtime import compile_pine, run_pine
from tests.test_pinets_htf import _expected_entries, _script, _session_bars


def _wave(count=600):
    return [
        Bar(1_700_003_600 + k * 300, 100 + math.sin(k / 3) * 5, 101 + math.sin(k / 3) * 5, 99 + math.sin(k / 3) * 5,
            100 + math.sin(k / 2.7) * 5 + (k % 7) * 0.3, 10)
        for k in range(count)
    ]


class FunctionHistoryTests(unittest.TestCase):
    def test_a_function_reads_its_own_past_values_like_the_same_code_at_the_top(self):
        inside = (
            '//@version=6\nstrategy("f", overlay=true)\n'
            "f(float x) =>\n    float d = x - x[1]\n    float s = d + d[2]\n    s\n"
            "v = f(close)\n"
            'if v > 0 and v[1] <= 0\n    strategy.entry("L", strategy.long)\n'
            'if v < 0\n    strategy.close("L")\n'
        )
        top = (
            '//@version=6\nstrategy("f", overlay=true)\n'
            "d = close - close[1]\ns = d + d[2]\nv = s\n"
            'if v > 0 and v[1] <= 0\n    strategy.entry("L", strategy.long)\n'
            'if v < 0\n    strategy.close("L")\n'
        )
        bars = _wave()
        a = run_pine(inside, bars, root="ES", timeframe="5m")
        b = run_pine(top, bars, root="ES", timeframe="5m")
        self.assertTrue(a)
        self.assertEqual([t["entry_time"] for t in a], [t["entry_time"] for t in b])

    def test_each_call_site_keeps_its_own_history(self):
        source = (
            '//@version=6\nstrategy("f", overlay=true)\n'
            "prev(float x) =>\n    float y = x\n    y[1]\n"
            "a = prev(close)\nb = prev(open)\n"
            'if a == close[1] and b == open[1] and bar_index == 5\n    strategy.entry("L", strategy.long)\n'
            'if bar_index == 8\n    strategy.close("L")\n'
        )
        self.assertEqual(len(run_pine(source, _wave(20), root="ES", timeframe="5m")), 1)


class SecurityTests(unittest.TestCase):
    def _entries(self, frame):
        return [t["entry_time"] for t in run_pine(_script(frame), _session_bars(), root="MNQ", timeframe="15m")]

    def test_a_60_minute_request_reads_hourly_bars(self):
        self.assertEqual(self._entries("60"), _expected_entries(_session_bars(), 60))

    def test_a_240_minute_request_starts_its_bars_at_the_18_00_open(self):
        expected = _expected_entries(_session_bars(), 240)
        self.assertTrue(expected)
        self.assertEqual(self._entries("240"), expected)

    def test_the_live_runtime_and_pinets_take_the_same_trades(self):
        with mock.patch.object(pinets_engine, "_lead_for", return_value=[]):
            pinets = pinets_engine.run_pinets(_script("240"), _session_bars(), "15m", "MNQ")
        self.assertEqual([t["entry_time"] for t in pinets], self._entries("240"))

    def test_any_expression_and_lookahead_compile(self):
        compile_pine(
            '//@version=6\nstrategy("s", overlay=true)\n'
            'r = request.security(syminfo.tickerid, "60", ta.ema(close, 9) - ta.sma(close, 20), lookahead=barmerge.lookahead_on)\n'
            'if r > 0\n    strategy.entry("L", strategy.long)\n'
        )

    def test_timeframe_in_seconds(self):
        source = (
            '//@version=6\nstrategy("t", overlay=true)\n'
            'if timeframe.in_seconds() == 900 and timeframe.in_seconds("240") == 14400 and timeframe.in_seconds("D") == 86400 and bar_index == 2\n'
            '    strategy.entry("L", strategy.long)\n'
            'if bar_index == 4\n    strategy.close("L")\n'
        )
        self.assertEqual(len(run_pine(source, _session_bars(2)[:10], root="MNQ", timeframe="15m")), 1)


if __name__ == "__main__":
    unittest.main()

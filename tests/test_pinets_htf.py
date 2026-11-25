"""request.security reads real higher-timeframe bars, built on the CME session clock (18:00 New York open, 17:00 close).

Before 2026-11-09 PineTS got the chart's candles for every timeframe, so a 60-minute request on a
15-minute chart read 15-minute bars. The owner's EMA VWMA Cross with the Technical Rating confluence
took 99 trades on MNQ 15m where TradingView took 161; with real 60 and 240-minute bars it takes 159.
"""

import unittest
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import pinets_engine
from futuresfund.backtrader_engine import Bar

NY = ZoneInfo("America/New_York")
MINUTES = 15


def _session_bars(sessions=4):
    """15-minute bars from Sunday 18:00 New York, with the 17:00-18:00 halt left out."""
    t = datetime(2024, 1, 7, 18, 0, tzinfo=NY)
    bars = []
    price = 100.0
    k = 0
    seen = 0
    while seen < sessions:
        local = t.astimezone(NY)
        if local.hour == 17:
            t += timedelta(minutes=MINUTES)
            continue
        if local.hour == 18 and local.minute == 0:
            seen += 1
            if seen > sessions:
                break
        k += 1
        price += ((k * 7919) % 11 - 5) * 0.25
        bars.append(Bar(int(t.timestamp()), price, price + 1, price - 1, price, 10))
        t += timedelta(minutes=MINUTES)
    return bars


def _bucket(epoch, frame):
    local = datetime.fromtimestamp(epoch, NY)
    session_minute = (local.hour * 60 + local.minute - 18 * 60) % 1440
    return (epoch - session_minute * 60, session_minute // frame)


def _expected_entries(bars, frame):
    """Long while the close is above the last completed higher-timeframe bar's close (lookahead_on, close[1])."""
    closes = {}
    order = []
    for bar in bars:
        key = _bucket(bar.epoch, frame)
        if key not in closes:
            order.append(key)
        closes[key] = bar.c
    position = 0
    entries = []
    for bar in bars:
        index = order.index(_bucket(bar.epoch, frame))
        if index == 0:
            continue
        level = closes[order[index - 1]]
        if position == 0 and bar.c > level:
            position = 1
            entries.append(datetime.fromtimestamp(bar.epoch, NY).strftime("%Y-%m-%d %H:%M"))
        elif position == 1 and bar.c < level:
            position = 0
    if position:
        entries.pop()  # still open at the last bar, so it is not a closed trade
    return entries


def _script(frame):
    return (
        "//@version=6\n"
        'strategy("htf", overlay=true, default_qty_type=strategy.fixed, default_qty_value=1, process_orders_on_close=true)\n'
        f'float level = request.security(syminfo.tickerid, "{frame}", close[1], lookahead=barmerge.lookahead_on)\n'
        "if strategy.position_size == 0 and close > level\n"
        '    strategy.entry("L", strategy.long)\n'
        "if strategy.position_size > 0 and close < level\n"
        '    strategy.close("L")\n'
    )


class HigherTimeframeTests(unittest.TestCase):
    def _entries(self, frame):
        with mock.patch.object(pinets_engine, "_lead_for", return_value=[]):
            trades = pinets_engine.run_pinets(_script(frame), _session_bars(), "15m", "MNQ")
        return [trade["entry_time"] for trade in trades]

    def test_a_60_minute_request_reads_hourly_bars(self):
        bars = _session_bars()
        self.assertEqual(self._entries("60"), _expected_entries(bars, 60))

    def test_a_240_minute_request_starts_its_bars_at_the_18_00_open(self):
        bars = _session_bars()
        expected = _expected_entries(bars, 240)
        self.assertTrue(expected)
        self.assertEqual(self._entries("240"), expected)

    def test_only_a_script_with_request_security_gets_the_lead(self):
        bars = _session_bars(1)
        calls = []
        with mock.patch.object(pinets_engine, "_lead_for", side_effect=lambda *args: calls.append(args) or []):
            pinets_engine.run_pinets(_script("60"), bars, "15m", "MNQ")
            pinets_engine.run_pinets('//@version=6\nstrategy("x")\nplot(close)\n', bars, "15m", "MNQ")
        self.assertEqual(len(calls), 1)

    def test_the_lead_is_the_chart_bars_before_the_window(self):
        rows = [{"t": 1_000_000 + k * 900, "o": 1, "h": 2, "l": 0, "c": 1, "v": 5} for k in range(400)]
        window = [Bar(rows[300]["t"], 1, 2, 0, 1, 5)]
        with mock.patch("futuresfund.research_bars.research_series", return_value=rows):
            lead = pinets_engine._lead_for(window, "MNQ", "15m", "test-window")
        self.assertEqual(len(lead), 300)
        self.assertEqual(lead[-1]["openTime"], rows[299]["t"] * 1000)


if __name__ == "__main__":
    unittest.main()

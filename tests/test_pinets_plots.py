import math
import shutil
import unittest
import unittest.mock
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from futuresfund.backtrader_engine import Bar

ROOT = Path(__file__).resolve().parent.parent
NY = ZoneInfo("America/New_York")

SCRIPT = """//@version=5
strategy("Plot probe", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, default_qty_value=1, pyramiding=0, process_orders_on_close=true, calc_on_every_tick=false, commission_type=strategy.commission.cash_per_contract, commission_value=5.50, slippage=1)
fast = ta.ema(close, 5)
slow = ta.ema(close, 20)
bool up = ta.crossover(fast, slow)
bool dn = ta.crossunder(fast, slow)
int sig = up ? 1 : dn ? -1 : 0
plot(sig, "cf_sig", display=display.none)
if up
    strategy.entry("Long", strategy.long)
if dn
    strategy.entry("Short", strategy.short)
"""


def bars(count: int = 400) -> list[Bar]:
    """Five-minute bars on a wave, from 09:00 New York on a Monday."""
    start = int(datetime(2026, 11, 2, 14, 0, tzinfo=timezone.utc).timestamp())
    out, price = [], 6000.0
    for index in range(count):
        close = price + math.sin(index / 7.0) * 6.0 + (2.0 if index % 5 == 0 else -0.5)
        out.append(Bar(start + index * 300, price, max(price, close) + 1.5, min(price, close) - 1.5, close, 100.0 + index % 9))
        price = close
    return out


def stamp(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, NY).strftime("%Y-%m-%d %H:%M")


@unittest.skipUnless(shutil.which("node") and (ROOT / ".tools" / "pinets" / "node_modules").is_dir(), "PineTS is not installed here")
class PlotTests(unittest.TestCase):
    def test_a_named_plot_comes_back_one_value_a_bar_beside_the_trades(self):
        from futuresfund.pinets_engine import run_pinets, run_pinets_plots

        series = bars()
        found = run_pinets_plots(SCRIPT, series, "5m", "ES", ["cf_sig", "not plotted"])
        values = found["plots"]["cf_sig"]
        self.assertEqual(len(values), len(series))
        self.assertEqual(found["epochs"], [bar.epoch for bar in series])
        self.assertEqual(found["attempts"], 1)
        self.assertIsNone(found["plots"]["not plotted"])
        self.assertTrue(set(values) <= {0, 1, -1})
        signal_at = {stamp(series[index].epoch): value for index, value in enumerate(values) if value}
        self.assertGreater(len(signal_at), 6)
        # Every trade was entered on a bar that plotted its side, at that bar's time.
        self.assertGreater(len(found["trades"]), 6)
        for trade in found["trades"]:
            self.assertEqual(signal_at.get(trade["entry_time"]), 1 if trade["side"] == "long" else -1, trade)
        # The plain run is the same run: the plots change no trade.
        self.assertEqual(run_pinets(SCRIPT, series, "5m", "ES"), found["trades"])

    def test_a_run_over_its_memory_cap_says_so_and_is_not_tried_again(self):
        from futuresfund import pinets_engine
        from futuresfund.pinets_engine import PineTSMemory, run_pinets_plots

        # A script that fills an array on every bar, under a heap too small for it.
        hungry = SCRIPT + """var float[] kept = array.new_float()
for index = 0 to 199999
    array.push(kept, close + index)
"""
        started = []
        real = pinets_engine._run_private

        def counted(*args, **kwargs):
            started.append(1)
            return real(*args, **kwargs)

        with unittest.mock.patch.object(pinets_engine, "_run_private", counted):
            with self.assertRaises(PineTSMemory):
                run_pinets_plots(hungry, bars(), "5m", "ES", ["cf_sig"], memory_mb=40)
        self.assertEqual(len(started), 1)

    def test_the_lead_bars_given_are_the_ones_request_security_reads(self):
        from futuresfund import pinets_engine
        from futuresfund.pinets_engine import run_pinets_plots

        script = SCRIPT + 'hour_close = request.security(syminfo.tickerid, "60", close[1], lookahead=barmerge.lookahead_on)\nplot(hour_close, "hour", display=display.none)\n'
        series = bars()
        lead = [Bar(series[0].epoch - (index + 1) * 300, 5000.0, 5001.0, 4999.0, 5000.0, 10.0) for index in range(24)][::-1]
        with unittest.mock.patch.object(pinets_engine, "_lead_for", side_effect=AssertionError("the desk's history was read")):
            found = run_pinets_plots(script, series, "5m", "ES", ["hour"], lead=lead)
        # The first hour of the window reads the hour before it, which only the lead holds.
        self.assertEqual(found["plots"]["hour"][0], 5000.0)

    def test_no_bars_gives_empty_plots(self):
        from futuresfund.pinets_engine import run_pinets_plots

        self.assertEqual(run_pinets_plots(SCRIPT, [], "5m", "ES", ["cf_sig"]),
                         {"trades": [], "plots": {"cf_sig": []}, "epochs": [], "attempts": 0})


if __name__ == "__main__":
    unittest.main()

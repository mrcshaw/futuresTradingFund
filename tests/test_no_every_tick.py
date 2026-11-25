"""Every run copy decides its signals on the bar close (owner, 2026-11-19): calc_on_every_tick=true flipped a live
GC script long/short inside one bar until TradingView stopped it for too many alerts."""

from __future__ import annotations

import unittest

from futuresfund.strategy_team import no_every_tick, prepare_backtest

TICKY = '''//@version=5
strategy("Ticky", overlay=true, process_orders_on_close=false, calc_on_every_tick=true,
  max_bars_back=5000)
if close > open
    strategy.entry("Long", strategy.long)
'''


class NoEveryTickTests(unittest.TestCase):
    def test_it_is_switched_off(self):
        out = no_every_tick(TICKY)
        self.assertIn("calc_on_every_tick=false", out)
        self.assertNotIn("calc_on_every_tick=true", out)
        self.assertEqual(no_every_tick(out), out)

    def test_spaced_and_any_case(self):
        self.assertEqual(no_every_tick("strategy('a', calc_on_every_tick = TRUE)"), "strategy('a', calc_on_every_tick=false)")

    def test_a_script_without_it_is_unchanged(self):
        plain = '//@version=5\nstrategy("A")\nstrategy.entry("L", strategy.long)\n'
        self.assertEqual(no_every_tick(plain), plain)

    def test_every_run_copy_has_it_off(self):
        out = prepare_backtest(TICKY, "GC")
        self.assertIn("calc_on_every_tick=false", out)
        self.assertNotIn("calc_on_every_tick=true", out)


if __name__ == "__main__":
    unittest.main()

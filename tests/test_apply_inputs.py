"""A tested setting lands on the input with that exact name, never on a longer name that ends with it."""

from __future__ import annotations

import unittest

from futuresfund.strategy import _apply_inputs

SCRIPT = """//@version=6
strategy("Test", overlay=true)
flt_ema_len = input.int(9, "EMA length", minval=2, maxval=100, group="Desk entry filters")
desk_cooldown_bars = input.int(0, "Desk cooldown", minval=0)
ema_len = input.int(20, "Trend VWMA Length", minval=1)
cooldown_bars = input.int(5, "Cooldown", minval=0)
plot(ta.ema(close, ema_len))
"""


class ApplyInputsTests(unittest.TestCase):
    def test_the_exact_name_is_set(self):
        text = _apply_inputs(SCRIPT, {"ema_len": 120, "cooldown_bars": 20})
        self.assertIn('ema_len = input.int(120, "Trend VWMA Length"', text)
        self.assertIn('cooldown_bars = input.int(20, "Cooldown"', text)

    def test_a_longer_name_that_ends_with_it_is_left_alone(self):
        text = _apply_inputs(SCRIPT, {"ema_len": 120, "cooldown_bars": 20})
        self.assertIn('flt_ema_len = input.int(9, "EMA length"', text)
        self.assertIn('desk_cooldown_bars = input.int(0, "Desk cooldown"', text)

    def test_the_longer_name_is_still_set_by_its_own_name(self):
        text = _apply_inputs(SCRIPT, {"flt_ema_len": 50})
        self.assertIn('flt_ema_len = input.int(50, "EMA length"', text)
        self.assertIn('ema_len = input.int(20, "Trend VWMA Length"', text)


if __name__ == "__main__":
    unittest.main()

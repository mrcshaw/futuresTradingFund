"""A micro chart's search starts at a $50 stop and a $100 take profit. A full-size chart starts at a $500 stop."""

import unittest

from futuresfund import research_rules as rules


class MicroLadderTests(unittest.TestCase):
    def test_micro_roots(self):
        for root in ("MES", "MNQ", "MNQ1!", "CME_MINI:MES1!", "M2K", "MGC"):
            self.assertTrue(rules.is_micro(root), root)
        for root in ("ES", "NQ", "GC", "YM", ""):
            self.assertFalse(rules.is_micro(root), root)

    def test_a_micro_search_opens_at_50_and_100(self):
        from futuresfund.learn import _start_on_the_ladder

        with rules.chart_root("MES"):
            opened = _start_on_the_ladder({"stop_dollars": 250, "tp_dollars": 500, "length": 14})
            self.assertEqual(rules.stop_checkpoints("stop_dollars"), [10.0, 25.0, 50.0, 75.0, 100.0, 150.0, 200.0, 300.0, 400.0, 500.0])
        # The micro opens at its $10 rung (a tenth of the full-size $100, owner 2026-11-18) and the take profit
        # at the first micro target above it.
        self.assertEqual(opened, {"stop_dollars": 10, "tp_dollars": 50, "length": 14})

    def test_a_micro_stop_walks_50_100_150(self):
        from futuresfund.learn import _raise_stop_hundred

        with rules.chart_root("MNQ"):
            first = _raise_stop_hundred({"stop_dollars": 50, "tp_dollars": 75}, "stop_dollars", set(), 50_000.0)
            second = _raise_stop_hundred(first, "stop_dollars", set(), 50_000.0)
            top = _raise_stop_hundred({"stop_dollars": 500, "tp_dollars": 750}, "stop_dollars", set(), 50_000.0)
            self.assertEqual(rules.exit_step("stop_dollars"), 5.0)
            self.assertEqual(rules.exit_cap("stop_dollars"), 500.0)
        self.assertEqual(first["stop_dollars"], 75)
        self.assertEqual(second["stop_dollars"], 100)
        self.assertIsNone(top)

    def test_a_full_size_chart_uses_its_own_ladder(self):
        from futuresfund.learn import _start_on_the_ladder

        with rules.chart_root("ES"):
            opened = _start_on_the_ladder({"stop_dollars": 250, "tp_dollars": 500})
            self.assertEqual(rules.stop_checkpoints("stop_dollars"), [100.0, 250.0, 500.0, 750.0, 1000.0, 1500.0, 2000.0, 3000.0, 4000.0, 5000.0])
        # The stop opens at the first rung and the take profit is lifted above it.
        self.assertEqual(opened, {"stop_dollars": 100, "tp_dollars": 500})
        self.assertIn("$100, $250, $500, $750, $1,000, $1,500, $2,000, $3,000, $4,000, and $5,000", rules.ladder_text("ES"))
        self.assertIn("$10, $25, $50, $75, $100, $150, $200, $300, $400, and $500", rules.ladder_text("MES"))

    def test_the_root_ends_with_the_block(self):
        with rules.chart_root("MES"):
            self.assertTrue(rules.is_micro())
        self.assertFalse(rules.is_micro())


class FloorTests(unittest.TestCase):
    def test_a_250_minval_does_not_push_a_micro_stop_back_up(self):
        from futuresfund.learn import _clamp_plan, _input_bounds

        facts = {"inputs": [
            {"name": "stop_dollars", "min": 250, "max": 700},
            {"name": "tp_dollars", "min": 250, "max": None},
            {"name": "length", "min": 5, "max": 50},
        ]}
        bounds = _input_bounds(facts)
        self.assertEqual(bounds["stop_dollars"], (10, 700))
        self.assertEqual(bounds["length"], (5, 50))
        self.assertEqual(_clamp_plan({"stop_dollars": 50, "tp_dollars": 100, "length": 2}, bounds), {"stop_dollars": 50, "tp_dollars": 100, "length": 5})

    def test_the_risk_block_minval_is_lowered_to_50(self):
        from futuresfund.strategy_team import open_exit_floor, prepare_backtest

        text = 'stop_dollars      = input.int(250, "Stop ($)", minval=250, maxval=700)\ntp_dollars = input.int(500, "Take Profit ($)", minval=250)\nlength = input.int(14, "Length", minval=250)\n'
        lowered = open_exit_floor(text)
        self.assertIn('input.int(250, "Stop ($)", minval=10, maxval=700)', lowered)
        self.assertIn('input.int(500, "Take Profit ($)", minval=10)', lowered)
        self.assertIn('"Length", minval=250', lowered)
        script = "\n".join([
            "//@version=5",
            'strategy("Micro", overlay=true, initial_capital=50000)',
            'pv = input.float(50, "Point Value ($)")',
            'stop_dollars = input.int(250, "Stop ($)", minval=250, maxval=700)',
            'tp_dollars = input.int(500, "Take Profit ($)", minval=250)',
            "if strategy.position_size != 0 and not na(stop_dollars)",
            "    if strategy.openprofit <= -stop_dollars",
            '        strategy.close_all(comment="Open P&L > SL Risk")',
            "",
        ])
        prepared = prepare_backtest(script, "MES")
        # The run copy's maxval is lifted to the stop cap (risk_style.STOP_CAP).
        self.assertIn('minval=10, maxval=5000', prepared)
        self.assertIn('pv = input.float(5, "Point Value ($)")', prepared)



# Counting on the micro is switched off on the desk (micro_account.COUNT_ON_MICRO, owner 2026-11-12).
# These tests keep checking that switchable workflow, so they turn it on for this module.
_SAVED_SWITCH = None


def setUpModule():
    global _SAVED_SWITCH
    from futuresfund import micro_account

    _SAVED_SWITCH = micro_account.COUNT_ON_MICRO
    micro_account.COUNT_ON_MICRO = True


def tearDownModule():
    from futuresfund import micro_account

    micro_account.COUNT_ON_MICRO = _SAVED_SWITCH


if __name__ == "__main__":
    unittest.main()

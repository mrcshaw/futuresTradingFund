"""A micro chart's ladder is a tenth of the full-size one: stops of $10 to $100, the cap $100, the take profit 2.0 to 3.0 times the stop."""

import unittest

from futuresfund import research_rules as rules


class MicroLadderTests(unittest.TestCase):
    def test_micro_roots(self):
        for root in ("MES", "MNQ", "MNQ1!", "CME_MINI:MES1!", "M2K", "MGC"):
            self.assertTrue(rules.is_micro(root), root)
        for root in ("ES", "NQ", "GC", "YM", ""):
            self.assertFalse(rules.is_micro(root), root)

    def test_a_micro_search_opens_at_10_and_20_when_the_script_is_off_the_rules(self):
        from futuresfund.learn import _start_on_the_ladder

        with rules.chart_root("MES"):
            opened = _start_on_the_ladder({"stop_dollars": 250, "tp_dollars": 500, "length": 14})
            kept = _start_on_the_ladder({"stop_dollars": 50, "tp_dollars": 100, "length": 14})
            self.assertEqual(rules.exit_ladder("stop_dollars"), [10.0, 25.0, 50.0, 75.0, 100.0])
        # A $250 stop is above the micro's $100 cap, so the pair opens at the first micro pair: $10 with a $20 take profit.
        self.assertEqual(opened, {"stop_dollars": 10, "tp_dollars": 20, "length": 14})
        # A pair inside the rules stands.
        self.assertEqual(kept, {"stop_dollars": 50, "tp_dollars": 100, "length": 14})

    def test_a_micro_stop_walks_75_100_and_stops_at_the_cap(self):
        from futuresfund.learn import _raise_stop_hundred

        with rules.chart_root("MNQ"):
            first = _raise_stop_hundred({"stop_dollars": 50, "tp_dollars": 100}, "stop_dollars", set(), 50_000.0)
            second = _raise_stop_hundred(first, "stop_dollars", set(), 50_000.0)
            top = _raise_stop_hundred(second, "stop_dollars", set(), 50_000.0)
            self.assertEqual(rules.exit_step("stop_dollars"), 5.0)
            self.assertEqual(rules.exit_cap("stop_dollars"), 100.0)
        # The take profit follows the stop at the pair's multiple.
        self.assertEqual(first, {"stop_dollars": 75, "tp_dollars": 150})
        self.assertEqual(second, {"stop_dollars": 100, "tp_dollars": 200})
        self.assertIsNone(top)

    def test_a_full_size_chart_uses_its_own_ladder(self):
        from futuresfund.learn import _start_on_the_ladder

        with rules.chart_root("ES"):
            opened = _start_on_the_ladder({"stop_dollars": 250, "tp_dollars": 500})
            self.assertEqual(rules.exit_ladder("stop_dollars"), [100.0, 250.0, 500.0, 750.0, 1000.0])
        # The desk's old template pair, $250 with a $500 take profit, is inside the rules and stands.
        self.assertEqual(opened, {"stop_dollars": 250, "tp_dollars": 500})
        self.assertIn("$100, $250, $500, $750, and $1,000", rules.ladder_text("ES"))
        self.assertIn("$10, $25, $50, $75, and $100", rules.ladder_text("MES"))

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
        # The run copy's maxval is the chart's stop cap, $100 on a micro (risk_style.stop_cap), and the $250 default comes down with it.
        self.assertIn('stop_dollars = input.int(100, "Stop ($)", minval=10, maxval=100)', prepared)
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

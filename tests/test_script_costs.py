"""The desk's trading costs on a script that declares none (owner, 2026-11-09)."""

import math
import unittest

from futuresfund.strategy_team import STANDARD_COMMISSION, ensure_costs, prepare_backtest

BARE = (
    '//@version=6\n'
    'strategy("Bare", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, default_qty_value=1)\n'
    'if ta.crossover(close, ta.sma(close, 5))\n    strategy.entry("L", strategy.long)\n'
    'if ta.crossunder(close, ta.sma(close, 5))\n    strategy.close("L")\n'
)
OWN = (
    '//@version=6\n'
    'strategy("Own", overlay=true, commission_type=strategy.commission.cash_per_contract, commission_value=2.25, slippage=2)\n'
    'plot(close)\n'
)


class EnsureCostsTests(unittest.TestCase):
    def test_a_script_without_costs_gets_the_desk_costs(self):
        text = ensure_costs(BARE)
        self.assertIn(
            "default_qty_value=1, commission_type=strategy.commission.cash_per_contract, commission_value=5.50, slippage=1)", text)
        self.assertEqual(text.replace(", commission_type=strategy.commission.cash_per_contract, commission_value=5.50, slippage=1", ""), BARE)

    def test_costs_the_script_sets_stay_as_written(self):
        self.assertEqual(ensure_costs(OWN), OWN)

    def test_only_the_missing_cost_is_added(self):
        no_slip = OWN.replace(", slippage=2", "")
        self.assertIn("commission_value=2.25, slippage=1)", ensure_costs(no_slip))
        no_fee = OWN.replace(", commission_value=2.25", "")
        text = ensure_costs(no_fee)
        self.assertIn("slippage=2, commission_value=5.50)", text)
        self.assertEqual(text.count("commission_type="), 1)

    def test_a_percent_type_without_a_value_becomes_per_contract(self):
        text = ensure_costs('//@version=6\nstrategy("P", commission_type=strategy.commission.percent)\nplot(close)\n')
        self.assertIn('strategy("P", commission_type=strategy.commission.cash_per_contract, commission_value=5.50, slippage=1)', text)

    def test_a_declaration_over_several_lines_and_a_commented_one(self):
        source = (
            '//@version=6\n// strategy("Old", overlay=true)\n'
            'strategy("Multi",\n     overlay=true,\n     pyramiding=0)\nplot(close)\n'
        )
        text = ensure_costs(source)
        self.assertIn('// strategy("Old", overlay=true)\n', text)
        self.assertIn("pyramiding=0, commission_type=strategy.commission.cash_per_contract, commission_value=5.50, slippage=1)", text)
        self.assertEqual(ensure_costs(text), text)

    def test_an_indicator_is_left_alone(self):
        source = '//@version=6\nindicator("I")\nplot(close)\n'
        self.assertEqual(ensure_costs(source), source)

    def test_research_copies_pay_costs_and_tradingview_copies_stay_as_written(self):
        from futuresfund.backtrader_engine import script_as_run

        self.assertIn(f"commission_value={STANDARD_COMMISSION:.2f}", prepare_backtest(BARE, "NQ"))
        self.assertIn("commission_value=5.50, slippage=1", script_as_run(BARE, None, "NQ"))
        self.assertEqual(script_as_run(BARE, None, "NQ", as_written=True), BARE)
        self.assertIn("commission_value=2.25, slippage=2", script_as_run(OWN, None, "NQ"))


class EngineCostTests(unittest.TestCase):
    def test_each_trade_pays_both_commissions_and_a_tick_on_each_market_fill(self):
        from futuresfund.backtrader_engine import Bar
        from futuresfund.pinets_engine import run_pinets

        bars = [Bar(1_700_003_600 + k * 300, 5000 + math.sin(k / 3) * 5, 5001 + math.sin(k / 3) * 5, 4999 + math.sin(k / 3) * 5,
                    5000 + math.sin(k / 2.7) * 5, 10) for k in range(150)]
        free = run_pinets(BARE, bars, "5m", "ES")
        paid = run_pinets(ensure_costs(BARE), bars, "5m", "ES")
        self.assertTrue(free)
        self.assertEqual([t["entry_time"] for t in paid], [t["entry_time"] for t in free])
        # ES: $5.50 a side twice, and one $12.50 tick on the market entry and on the market exit.
        for before, after in zip(free, paid):
            self.assertAlmostEqual(before["pnl"] - after["pnl"], 2 * 5.5 + 2 * 12.5, places=2)

    def test_the_live_runtime_charges_the_same_costs(self):
        from futuresfund.backtrader_engine import Bar
        from futuresfund.pine_runtime import run_pine

        bars = [Bar(1_700_003_600 + k * 300, 5000 + math.sin(k / 3) * 5, 5001 + math.sin(k / 3) * 5, 4999 + math.sin(k / 3) * 5,
                    5000 + math.sin(k / 2.7) * 5, 10) for k in range(150)]
        free = run_pine(BARE, bars, root="ES", timeframe="5m")
        paid = run_pine(ensure_costs(BARE), bars, root="ES", timeframe="5m")
        self.assertTrue(free)
        for before, after in zip(free, paid):
            self.assertAlmostEqual(before["pnl"] - after["pnl"], 36.0, places=2)


if __name__ == "__main__":
    unittest.main()

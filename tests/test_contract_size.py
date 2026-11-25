"""How many contracts a script trades: not searched on a full-size chart counted on its micro, up to 10 on a micro chart."""

import unittest

from futuresfund import contract_size
from futuresfund.strategy import _apply_inputs

SCRIPT = (
    '//@version=6\n'
    'strategy("Sized", overlay=true,\n'
    '  initial_capital=50000, default_qty_type=strategy.fixed, default_qty_value=1)\n'
    'fast = input.int(9, "Fast")\n'
    'if ta.crossover(close, ta.sma(close, fast))\n'
    '    strategy.entry("L", strategy.long)\n'
)


class ContractSizeTests(unittest.TestCase):
    def test_micro_charts_may_trade_ten_and_a_chart_counted_on_its_micro_is_not_searched(self):
        self.assertEqual(contract_size.contract_limit("MES"), 10)
        self.assertEqual(contract_size.contract_limit("M2K"), 10)
        # The size on ES, NQ, YM and GC is solved in micros, so the count stays at the script's own.
        for root in ("ES", "NQ", "YM", "GC", "ES1!"):
            self.assertEqual(contract_size.contract_limit(root), 1, root)
        # A full-size chart with no micro on the desk keeps the old limit.
        self.assertEqual(contract_size.contract_limit("CL"), 5)

    def test_the_prepared_copy_gets_a_contracts_input(self):
        text = contract_size.promote_contracts(SCRIPT, "MES")
        self.assertIn('trade_contracts = input.int(1, "Contracts", minval=1, maxval=10', text)
        self.assertEqual(contract_size.contracts_of(text), 1)
        # Promoting again changes nothing.
        self.assertEqual(contract_size.promote_contracts(text, "MES"), text)

    def test_a_searched_value_sets_the_header(self):
        text = _apply_inputs(contract_size.promote_contracts(SCRIPT, "MES"), {"trade_contracts": 7})
        self.assertIn("default_qty_value=7)", text)
        self.assertIn("input.int(7,", text)

    def test_the_count_stays_inside_the_limit(self):
        text = _apply_inputs(contract_size.promote_contracts(SCRIPT, "ES"), {"trade_contracts": 40})
        self.assertIn("default_qty_value=1)", text)
        text = _apply_inputs(contract_size.promote_contracts(SCRIPT, "CL"), {"trade_contracts": 40})
        self.assertIn("default_qty_value=5)", text)

    def test_a_script_that_trades_two_contracts_keeps_two_on_a_full_size_chart(self):
        two = SCRIPT.replace("default_qty_value=1", "default_qty_value=2")
        text = contract_size.promote_contracts(two, "ES")
        self.assertIn('trade_contracts = input.int(2, "Contracts", minval=1, maxval=2', text)
        self.assertIn("default_qty_value=2)", text)

    def test_a_header_without_a_size_gets_one(self):
        bare = SCRIPT.replace(", default_qty_type=strategy.fixed, default_qty_value=1", "")
        text = _apply_inputs(contract_size.promote_contracts(bare, "M2K"), {"trade_contracts": 4})
        self.assertIn("initial_capital=50000, default_qty_value=4)", text)

    def test_a_script_sized_by_percent_is_left_as_written(self):
        percent = SCRIPT.replace("strategy.fixed, default_qty_value=1", "strategy.percent_of_equity, default_qty_value=10")
        self.assertEqual(contract_size.promote_contracts(percent, "MES"), percent)

    def test_the_search_does_not_drop_the_contracts_input_as_unread(self):
        from futuresfund.script_diagnosis import unread_inputs

        self.assertNotIn("trade_contracts", unread_inputs(contract_size.promote_contracts(SCRIPT, "MES")))

    def test_the_backtest_copy_carries_the_input(self):
        from futuresfund.strategy_team import prepare_backtest

        self.assertIn("trade_contracts = input.int(", prepare_backtest(SCRIPT, "MES"))


if __name__ == "__main__":
    unittest.main()

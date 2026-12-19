"""What a share costs to trade (owner, 2026-12-19: "add the stock costs").

Before this the desk had no tick size and no fee for a share, so a run of a stock script was charged a futures
tick, a quarter a side, where the real spread is a cent. A share is not a contract: it quotes in cents, a point
is a dollar, its session is 9:30 to 16:00 New York, and what it pays is the SEC's sell-leg fee on the dollars
sold rather than a commission a contract.
"""

import unittest

from futuresfund.contracts import (
    DAY_SESSION,
    SEC_FEE_PER_MILLION,
    SHARE_FEE,
    SHARE_FEE_PERCENT,
    STOCKS,
    is_stock,
    root_of,
    tick_size,
)
from futuresfund.risk_style import point_value
from futuresfund.strategy_team import STANDARD_COMMISSION, ensure_costs, stock_costs

BARE = '//@version=5\nstrategy("Bare")\nplot(close)\n'


class StockCosts(unittest.TestCase):
    def test_a_share_quotes_in_cents(self) -> None:
        self.assertEqual(tick_size("QQQ"), 0.01)
        self.assertEqual(tick_size("TQQQ"), 0.01)

    def test_a_share_has_no_multiplier(self) -> None:
        self.assertEqual(point_value("QQQ"), 1)
        self.assertEqual(point_value("TQQQ"), 1)

    def test_a_share_is_its_own_root_and_not_a_future(self) -> None:
        self.assertEqual(root_of("QQQ"), "QQQ")
        self.assertEqual(root_of("NASDAQ:TQQQ"), "TQQQ")
        self.assertTrue(is_stock("qqq"))
        self.assertFalse(is_stock("NQ"))
        # TQQQ must not be read as a futures root by its leading letters.
        self.assertNotEqual(root_of("TQQQ"), "NQ")

    def test_a_share_trades_the_regular_session(self) -> None:
        for symbol in STOCKS:
            self.assertEqual(DAY_SESSION[symbol], (9 * 60 + 30, 16 * 60))

    def test_the_fee_is_half_the_sec_rate_on_each_leg(self) -> None:
        # The fee is charged on the sell leg only, and a strategy charges both legs, so each pays half.
        self.assertAlmostEqual(SHARE_FEE_PERCENT * 2, SEC_FEE_PER_MILLION / 1_000_000 * 100, places=6)
        self.assertEqual(SHARE_FEE, 0.0)

    def test_a_share_pays_a_percentage_and_a_contract_pays_cash(self) -> None:
        self.assertEqual(stock_costs("QQQ"), ("strategy.commission.percent", SHARE_FEE_PERCENT))
        self.assertIsNone(stock_costs("NQ"))
        self.assertIsNone(stock_costs(""))

    def test_a_stock_script_is_charged_the_share_fee(self) -> None:
        text = ensure_costs(BARE, "QQQ")
        self.assertIn("commission_type=strategy.commission.percent", text)
        self.assertIn(f"commission_value={SHARE_FEE_PERCENT:.5f}", text)
        self.assertIn("slippage=1", text)
        self.assertNotIn("cash_per_contract", text)

    def test_a_futures_script_is_charged_the_contract_fee(self) -> None:
        for root in ("NQ", "ES", ""):
            text = ensure_costs(BARE, root)
            self.assertIn("commission_type=strategy.commission.cash_per_contract", text)
            self.assertIn(f"commission_value={STANDARD_COMMISSION:.2f}", text)

    def test_a_stock_script_that_sets_its_own_costs_keeps_them(self) -> None:
        own = '//@version=5\nstrategy("Own", commission_type=strategy.commission.percent, commission_value=0.01, slippage=2)\nplot(close)\n'
        self.assertEqual(ensure_costs(own, "QQQ"), own)

    def test_a_stock_script_with_a_contract_commission_is_moved_to_the_percentage(self) -> None:
        text = ensure_costs('//@version=5\nstrategy("P", commission_type=strategy.commission.cash_per_contract)\nplot(close)\n', "QQQ")
        self.assertIn("commission_type=strategy.commission.percent", text)
        self.assertNotIn("cash_per_contract", text)

    def test_a_contract_commission_is_replaced_on_a_share_not_kept(self) -> None:
        # A script written for NQ charges $5.50 a contract. On one QQQ share that is more than the trade, so the
        # kind and the figure are both replaced. This is the one declared cost a stock run does not keep.
        nq = ('//@version=5\nstrategy("NQ", commission_type=strategy.commission.cash_per_contract, '
              'commission_value=5.50, slippage=1)\nplot(close)\n')
        text = ensure_costs(nq, "QQQ")
        self.assertIn("commission_type=strategy.commission.percent", text)
        self.assertIn(f"commission_value={SHARE_FEE_PERCENT:.5f}", text)
        self.assertNotIn("5.50", text)
        self.assertNotIn("cash_per_contract", text)
        # the same script run on its own root keeps what it wrote
        self.assertEqual(ensure_costs(nq, "NQ"), nq)

    def test_a_share_script_that_charges_a_percentage_keeps_its_figure(self) -> None:
        own = '//@version=5\nstrategy("Own", commission_type=strategy.commission.percent, commission_value=0.02)\nplot(close)\n'
        self.assertIn("commission_value=0.02", ensure_costs(own, "QQQ"))

    def test_the_cent_of_slippage_is_what_the_desk_charges_a_share(self) -> None:
        # A quarter a side on a 600 dollar share is 25 times the real spread; a cent is 0.0017 percent.
        self.assertAlmostEqual(tick_size("QQQ") / 600 * 100, 0.00167, places=5)
        self.assertEqual(tick_size("NQ") / tick_size("QQQ"), 25)


if __name__ == "__main__":
    unittest.main()

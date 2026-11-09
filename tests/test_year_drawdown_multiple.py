"""The year is filed when its profit is at least three times its drawdown. Stages keep the account cushion."""

import unittest

from futuresfund import objective

LIMITS = {
    "use_drawdown": True, "use_trades": True, "use_profit": True, "use_factor": True, "use_win_rate": True,
    "min_trades": 60, "min_profit": 6000.0, "profit_factor": 1.1, "win_rate": 40.0, "size": 50000.0,
}


def _year(profit, drawdown, dips=None):
    row = {
        "net_profit": profit, "max_drawdown": drawdown, "trades": 95, "win_rate": 47.4, "profit_factor": 1.57,
        "biggest_loser": -736.0, "held_loser": -736.0, "stop_dollars": 700.0, "days": 260,
    }
    if dips is not None:
        row["dips"] = dips
    return row


class YearMultipleTests(unittest.TestCase):
    def test_a_year_that_opens_with_a_deep_dip_passes_when_profit_is_three_times_the_drawdown(self):
        # Day Shift DVB colored Back ground No trail, ES 15m: it fell $3,037 before any profit, then made $20,980.
        row = _year(20980.0, 4646.5, [[0.0, 2863.5], [245.0, 3037.0], [15094.5, 3537.0], [19509.0, 4646.5]])
        self.assertNotIn("drawdown", objective.acceptance_misses(row, limits=LIMITS))

    def test_a_year_whose_profit_barely_covers_its_drawdown_fails(self):
        # DeltaVolumeBreakOutBigGainsRisky redesign2, MNQ 5m.
        row = _year(6290.5, 5913.0)
        self.assertIn("drawdown", objective.acceptance_misses(row, limits=LIMITS))
        self.assertIn("less than 3 times the drawdown", objective.acceptance_reason(row, misses={"drawdown": 5913.0}, limits=LIMITS))

    def test_exactly_three_times_passes(self):
        self.assertTrue(objective.profit_covers_drawdown({"net_profit": 9000.0, "max_drawdown": 3000.0}))
        self.assertFalse(objective.profit_covers_drawdown({"net_profit": 8999.0, "max_drawdown": 3000.0}))

    def test_a_stage_still_uses_the_account_cushion(self):
        # Seven days down $3,037 before any profit is past the $2,500 cushion, whatever the ratio.
        row = {"net_profit": 12000.0, "max_drawdown": 3037.0, "dips": [[245.0, 3037.0]], "trades": 20,
               "win_rate": 60.0, "profit_factor": 2.0, "biggest_loser": -500.0, "held_loser": -500.0, "days": 5}
        self.assertFalse(objective.account_survives(row, 2500.0))
        self.assertIn("drawdown", objective.acceptance_misses(row, days=7, limits=LIMITS, start=2500.0))


if __name__ == "__main__":
    unittest.main()

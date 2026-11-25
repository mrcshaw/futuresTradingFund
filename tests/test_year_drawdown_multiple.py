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
        "biggest_loser": -736.0, "biggest_winner": 900.0, "held_loser": -736.0, "stop_dollars": 700.0, "days": 260,
    }
    if dips is not None:
        row["dips"] = dips
    return row


class YearMultipleTests(unittest.TestCase):
    # The year is judged on its drawdown against the $1,000 limit, in the dollars of the chart it ran on
    # (owner, 2026-11-12); the three-times-the-drawdown rule is not acceptance any more.
    def test_a_year_that_opens_with_a_deep_dip_passes_when_the_drawdown_is_inside_the_limit(self):
        # A year on its own contract that fell $607 before any profit, then made $6,500 with a $929 drawdown.
        row = _year(6500.0, 929.3, [[0.0, 572.7], [49.0, 607.4], [3018.9, 707.4], [3901.8, 929.3]])
        row.update({"stop_dollars": 350.0, "biggest_loser": -368.0, "held_loser": -368.0})
        misses = objective.acceptance_misses(row, limits=LIMITS)
        self.assertEqual(misses, {})
        # The same year past the limit fails on its drawdown alone.
        self.assertEqual(objective.acceptance_misses({**row, "max_drawdown": 1000.01}, limits=LIMITS), {"drawdown": 1000.01})
        # A row counted on MES while that was on is read on its ES dollars again: its $700 stop is past the $500 cap.
        counted = _year(2098.0, 464.65, [[0.0, 286.35], [24.5, 303.7], [1509.45, 353.7], [1950.9, 464.65]])
        counted.update({"instrument": "ES1!", "signals_on": "ES", "trades_on": "MES", "unit_contracts": 1, "unit_risk": 72.0})
        self.assertEqual(objective.acceptance_misses(counted, limits=LIMITS).get("trade_loss"), 700.0)

    def test_a_year_whose_drawdown_at_one_micro_is_past_the_limit_fails(self):
        # DeltaVolumeBreakOutBigGainsRisky redesign2, MNQ 5m: on its own micro chart one contract already falls $5,913.
        row = _year(6290.5, 5913.0)
        row["instrument"] = "MNQ1!"
        self.assertEqual(objective.acceptance_misses(row, limits=LIMITS).get("drawdown"), 5913.0)
        self.assertIn("more than the $1,000 limit", objective.acceptance_reason(row, misses={"drawdown": 5913.0}, limits=LIMITS))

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

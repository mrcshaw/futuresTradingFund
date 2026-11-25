"""Signals on the full-size chart, trades on the micro: a tenth of the move, the micro's commission, a solved size."""

from __future__ import annotations

import unittest

from futuresfund import micro_account
from futuresfund.tv_broker import tv_metrics

LIMITS = {"micro_commission": 1.0, "risk_cap": 500.0, "max_fall": 1000.0, "max_micros": 10}


def es_trade(entry, exit_price, side="long", worst=None, best=None, size=1, day="2026-01-05"):
    """One ES trade as the engine lists it: $50 a point, $5.50 a side, excursions carrying the entry commission."""
    sign = 1.0 if side == "long" else -1.0
    gross = (exit_price - entry) * sign * 50.0 * size
    fee = 5.5 * size
    trade = {"side": side, "entry_price": entry, "exit_price": exit_price, "size": size * sign, "pnl": gross - 2 * fee,
             "entry_time": f"{day} 10:00", "exit_time": f"{day} 11:00"}
    if worst is not None:
        trade["adverse"] = min(0.0, worst) - fee
    if best is not None:
        trade["favorable"] = max(0.0, best) - fee
    return trade


def four_trades():
    # Win $989, lose $711, win $989, lose $711 on one ES contract with a $700 stop.
    return [es_trade(6000.0, 6020.0, worst=-100.0, best=1000.0, day="2026-01-05"),
            es_trade(6000.0, 5986.0, worst=-700.0, best=50.0, day="2026-01-06"),
            es_trade(6000.0, 6020.0, worst=-200.0, best=1000.0, day="2026-01-07"),
            es_trade(6000.0, 5986.0, worst=-700.0, best=0.0, day="2026-01-08")]


class UnitTradeTests(unittest.TestCase):
    def test_a_micro_keeps_a_tenth_of_the_move_and_pays_its_own_commission(self):
        # 20 ES points up is $1,000 before costs; the script's result is $989 after $5.50 a side.
        trade = es_trade(6000.0, 6020.0, worst=-250.0, best=1000.0)
        self.assertEqual(trade["pnl"], 989.0)
        unit = micro_account.unit_trade(trade, 50.0, 1.0)
        self.assertEqual(unit["pnl"], 98.0)          # $100 of move less $1 a side
        self.assertEqual(unit["adverse"], -26.0)     # a tenth of $250 against, and the entry commission
        self.assertEqual(unit["favorable"], 99.0)
        self.assertEqual(unit["full_pnl"], 989.0)
        self.assertEqual(trade["pnl"], 989.0)        # the engine's own trade is not changed

    def test_a_short_and_a_loss(self):
        trade = es_trade(6000.0, 6014.0, side="short", worst=-700.0, best=0.0)
        unit = micro_account.unit_trade(trade, 50.0, 1.0)
        self.assertEqual(unit["pnl"], -72.0)         # $70 of move and $2 of commission
        self.assertEqual(unit["adverse"], -71.0)

    def test_two_contracts_are_two_micros(self):
        unit = micro_account.unit_trade(es_trade(6000.0, 6020.0, size=2), 50.0, 1.0)
        self.assertEqual(unit["pnl"], 196.0)

    def test_a_jump_past_the_stop_shrinks_with_the_trade(self):
        trade = es_trade(6000.0, 5980.0)
        trade["jump"] = 300.0
        self.assertEqual(micro_account.unit_trade(trade, 50.0, 1.0)["jump"], 30.0)

    def test_a_trade_with_no_result_is_left_alone(self):
        open_trade = {"side": "long", "entry_price": 6000.0, "size": 1}
        self.assertEqual(micro_account.unit_trade(open_trade, 50.0, 1.0), open_trade)

    def test_a_trade_with_no_prices_keeps_a_tenth_of_its_result(self):
        unit = micro_account.unit_trade({"side": "long", "pnl": 500.0, "size": 1}, 50.0, 1.0)
        self.assertEqual(unit["pnl"], 48.0)


class SolveTests(unittest.TestCase):
    def test_the_risk_on_one_micro_is_a_tenth_of_the_stop_and_both_commissions(self):
        self.assertEqual(micro_account.unit_risk(1500, 1, 1.0), 152.0)
        self.assertEqual(micro_account.unit_risk(700, 2, 1.0), 144.0)
        self.assertEqual(micro_account.unit_risk(250, 1, 1.0), 27.0)

    def test_a_script_with_no_dollar_stop_is_judged_on_its_largest_loss(self):
        self.assertEqual(micro_account.unit_risk(None, 1, 1.0, worst_loss=-81.5), 81.5)
        self.assertIsNone(micro_account.unit_risk(None, 1, 1.0, worst_loss=40.0))
        self.assertIsNone(micro_account.unit_risk(None, 1, 1.0))

    def test_the_size_is_the_most_micros_inside_both_limits(self):
        # A $1,500 stop is $152 a micro: three micros stay under $500.
        self.assertEqual(micro_account.solve_micros(152.0, 100.0, 500.0, 1000.0, 10), 3)
        # $72 a trade allows six; a $350 drawdown allows two under $1,000.
        self.assertEqual(micro_account.solve_micros(72.0, 350.0, 500.0, 1000.0, 10), 2)
        self.assertEqual(micro_account.solve_micros(27.0, 60.0, 500.0, 1000.0, 10), 10)   # never more than a full contract
        self.assertEqual(micro_account.solve_micros(100.0, 500.0, 500.0, 1000.0, 10), 2)  # exactly on both limits

    def test_a_run_that_breaks_a_limit_at_one_micro_stays_at_one(self):
        self.assertEqual(micro_account.solve_micros(72.0, 1200.0, 500.0, 1000.0, 10), 1)
        self.assertEqual(micro_account.solve_micros(752.0, 100.0, 500.0, 1000.0, 10), 1)

    def test_no_risk_and_no_fall_take_the_most_micros(self):
        self.assertEqual(micro_account.solve_micros(None, 0.0, 500.0, 1000.0, 10), 10)


class RatioTests(unittest.TestCase):
    def row(self, **kept):
        return {"trades_on": "MES", "unit_risk": 152.0, "unit_contracts": 1, **kept}

    def test_the_ratio_is_profit_over_the_drawdown(self):
        self.assertEqual(micro_account.ratio_of(self.row(net_profit=2400.0, max_drawdown=400.0), LIMITS), 6.0)

    def test_the_drawdown_is_never_less_than_two_losing_trades(self):
        # $152 a trade: two of them are $304, so a $90 drawdown counts as $304.
        self.assertEqual(micro_account.ratio_of(self.row(net_profit=912.0, max_drawdown=90.0), LIMITS), 3.0)

    def test_on_a_micro_the_drawdown_is_never_less_than_a_tenth_of_the_limit(self):
        # $27 a trade and a $20 drawdown: ten micros is the most, so the drawdown counts as $100.
        row = self.row(unit_risk=27.0, net_profit=500.0, max_drawdown=20.0)
        self.assertEqual(micro_account.ratio_of(row, LIMITS), 5.0)
        # The ratio times the drawdown limit is the profit at the solved size.
        self.assertEqual(micro_account.sized(row, LIMITS)["net_profit"], 5000.0)

    def test_a_loss_is_measured_on_the_risk_alone(self):
        shallow = micro_account.ratio_of(self.row(net_profit=-304.0, max_drawdown=310.0), LIMITS)
        deep = micro_account.ratio_of(self.row(net_profit=-304.0, max_drawdown=900.0), LIMITS)
        self.assertEqual((shallow, deep), (-1.0, -1.0))

    def test_a_row_on_its_own_contract_uses_its_stop_times_its_contracts(self):
        row = {"net_profit": 3000.0, "max_drawdown": 500.0, "stop_dollars": 150.0, "params": {"trade_contracts": 2}}
        # $300 of risk: two losing trades are $600, more than the $500 drawdown.
        self.assertEqual(micro_account.ratio_of(row, LIMITS), 5.0)

    def test_no_profit_figure_is_no_ratio(self):
        self.assertIsNone(micro_account.ratio_of({"max_drawdown": 10.0}, LIMITS))
        self.assertIsNone(micro_account.ratio_of(None, LIMITS))


class SizedTests(unittest.TestCase):
    def test_a_micro_row_is_multiplied_by_the_solved_number(self):
        row = {"trades_on": "MES", "unit_risk": 152.0, "unit_contracts": 1, "net_profit": 1200.0, "max_drawdown": 300.0}
        self.assertEqual(micro_account.sized(row, LIMITS),
                         {"micros": 3, "times": 3, "risk": 456.0, "net_profit": 3600.0, "max_drawdown": 900.0})

    def test_the_drawdown_limit_can_hold_the_size_under_the_risk_limit(self):
        row = {"trades_on": "MES", "unit_risk": 72.0, "unit_contracts": 1, "net_profit": 900.0, "max_drawdown": 450.0}
        self.assertEqual(micro_account.sized(row, LIMITS)["micros"], 2)

    def test_a_script_that_trades_two_contracts_counts_two_micros_each_time(self):
        row = {"trades_on": "MNQ", "unit_risk": 60.0, "unit_contracts": 2, "net_profit": 500.0, "max_drawdown": 100.0}
        at = micro_account.sized(row, LIMITS)
        self.assertEqual((at["times"], at["micros"]), (5, 10))     # ten micros is the most

    def test_new_limits_change_the_size_of_a_stored_row(self):
        row = {"trades_on": "MES", "unit_risk": 152.0, "unit_contracts": 1, "net_profit": 1200.0, "max_drawdown": 300.0}
        self.assertEqual(micro_account.sized(row, dict(LIMITS, max_fall=700.0))["micros"], 2)
        self.assertEqual(micro_account.sized(row, dict(LIMITS, risk_cap=310.0))["micros"], 2)

    def test_a_row_on_its_own_contract_is_read_as_it_stands(self):
        row = {"net_profit": 800.0, "max_drawdown": 200.0, "stop_dollars": 100.0}
        self.assertEqual(micro_account.sized(row, LIMITS),
                         {"micros": None, "times": 1, "risk": 100.0, "net_profit": 800.0, "max_drawdown": 200.0})

    def test_the_months_to_pass_the_evaluation(self):
        # $18,000 a year at its size is $1,500 a month; four like it make $6,000 in one month.
        row = {"trades_on": "MES", "unit_risk": 152.0, "unit_contracts": 1, "net_profit": 6000.0, "max_drawdown": 320.0}
        self.assertEqual(micro_account.sized(row, LIMITS)["net_profit"], 18000.0)
        self.assertEqual(micro_account.months_to_pass(row, limits=LIMITS), 1.0)
        self.assertEqual(micro_account.months_to_pass(dict(row, net_profit=1500.0), limits=LIMITS), 4.0)
        self.assertIsNone(micro_account.months_to_pass(dict(row, net_profit=-5.0), limits=LIMITS))
        self.assertEqual(micro_account.goal_ratio(LIMITS), 18.0)


class PriceRunTests(unittest.TestCase):
    def test_a_full_size_run_is_counted_on_one_micro(self):
        trades = four_trades()
        unit, gained = micro_account.price_run(trades, "ES", 700, LIMITS)
        one = tv_metrics(unit)
        # One micro: +98, -72, +98, -72 = $52. The drawdown is $93: from the $98 high to the third trade's
        # worst open price ($26 banked less $21 against), as the engine counts an open trade's dip.
        self.assertEqual(one["net_profit"], 52.0)
        self.assertEqual(one["max_drawdown"], 93.0)
        self.assertEqual((gained["signals_on"], gained["trades_on"]), ("ES", "MES"))
        self.assertEqual(gained["unit_risk"], 72.0)
        self.assertEqual(gained["unit_contracts"], 1)
        self.assertEqual(gained["micros"], 6)                 # $72 a trade allows six; the drawdown allows ten
        self.assertEqual(gained["risk"], 432.0)
        self.assertEqual(gained["sized"], {"net_profit": 312.0, "max_drawdown": 558.0})
        self.assertEqual(gained["ratio"], round(52.0 / 144.0, 3))   # two losing trades are more than the drawdown
        self.assertEqual(gained["full_size"]["net_profit"], tv_metrics(trades)["net_profit"])
        self.assertEqual(set(gained), set(micro_account.ROW_KEYS))
        self.assertEqual(trades[0]["pnl"], 989.0)             # the engine's own trades are not changed

    def test_the_drawdown_limit_caps_the_size(self):
        _unit, gained = micro_account.price_run(four_trades(), "ES1!", 700, dict(LIMITS, max_fall=200.0))
        self.assertEqual(gained["micros"], 2)

    def test_a_micro_or_an_unknown_contract_is_left_as_it_is(self):
        trades = four_trades()
        for name in ("MES", "MNQ1!", "ZB"):
            same, gained = micro_account.price_run(trades, name, 700, LIMITS)
            self.assertIs(same, trades)
            self.assertIsNone(gained)

    def test_a_run_with_no_trades_is_still_sized_by_its_stop(self):
        unit, gained = micro_account.price_run([], "NQ", 1500, LIMITS)
        self.assertEqual(unit, [])
        self.assertEqual(gained["trades_on"], "MNQ")
        self.assertEqual(gained["micros"], 3)                 # $152 a trade

    def test_a_script_with_no_stop_is_sized_by_its_largest_loss(self):
        _unit, gained = micro_account.price_run(four_trades(), "ES", None, LIMITS)
        self.assertEqual(gained["unit_risk"], 72.0)


class ViewTests(unittest.TestCase):
    def test_a_row_filed_in_full_size_dollars_is_repriced_from_its_totals(self):
        filed = {"contract": "ES1!", "timeframe": "15m", "net_profit": 8900.0, "max_drawdown": 3000.0, "trades": 100,
                 "stop_dollars": 700.0, "biggest_loser": -711.0, "profit_factor": 1.6,
                 "spans": {"365": {"net_profit": 8900.0, "trades": 100}},
                 "weekly": {"worst_week": -900.0, "weeks": 52}, "params": {"trade_contracts": 1}}
        shown = micro_account.view(filed, LIMITS)
        # $8,900 plus $1,100 of commission is $10,000 of move: a tenth is $1,000, less $200 of micro commission.
        self.assertEqual(shown["net_profit"], 800.0)
        self.assertEqual(shown["max_drawdown"], 300.0)
        self.assertEqual(shown["biggest_loser"], -71.1)
        self.assertEqual(shown["spans"]["365"], {"net_profit": 890.0, "trades": 100})
        self.assertEqual(shown["weekly"], {"worst_week": -90.0, "weeks": 52})
        self.assertEqual((shown["signals_on"], shown["trades_on"], shown["repriced"]), ("ES", "MES", True))
        self.assertEqual(shown["unit_risk"], 72.0)
        self.assertEqual(shown["micros"], 3)                  # the $1,000 drawdown limit allows three
        self.assertEqual(shown["sized"], {"net_profit": 2400.0, "max_drawdown": 900.0})
        self.assertEqual(shown["full_size"], {"net_profit": 8900.0, "max_drawdown": 3000.0})
        self.assertEqual(shown["profit_factor"], 1.6)         # kept as stored
        self.assertEqual(filed["net_profit"], 8900.0)         # the stored row is not changed

    def test_a_row_counted_on_a_micro_is_sized_again_under_todays_limits(self):
        row = {"contract": "ES1!", "trades_on": "MES", "signals_on": "ES", "unit_risk": 152.0, "unit_contracts": 1,
               "net_profit": 1200.0, "max_drawdown": 300.0, "micros": 3, "sized": {"net_profit": 3600.0, "max_drawdown": 900.0}}
        shown = micro_account.view(row, dict(LIMITS, max_fall=700.0))
        self.assertEqual(shown["micros"], 2)
        self.assertEqual(shown["sized"], {"net_profit": 2400.0, "max_drawdown": 600.0})
        self.assertEqual(shown["net_profit"], 1200.0)
        self.assertNotIn("repriced", shown)

    def test_a_row_on_a_micro_chart_keeps_its_dollars(self):
        row = {"contract": "MNQ1!", "net_profit": 4000.0, "max_drawdown": 1000.0, "stop_dollars": 150.0, "trades": 80}
        shown = micro_account.view(row, LIMITS)
        self.assertEqual((shown["net_profit"], shown["max_drawdown"]), (4000.0, 1000.0))
        self.assertEqual(shown["risk"], 150.0)
        self.assertEqual(shown["ratio"], 4.0)
        self.assertNotIn("trades_on", shown)

    def test_a_row_with_no_numbers_comes_back_as_it_is(self):
        added = {"contract": "ES1!", "kind": "Added"}
        self.assertEqual(micro_account.view(added, LIMITS), added)
        self.assertIsNone(micro_account.view(None, LIMITS))


class NameTests(unittest.TestCase):
    def test_the_names(self):
        self.assertEqual(micro_account.root_name("es1!"), "ES")
        self.assertEqual(micro_account.root_name("NQ 12-26"), "NQ")
        self.assertEqual(micro_account.micro_of("GC1!"), "MGC")
        self.assertIsNone(micro_account.micro_of("MGC"))
        self.assertTrue(micro_account.signal_root("YM"))
        self.assertFalse(micro_account.signal_root("MYM"))
        row = {"trades_on": "MES", "unit_risk": 152.0, "unit_contracts": 1, "net_profit": 10.0, "max_drawdown": 5.0}
        self.assertEqual(micro_account.size_text(row, LIMITS), "3 MES")
        self.assertEqual(micro_account.size_text({"net_profit": 1.0}, LIMITS), "")

    def test_saved_numbers_replace_the_defaults_and_bad_ones_do_not(self):
        chosen = micro_account.settings({"micro_commission": 0.5, "risk_cap": "400", "max_fall": None, "max_micros": 0})
        self.assertEqual(chosen, {"micro_commission": 0.5, "risk_cap": 400.0, "max_fall": 1000.0, "max_micros": 10})
        self.assertEqual(micro_account.settings({"micro_commission": 0})["micro_commission"], 0.0)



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

"""Acceptance on micros (owner, 2026-11-12): every rule is judged at the solved size, the search steers by the profit,
and a year needs at least 60 percent of its months to make money (owner, 2026-11-13)."""

from __future__ import annotations

import unittest
from unittest import mock

from futuresfund import micro_account, objective

# The boxes as the design saves them. Passed in, or patched over the book, so the desk's own book is never read.
LIMITS = {
    "min_profit": 3000.0, "profit_factor": 1.1, "min_trades": 50, "win_rate": 0.0, "goal": "min_profit",
    "use_profit": True, "use_factor": True, "use_trades": True, "use_drawdown": True, "use_win_rate": False,
    "risk_cap": 500.0, "max_fall": 1000.0, "max_micros": 10, "micro_commission": 1.0, "min_profit_micro": 12000.0,
}
# Twelve calendar months of a year, every one of them up; the same year with four months down (8 of 12, 66.7
# percent, passes); and with five down (7 of 12, 58.3 percent, under the 60 percent rule).
UP_MONTHS = {f"2026-{month:02d}": 100.0 for month in range(1, 13)}
EIGHT_UP = {**UP_MONTHS, "2026-03": -40.0, "2026-05": -40.0, "2026-07": -40.0, "2026-09": -40.0}
DOWN_MONTH = {**EIGHT_UP, "2026-11": -40.0}


def micro(profit=1200.0, drawdown=300.0, trades=80, risk=152.0, **extra):
    """A year on the ES chart counted on one MES: a $1,500 stop is $152 of risk on one micro."""
    row = {
        "instrument": "ES", "timeframe": "5m", "signals_on": "ES", "trades_on": "MES", "unit_contracts": 1,
        "unit_risk": risk, "micro_commission": 1.0, "stop_dollars": 1500, "net_profit": profit,
        "max_drawdown": drawdown, "trades": trades, "days": 260, "profit_factor": 1.4, "win_rate": 30.0,
    }
    row.update(extra)
    return row


def own(profit=12400.0, drawdown=850.0, trades=90, stop=150, contracts=2, **extra):
    """A year on the MES chart itself: its dollars and its size are its own."""
    row = {
        "instrument": "MES", "timeframe": "5m", "stop_dollars": stop, "params": {"stop_dollars": stop, "trade_contracts": contracts},
        "net_profit": profit, "max_drawdown": drawdown, "trades": trades, "days": 260, "profit_factor": 1.3, "win_rate": 30.0,
    }
    row.update(extra)
    return row


def legacy(profit=40000.0, drawdown=6000.0, **extra):
    """A year stored in full-size dollars on the ES chart: 200 trades at $5.50 a side, a $700 stop."""
    row = {
        "instrument": "ES", "contract": "ES1!", "timeframe": "15m", "stop_dollars": 700, "net_profit": profit,
        "max_drawdown": drawdown, "trades": 200, "days": 260, "profit_factor": 1.5, "win_rate": 45.0, "biggest_loser": -711.0,
        "biggest_winner": 1500.0,
    }
    row.update(extra)
    return row


def misses(row, **named):
    return objective.acceptance_misses(row, limits=named.pop("limits", LIMITS), **named)


class SavedBook(unittest.TestCase):
    """Functions that take no limits read the book; these tests give them LIMITS in its place."""

    def setUp(self):
        patcher = mock.patch("futuresfund.book.strategy_acceptance", return_value=dict(LIMITS))
        patcher.start()
        self.addCleanup(patcher.stop)


class SolvedSizeTests(unittest.TestCase):
    def test_a_one_micro_row_passes_when_three_micros_make_the_profit(self):
        row = micro()
        self.assertLess(row["net_profit"], LIMITS["min_profit"])
        at = micro_account.sized(row, LIMITS)
        self.assertEqual((at["micros"], at["risk"], at["net_profit"], at["max_drawdown"]), (3, 456.0, 3600.0, 900.0))
        self.assertEqual(misses(row), {})

    def test_the_profit_is_missed_at_the_solved_size_and_recorded_there(self):
        # The sliding scale (owner, 2026-11-13): the profit misses at or under 75% of the $3,000 box, $2,250.
        self.assertEqual(misses(micro(profit=750.0)), {"profit": 2250.0})
        self.assertEqual(misses(micro(profit=1000.0)), {})
        # Between $2,250 and $3,000 the win rate needed rises from the box (off, 0) to 65 percent:
        # $2,700 needs 26 percent and $2,400 needs 52, and this row wins 30 percent.
        self.assertEqual(misses(micro(profit=900.0)), {})
        self.assertEqual(misses(micro(profit=800.0)), {"win_rate": 30.0})
        self.assertEqual(objective.needed_win_rate(2400.0, 3000.0, LIMITS), 52.0)
        self.assertEqual(misses(micro(profit=-40.0)), {"profit": -120.0})
        # With the profit box off only a profit above $0 is asked.
        off = {**LIMITS, "use_profit": False}
        self.assertEqual(misses(micro(profit=1.0), limits=off), {})
        self.assertEqual(misses(micro(profit=0.0), limits=off), {"profit": 0.0})
        self.assertEqual(misses(micro(profit=None)), {"profit": None})

    def test_the_risk_on_one_trade_fails_only_when_one_micro_breaks_it(self):
        # $500 of risk on one micro is the limit: one micro fits and has to make the profit alone.
        self.assertEqual(misses(micro(profit=3500.0, risk=500.0)), {})
        self.assertEqual(misses(micro(profit=3500.0, risk=500.01)), {"trade_loss": 500.01})
        # A caller's loss_cap stands in for the saved risk_cap.
        self.assertEqual(misses(micro(profit=3500.0, risk=520.0), loss_cap=600.0), {})
        self.assertEqual(misses(micro(profit=3500.0, risk=300.0), loss_cap=250.0), {"trade_loss": 300.0})

    def test_a_one_micro_drawdown_above_the_limit_fails_the_drawdown(self):
        self.assertEqual(misses(micro(profit=3500.0, drawdown=1000.0)), {})
        self.assertEqual(misses(micro(profit=3500.0, drawdown=1000.01)), {"drawdown": 1000.01})
        self.assertEqual(misses(micro(profit=3500.0, drawdown=1000.01), limits={**LIMITS, "use_drawdown": False}), {})
        # A drawdown that fits is never the miss: the size comes down until it does.
        self.assertEqual(misses(micro(profit=1600.0, drawdown=450.0)), {})
        self.assertEqual(micro_account.sized(micro(profit=1600.0, drawdown=450.0), LIMITS)["micros"], 2)

    def test_the_trade_count_the_profit_factor_and_the_months(self):
        self.assertEqual(misses(micro(trades=49)), {"trades": 49.0})
        self.assertEqual(misses(micro(trades=50)), {})
        # Four trades a year is the floor with the box off.
        off = {**LIMITS, "use_trades": False}
        self.assertEqual(misses(micro(trades=3), limits=off), {"trades": 3.0})
        self.assertEqual(misses(micro(trades=4), limits=off), {})
        self.assertEqual(misses(micro(profit_factor=1.1)), {"factor": 1.1})
        self.assertEqual(misses(micro(profit_factor=1.11)), {})
        self.assertEqual(misses(micro(profit_factor=None)), {"factor": None})
        self.assertEqual(misses(micro(profit_factor=0.9), limits={**LIMITS, "use_factor": False}), {})
        # A year misses when under 60 percent of the months it covers made money; the value is the percent that did.
        down = {"weeks": 51, "weeks_up": 20, "up_share": 39.2, "weeks_down": 24, "down_share": 47.1, "by_month": dict(DOWN_MONTH)}
        self.assertEqual(misses(micro(weekly=down)), {"months_up": 58.3})
        # A flat month made no money, so it counts with the losing ones: 6 of 12 is 50 percent.
        self.assertEqual(misses(micro(weekly={**down, "by_month": {**DOWN_MONTH, "2026-01": 0.0}})), {"months_up": 50.0})
        # 8 of 12 months up (66.7 percent) passes.
        self.assertEqual(misses(micro(weekly={**down, "by_month": dict(EIGHT_UP)})), {})
        # Losing weeks are no longer a rule: every month up passes whatever the share of losing weeks.
        self.assertEqual(misses(micro(weekly={**down, "by_month": dict(UP_MONTHS)})), {})
        # Under 26 weeks is not a year, and a year measured before months were recorded passes.
        self.assertEqual(misses(micro(weekly={**down, "weeks": 25})), {})
        self.assertEqual(misses(micro(weekly={key: value for key, value in down.items() if key != "by_month"})), {})
        self.assertEqual(misses(micro(error="boom")), {"error": None})
        self.assertEqual(misses(None), {"error": None})

    def test_a_stage_is_held_to_its_share_of_the_profit_and_the_trades(self):
        # 30 days are 21 of 260 sessions: more than $242.31 and 5 trades, at the solved size.
        stage = micro(profit=81.0, drawdown=100.0, trades=5, days=21)
        self.assertEqual(micro_account.sized(stage, LIMITS)["micros"], 3)
        self.assertEqual(misses(stage, days=30), {})
        # The profit misses at or under 75% of $242.31, $181.73: 60 at 3 MES is $180.
        self.assertEqual(misses(micro(profit=60.0, drawdown=100.0, trades=4, days=21), days=30), {"profit": 180.0, "trades": 4.0})
        # $240 is inside the scale and needs a win rate of about 2 percent, so only the trades miss.
        self.assertEqual(misses(micro(profit=80.0, drawdown=100.0, trades=4, days=21), days=30), {"trades": 4.0})
        # The months wait for the year, and the same row judged without days is judged as a year.
        down = {"weeks": 51, "weeks_down": 40, "down_share": 78.4, "by_month": dict(DOWN_MONTH)}
        self.assertEqual(misses({**stage, "weekly": down}, days=30), {})
        self.assertEqual(set(misses({**stage, "weekly": down})), {"profit", "trades", "months_up"})
        # The drawdown and the risk are the year's, not scaled.
        self.assertEqual(misses(micro(profit=300.0, drawdown=1200.0, trades=5), days=30), {"drawdown": 1200.0})
        self.assertEqual(misses(micro(profit=300.0, risk=501.0, trades=5), days=7), {"trade_loss": 501.0})

    def test_a_script_that_trades_two_contracts_is_two_micros_an_entry(self):
        # One entry is 2 MES and risks $304; the limit of ten micros allows five of them, the risk allows one.
        row = micro(profit=3100.0, risk=304.0, unit_contracts=2)
        at = micro_account.sized(row, LIMITS)
        self.assertEqual((at["micros"], at["risk"]), (2, 304.0))
        self.assertEqual(misses(row), {})
        self.assertEqual(misses(micro(profit=3100.0, risk=504.0, unit_contracts=2)), {"trade_loss": 504.0})


class StoredRowTests(unittest.TestCase):
    def test_a_full_size_es_row_is_judged_after_it_is_re_priced(self):
        row = legacy()
        seen = micro_account.view(row, LIMITS)
        # A tenth of the profit with the $5.50 a side taken back out and $1.00 a side charged; a tenth of the drawdown.
        self.assertTrue(seen["repriced"])
        self.assertEqual((seen["trades_on"], seen["net_profit"], seen["max_drawdown"], seen["unit_risk"]), ("MES", 3820.0, 600.0, 72.0))
        self.assertEqual(misses(row), {})
        # The stored row is not changed.
        self.assertEqual((row["net_profit"], row["max_drawdown"]), (40000.0, 6000.0))
        self.assertNotIn("trades_on", row)

    def test_a_re_priced_row_misses_with_its_micro_dollars(self):
        self.assertEqual(misses(legacy(drawdown=12000.0)), {"drawdown": 1200.0})
        # $20,000 at full size is $1,820 on one micro, and a $600 drawdown leaves room for one micro only.
        self.assertEqual(misses(legacy(profit=20000.0)), {"profit": 1820.0})
        # With a $400 drawdown two micros fit, and two make the profit.
        self.assertEqual(misses(legacy(profit=20000.0, drawdown=4000.0)), {})

    def test_a_biggest_loss_bigger_than_the_biggest_win_misses(self):
        # Owner, 2026-11-13: the biggest losing trade may not be bigger than the biggest winning trade.
        # Both are judged in the same re-priced dollars: -$71.10 against a $50 win misses, against $71.10 passes.
        self.assertEqual(misses(legacy(biggest_winner=500.0)), {"loss_win": -71.1})
        self.assertEqual(misses(legacy(biggest_winner=711.0)), {})
        self.assertEqual(misses(legacy(biggest_winner=None)), {"loss_win": -71.1})
        # The stage windows are judged on the same rule, with the winner re-priced alongside the loser.
        span = {"30": {"net_profit": 1000.0, "trades": 20, "biggest_loser": -500.0, "biggest_winner": 400.0}}
        self.assertEqual(micro_account.view(legacy(spans=span), LIMITS)["spans"]["30"]["biggest_winner"], 40.0)
        self.assertEqual(objective.MISS_NAMES["loss_win"], "biggest loss bigger than the biggest win")
        self.assertIn("The biggest losing trade may not be bigger than the biggest winning trade.", objective.acceptance_line())
        with mock.patch("futuresfund.book.strategy_acceptance", return_value=dict(LIMITS)):
            self.assertIn(
                "The biggest losing trade was -$71, bigger than the biggest winning trade ($50), so it was not filed.",
                objective.acceptance_reason(legacy(biggest_winner=500.0)),
            )

    def test_the_same_numbers_on_a_contract_with_no_micro_are_its_own_dollars(self):
        gas = legacy(instrument="NG", contract="NG1!")
        self.assertEqual(misses(gas), {"trade_loss": 700.0, "drawdown": 6000.0})
        # Crude once had a wider cap ($10,000 a trade, owner 2026-11-18); since 2026-12-18 no stop is above $1,000 on any
        # chart, so its $700 stop breaks the $500 fixture cap like every other full-size chart's.
        crude = legacy(instrument="CL", contract="CL1!")
        self.assertEqual(misses(crude), {"trade_loss": 700.0, "drawdown": 6000.0})

    def test_a_row_on_a_micro_chart_is_judged_on_its_own_dollars(self):
        row = own()
        at = micro_account.sized(row, LIMITS)
        self.assertEqual((at["micros"], at["times"], at["risk"], at["net_profit"]), (None, 1, 300.0, 12400.0))
        self.assertEqual(misses(row), {})
        # A micro chart has its own profit box (min_profit_micro), not the full-size charts' $3,000.
        # Under the scale the profit misses at or under 75% of $12,000, $9,000; above it a win rate is asked.
        self.assertEqual(misses(own(profit=9000.0)), {"profit": 9000.0})
        self.assertEqual(misses(own(profit=11900.0)), {})
        self.assertEqual(misses(own(profit=10000.0)), {"win_rate": 30.0})
        self.assertEqual(misses(own(profit=3400.0)), {"profit": 3400.0})
        self.assertEqual(misses(own(profit=3400.0), limits={**LIMITS, "min_profit_micro": 3000.0}), {})
        self.assertEqual(misses(own(profit=1000.0, days=21), days=30), {})
        # The 30-day micro bar is $969; the profit misses at or under 75% of it ($727), and $800 needs about 45 percent.
        self.assertEqual(misses(own(profit=700.0, days=21), days=30), {"profit": 700.0})
        self.assertEqual(misses(own(profit=800.0, days=21), days=30), {"win_rate": 30.0})
        self.assertEqual(misses(own(drawdown=1100.0)), {"drawdown": 1100.0})
        # The stop times the contracts the script trades.
        self.assertEqual(misses(own(stop=300)), {"trade_loss": 600.0})
        # With no stop recorded the largest loss it took is the risk, and a row with neither is not failed on it.
        self.assertEqual(misses({"net_profit": 3400.0, "max_drawdown": 850.0, "trades": 90, "profit_factor": 1.3, "held_loser": -520.0}), {"trade_loss": 520.0})
        self.assertEqual(misses({"net_profit": 3400.0, "max_drawdown": 850.0, "trades": 90, "profit_factor": 1.3}), {})


class DroppedRuleTests(unittest.TestCase):
    def test_the_dropped_rules_no_longer_miss(self):
        boxes = {**LIMITS, "use_win_rate": True, "win_rate": 60.0}
        # 800 trades a year and a small stop with a profit factor under the old steady 1.3. The win rate is a rule
        # again (owner, 2026-11-12): with its box on a 12 percent win rate misses, with the box off it passes.
        self.assertEqual(misses(micro(trades=800, win_rate=12.0, profit_factor=1.15), limits=boxes), {"win_rate": 12.0})
        self.assertEqual(misses(micro(trades=800, win_rate=12.0, profit_factor=1.15), limits={**boxes, "use_win_rate": False}), {})
        self.assertEqual(misses(micro(trades=800, win_rate=60.0, profit_factor=1.15), limits=boxes), {})
        # Profit that does not grow from 7 to 365 days, one big week, and a week worse than the old limits.
        spans = {"7": {"net_profit": 900.0}, "30": {"net_profit": 100.0}, "90": {"net_profit": 50.0}, "365": {"net_profit": 1200.0}}
        weekly = {"weeks": 51, "weeks_up": 30, "up_share": 58.8, "weeks_down": 20, "down_share": 39.2, "top_share": 99.0, "worst_week": -9000.0}
        # The win rate box is off here: these rows are about the dropped rules alone.
        dropped = {**boxes, "use_win_rate": False}
        self.assertEqual(misses(micro(spans=spans, weekly=weekly), limits=dropped), {})
        # A profit no larger than its drawdown passes when the profit box is off.
        self.assertEqual(misses(own(profit=800.0, drawdown=850.0), limits={**dropped, "use_profit": False}), {})

    def test_the_weekly_check_is_the_45_percent_rule_alone(self):
        weekly = {"weeks": 51, "weeks_down": 26, "down_share": 51.0, "top_share": 99.0, "worst_week": -9000.0}
        self.assertEqual(objective.weekly_misses({"weekly": weekly}), {"weeks_up": 49.0})
        # steady is accepted and changes nothing: 42 percent losing weeks pass on every run.
        calm = {"weeks": 51, "weeks_down": 21, "down_share": 42.0, "top_share": 99.0, "worst_week": -9000.0}
        self.assertEqual(objective.weekly_misses({"weekly": calm}, steady=True), {})
        self.assertEqual(objective.weekly_misses({"weekly": calm}), {})

    def test_no_miss_label_and_no_public_name_left(self):
        for key in ("error", "profit", "trade_loss", "drawdown", "under_drawdown", "trades", "pace", "factor", "win_rate",
                    "growth", "weeks_up", "best_weeks", "worst_week", "loss_win"):
            self.assertIn(key, objective.MISS_NAMES)
        self.assertEqual(objective.MISS_NAMES["trade_loss"], "the risk on one trade")
        self.assertEqual(objective.MISS_NAMES["drawdown"], "drawdown")
        for name in ("steady_track", "track_of", "steady_rule_text", "profit_grows", "account_survives", "profit_covers_drawdown",
                     "stop_setting", "held_loss", "paced", "pace_gap", "win_rate_percent", "account_trade_loss_cap", "scale_goal"):
            self.assertTrue(callable(getattr(objective, name)), name)
        self.assertEqual(objective.steady_rule_text(), "")


class StageBarTests(unittest.TestCase):
    def test_the_bars_hold_the_sizing_numbers_and_the_month(self):
        year = objective.stage_bars(None, LIMITS)
        self.assertEqual((year["year_profit"], year["monthly_profit"], year["profit"]), (3000.0, 250.0, 3000.0))
        self.assertEqual((year["risk_cap"], year["max_fall"], year["max_micros"], year["micro_commission"]), (500.0, 1000.0, 10, 1.0))
        self.assertEqual((year["goal_ratio"], year["weeks_down_max"]), (18.0, 45.0))
        week = objective.stage_bars(7, LIMITS)
        self.assertAlmostEqual(week["profit"], 3000.0 * 5 / 260, places=2)
        self.assertEqual((week["risk_cap"], week["max_fall"]), (year["risk_cap"], year["max_fall"]))

    def test_the_keys_of_the_dropped_rules_stay_and_the_win_rate_box_is_carried(self):
        for days in (7, None):
            bars = objective.stage_bars(days, {**LIMITS, "use_win_rate": True, "win_rate": 40.0})
            self.assertIsNone(bars["max_trades"])
            self.assertEqual(bars["trade_loss"], 500.0)
            # The win rate box is carried from the limits; the other dropped rules stay off.
            self.assertEqual((bars["use_win_rate"], bars["under_drawdown"], bars["growth"]), (True, False, False))
            self.assertEqual(bars["win_rate"], 40.0)
            self.assertIs(objective.stage_bars(days, {**LIMITS, "use_win_rate": False})["use_win_rate"], False)
            for key in ("trades_year_max", "drawdown_start", "drawdown_target", "drawdown_share", "win_rate"):
                self.assertIn(key, bars)
            for key in ("days", "name", "year", "sessions", "share", "use_profit", "weekly_profit", "use_trades", "min_trades",
                        "library_trades", "year_trades", "weekly_trades", "floor_week", "floor_trades", "least_trades",
                        "use_drawdown", "use_factor", "profit_factor"):
                self.assertIn(key, bars)

    def test_saved_sizing_numbers_move_the_bars_and_the_check(self):
        tight = {**LIMITS, "risk_cap": 300.0, "max_fall": 600.0, "max_micros": 4}
        bars = objective.stage_bars(None, tight)
        self.assertEqual((bars["risk_cap"], bars["max_fall"], bars["max_micros"], bars["goal_ratio"]), (300.0, 600.0, 4, 30.0))
        # $152 of risk fits once under $300, so one micro has to make the year.
        self.assertEqual(misses(micro(), limits=tight), {"profit": 1200.0})
        self.assertEqual(misses(micro(profit=3100.0, drawdown=601.0), limits=tight), {"drawdown": 601.0})


class RiskTests(SavedBook):
    def test_the_risk_on_one_trade_is_at_the_solved_size(self):
        self.assertEqual(objective.trade_risk(micro()), 456.0)
        self.assertEqual(objective.trade_risk(micro(), LIMITS), 456.0)
        self.assertEqual(objective.trade_risk(own()), 300.0)
        self.assertEqual(objective.trade_risk(legacy()), 72.0)
        self.assertIsNone(objective.trade_risk({"net_profit": 10.0}))
        self.assertIsNone(objective.trade_risk(None))

    def test_the_risk_is_ok_at_or_under_the_cap(self):
        self.assertTrue(objective.trade_loss_ok(micro()))
        self.assertTrue(objective.trade_loss_ok(micro(risk=500.0)))
        self.assertFalse(objective.trade_loss_ok(micro(risk=500.01)))
        self.assertTrue(objective.trade_loss_ok(micro(risk=520.0), 600.0))
        self.assertFalse(objective.trade_loss_ok(micro(risk=300.0), 250.0))
        self.assertTrue(objective.trade_loss_ok(own(stop=250)))
        self.assertFalse(objective.trade_loss_ok(own(stop=251)))
        # A row with no stop and no loss is not held against the rule.
        self.assertTrue(objective.trade_loss_ok({"net_profit": 10.0}))
        self.assertTrue(objective.trade_loss_ok(None))

    def test_the_wrappers_follow_the_one_check(self):
        self.assertTrue(objective.passes_acceptance(micro()))
        self.assertTrue(objective.counted_success(micro(), 50000))
        self.assertTrue(objective.research_success(micro(), 50000))
        self.assertFalse(objective.passes_acceptance(micro(profit=750.0)))
        # Inside the sliding scale the win rate decides: $2,400 needs 52 percent.
        self.assertFalse(objective.passes_acceptance(micro(profit=800.0)))
        self.assertTrue(objective.passes_acceptance(micro(profit=800.0, win_rate=52.0)))
        self.assertTrue(objective.stage_passed(micro(profit=81.0, drawdown=100.0, trades=5, days=21), 30))
        self.assertFalse(objective.stage_passed(micro(profit=60.0, drawdown=100.0, trades=5, days=21), 30))
        self.assertEqual(objective.acceptance_summary(micro(profit=3500.0, risk=501.0, drawdown=1001.0)), "the risk on one trade, drawdown")


class RankTests(SavedBook):
    def test_the_rank_is_tier_then_profit_then_trades(self):
        rank = objective.research_rank
        made = micro()
        # The second key is the profit the row is seen with (one MES here), not the ratio.
        self.assertEqual(rank(made), (3, 1200.0, 80.0))
        self.assertEqual(rank(made)[1], micro_account.view(made, LIMITS)["net_profit"])
        self.assertEqual(rank(micro(profit=-150.0))[0], 2)
        self.assertEqual(rank(micro(risk=501.0))[0], 1)
        self.assertEqual(rank(micro(trades=3))[0], 0)
        self.assertEqual(rank({"net_profit": 0.0, "max_drawdown": 0.0, "trades": 0}), (0, objective.NO_RATIO, 0.0))
        self.assertEqual(rank({"error": "boom", "net_profit": 9000.0, "max_drawdown": 1.0, "trades": 50}), (0, objective.NO_RATIO, 0.0))
        self.assertEqual(rank(None), (0, objective.NO_RATIO, 0.0))
        for row in (made, micro(profit=-150.0), micro(risk=501.0), micro(trades=3), None):
            key = rank(row)
            self.assertEqual((len(key), type(key[0]), type(key[1]), type(key[2])), (3, int, float, float))

    def test_the_order_of_the_tiers(self):
        rank = objective.research_rank
        made = micro(profit=50.0, drawdown=900.0)
        lost = micro(profit=-20.0)
        wide = micro(profit=9000.0, risk=501.0)
        few = micro(profit=9000.0, drawdown=10.0, trades=3)
        flat = {"net_profit": 0.0, "max_drawdown": 0.0, "trades": 0}
        ordered = [made, lost, wide, few, flat]
        self.assertEqual(sorted(ordered, key=rank, reverse=True), ordered)
        # A losing run of two trades still ranks above a run that did not trade.
        self.assertGreater(rank(micro(profit=-500.0, trades=2)), rank(flat))

    def test_inside_a_tier_the_higher_profit_wins_whatever_the_ratio(self):
        rank = objective.research_rank
        small = micro(profit=900.0, drawdown=310.0)      # 2.903
        large = micro(profit=2000.0, drawdown=900.0)     # 2.222
        self.assertGreater(rank(large), rank(small))
        # The smaller loss is the better losing run; a deeper drawdown does not make a loss look better.
        self.assertGreater(rank(micro(profit=-100.0, drawdown=800.0)), rank(micro(profit=-200.0, drawdown=2000.0)))
        self.assertEqual(rank(micro(profit=-100.0, drawdown=800.0))[1], rank(micro(profit=-100.0, drawdown=2000.0))[1])
        # Trades only break a tie.
        self.assertGreater(rank(micro(trades=90)), rank(micro(trades=80)))
        self.assertGreater(rank(micro(profit=1210.0, trades=80)), rank(micro(trades=90)))

    def test_a_stored_full_size_row_ranks_on_its_re_priced_profit(self):
        row = legacy()
        self.assertEqual(objective.research_rank(row), (3, micro_account.view(row, LIMITS)["net_profit"], 200.0))
        # $40,000 on the ES chart is $3,820 on one micro.
        self.assertEqual(objective.research_rank(row)[1], 3820.0)

    def test_the_distance_to_the_goal_is_the_profit(self):
        self.assertEqual(objective.goal_distance(micro(), 50000), 1200.0)
        # The drawdown does not move it.
        self.assertEqual(objective.goal_distance(micro(profit=1200.0, drawdown=400.0), 50000), 1200.0)
        self.assertEqual(objective.goal_distance(legacy(), 50000), 3820.0)
        self.assertIsNone(objective.goal_distance({"net_profit": 0.0, "max_drawdown": 0.0, "trades": 0}, 50000))
        self.assertIsNone(objective.goal_distance(None, 50000))


class ScaleMoveTests(SavedBook):
    def test_more_profit_is_closer_and_less_is_farther(self):
        move = objective.scale_move
        base = micro(profit=1200.0, drawdown=400.0)
        self.assertEqual(move(base, micro(profit=1300.0, drawdown=400.0), 50000), "closer")
        self.assertEqual(move(base, micro(profit=1100.0, drawdown=400.0), 50000), "farther")
        self.assertEqual(move(base, dict(base), 50000), "flat")
        # The drawdown does not move it: more profit with a deeper drawdown is closer, a deeper one alone is flat.
        self.assertEqual(move(base, micro(profit=1500.0, drawdown=600.0), 50000), "closer")
        self.assertEqual(move(base, micro(profit=1200.0, drawdown=450.0), 50000), "flat")
        # Under a dollar is no move.
        self.assertEqual(move(base, micro(profit=1200.4, drawdown=400.0), 50000), "flat")
        self.assertEqual(move(base, micro(profit=1200.6, drawdown=400.0), 50000), "closer")
        # A wider stop that changes no trade leaves the profit where it was.
        self.assertEqual(move(base, micro(profit=1200.0, drawdown=400.0, risk=102.0, stop_dollars=1000), 50000), "flat")
        # The win rate, the profit factor, and the trade count do not move it.
        self.assertEqual(move(base, micro(profit=1200.0, drawdown=400.0, win_rate=70.0, profit_factor=3.0, trades=900), 50000), "flat")

    def test_a_run_that_stopped_entering_and_a_risk_past_the_cap_are_farther(self):
        move = objective.scale_move
        base = micro(profit=-300.0)
        quiet = {"net_profit": 0.0, "max_drawdown": 0.0, "trades": 0}
        self.assertEqual(move(base, quiet, 50000), "farther")
        self.assertEqual(move(quiet, base, 50000), "closer")
        wide = micro(profit=5000.0, drawdown=100.0, risk=501.0)
        self.assertEqual(move(micro(), wide, 50000), "farther")
        self.assertEqual(move(wide, micro(), 50000), "closer")
        self.assertEqual(move(None, None, 50000), "flat")
        self.assertEqual(move(None, micro(), 50000), "closer")


class WordTests(SavedBook):
    def test_the_size_line(self):
        self.assertEqual(
            objective.size_line(micro(risk=150.0)),
            "Signals on the ES chart, orders on 3 MES: $450 at risk on a trade, $3,600 profit and $900 drawdown at that size, profit / drawdown 4.0.",
        )
        self.assertEqual(objective.size_line(micro(risk=150.0), LIMITS), objective.size_line(micro(risk=150.0)))
        # A row on its own contract names the contract and no micros.
        self.assertEqual(
            objective.size_line(own()),
            "Signals and orders on MES: $300 at risk on a trade, $12,400 profit and $850 drawdown, profit / drawdown 14.6.",
        )
        # A stored full-size row is shown as it is judged: on the micro, re-priced.
        self.assertEqual(
            objective.size_line(legacy()),
            "Signals on the ES chart, orders on 1 MES: $72 at risk on a trade, $3,820 profit and $600 drawdown at that size, profit / drawdown 6.4.",
        )
        for empty in (None, {}, {"trades": 0}, {"instrument": "ES", "error": "boom"}):
            self.assertEqual(objective.size_line(empty), "")

    def test_the_acceptance_line_says_the_rules_in_the_charts_own_dollars(self):
        text = objective.acceptance_line()
        for phrase in (
            "A strategy is filed when the year's profit is above $3,000 on a full-size chart (ES, NQ, YM, GC) "
            "or above $12,000 on a micro chart (MES, MNQ, MYM, MGC, M2K)",
            "the stop on one trade is at or under $500",
            "the drawdown is at or under $1,000",
            "the profit factor is above 1.1",
            "the run has at least 50 trades",
            "On the year, at least 60 percent of the months must make money.",
            "in the chart's own dollars, as the TradingView Strategy Tester shows it",
            "The most profitable run is the best one.",
        ):
            self.assertIn(phrase, text)
        # The win-rate box is off; the only win rate named is the sliding scale under the profit (owner, 2026-11-13).
        self.assertIn(
            "Under that profit a run can still pass with a higher win rate: the win rate needed rises from 0 percent at "
            "$3,000 ($12,000 on a micro chart) to 65 percent at $2,250 ($9,000), and under that no win rate is enough.", text)
        for gone in ("of the trades win", "600", "1.5 percent", "steady track", "best 5 weeks", "3 times the drawdown", "more than its drawdown", "$750",
                     "solved size", "45 percent", "counted on the micro", "profit / drawdown"):
            self.assertNotIn(gone, text)
        self.assertEqual(objective.weekly_rule_text(), "On the year, at least 60 percent of the months must make money. ")
        # A saved micro box is read into the line.
        with mock.patch("futuresfund.book.strategy_acceptance", return_value={**LIMITS, "min_profit_micro": 9000.0}):
            self.assertIn("or above $9,000 on a micro chart", objective.acceptance_line())
        self.assertEqual(objective.short(), f"{text} Take profit larger than the stop.")

    def test_a_box_that_is_off_leaves_the_line(self):
        off = {**LIMITS, "use_profit": False, "use_drawdown": False, "use_factor": False, "use_trades": False}
        with mock.patch("futuresfund.book.strategy_acceptance", return_value=off):
            text = objective.acceptance_line()
        self.assertIn("A strategy is filed when the profit is above $0 and the stop on one trade is at or under $500.", text)
        self.assertNotIn("micro chart", text)
        self.assertNotIn("profit factor", text)

    def test_the_other_shared_sentences(self):
        self.assertEqual(objective.drawdown_share_text(), "$1,000 at the solved size")
        account = objective.account_line()
        self.assertIn("Results are in the dollars of the chart the script runs on.", account)
        self.assertIn("The stop on one trade stays at or under $500.", account)
        self.assertNotIn("micros", account)
        goal = objective.goal_line()
        self.assertIn("More profit. That is the goal on the scale", goal)
        self.assertIn("Profit above $3,000 a year on a full-size chart, $12,000 on a micro chart, with at least 60 percent of the months making money.", goal)
        self.assertNotIn("profit / drawdown", goal)
        whole = objective.describe()
        self.assertIn(goal, whole)
        self.assertIn(objective.acceptance_line(), whole)
        self.assertIn("Among results that pass, the higher profit wins.", whole)
        self.assertNotIn("profit / drawdown wins", whole)
        for text in (account, goal, whole):
            for gone in ("of the trades win", "1.5 percent", "$750", "130 to 600", "pro account rule"):
                self.assertNotIn(gone, text)
        # Only the acceptance line's sliding scale names a win rate; the account and goal lines do not.
        for text in (account, goal):
            self.assertNotIn("win rate", text)
        self.assertIn(objective.scale_text(LIMITS), whole)

    def test_the_stage_sentence(self):
        self.assertEqual(
            objective.stage_bars_text(30),
            "The 30-day test needs more than $242 profit on a full-size chart ($969 on a micro chart), "
            "at least 5 trades, and a profit factor above 1.1, and a biggest loss no bigger than its biggest win.",
        )
        year = objective.stage_bars_text(None)
        self.assertIn(
            "The year needs more than $3,000 profit on a full-size chart ($12,000 on a micro chart), at least 50 trades, "
            "and a profit factor above 1.1, and a biggest loss no bigger than its biggest win.", year)
        self.assertTrue(year.endswith("On the year, at least 60 percent of the months must make money."))

    def test_each_miss_has_a_sentence_with_the_size(self):
        reason = objective.acceptance_reason
        self.assertEqual(reason(micro()), "")
        self.assertEqual(
            reason(micro(profit=700.0)),
            "The library keeps a profit over $3,000 a year ($250 a month) at the solved size. This run made $2,100 at 3 MES, so it was not filed.",
        )
        self.assertEqual(
            reason(micro(profit=800.0)),
            "At $2,400 at 3 MES the year needs a win rate of at least 52 percent. This run's win rate is 30.0 percent, so it was not filed.",
        )
        self.assertEqual(
            reason(micro(profit=3500.0, risk=520.0)),
            "The risk on one trade is $520 at 1 MES, the smallest size, more than the $500 limit, so this strategy was not included.",
        )
        self.assertEqual(
            reason(micro(profit=3500.0, drawdown=1200.0)),
            "The drawdown is $1,200 at 1 MES, the smallest size, more than the $1,000 limit, so this strategy was not included.",
        )
        self.assertEqual(reason(own(stop=300)), "The risk on one trade is $600, more than the $500 limit, so this strategy was not included.")
        self.assertEqual(reason(micro(trades=49)), "The library keeps a strategy after at least 50 trades. This run has 49, so it was not filed.")
        self.assertEqual(reason(micro(profit_factor=1.0)), "The library keeps a profit factor above 1.1. This run's profit factor is 1.0.")
        down = {"weeks": 51, "weeks_up": 20, "up_share": 39.2, "weeks_down": 26, "down_share": 51.0, "by_month": dict(DOWN_MONTH)}
        self.assertIn("a strategy that makes money in at least 60 percent of its months", reason(micro(weekly=down)))
        self.assertIn("This run lost money in 5 of 12 months (2026-03, 2026-05, 2026-07, 2026-09, 2026-11), so it was not filed.", reason(micro(weekly=down)))
        # 26 of 51 weeks down with every month up is no miss.
        self.assertEqual(reason(micro(weekly={**down, "by_month": dict(UP_MONTHS)})), "")

    def test_a_stage_miss_names_the_stage_and_the_size(self):
        lines = objective.stage_miss_lines(micro(profit=50.0, drawdown=100.0, trades=4, days=21, profit_factor=1.0), 30)
        self.assertEqual(lines, [
            "The 30-day test needs at least 5 trades in 30 days (50 a year at a steady pace). This run took 4.",
            "The 30-day test needs more than $242 profit in 30 days (a $3,000 year at a steady pace). This run made $150 at 3 MES.",
            "The 30-day test needs a profit factor above 1.1, the same as the year. This run's profit factor is 1.0.",
        ])
        deep = objective.stage_miss_lines(micro(profit=300.0, drawdown=1200.0, risk=520.0, trades=5), 30)
        self.assertEqual(deep, [
            "The risk on one trade is $520 at 1 MES, the smallest size, more than the $500 limit, so it did not pass the 30-day test.",
            "The drawdown is $1,200 at 1 MES, the smallest size, more than the $1,000 limit, the same as the year, so it did not pass the 30-day test.",
        ])
        self.assertEqual(objective.acceptance_reason(micro(profit=300.0, drawdown=1200.0, risk=520.0, trades=5), 30), deep[0])

    def test_the_stamp_has_no_pace_numbers(self):
        from futuresfund.library import OBJECTIVE_TAG

        with mock.patch.object(objective, "limits", lambda: {"profit_target": 4500.0, "max_drawdown": 2500.0, "size": 50000.0}):
            self.assertEqual(objective.stamp(), f"{OBJECTIVE_TAG}@4500/2500")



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

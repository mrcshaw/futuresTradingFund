"""One set of rules for every run (owner, 2026-11-12): the steady track is gone. The stop on one trade is at most
$500 for every run, and the profit factor and the months have one bar each. The win rate is a rule again when its
box is on (owner, 2026-11-12): at least 40 percent of the trades winning."""

from __future__ import annotations

import unittest
from unittest import mock

from futuresfund import objective
from futuresfund.objective import acceptance_misses, acceptance_reason, steady_track, track_of, trade_risk
from futuresfund.research_rules import STOP_LADDER, chart_root, opening_stop_value

# The win-rate box is on at 40 percent: a run under it misses the win rate.
LIMITS = {
    "use_profit": True, "min_profit": 6000.0, "use_drawdown": True, "use_trades": True, "min_trades": 60,
    "use_factor": True, "profit_factor": 1.1, "use_win_rate": True, "win_rate": 40.0,
}


def year(stop=250, contracts=1, win=45.0, factor=1.45, up=62.0, worst=-900.0, losing_months=()):
    """A year on its own contract, inside the $1,000 drawdown. Every month makes money except losing_months."""
    months = {f"2026-{month:02d}": (-150.0 if f"2026-{month:02d}" in losing_months else 540.0) for month in range(1, 13)}
    return {
        "params": {"stop_dollars": stop, "trade_contracts": contracts, "tp_dollars": 750},
        "stop_dollars": stop, "net_profit": 6500.0, "max_drawdown": 900.0, "trades": 220, "days": 260,
        "win_rate": win, "profit_factor": factor, "biggest_loser": -stop, "biggest_winner": max(750.0, stop), "held_loser": -stop,
        "spans": {"7": {"net_profit": 400}, "30": {"net_profit": 1800}, "90": {"net_profit": 6000}, "365": {"net_profit": 24000}},
        "weekly": {"weeks": 51, "weeks_up": round(up * 0.51), "up_share": up, "worst_week": worst, "median_week": 400.0, "top_share": 40.0,
                   "by_month": months},
    }


# Four losing months leave 8 of 12 up (66.7 percent, passes); five leave 7 of 12 (58.3 percent, under the 60).
FOUR_DOWN = ("2026-03", "2026-05", "2026-07", "2026-09")
FIVE_DOWN = FOUR_DOWN + ("2026-11",)


class OneRuleSetTests(unittest.TestCase):
    def test_the_risk_is_the_stop_times_the_contracts(self):
        with mock.patch("futuresfund.book.strategy_acceptance", return_value=LIMITS):
            self.assertEqual(trade_risk(year(250, 2)), 500.0)
            # The track helpers stay for older readers; acceptance does not call them.
            self.assertEqual(track_of(year(250, 2)), "steady")
            self.assertEqual(track_of(year(250, 3)), "big")
            self.assertEqual(track_of(year(700)), "big")
            self.assertFalse(steady_track({"net_profit": 1.0}))

    def test_a_run_passes_at_any_stop_inside_the_risk_and_the_win_rate_box_is_a_rule(self):
        with mock.patch("futuresfund.book.strategy_acceptance", return_value=LIMITS):
            self.assertEqual(acceptance_misses(year(), limits=LIMITS), {})
            self.assertEqual(acceptance_misses(year(stop=500), limits=LIMITS), {})
            # A $700 stop on its own contract is past the $500 risk on one trade.
            self.assertEqual(acceptance_misses(year(stop=700), limits=LIMITS), {"trade_loss": 700.0})
            self.assertEqual(acceptance_misses(year(contracts=3), limits=LIMITS), {"trade_loss": 750.0})
            # Under the 40 percent box the run misses the win rate; at 40 it passes, and with the box off it decides nothing.
            self.assertEqual(acceptance_misses(year(win=32.0), limits=LIMITS), {"win_rate": 32.0})
            self.assertEqual(acceptance_misses(year(win=40.0), limits=LIMITS), {})
            self.assertEqual(acceptance_misses(year(win=32.0), limits={**LIMITS, "use_win_rate": False}), {})

    def test_the_profit_factor_and_the_months_have_one_bar_for_every_stop(self):
        for stop in (250, 500):
            # 1.2 was under the old steady bar of 1.3 and 57 percent under its 60; both pass the one bar.
            self.assertNotIn("factor", acceptance_misses(year(stop=stop, factor=1.2), limits=LIMITS))
            self.assertIn("factor", acceptance_misses(year(stop=stop, factor=1.1), limits=LIMITS))
            # The weekly share is no longer a rule (owner, 2026-11-12): at least 60 percent of the year's months must
            # make money (owner, 2026-11-13).
            self.assertNotIn("weeks_up", acceptance_misses(year(stop=stop, up=54.0), limits=LIMITS))
            self.assertNotIn("months_up", acceptance_misses(year(stop=stop), limits=LIMITS))
            self.assertNotIn("months_up", acceptance_misses(year(stop=stop, losing_months=FOUR_DOWN), limits=LIMITS))
            self.assertEqual(acceptance_misses(year(stop=stop, losing_months=FIVE_DOWN), limits=LIMITS), {"months_up": 58.3})
            # The worst week is not a rule.
            self.assertEqual(acceptance_misses(year(stop=stop, worst=-1600.0), limits=LIMITS), {})

    def test_the_reason_names_the_one_bar(self):
        text = acceptance_reason(year(factor=1.05), limits=LIMITS)
        self.assertIn("profit factor above 1.1", text)
        self.assertEqual(acceptance_reason(year(up=54.0), limits=LIMITS), "")
        self.assertEqual(acceptance_reason(year(losing_months=FOUR_DOWN), limits=LIMITS), "")
        text = acceptance_reason(year(losing_months=FIVE_DOWN), limits=LIMITS)
        self.assertIn("makes money in at least 60 percent of its months", text)
        self.assertIn("lost money in 5 of 12 months (2026-03, 2026-05, 2026-07, 2026-09, 2026-11)", text)
        self.assertEqual(acceptance_reason(year(worst=-1600.0), limits=LIMITS), "")
        self.assertEqual(
            acceptance_reason(year(stop=700), limits=LIMITS),
            "The risk on one trade is $700, more than the $500 limit, so this strategy was not included.",
        )

    def test_the_stage_check_judges_every_stop_the_same_way(self):
        stage = year(win=30.0, factor=1.4)
        stage.update({"trades": 12, "days": 21, "net_profit": 900.0, "max_drawdown": 600.0})
        # A stage is held to the win-rate box too.
        self.assertEqual(acceptance_misses(stage, days=30, limits=LIMITS), {"win_rate": 30.0})
        stage["win_rate"] = 45.0
        self.assertEqual(acceptance_misses(stage, days=30, limits=LIMITS), {})
        stage["profit_factor"] = 1.15
        self.assertNotIn("factor", acceptance_misses(stage, days=30, limits=LIMITS))
        stage["profit_factor"] = 1.1
        self.assertEqual(acceptance_misses(stage, days=30, limits=LIMITS), {"factor": 1.1})

    def test_the_rules_are_told_to_the_researchers(self):
        with mock.patch("futuresfund.book.strategy_acceptance", return_value=LIMITS):
            text = objective.acceptance_line()
        self.assertNotIn("steady track", text)
        self.assertIn("at least 40 percent of the trades win", text)
        self.assertIn("the stop on one trade is at or under $500", text)
        self.assertIn("On the year, at least 60 percent of the months must make money.", text)
        self.assertEqual(objective.steady_rule_text(), "")


class OpeningStopTests(unittest.TestCase):
    def test_a_full_contract_keeps_a_stop_inside_the_cap_and_the_ladder_ends_at_1000(self):
        self.assertEqual(STOP_LADDER, (100.0, 250.0, 500.0, 750.0, 1000.0))
        with chart_root("ES"):
            # A dollar stop inside the $1,000 cap stands; one above it opens at the first rung (owner, 2026-12-18).
            self.assertEqual(opening_stop_value("stop_dollars", 700), 700)
            self.assertEqual(opening_stop_value("stop_dollars", 2400.0), 100.0)
            self.assertEqual(opening_stop_value("stop_dollars", 250), 250)
            self.assertEqual(opening_stop_value("tp_dollars", 3000), 3000)

    def test_a_micro_opens_at_10_above_its_100_cap(self):
        with chart_root("MNQ"):
            self.assertEqual(opening_stop_value("stop_dollars", 700), 10)
            self.assertEqual(opening_stop_value("stop_dollars", 70), 70)


if __name__ == "__main__":
    unittest.main()

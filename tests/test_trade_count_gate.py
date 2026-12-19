"""The trade-count acceptance box is enforced everywhere a run is judged or filed (owner, 2026-12-18:
"make sure the application is enforcing the acceptance test for the number of trades also").

The box is "min_trades" with its switch "use_trades" on the strategy library page. These tests pin, against the
desk's own saved profile (tests.PRODUCTION_DEFAULTS: 150 trades a year), that:
  - the one acceptance check (objective.acceptance_misses) fails a year one trade short and passes at the bar;
  - every proving stage is held to its pro-rated share of the year's count (3, 13, 37 on 7, 30 and 90 days);
  - the library's own gate (library.library_ready) and the Not tested list (library.record_untested) refuse a
    measured run under the bar, so a thin run cannot be filed for research;
  - a script added by hand still reaches the Not tested list, because it has no trades to count yet;
  - clearing the switch is the only way to turn the rule off, and even then a year needs objective.MIN_TRADES.
A year that is short of trades is a real case on this desk: the Final's 2021 stub (65 trades in a quarter) and the
evening script on its own (76 trades a year) both miss this box.
"""

from __future__ import annotations

import unittest
from unittest import mock

from futuresfund import book, library, objective
from tests import PRODUCTION_DEFAULTS

LIMITS = dict(PRODUCTION_DEFAULTS)
CLEAN_SHAPE = {"windows": [[570, 1020], [1080, 2010]], "declared": False, "max_per_day": 2, "max_per_window": 2,
               "retries_after_win": 0, "outside_window": 0, "days": 248}


def row(**values) -> dict:
    """A year on the NQ chart that clears every other box of the owner's profile."""
    base = {
        "instrument": "NQ", "contract": "NQ1!", "timeframe": "5m", "net_profit": 50300.0, "max_drawdown": 8000.0,
        "trades": 233, "win_rate": 44.2, "profit_factor": 1.5, "profit_ratio": 1.9, "biggest_winner": 2000.0,
        "biggest_loser": -1000.0, "stop_dollars": 1000.0, "days": 260,
        "params": {"stop_dollars": 1000, "tp_dollars": 2000, "or_minutes": 5},
        "shape": dict(CLEAN_SHAPE), "holes": 0,
    }
    base.update(values)
    return base


class TradeCountGate(unittest.TestCase):
    def test_the_box_is_on_at_150_in_the_desks_own_profile(self):
        self.assertEqual((LIMITS["min_trades"], LIMITS["use_trades"]), (150, True))
        bars = objective.stage_bars(None, LIMITS)
        self.assertEqual((bars["min_trades"], bars["use_trades"], bars["year_trades"]), (150, True, 150))

    def test_a_year_one_trade_short_misses_and_the_bar_itself_passes(self):
        self.assertEqual(objective.acceptance_misses(row(trades=149), limits=LIMITS), {"trades": 149.0})
        self.assertEqual(objective.acceptance_misses(row(trades=150), limits=LIMITS), {})
        # The evening script on its own takes about 76 trades a year: it cannot be filed on this box alone.
        self.assertEqual(objective.acceptance_misses(row(trades=76), limits=LIMITS), {"trades": 76.0})

    def test_every_proving_stage_is_held_to_its_share_of_the_year(self):
        self.assertEqual([objective.stage_bars(days, LIMITS)["min_trades"] for days in (7, 30, 90, None)],
                         [3, 13, 37, 150])
        for days, fewest in ((7, 3), (30, 13), (90, 37)):
            self.assertEqual(objective.acceptance_misses(row(trades=fewest - 1), days=days, limits=LIMITS),
                             {"trades": float(fewest - 1)}, days)
            self.assertEqual(objective.acceptance_misses(row(trades=fewest), days=days, limits=LIMITS), {}, days)

    def test_a_run_with_no_trade_count_at_all_misses(self):
        self.assertIn("trades", objective.acceptance_misses(row(trades=None), limits=LIMITS))

    def test_the_library_gate_refuses_a_thin_run(self):
        thin, full = row(trades=149), row(trades=150)
        with mock.patch.object(book, "strategy_acceptance", return_value=LIMITS):
            self.assertFalse(library.library_ready(thin))
            self.assertTrue(library.library_ready(full))
            self.assertFalse(objective.passes_acceptance(thin))

    def test_a_thin_measured_run_is_not_filed_for_research(self):
        """record_untested files a measured run only when it passes, so a thin one never joins the research list."""
        thin = {**row(trades=149), "id": "thin-1", "script": "Thin", "file": "thin.pine", "kind": "Found"}
        full = {**row(trades=150), "id": "full-1", "script": "Full", "file": "full.pine", "kind": "Found"}
        with mock.patch.object(book, "strategy_acceptance", return_value=LIMITS), \
             mock.patch.object(library, "_has_script", return_value=True), \
             mock.patch.object(library, "_load_untested", return_value=[]), \
             mock.patch.object(library, "_write_untested") as wrote:
            self.assertFalse(library.record_untested(thin))
            self.assertEqual(wrote.call_count, 0)
            library.record_untested(full)
            self.assertEqual(wrote.call_count, 1)
            self.assertEqual([r.get("id") for r in wrote.call_args[0][0]], ["full-1"])

    def test_a_script_added_by_hand_still_reaches_the_research_list(self):
        """An added script has no trades yet, so the count cannot judge it; research measures it first."""
        added = {"id": "added-1", "script": "New idea", "file": "added_new.pine", "kind": "Added",
                 "trades": None, "net_profit": None, "max_drawdown": None}
        self.assertTrue(library.measured_on_one_year(added))
        with mock.patch.object(book, "strategy_acceptance", return_value=LIMITS), \
             mock.patch.object(library, "_has_script", return_value=True), \
             mock.patch.object(library, "_load_untested", return_value=[]), \
             mock.patch.object(library, "_write_untested") as wrote:
            self.assertTrue(library.record_untested(added))
            self.assertEqual([r.get("id") for r in wrote.call_args[0][0]], ["added-1"])

    def test_the_count_is_in_the_sentence_the_researchers_read(self):
        with mock.patch.object(book, "strategy_acceptance", return_value=LIMITS):
            self.assertIn("at least 150 trades", objective.acceptance_line())

    def test_clearing_the_switch_is_the_only_way_off_and_the_number_is_kept(self):
        off = {**LIMITS, "use_trades": False}
        # With the box off a year still needs objective.MIN_TRADES, never nothing at all.
        self.assertEqual(objective.stage_bars(None, off)["min_trades"], objective.MIN_TRADES)
        self.assertEqual(objective.acceptance_misses(row(trades=149), limits=off), {})
        self.assertIn("trades", objective.acceptance_misses(row(trades=objective.MIN_TRADES - 1), limits=off))
        # A save keeps both the number and the switch, so an older page cannot drop the box.
        saved = book.strategy_acceptance({"strategy_acceptance": {**LIMITS, "min_trades": 150, "use_trades": True}})
        self.assertEqual((saved["min_trades"], saved["use_trades"]), (150, True))


if __name__ == "__main__":
    unittest.main()

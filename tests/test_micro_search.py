"""The search half of the micro workflow (owner, 2026-11-12).

A script is studied on the 5-minute and 15-minute charts of ES, GC, NQ and YM. Its trades are counted
on the micro, so a trial row carries the keys the engine adds for that (micro_account.ROW_KEYS). A row
has passed when it misses nothing on acceptance for its own window, and the better of two rows is the
one that passes, then the one with the higher profit / drawdown ratio. The contract count is not
searched. A profit is compared with its box at the solved size.

Every test points book.BOOK_PATH at a temporary file, so the owner's saved book is never read.
"""

from __future__ import annotations

import inspect
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import book, learn, micro_account, objective, research_rules

LIMITS = {"micro_commission": 1.0, "risk_cap": 500.0, "max_fall": 1000.0, "max_micros": 10}
SAVED = {
    "min_profit": 3000.0, "profit_factor": 1.1, "win_rate": 0.0, "min_trades": 50, "drawdown_pct": 1.5,
    "goal": "min_profit",
    "use_drawdown": True, "use_trades": True, "use_profit": True, "use_factor": True, "use_win_rate": False,
    **LIMITS,
}


def _micro_row(profit: float, drawdown: float, *, trades: int = 60, stop: float = 1000.0, **more) -> dict:
    """A result on the ES chart counted on one MES: one-micro dollars, as the engine stores it."""
    row = {
        "net_profit": profit, "max_drawdown": drawdown, "trades": trades, "profit_factor": 1.8, "win_rate": 55.0,
        "stop_dollars": stop, "instrument": "ES", "contract": "ES1!", "timeframe": "5m", "days": 260,
        "signals_on": "ES", "trades_on": "MES", "unit_contracts": 1,
        "unit_risk": micro_account.unit_risk(stop), "micro_commission": 1.0,
        "full_size": {"net_profit": profit * 10, "max_drawdown": drawdown * 10},
    }
    row.update(more)
    at = micro_account.sized(row, LIMITS)
    row.update({
        "micros": at["micros"], "risk": at["risk"],
        "sized": {"net_profit": at["net_profit"], "max_drawdown": at["max_drawdown"]},
        "ratio": micro_account.ratio_of(row, LIMITS),
    })
    return row


class _TempBook(unittest.TestCase):
    """The acceptance boxes of the design, saved in a temporary book."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.book_path = Path(folder.name) / "book.json"
        self.save(SAVED)
        patcher = mock.patch.object(book, "BOOK_PATH", self.book_path)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch("futuresfund.attempt_reason.reasoned_change", lambda *args, **kwargs: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def save(self, saved: dict) -> None:
        self.book_path.write_text(json.dumps({"strategy_acceptance": saved}), encoding="utf-8")


def _executor(results, **source):
    calls = []

    def execute(params):
        calls.append(dict(params))
        return results(params)

    execute.source = {"text": "", "stamp": 0, "sessions": None, **source}
    return execute, calls


class ChartListTests(unittest.TestCase):
    def test_two_charts(self):
        # The 1-hour chart joined on 2026-11-15.
        self.assertEqual(learn.RESEARCH_CHARTS, ("5m", "15m", "1h"))

    def test_four_roots_in_order_whatever_folders_exist(self):
        # Seven since 2026-11-14: the full-size four, then MNQ, MES and M2K. MGC, MYM and QO are not studied.
        folders = ["ES", "GC", "M2K", "MES", "MGC", "MNQ", "MYM", "NQ", "QO", "YM"]
        with mock.patch("futuresfund.charts.chart_roots", lambda: list(folders)), mock.patch("futuresfund.research_pause.paused", return_value=set()):
            self.assertEqual(learn.research_instruments(), ["ES", "GC", "NQ", "YM", "MNQ", "MES", "M2K"])

    def test_a_root_without_a_folder_is_left_out_and_nq_always_listed(self):
        with mock.patch("futuresfund.charts.chart_roots", lambda: ["ES", "MES", "MNQ", "QO"]), mock.patch("futuresfund.research_pause.paused", return_value=set()):
            self.assertEqual(learn.research_instruments(), ["ES", "NQ", "MNQ", "MES"])

    def test_an_instrument_is_finished_on_the_two_charts(self):
        ran = {"attempts": 3, "trials": [{"trades": 4}]}
        self.assertTrue(learn._instrument_finished({"charts": {"5m": ran, "15m": ran, "1h": ran}}))
        # A script finished on 5m and 15m before the 1-hour chart joined still needs its 1-hour run.
        self.assertFalse(learn._instrument_finished({"charts": {"5m": ran, "15m": ran}}))
        self.assertFalse(learn._instrument_finished({"charts": {"5m": ran, "2m": ran}}))

    def test_a_script_is_ready_to_file_without_micro_or_two_minute_studies(self):
        ran = {"attempts": 3, "trials": [{"trades": 4}]}
        # A script waits for the micro charts too since 2026-11-14, and never for a 2-minute study.
        four = {"instruments": {root: {"charts": {"5m": ran, "15m": ran, "1h": ran}} for root in ("ES", "GC", "NQ", "YM")}}
        with mock.patch("futuresfund.charts.chart_roots", lambda: ["ES", "GC", "M2K", "MES", "MNQ", "NQ", "YM"]), mock.patch("futuresfund.research_pause.paused", return_value=set()):
            self.assertEqual(learn.pending_instruments(four), ["MNQ", "MES", "M2K"])
            self.assertFalse(learn.ready_to_file(four))
        notes = {"instruments": {root: {"charts": {"5m": ran, "15m": ran, "1h": ran}} for root in ("ES", "GC", "NQ", "YM", "MNQ", "MES", "M2K")}}
        with mock.patch("futuresfund.charts.chart_roots", lambda: ["ES", "GC", "M2K", "MES", "MNQ", "NQ", "YM"]), mock.patch("futuresfund.research_pause.paused", return_value=set()):
            self.assertEqual(learn.pending_instruments(notes), [])
            self.assertTrue(learn.ready_to_file(notes))
            self.assertEqual(learn.pending_for_chart(notes, "5m"), [])
        # Without its 1-hour runs the same script is not ready.
        no_hour = {"instruments": {root: {"charts": {"5m": ran, "15m": ran}} for root in ("ES", "GC", "NQ", "YM", "MNQ", "MES", "M2K")}}
        with mock.patch("futuresfund.charts.chart_roots", lambda: ["ES", "GC", "M2K", "MES", "MNQ", "NQ", "YM"]), mock.patch("futuresfund.research_pause.paused", return_value=set()):
            self.assertFalse(learn.ready_to_file(no_hour))
            self.assertEqual(learn.pending_for_chart(no_hour, "1h"), ["ES", "GC", "NQ", "YM", "MNQ", "MES", "M2K"])

    def test_engine_4_helps_only_with_the_research_charts(self):
        desks = (
            {"timeframe": "2m", "label": "2-minute"},
            {"timeframe": "5m", "label": "5-minute"},
            {"timeframe": "15m", "label": "15-minute"},
        )
        # The instrument round's order is its own test (test_instrument_round); here the research list is kept as it is.
        with mock.patch("futuresfund.roster.CHART_DESKS", desks), \
                mock.patch("futuresfund.roster.ENGINE_ROOTS", ("ES", "GC", "NQ", "YM")), \
                mock.patch("futuresfund.charts.chart_roots", lambda: ["ES", "GC", "MES", "MNQ", "NQ", "YM"]), \
                mock.patch("futuresfund.learn.research_instruments", return_value=["ES", "GC", "NQ", "YM"]), \
                mock.patch("futuresfund.instrument_round.order", lambda roots, timeframe=None: list(roots)):
            pairs = [(root, desk["timeframe"]) for root, desk in learn._spare_charts()]
        self.assertEqual(pairs, [(root, chart) for root in ("ES", "GC", "NQ", "YM") for chart in ("5m", "15m")])

    def test_no_two_minute_series_is_built(self):
        asked = []

        def series(root, name, **kwargs):
            asked.append((root, name))
            return [1, 2, 3]

        with mock.patch("futuresfund.research_bars.research_series", series):
            self.assertEqual(sorted(learn._load_frames("ES")), ["15m", "1h", "5m"])
            self.assertEqual(learn._load_frames("ES", timeframes=("2m",)), {})
        self.assertNotIn(("ES", "2m"), asked)

    def test_the_chart_counts_have_one_row_for_each_research_chart(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(learn, "LEARNING", Path(tmp) / "learning"), \
                mock.patch.object(learn, "CREATED", Path(tmp) / "created"), \
                mock.patch.object(learn, "NOTES", Path(tmp) / "notes"):
            rows = learn.chart_folder_counts()
        self.assertEqual([row["timeframe"] for row in rows], ["5m", "15m", "1h"])

    def test_no_study_defaults_to_the_two_minute_chart(self):
        for function in (learn._study, learn._study_chart, learn._engine_execute):
            default = inspect.signature(function).parameters["timeframe"].default
            self.assertIn(default, learn.RESEARCH_CHARTS, function.__name__)


class ContractCountTests(_TempBook):
    def test_trade_contracts_is_frozen(self):
        self.assertIn("trade_contracts", learn.FROZEN)
        self.assertFalse(learn._searchable("trade_contracts", 1))
        self.assertNotIn("trade_contracts", learn._input_order({"trade_contracts": 1, "length": 20}))

    def test_the_search_never_moves_the_contract_count(self):
        def result(params):
            return {"net_profit": 100 + float(params.get("length", 0)), "max_drawdown": 50, "trades": 60, "days": 260}

        execute, calls = _executor(result)
        base = {"trade_contracts": 1, "length": 20, "lookback": 10}
        trials = learn._search(base, execute, learn.ACCOUNT_SIZE, 12, None, None, None)
        self.assertGreater(len(calls), 3)
        self.assertEqual({call.get("trade_contracts", 1) for call in calls}, {1})
        self.assertEqual({(row.get("params") or {}).get("trade_contracts", 1) for row in trials}, {1})


class TrialRowTests(_TempBook):
    def test_the_row_keeps_what_the_engine_added_for_the_micro(self):
        measured = _micro_row(40.0, 80.0)
        self.assertEqual(sorted(key for key in micro_account.ROW_KEYS if key not in measured), [])
        execute, _calls = _executor(lambda params: dict(measured))
        trials = learn._search({"length": 20}, execute, learn.ACCOUNT_SIZE, 1, None, None, None)
        self.assertEqual(len(trials), 1)
        for key in micro_account.ROW_KEYS:
            self.assertEqual(trials[0][key], measured[key], key)
        # The script's stop stays in full-size dollars on the chart.
        self.assertEqual(trials[0]["stop_dollars"], 1000.0)

    def test_a_run_on_its_own_contract_gains_no_micro_keys(self):
        execute, _calls = _executor(lambda params: {"net_profit": 40.0, "max_drawdown": 80.0, "trades": 60, "days": 260})
        trials = learn._search({"length": 20}, execute, learn.ACCOUNT_SIZE, 1, None, None, None)
        self.assertEqual([key for key in micro_account.ROW_KEYS if key in trials[0]], [])


class PassedTests(_TempBook):
    def test_passed_is_acceptance_for_the_window_given(self):
        seen = []

        def misses(row, *, days=None, **kwargs):
            seen.append(days)
            return {} if days == 7 else {"profit": 1.0}

        row = {"net_profit": 10.0, "max_drawdown": 5.0, "trades": 3}
        with mock.patch.object(objective, "acceptance_misses", misses):
            self.assertTrue(learn._passed(row, learn.ACCOUNT_SIZE, 7))
            self.assertFalse(learn._passed(row, learn.ACCOUNT_SIZE))
            self.assertTrue(learn._passed({**row, "stage_days": 7}))
            self.assertFalse(learn._passed({**row, "stage_days": 30}))
        self.assertEqual(seen, [7, None, 7, 30])

    def test_a_run_with_no_result_never_passes(self):
        with mock.patch.object(objective, "acceptance_misses", lambda row, **kwargs: {}):
            self.assertFalse(learn._passed({"error": "boom", "net_profit": 10.0, "max_drawdown": 1.0}))
            self.assertFalse(learn._passed({"net_profit": None, "max_drawdown": None}))

    def test_a_week_that_passes_its_own_bars_is_not_a_year_that_passes(self):
        # 4 MES fit a $500 risk at a $1,000 stop: $120 in a week clears the week's share of $3,000 a year, not the year.
        week = _micro_row(30.0, 40.0, trades=6, days=5)
        self.assertTrue(learn._passed(week, days=7))
        self.assertTrue(learn._passed({**week, "stage_days": 7}))
        self.assertFalse(learn._passed(week))

    def test_the_headquarters_target_does_not_mark_a_row(self):
        # $4,000 on one micro inside a small drawdown met the old headquarters rule. Its profit factor fails acceptance.
        row = _micro_row(4000.0, 300.0, profit_factor=1.0)
        self.assertFalse(learn._passed(row))
        self.assertTrue(learn._passed({**row, "profit_factor": 1.6}))

    def test_the_trial_row_is_marked_for_the_stage_it_ran_on(self):
        week = _micro_row(30.0, 40.0, trades=6, days=5)
        execute, _calls = _executor(lambda params: dict(week), sessions=5)
        stage = learn._search({"length": 20}, execute, learn.ACCOUNT_SIZE, 1, None, None, None, stage_days=7)
        self.assertTrue(stage[0]["passed"])
        self.assertTrue(stage[0]["stage_passed"])
        execute, _calls = _executor(lambda params: dict(week))
        year = learn._search({"length": 20}, execute, learn.ACCOUNT_SIZE, 1, None, None, None, year=True)
        self.assertFalse(year[0]["passed"])

    def test_the_engine_marks_a_run_for_the_window_it_covered(self):
        asked = []

        def passed(row, account_size=None, days=None):
            asked.append(days)
            return days == 30

        bars = [{"time": index} for index in range(100)]
        with mock.patch("futuresfund.backtrader_engine.run_script", lambda *args, **kwargs: {"net_profit": 5.0, "max_drawdown": 1.0, "trades": 2}), \
                mock.patch.object(learn, "_passed", passed):
            execute = learn._engine_execute("//@version=6", {"5m": bars}, {"title": "Check"}, None, "ES", timeframe="5m")
            execute.source["sessions"] = 21
            month = execute({})
            execute.source["sessions"] = None
            year = execute({})
        self.assertEqual(asked, [30, None])
        self.assertTrue(month["passed"])
        self.assertFalse(year["passed"])

    def test_stored_bests_are_chosen_again_on_acceptance_today(self):
        stale = {"net_profit": 900.0, "max_drawdown": 900.0, "trades": 60, "passed": True, "ratio": 1.0}
        good = {"net_profit": 500.0, "max_drawdown": 250.0, "trades": 60, "passed": False, "ratio": 2.0}
        data = {"instruments": {"ES": {"charts": {"5m": {"best": dict(stale), "trials": [dict(stale), dict(good)]}}}}}
        with mock.patch.object(learn, "_passed", lambda row, *args, **kwargs: row.get("net_profit") == 500.0), \
                mock.patch.object(objective, "research_rank", lambda row: (3, float(row.get("ratio") or 0), 60.0)):
            moved = learn._rerank_study(data)
        self.assertGreater(moved, 0)
        self.assertEqual(data["instruments"]["ES"]["charts"]["5m"]["best"]["net_profit"], 500.0)
        # The stored rows are kept as they were measured.
        self.assertTrue(data["instruments"]["ES"]["charts"]["5m"]["trials"][0]["passed"])


class StepFromTheBestTests(_TempBook):
    """A new input starts from the best run, so it is compared with that run and not with the one before it (2026-12-25)."""

    def rows(self):
        def row(profit, **params):
            return {**_micro_row(profit, 300.0, passed=False), "params": {"a_on": True, "wait": 20, "length": 10, **params}}
        # The best run, a worse wait on it, then setup a off, tried from the best run again: two values from the run before.
        return [row(900.0), row(800.0, wait=30), row(300.0, a_on=False)]

    def test_the_change_is_read_against_the_run_it_was_made_on(self):
        rows = self.rows()
        self.assertIsNone(learn._focus_name(rows[1], rows[2]))
        self.assertIs(learn._start_row(rows, 2), rows[0])
        self.assertIs(learn._start_row(rows, 1), rows[0])

    def test_the_next_change_goes_on_from_the_best_run_not_from_the_bad_one(self):
        rows = self.rows()
        seen = {learn._key(row["params"]) for row in rows}
        with mock.patch.object(learn, "_opening_is_best", return_value=True):
            plan = learn._scale_plan(rows[0]["params"], rows, seen, None, None, learn.ACCOUNT_SIZE)
        self.assertIsNotNone(plan)
        self.assertTrue(plan["a_on"])

    def test_the_values_of_a_setup_that_is_off_are_left_alone(self):
        params = {"a_on": False, "a_size": 3.0, "b_on": True, "b_swing": 6, "length": 10}
        names = learn._input_order(params)
        self.assertNotIn("a_size", names)
        self.assertLessEqual({"a_on", "b_on", "b_swing", "length"}, set(names))
        self.assertIn("a_size", learn._input_order({**params, "a_on": True}))


class BetterRowTests(_TempBook):
    def setUp(self):
        super().setUp()
        # More raw profit and a far deeper drawdown, against less profit with a shallow one.
        self.rich = _micro_row(900.0, 900.0, passed=False)
        self.steady = _micro_row(500.0, 250.0, passed=False)

    def test_the_ratio_is_the_rows_own(self):
        self.assertEqual(learn._ratio(self.rich), 1.0)
        self.assertEqual(learn._ratio(self.steady), 2.0)
        # The engine's figure is read as stored, not worked out again.
        self.assertEqual(learn._ratio({**self.steady, "ratio": 7.5}), 7.5)
        # A row on its own contract carries no ratio, so it is worked out from its dollars.
        own = {"net_profit": 600.0, "max_drawdown": 300.0, "trades": 10, "stop_dollars": 100.0}
        self.assertEqual(learn._ratio(own), micro_account.ratio_of(own, LIMITS))
        self.assertLess(learn._ratio({"error": "boom"}), learn._ratio(_micro_row(-50.0, 60.0)))

    def test_the_higher_ratio_is_the_better_row(self):
        self.assertGreater(learn._steer(self.steady), learn._steer(self.rich))
        self.assertIs(learn._richest([self.rich, self.steady]), self.steady)
        self.assertIs(learn._closest_row([self.steady, self.rich], learn.ACCOUNT_SIZE), self.steady)
        self.assertGreater(learn._pass_score(self.steady), learn._pass_score(self.rich))

    def test_the_rank_takes_the_higher_profit_whatever_the_drawdown(self):
        # objective.research_rank orders by the profit (owner, 2026-11-12): $900 beats $500 with a deeper drawdown.
        self.assertGreater(learn._rank(self.rich), learn._rank(self.steady))
        self.assertEqual(max([self.steady, self.rich], key=learn._rank), self.rich)
        # Passing its window still comes first.
        self.assertGreater(learn._rank({**self.steady, "passed": True}), learn._rank(self.rich))

    def test_a_passing_row_beats_a_failing_one_with_a_higher_ratio(self):
        passing = {**self.rich, "passed": True}
        self.assertGreater(learn._steer(passing), learn._steer(self.steady))
        self.assertIs(learn._richest([self.steady, passing]), passing)
        self.assertIs(learn._closest_row([self.steady, passing], learn.ACCOUNT_SIZE), passing)
        self.assertGreater(learn._rank(passing), learn._rank(self.steady))
        self.assertEqual(max([self.steady, passing], key=learn._rank), passing)

    def test_rank_puts_the_pass_ahead_of_the_objective_key(self):
        with mock.patch.object(objective, "research_rank", lambda row: (3, float(row["ratio"]), float(row["trades"]))):
            self.assertEqual(learn._rank(self.steady), (0, 3, 2.0, 60.0))
            self.assertEqual(learn._rank({**self.rich, "passed": True}), (1, 3, 1.0, 60.0))

    def test_a_run_that_never_entered_is_not_the_closest(self):
        flat = {"net_profit": 0.0, "max_drawdown": 0.0, "trades": 0, "ratio": 0.0, "passed": False}
        loser = _micro_row(-80.0, 120.0, passed=False)
        self.assertIs(learn._closest_row([loser, flat], learn.ACCOUNT_SIZE), loser)

    def test_the_best_pass_of_a_stage_is_the_higher_ratio(self):
        first = {**self.rich, "stage_passed": True, "passed": True}
        second = {**self.steady, "stage_passed": True, "passed": True}
        failed = {**_micro_row(2000.0, 100.0), "stage_passed": False, "passed": False}
        self.assertIs(learn._best_pass([first, second, failed]), second)
        self.assertIs(learn._best_pass([second, first]), second)
        self.assertIsNone(learn._best_pass([failed]))

    def test_the_kept_search_scores_a_pass_first_then_the_ratio(self):
        score = learn._Progress._score
        self.assertGreater(score(self.rich, True), score(self.steady, False))
        self.assertGreater(score(self.steady, True), score(self.rich, True))
        self.assertGreater(score(self.steady, False), score(self.rich, False))
        self.assertIsNone(score({**self.steady, "over_cap": True}, True))
        self.assertIsNone(score({"net_profit": 0.0, "max_drawdown": 0.0, "trades": 0}, False))
        # The score is written to the progress file.
        json.dumps(score(self.steady, True))

    def test_a_stage_search_keeps_the_pass_with_the_higher_ratio(self):
        def result(params):
            # A longer length makes more raw profit and a much deeper drawdown.
            if float(params.get("length", 20)) > 20:
                return dict(_micro_row(900.0, 900.0, trades=6, days=5))
            return dict(_micro_row(500.0, 250.0, trades=6, days=5))

        execute, _calls = _executor(result, sessions=5)
        trials = learn._search({"length": 20}, execute, learn.ACCOUNT_SIZE, 6, None, None, None, stage_days=7)
        self.assertTrue(any(row["net_profit"] == 900.0 and row["stage_passed"] for row in trials))
        self.assertEqual(trials.best_pass["net_profit"], 500.0)

    def test_the_climb_follows_the_ratio_not_the_raw_dollars(self):
        before = _micro_row(400.0, 400.0, passed=False)
        deeper_but_better = _micro_row(900.0, 600.0, passed=False)
        richer_but_worse = _micro_row(500.0, 1000.0, passed=False)
        self.assertEqual(learn._climb_choice(before, deeper_but_better, True, "length"), "continue")
        self.assertEqual(learn._climb_choice(before, richer_but_worse, True, "length"), "reverse")
        # A pass that became a miss is turned back, whatever its ratio.
        self.assertEqual(learn._climb_choice({**before, "passed": True}, deeper_but_better, True, "length"), "reverse")
        self.assertEqual(learn._climb_choice(before, {**richer_but_worse, "passed": True}, True, "length"), "continue")

    def test_a_small_fall_of_the_ratio_does_not_end_a_climb(self):
        before = _micro_row(400.0, 100.0, passed=False)
        self.assertFalse(learn._fell_back(before, _micro_row(390.0, 100.0, passed=False)))
        self.assertTrue(learn._fell_back(before, _micro_row(370.0, 100.0, passed=False)))

    def test_the_lesson_names_the_change_with_the_best_ratio(self):
        origin = {**_micro_row(100.0, 100.0, passed=False), "params": {"length": 20}}
        rich = {**self.rich, "params": {"length": 30}}
        steady = {**self.steady, "params": {"length": 10}}
        self.assertEqual(learn._beating_change([origin, rich, steady]), "length 20 to 10")


class SolvedSizeTests(_TempBook):
    def test_the_profit_box_is_compared_at_the_solved_size(self):
        # A $1,000 stop is $102 a micro with the commissions, so 4 MES fit the $500 risk cap.
        short = _micro_row(400.0, 90.0)
        enough = _micro_row(800.0, 90.0)
        self.assertEqual(micro_account.sized(enough, LIMITS)["micros"], 4)
        self.assertFalse(learn._meets_profit_acceptance(short))     # $1,600 at 4 MES is under $3,000
        self.assertTrue(learn._meets_profit_acceptance(enough))     # $800 on one micro is $3,200 at 4 MES

    def test_the_profit_box_is_the_windows_own(self):
        week = _micro_row(20.0, 30.0, trades=6, days=5)
        # $80 at 4 MES clears a week's share of the year ($57.69) and is far under the year's $3,000.
        self.assertTrue(learn._meets_profit_acceptance({**week, "stage_days": 7}))
        self.assertFalse(learn._meets_profit_acceptance(week))
        self.assertTrue(learn._opening_is_best([{**week, "stage_days": 7, "params": {"stop_dollars": 1000.0}}]))

    def test_the_pass_counts_while_the_profit_box_is_off(self):
        # With the profit box off (the one-shot profile) the gate is the window's pass, so a passing opening run keeps
        # its own stop and take profit (owner, 2026-12-18); a losing one does not.
        self.save({**SAVED, "use_profit": False})
        self.assertTrue(learn._meets_profit_acceptance(_micro_row(800.0, 90.0)))
        self.assertFalse(learn._meets_profit_acceptance(_micro_row(-800.0, 90.0)))

    def test_a_row_on_its_own_contract_is_compared_as_it_stands(self):
        own = {"net_profit": 3500.0, "max_drawdown": 400.0, "trades": 60, "stop_dollars": 100.0}
        self.assertTrue(learn._meets_profit_acceptance(own))
        self.assertFalse(learn._meets_profit_acceptance({**own, "net_profit": 2500.0}))

    def test_the_drawdown_limit_is_checked_at_the_solved_size(self):
        inside = _micro_row(300.0, 400.0)       # 2 MES keep the drawdown at $800
        past = _micro_row(300.0, 1200.0)        # one micro already falls $1,200
        self.assertFalse(learn._past_drawdown_limit(inside))
        self.assertTrue(learn._past_drawdown_limit(past))
        self.assertTrue(learn._exit_is_profitable(inside))
        self.assertFalse(learn._exit_is_profitable(past))
        self.assertFalse(learn._should_cut_trades(inside, learn.ACCOUNT_SIZE))
        self.assertTrue(learn._should_cut_trades(past, learn.ACCOUNT_SIZE))
        self.save({**SAVED, "use_drawdown": False})
        self.assertFalse(learn._past_drawdown_limit(past))


class TradeCapTests(_TempBook):
    def test_a_year_is_over_the_cap_above_900_trades(self):
        self.assertFalse(learn._over_trade_cap({"trades": objective.TRADE_SAVE_MAX, "days": 260}))
        self.assertTrue(learn._over_trade_cap({"trades": objective.TRADE_SAVE_MAX + 1, "days": 260}))

    def test_a_stage_keeps_only_the_900_cap_pro_rated(self):
        # 15 trades in 5 sessions is 780 a year: over the 600-a-year pace the search dropped, under the 900 cap.
        self.assertFalse(learn._over_trade_cap({"trades": 15, "days": 5}, 7))
        self.assertTrue(learn._over_trade_cap({"trades": 18, "days": 5}, 7))
        self.assertIn("900", learn._trade_cap_text({"trades": 18, "days": 5}, 7))
        self.assertNotIn("600", learn._trade_cap_text({"trades": 18, "days": 5}, 7))

    def test_the_owner_question_names_only_the_900_cap(self):
        text = learn._over_trades_question("the script", {"count": 1200, "steps": []}, None, {})
        self.assertIn("900", text)
        self.assertNotIn("600", text)


class LadderTests(_TempBook):
    BASE = {"stop_dollars": 1250.0, "tp_dollars": 3000.0, "length": 20}
    INSIDE = {"stop_dollars": 750.0, "tp_dollars": 1500.0, "length": 20}

    def _first_run(self, base=None, **source):
        execute, calls = _executor(lambda params: dict(_micro_row(30.0, 40.0, trades=30, days=21)), root="ES", timeframe="5m", **source)
        learn._search(dict(base or self.BASE), execute, learn.ACCOUNT_SIZE, 1, None, None, None, stage_days=30)
        return calls[0]

    def test_the_first_search_opens_on_the_first_pair_when_the_script_is_off_the_rules(self):
        # A $1,250 stop is above the $1,000 cap, so the study opens on the first pair: $100 with a $200 take profit.
        first = research_rules.stop_ladder("ES")[0]
        self.assertNotEqual(first, self.BASE["stop_dollars"])
        opened = self._first_run()
        self.assertEqual((opened["stop_dollars"], opened["tp_dollars"]), (first, 2 * first))

    def test_the_first_search_keeps_a_pair_inside_the_rules(self):
        opened = self._first_run(base=self.INSIDE)
        self.assertEqual((opened["stop_dollars"], opened["tp_dollars"]), (750.0, 1500.0))

    def test_a_stage_that_starts_from_a_passed_stage_keeps_its_stop(self):
        passed = {7: {"net_profit": 30.0, "params": dict(self.INSIDE), "stage_days": 7}}
        self.assertEqual(self._first_run(base=self.INSIDE, stage_runs=passed)["stop_dollars"], self.INSIDE["stop_dollars"])
        # A passed stage's stop above the cap is still held at the cap: no stop above $1,000, anywhere.
        passed = {7: {"net_profit": 30.0, "params": dict(self.BASE), "stage_days": 7}}
        self.assertEqual(self._first_run(stage_runs=passed)["stop_dollars"], 1000.0)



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

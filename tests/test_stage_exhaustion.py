"""A proving stage fails only when its attempts are spent (or no new setting is left), and says why."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import learn


def _measured(profit, trades, drawdown=300.0):
    return {"net_profit": profit, "max_drawdown": drawdown, "trades": trades, "days": 5, "profit_factor": 1.0, "win_rate": 40.0}


class StageExhaustionTests(unittest.TestCase):
    def _run(self, execute, limit=12, stage_days=7):
        from futuresfund import script_diagnosis as diagnosis
        from futuresfund.board import Board

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            script = folder / "s.pine"
            script.write_text('//@version=5\nstrategy("S")\nlength = input.int(10, "Length", minval=2, maxval=200)\n', encoding="utf-8")
            with mock.patch.object(learn, "_ensure_worker", lambda: None), mock.patch.object(diagnosis, "HOME", folder / "d"), \
                    mock.patch.object(learn, "LEARNING", folder), mock.patch.object(learn, "NOTES", folder / "notes"), \
                    mock.patch.object(learn, "PROGRESS_DIR", folder / "progress"), \
                    mock.patch("futuresfund.attempt_reason.reasoned_change", lambda *args, **kwargs: None):
                trials = learn._search({"length": 10}, execute, 50000, limit, Board(), script, None, extras=False, stage_days=stage_days)
                learn.drain_decisions()
        return trials

    def test_a_stage_with_no_trades_on_its_first_run_keeps_searching(self):
        calls = []

        def execute(params):
            calls.append(dict(params))
            # The starting settings take no trades on this short window; a longer length does.
            return _measured(120.0, 4) if int(params.get("length", 10)) > 10 else _measured(0.0, 0, 0.0)

        trials = self._run(execute)
        self.assertGreater(len(calls), 1)
        self.assertTrue(any(int(row.get("trades") or 0) > 0 for row in trials))
        self.assertFalse(trials[0].get("skipped"))

    def test_a_stage_that_never_trades_spends_its_attempts_or_runs_out_of_settings(self):
        calls = []

        def execute(params):
            calls.append(dict(params))
            return _measured(0.0, 0, 0.0)

        trials = self._run(execute, limit=12)
        # It is not ended after the first run: it either spends all 12 runs or tries every setting it has.
        self.assertGreater(len(calls), 1)
        if len(calls) < 12:
            self.assertEqual(getattr(trials, "stop_reason", ""), "No new settings were left to try.")

    def test_a_stage_with_no_trade_on_this_chart_leaves_after_twenty_flat_runs(self):
        calls = []

        def execute(params):
            calls.append(dict(params))
            # A 9:30 opening range on hourly bars: no setting ever enters.
            return _measured(0.0, 0, 0.0)

        trials = self._run(execute, limit=60)
        self.assertEqual(len(calls), learn.FLAT_RUNS)
        self.assertEqual(getattr(trials, "stop_reason", ""), f"It took no trades {learn.FLAT_RUNS} times in a row on this chart.")
        self.assertIn("7-day stage", trials[-1].get("note") or "")
        # The chart counts as finished, so it does not take the same script again.
        self.assertTrue(trials[-1].get("skipped"))
        self.assertTrue(learn._attempted({"attempts": 1, "trials": [dict(row) for row in trials], "best": dict(trials[-1])}))
        # The stage fails on this chart only: it is not parked for the owner and not cut off.
        self.assertFalse(getattr(trials, "flat_stop", False))
        self.assertFalse(getattr(trials, "skipped", False))
        self.assertEqual(
            learn._stage_fail_reason(trials, len(calls), 60),
            f"It took no trades {learn.FLAT_RUNS} times in a row on this chart. It ran {learn.FLAT_RUNS} of 60 attempts and none passed.",
        )

    def test_the_flat_count_carries_across_a_stage_that_was_cut_off_and_resumed(self):
        from futuresfund import script_diagnosis as diagnosis
        from futuresfund.board import Board

        calls = []

        def execute(params):
            calls.append(dict(params))
            return _measured(0.0, 0, 0.0)

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            script = folder / "s.pine"
            script.write_text('//@version=5\nstrategy("S")\nlength = input.int(10, "Length", minval=2, maxval=200)\n', encoding="utf-8")
            with mock.patch.object(learn, "_ensure_worker", lambda: None), mock.patch.object(diagnosis, "HOME", folder / "d"), \
                    mock.patch.object(learn, "LEARNING", folder), mock.patch.object(learn, "NOTES", folder / "notes"), \
                    mock.patch.object(learn, "PROGRESS_DIR", folder / "progress"), \
                    mock.patch("futuresfund.attempt_reason.reasoned_change", lambda *args, **kwargs: None):
                # The first search is cut off after 12 runs (its budget here), as a desk restart would.
                first = learn._search({"length": 10}, execute, 50000, 12, Board(), script, None, extras=False, stage_days=7)
                self.assertNotIn("took no trades", str(getattr(first, "stop_reason", "") or ""))
                done = len(calls)
                second = learn._search({"length": 10}, execute, 50000, 60, Board(), script, None, extras=False, stage_days=7)
                learn.drain_decisions()
        self.assertEqual(len(calls), learn.FLAT_RUNS)
        self.assertLess(len(calls) - done, learn.FLAT_RUNS)
        self.assertEqual(getattr(second, "stop_reason", ""), f"It took no trades {learn.FLAT_RUNS} times in a row on this chart.")

    def test_a_stage_that_traded_on_this_chart_is_not_left_for_flat_runs(self):
        calls = []

        def execute(params):
            calls.append(dict(params))
            # The first run enters; every later setting walks into ones that do not.
            return _measured(80.0, 3) if len(calls) == 1 else _measured(0.0, 0, 0.0)

        trials = self._run(execute, limit=30)
        # It ends on its budget or the settings it has left, never on the no-trade rule.
        self.assertGreater(len(calls), 1)
        self.assertNotIn("took no trades", str(getattr(trials, "stop_reason", "") or ""))

    def test_every_engine_run_of_a_stage_is_an_attempt(self):
        calls = []

        def execute(params):
            calls.append(dict(params))
            # Every setting gives the same result: repeats are runs too, so the budget ends the stage.
            return _measured(50.0, 3)

        trials = self._run(execute, limit=10)
        self.assertLessEqual(len(calls), 10)
        self.assertEqual(int(trials.engine_runs), len(calls))


class FailReasonTests(unittest.TestCase):
    def test_the_reason_a_stage_failed(self):
        spent = learn._Trials([{"net_profit": 10.0, "trades": 3}])
        self.assertEqual(learn._stage_fail_reason(spent, 100, 100), "It used all 100 attempts and none passed the stage.")
        short = learn._Trials([{"net_profit": 10.0, "trades": 3}])
        short.stop_reason = "No new settings were left to try."
        self.assertEqual(learn._stage_fail_reason(short, 19, 100), "No new settings were left to try. It ran 19 of 100 attempts and none passed.")
        broken = learn._Trials([{"unrunnable": "The session string is not valid."}])
        self.assertEqual(learn._stage_fail_reason(broken, 1, 100), "The session string is not valid.")

    def test_the_ledger_keeps_a_failed_stages_reason_and_the_table_shows_it(self):
        from futuresfund import proving

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(proving, "_home", lambda: Path(tmp)):
            proving.mark("S.txt", "ES", "5m", 7, "testing")
            proving.mark("S.txt", "ES", "5m", 7, "failed", {"attempts_used": 100, "attempt_budget": 100}, reason="It used all 100 attempts and none passed the stage.")
            row = next(iter(proving._load().values()))
            self.assertEqual(row["reason"], "It used all 100 attempts and none passed the stage.")
            proving.mark("S.txt", "ES", "5m", 7, "testing")
            self.assertNotIn("reason", next(iter(proving._load().values())))
        app = (Path(learn.__file__).resolve().parent / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('(row.status === "stopped" || row.status === "failed") && row.reason', app)


if __name__ == "__main__":
    unittest.main()

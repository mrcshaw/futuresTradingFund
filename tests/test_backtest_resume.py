"""A backtest is stopped only when PineTS stalls, a timeout is not a failed stage, and a cut-off search resumes."""

import json
import queue
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import pinets_engine as pe


class _FakeProc:
    def __init__(self):
        self.lines = []
        self.stdin = self

    def poll(self):
        return None

    def write(self, text):
        self.lines.append(text)

    def flush(self):
        pass


def _server(replies):
    server = pe._Server()
    server.proc = _FakeProc()
    server.replies = replies
    server.close = lambda: None
    return server


class HeartbeatTests(unittest.TestCase):
    def test_a_long_run_that_keeps_beating_is_not_cut(self):
        replies = queue.Queue()

        def feed():
            for bar in range(6):
                time.sleep(0.3)
                replies.put({"id": 1, "beat": bar * 1024, "of": 9000})
            replies.put({"id": 1, "trades": []})

        threading.Thread(target=feed, daemon=True).start()
        with mock.patch.object(pe, "STALL_SECONDS", 1):
            # 1.8 seconds in all, longer than the stall limit, but never 1 second without a beat.
            reply = _server(replies)._ask({"id": 1})
        self.assertEqual(reply, {"id": 1, "trades": []})

    def test_a_run_that_stops_moving_is_stopped_as_a_stall(self):
        with mock.patch.object(pe, "STALL_SECONDS", 1):
            started = time.monotonic()
            with self.assertRaises(pe.PineTSStalled) as caught:
                _server(queue.Queue())._ask({"id": 1})
        self.assertLess(time.monotonic() - started, 5)
        self.assertIn("stopped moving", str(caught.exception))
        self.assertNotIn("10 minutes", str(caught.exception))

    def test_the_runner_sends_the_heartbeat_from_the_bar_loop(self):
        runner = pe.RUNNER.read_text(encoding="utf-8")
        self.assertIn('name: "bar heartbeat"', runner)
        self.assertIn("globalThis.__deskBeat", runner)
        self.assertIn("fs.writeSync(1", runner)


class RetryTests(unittest.TestCase):
    def _bars(self):
        from futuresfund.backtrader_engine import Bar

        return [Bar(1_700_000_000 + 300 * i, 100.0, 101.0, 99.0, 100.5, 10.0) for i in range(3)]

    def test_a_stalled_run_is_tried_once_more_on_a_fresh_node(self):
        calls = []

        def served(request, candles, key, lead=None):
            calls.append(1)
            if len(calls) == 1:
                raise pe.PineTSStalled("PineTS stopped moving.")
            return {"trades": []}

        with mock.patch.object(pe, "_run_served", served), mock.patch.object(pe, "_server_wanted", lambda: True):
            self.assertEqual(pe.run_pinets('//@version=5\nstrategy("S")\n', self._bars(), "5m", "ES"), [])
        self.assertEqual(len(calls), 2)

    def test_a_second_stall_counts_and_a_script_error_is_not_tried_again(self):
        stalls = mock.Mock(side_effect=pe.PineTSStalled("PineTS stopped moving."))
        with mock.patch.object(pe, "_run_served", stalls), mock.patch.object(pe, "_server_wanted", lambda: True):
            with self.assertRaises(pe.PineTSStalled):
                pe.run_pinets('//@version=5\nstrategy("S")\n', self._bars(), "5m", "ES")
        self.assertEqual(stalls.call_count, 2)
        broken = mock.Mock(side_effect=pe.PineTSScriptError("bad session"))
        with mock.patch.object(pe, "_run_served", broken), mock.patch.object(pe, "_server_wanted", lambda: True):
            with self.assertRaises(pe.PineTSScriptError):
                pe.run_pinets('//@version=5\nstrategy("S")\n', self._bars(), "5m", "ES")
        self.assertEqual(broken.call_count, 1)

    def test_a_run_beside_the_shared_node_gets_its_own_node_with_the_heartbeat(self):
        private = mock.Mock(return_value={"trades": []})
        with mock.patch.object(pe, "_run_served", lambda *args: None), mock.patch.object(pe, "_run_private", private), \
                mock.patch.object(pe, "_server_wanted", lambda: True), mock.patch.object(pe, "_run_once") as once:
            pe.run_pinets('//@version=5\nstrategy("S")\n', self._bars(), "5m", "ES")
        private.assert_called_once()
        once.assert_not_called()


class StageCutOffTests(unittest.TestCase):
    def test_an_engine_fault_cuts_the_stage_off_instead_of_failing_or_passing_it(self):
        from futuresfund import learn

        trials = learn._Trials([{"net_profit": 500.0, "stage_passed": True}, {"error": "PineTS stopped moving.", "fatal": True, "engine_fault": True}])
        self.assertTrue(learn._stage_cut_off(trials, None, trials[0]))
        self.assertTrue(learn._stage_cut_off(trials, None, None))
        self.assertFalse(learn._stage_cut_off(learn._Trials([{"net_profit": 1.0}]), None, None))


class ProgressTests(unittest.TestCase):
    def setUp(self):
        from futuresfund import learn

        self.learn = learn
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(learn, "PROGRESS_DIR", Path(folder.name) / "progress")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = Path(folder.name) / "Script.txt"
        self.holder = {"root": "ES", "timeframe": "5m", "text": '//@version=5\nstrategy("S")\n'}

    def _open(self, base=None, year=True, stage=None):
        return self.learn._Progress.open(self.path, self.holder, stage, year, base or {"length": 10}, object())

    def test_kept_attempts_resume_from_the_best_with_the_attempts_left(self):
        progress = self._open()
        rows = [
            ({"length": 10}, {"params": {"length": 10}, "net_profit": 100.0, "trades": 5}),
            ({"length": 12}, {"params": {"length": 12}, "net_profit": 400.0, "trades": 5}),
            ({"length": 14}, {"params": {"length": 14}, "net_profit": 200.0, "trades": 5}),
        ]
        for done, (plan, row) in enumerate(rows, 1):
            progress.record(self.learn._key(plan), row, done)
        resumed = self._open().resume(300)
        self.assertEqual(resumed["done"], 3)
        self.assertEqual(resumed["left"], 297)
        self.assertEqual(resumed["best"], {"length": 12})
        # The best runs first again for its full result; the other two are not run again.
        self.assertEqual(resumed["tried"], {self.learn._key({"length": 10}), self.learn._key({"length": 14})})

    def test_a_pass_beats_a_bigger_profit_that_did_not_pass(self):
        progress = self._open(stage=7, year=False)
        progress.record("a", {"params": {"length": 1}, "net_profit": 900.0, "trades": 5}, 1, passed=False)
        progress.record("b", {"params": {"length": 2}, "net_profit": 300.0, "max_drawdown": 50.0, "trades": 5}, 2, passed=True)
        progress.record("c", {"params": {"length": 3}, "net_profit": 950.0, "trades": 5}, 3, passed=False)
        self.assertEqual(self._open(stage=7, year=False).resume(100)["best"], {"length": 2})

    def test_other_settings_or_a_changed_script_start_a_new_search(self):
        progress = self._open()
        progress.record("a", {"params": {"length": 10}, "net_profit": 1.0, "trades": 1}, 1)
        self.assertIsNone(self._open(base={"length": 99}).resume(300))
        self.assertFalse(progress.file.exists())
        progress = self._open()
        progress.record("a", {"params": {"length": 10}, "net_profit": 1.0, "trades": 1}, 1)
        self.holder["text"] += "// changed\n"
        self.assertIsNone(self._open().resume(300))

    def test_each_stage_and_chart_keeps_its_own(self):
        year = self._open()
        stage = self._open(stage=30, year=False)
        self.assertNotEqual(year.file, stage.file)
        self.holder["root"] = "NQ"
        self.assertNotEqual(self._open().file, year.file)
        self.assertIsNone(self.learn._Progress.open(self.path, self.holder, None, False, {}, object()))
        self.assertIsNone(self.learn._Progress.open(self.path, self.holder, 7, False, {}, None))


    def test_a_resumed_stage_starts_from_its_pass_not_a_bigger_failing_profit(self):
        from futuresfund import learn
        from futuresfund.objective import stage_passed

        rows = {
            learn._key({"length": 10}): {"params": {"length": 10}, "net_profit": 300.0, "max_drawdown": 80.0, "trades": 4, "days": 5, "profit_factor": 2.0, "win_rate": 60.0},
            learn._key({"length": 12}): {"params": {"length": 12}, "net_profit": 950.0, "max_drawdown": 2500.0, "trades": 4, "days": 5, "profit_factor": 1.2, "win_rate": 40.0},
        }
        progress = self._open(stage=7, year=False)
        for done, (mark, row) in enumerate(rows.items(), 1):
            progress.record(mark, row, done, passed=bool(stage_passed(row, 7, 50000)))
        self.assertTrue(stage_passed(rows[learn._key({"length": 10})], 7, 50000))
        self.assertFalse(stage_passed(rows[learn._key({"length": 12})], 7, 50000))
        self.assertEqual(self._open(stage=7, year=False).resume(100)["best"], {"length": 10})


class SearchResumeTests(unittest.TestCase):
    def test_a_stage_cut_off_by_a_stop_resumes_where_it_stopped(self):
        from futuresfund import learn
        from futuresfund import script_diagnosis as diagnosis
        from futuresfund.board import Board

        board = Board()
        runs = []
        stop_at = [3]

        def execute(params):
            runs.append(dict(params))
            if len(runs) == stop_at[0]:
                board.cancel.set()
            length = float(params.get("length", 0))
            return {"net_profit": 50.0 + length, "max_drawdown": 400.0, "trades": 3, "days": 5, "profit_factor": 1.1, "win_rate": 40.0}

        execute.source = {"root": "ES", "timeframe": "5m", "text": '//@version=5\nstrategy("S")\nlength = input.int(10, "Length", minval=2, maxval=200)\n'}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(learn, "_ensure_worker", lambda: None):
            folder = Path(tmp)
            script = folder / "s.pine"
            script.write_text(execute.source["text"], encoding="utf-8")
            with mock.patch.object(diagnosis, "HOME", folder / "d"), mock.patch.object(learn, "LEARNING", folder), \
                    mock.patch.object(learn, "NOTES", folder / "notes"), mock.patch.object(learn, "PROGRESS_DIR", folder / "progress"), \
                    mock.patch("futuresfund.attempt_reason.reasoned_change", lambda *args, **kwargs: None):
                first = learn._search({"length": 10}, execute, 50000, 8, board, script, None, stage_days=7)
                learn.drain_decisions()
                kept = json.loads(next((folder / "progress").glob("*.json")).read_text(encoding="utf-8"))
                self.assertEqual(kept["done"], len(first))
                tried_first = [learn._key(row["params"]) for row in first]
                board.cancel.clear()
                runs.clear()
                stop_at[0] = 0
                second = learn._search({"length": 10}, execute, 50000, 8, board, script, None, stage_days=7)
                learn.drain_decisions()
                left = list((folder / "progress").glob("*.json"))
        self.assertGreaterEqual(len(first), 1)
        self.assertEqual(second.resumed_attempts, len(first))
        self.assertLessEqual(len(second), 8 - len(first))
        # The resumed search starts from the best result, then runs only settings it had not tried.
        self.assertEqual(second[0]["params"], max(first, key=lambda row: row["net_profit"])["params"])
        self.assertFalse(set(learn._key(row["params"]) for row in second[1:]) & set(tried_first))
        self.assertTrue(any("resumes its 7-day stage where it stopped" in message["text"] for message in board.messages))
        # It ended on its own this time, so nothing is kept to resume.
        self.assertEqual(left, [])


class StopTests(unittest.TestCase):
    def test_a_stop_cuts_a_backtest_that_is_running(self):
        from types import SimpleNamespace

        from futuresfund import engine_workers

        desk = engine_workers.EngineDesk.__new__(engine_workers.EngineDesk)
        desk._closed = threading.Event()
        ended = []

        class Proc:
            def is_alive(self):
                return True

            def terminate(self):
                ended.append(1)

            def join(self, timeout=None):
                pass

        worker = SimpleNamespace(inbound=queue.Queue(), outbound=queue.Queue(), proc=Proc(), charts={"k": 1})
        cancel = threading.Event()
        threading.Timer(0.3, cancel.set).start()
        started = time.monotonic()
        message = desk._ask(worker, 0, {"id": 1, "cancel": cancel, "timeframe": "5m", "label": "s"}, {})
        self.assertLess(time.monotonic() - started, 3)
        self.assertTrue(message["ok"])
        self.assertTrue(message["result"].get("stopped"))
        self.assertEqual(ended, [1])

    def test_the_desk_going_down_tells_research_first_and_keeps_research_on(self):
        from futuresfund import server

        server.board.cancel.clear()
        with mock.patch.object(server.time, "sleep") as slept, mock.patch.object(server, "_RESEARCH_ON") as marker:
            server._shutdown()
        self.assertTrue(server.board.cancel.is_set())
        slept.assert_called_once()
        marker.unlink.assert_not_called()
        server.board.cancel.clear()


if __name__ == "__main__":
    unittest.main()

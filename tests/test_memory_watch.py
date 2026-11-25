"""The memory and research-progress watch: one post and one email for each spell."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import memory_watch
from futuresfund import pinets_engine

MEMINFO = "MemTotal:       49283072 kB\nMemFree:  100 kB\nMemAvailable:    {free} kB\nSwapTotal:      16777216 kB\nSwapFree:        4194304 kB\n"


def memory(free_gb: float) -> dict:
    return memory_watch.meminfo(MEMINFO.format(free=int(free_gb * 1048576)))


class MemoryWatchTests(unittest.TestCase):
    def setUp(self):
        memory_watch._open.clear()
        memory_watch._low_checks = 0

    def test_meminfo_reads_free_memory_and_swap(self):
        found = memory(2.3)
        self.assertAlmostEqual(found["total"], 47.0, places=1)
        self.assertAlmostEqual(found["available"], 2.3, places=1)
        self.assertAlmostEqual(found["swap_used"], 12.0, places=1)
        self.assertEqual(memory_watch.meminfo("nothing here"), {})

    def test_low_memory_alerts_once_after_five_minutes(self):
        sent = []
        board = mock.MagicMock()
        for minute in range(memory_watch.LOW_MINUTES + 3):
            memory_watch.check(board, lambda body, subject: sent.append(subject), memory=memory(2.3),
                               newest=time.time(), research_on=True)
        self.assertEqual(sent, ["Futures desk is low on memory"])
        self.assertIn("12.0 GB is in swap", board.post.call_args.args[1])

    def test_a_new_spell_after_recovery_alerts_again(self):
        sent = []
        send = lambda body, subject: sent.append(subject)
        for free in [2.0] * memory_watch.LOW_MINUTES + [20.0] + [2.0] * memory_watch.LOW_MINUTES:
            memory_watch.check(None, send, memory=memory(free), newest=time.time(), research_on=True)
        self.assertEqual(len(sent), 2)

    def test_enough_memory_says_nothing(self):
        sent = []
        for _ in range(10):
            memory_watch.check(None, lambda body, subject: sent.append(subject), memory=memory(20.0),
                               newest=time.time(), research_on=True)
        self.assertEqual(sent, [])

    def test_research_that_stopped_moving_alerts_once(self):
        sent = []
        now = time.time()
        old = now - (memory_watch.STALLED_MINUTES + 1) * 60
        for _ in range(3):
            memory_watch.check(None, lambda body, subject: sent.append(subject), memory={}, newest=old,
                               research_on=True, now=now)
        self.assertEqual(sent, ["Futures desk research has stopped moving"])

    def test_stopped_research_is_not_stalled(self):
        old = time.time() - 10 * 3600
        self.assertEqual(memory_watch.progress_issue(old, time.time(), research_on=False), "")
        self.assertEqual(memory_watch.progress_issue(0, time.time(), research_on=True), "")

    def test_newest_progress_reads_the_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(memory_watch.newest_progress(Path(tmp)), 0.0)
            (Path(tmp) / "a_365d.json").write_text("{}")
            self.assertGreater(memory_watch.newest_progress(Path(tmp)), 0.0)


class PineTSServerMemoryTests(unittest.TestCase):
    def test_a_large_server_is_started_again(self):
        server = pinets_engine._Server()
        server.proc = mock.MagicMock()
        server.proc.poll.return_value = None
        with mock.patch.object(server, "memory_mb", return_value=pinets_engine.SERVER_MEMORY_MB + 1), \
                mock.patch.object(server, "_start", side_effect=RuntimeError("started")) as started:
            with self.assertRaises(RuntimeError):
                server.run({}, [], None)
        started.assert_called_once()

    def test_memory_is_zero_without_proc(self):
        server = pinets_engine._Server()
        self.assertEqual(server.memory_mb(), 0.0)
        server.proc = mock.MagicMock(pid=999999999)
        self.assertEqual(server.memory_mb(), 0.0)


if __name__ == "__main__":
    unittest.main()


class ModelWatchTests(unittest.TestCase):
    def setUp(self):
        from futuresfund import memory_watch as mw
        mw._model_misses = 0
        mw._open.discard("model")

    def test_model_down_alerts_once_after_three_minutes_and_again_after_recovery(self):
        from futuresfund import memory_watch as mw
        sent = []
        send = lambda text, subject: sent.append(subject)
        self.assertEqual([mw.check_model(None, send, answers=False) != "" for _ in range(5)], [False, False, True, False, False])
        self.assertEqual(len(sent), 1)
        mw.check_model(None, send, answers=True)
        for _ in range(3):
            mw.check_model(None, send, answers=False)
        self.assertEqual(len(sent), 2)

    def test_heartbeat_counts_as_progress(self):
        import tempfile, os
        from pathlib import Path
        from futuresfund import memory_watch as mw
        with tempfile.TemporaryDirectory() as folder:
            old = Path(folder) / "a.json"
            old.write_text("{}")
            os.utime(old, (1000, 1000))
            (Path(folder) / "_heartbeat").touch()
            self.assertGreater(mw.newest_progress(Path(folder)), 1000)

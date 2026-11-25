"""Start pressed while a Stop is finishing brings the chart engines back (owner, 2026-11-21)."""

import threading
import time
import unittest
from unittest import mock

from futuresfund import learn


class _Board:
    def __init__(self):
        self.cancel = threading.Event()
        self.posts = []

    def post(self, author, text, kind="log", channel=None):
        self.posts.append(text)


class RevivalTests(unittest.TestCase):
    def setUp(self):
        self.board = _Board()
        self.starts = {"engine": 0, "writer": 0}
        threads = mock.patch.object(learn, "_engine_threads", {})
        starters = mock.patch.object(learn, "_engine_starters", {})
        self.threads = threads.start()
        self.starters = starters.start()
        self.addCleanup(threads.stop)
        self.addCleanup(starters.stop)

    def _loop(self, kind):
        """An engine loop: it runs until Stop, like developer_loop and run_chart_creation."""
        def run():
            self.starts[kind] += 1
            while not self.board.cancel.is_set():
                time.sleep(0.01)
        return run

    def _engine(self):
        def start():
            thread = threading.Thread(target=self._loop("engine"), daemon=True)
            self.threads[1] = thread
            return thread
        self.starters[1] = start
        start().start()

    def _writer(self):
        make = lambda: threading.Thread(target=self._loop("writer"), daemon=True)
        thread = make()
        thread.start()
        return {"writer": make}, {"writer": thread}

    def _supervise(self, writers, writer_threads):
        thread = threading.Thread(target=learn.keep_engines_running, args=(self.board, writers, writer_threads, 0.02), daemon=True)
        thread.start()
        return thread

    def _wait_for(self, check, seconds=3.0):
        end = time.time() + seconds
        while time.time() < end:
            if check():
                return True
            time.sleep(0.01)
        return False

    def test_stop_then_start_brings_a_finished_engine_back(self):
        self._engine()
        writers, writer_threads = self._writer()
        supervisor = self._supervise(writers, writer_threads)
        # Stop: the engine ends. The writer is still busy (here: kept alive by hand).
        busy = threading.Event()
        writer_threads["writer"] = threading.Thread(target=busy.wait, daemon=True)
        writer_threads["writer"].start()
        self.board.cancel.set()
        self.assertTrue(self._wait_for(lambda: not self.threads[1].is_alive()))
        # Start, before the Stop finished: the run goes on and the engine comes back.
        self.board.cancel.clear()
        self.assertTrue(self._wait_for(lambda: self.starts["engine"] == 2 and self.threads[1].is_alive()))
        self.assertTrue(any("engine 1" in text for text in self.board.posts))
        busy.set()
        self.board.cancel.set()
        supervisor.join(timeout=3)
        self.assertFalse(supervisor.is_alive(), "Stop ends the run once every thread has ended")

    def test_a_writer_that_ended_comes_back_too(self):
        self._engine()
        writers, writer_threads = self._writer()
        writer_threads["writer"] = threading.Thread(target=lambda: None, daemon=True)
        writer_threads["writer"].start()
        supervisor = self._supervise(writers, writer_threads)
        self.assertTrue(self._wait_for(lambda: self.starts["writer"] == 2))
        self.board.cancel.set()
        supervisor.join(timeout=3)
        self.assertFalse(supervisor.is_alive())

    def test_stop_ends_the_run_without_starting_anything(self):
        self._engine()
        writers, writer_threads = self._writer()
        supervisor = self._supervise(writers, writer_threads)
        self.board.cancel.set()
        supervisor.join(timeout=3)
        self.assertFalse(supervisor.is_alive())
        self.assertEqual(self.starts, {"engine": 1, "writer": 1})
        self.assertEqual(self.board.posts, [])


if __name__ == "__main__":
    unittest.main()

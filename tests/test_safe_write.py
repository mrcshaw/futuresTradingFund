"""A file a Windows program holds for a moment is written once it is let go (2026-12-24, OSError 22 on the bind mount)."""

import errno
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import safe_write, strategy_team

# Maps the file, as git status does, or only opens it, and says so. Lets it go after the seconds given.
_HOLDER = """
import mmap, sys, time
handle = open(sys.argv[1], "rb")
if sys.argv[3] == "map":
    view = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
print("held", flush=True)
time.sleep(float(sys.argv[2]))
"""


class SafeWriteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = self.folder / "creation_queue.json"
        self.file.write_text("old " * 5000, encoding="utf-8")

    def _hold(self, seconds: float, how: str = "map") -> subprocess.Popen:
        held = subprocess.Popen([sys.executable, "-c", _HOLDER, str(self.file), str(seconds), how], stdout=subprocess.PIPE, text=True)
        self.addCleanup(held.stdout.close)
        self.addCleanup(held.wait)
        self.addCleanup(held.kill)
        self.assertEqual(held.stdout.readline().strip(), "held")
        return held

    def _only_the_file(self):
        self.assertEqual([path.name for path in self.folder.iterdir()], [self.file.name])

    @unittest.skipUnless(os.name == "nt", "Only Windows refuses a mapped file.")
    def test_a_mapped_file_is_written_whole_once_it_is_let_go(self):
        self._hold(1.5)
        with self.assertRaises(OSError) as refused:
            open(self.file, "w", encoding="utf-8")
        self.assertEqual(refused.exception.errno, errno.EINVAL)
        text = json.dumps({"scripts": [f"draft_{number}.pine" for number in range(3000)]})
        started = time.monotonic()
        safe_write.write_text(self.file, text)
        self.assertGreater(time.monotonic() - started, 0.5)
        self.assertEqual(self.file.read_text(encoding="utf-8"), text)
        self._only_the_file()

    @unittest.skipUnless(os.name == "nt", "Only Windows refuses a mapped file.")
    def test_the_creation_queue_survives_a_mapped_file(self):
        self.file.write_text(json.dumps({"kind": "creation_queue", "scripts": ["first.pine"]}), encoding="utf-8")
        self._hold(1.0)
        strategy_team.enqueue_script("second.pine", self.file)
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8"))["scripts"], ["first.pine", "second.pine"])
        self._only_the_file()

    @unittest.skipUnless(os.name == "nt", "Only Windows refuses the swap onto an open file.")
    def test_a_file_only_open_for_reading_is_written_before_it_is_let_go(self):
        held = self._hold(30, "open")
        with mock.patch.object(safe_write, "SWAP_ONLY_SECONDS", 0.2):
            safe_write.write_text(self.file, "new")
        self.assertIsNone(held.poll())
        self.assertEqual(self.file.read_text(encoding="utf-8"), "new")
        self._only_the_file()

    @unittest.skipUnless(os.name == "nt", "Only Windows refuses a mapped file.")
    def test_a_file_that_is_never_let_go_stays_whole_and_the_error_is_raised(self):
        before = self.file.read_text(encoding="utf-8")
        self._hold(30)
        for swap_only in (False, True):
            with mock.patch.object(safe_write, "WAIT_SECONDS", 0.4), mock.patch.object(safe_write, "SWAP_ONLY_SECONDS", 0.1):
                with self.assertRaises(PermissionError):
                    safe_write.write_text(self.file, "new", swap_only=swap_only)
            self.assertEqual(self.file.read_text(encoding="utf-8"), before)
            self._only_the_file()

    def test_swap_only_never_writes_straight_onto_the_file(self):
        with mock.patch("os.replace", side_effect=PermissionError(13, "Permission denied")), \
             mock.patch.object(safe_write, "WAIT_SECONDS", 0.2), mock.patch.object(safe_write, "SWAP_ONLY_SECONDS", 0.0), \
             mock.patch.object(safe_write, "_write_onto") as onto:
            with self.assertRaises(PermissionError):
                safe_write.write_text(self.file, "new", swap_only=True)
        onto.assert_not_called()

    def test_another_error_is_raised_at_once(self):
        with mock.patch.object(safe_write.time, "sleep") as pause:
            with self.assertRaises(FileNotFoundError):
                safe_write.write_text(self.folder / "missing" / "note.json", "new")
        pause.assert_not_called()

    def test_threads_writing_the_same_file_leave_one_whole_text(self):
        texts = [str(number) * 20000 for number in range(6)]
        threads = [threading.Thread(target=safe_write.write_text, args=(self.file, text)) for text in texts]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertIn(self.file.read_text(encoding="utf-8"), texts)
        self._only_the_file()


if __name__ == "__main__":
    unittest.main()

"""After a restart, a chart runs its stopped stages first, and a script the engine could not finish gets its turn back."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import learn


class ResumeFirstTests(unittest.TestCase):
    def test_a_chart_runs_the_stage_closest_to_filing_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            names = ["a_fresh.txt", "b_year.txt", "c_ninety.txt"]
            for name in names:
                (folder / name).write_text('//@version=5\nstrategy("S")\nif close > open\n    strategy.entry("L", strategy.long)\n', encoding="utf-8")
            resumes = {"b_year.txt": {"YM": 365}, "c_ninety.txt": {"YM": 90}}
            with mock.patch.object(learn, "LEARNING", folder), mock.patch.object(learn, "CREATED", folder / "none"), \
                    mock.patch.object(learn, "_resumable_roots", lambda path, timeframe: resumes.get(path.name, {})), \
                    mock.patch.object(learn, "_needs", lambda path, timeframe, views, root: True), \
                    mock.patch.object(learn, "_folder_views", lambda folder: {}):
                order = [path.name for path in learn.jobs_for_chart("2m", root="YM")]
        self.assertEqual(order, ["b_year.txt", "c_ninety.txt", "a_fresh.txt"])

    def test_the_resume_stage_of_a_file(self):
        with mock.patch.object(learn, "_resumable_roots", lambda path, timeframe: {"YM": 365, "ES": 30}):
            self.assertEqual(learn._resume_stage_of(Path("s.txt"), "2m", "YM"), 365)
            self.assertEqual(learn._resume_stage_of(Path("s.txt"), "2m", "ES"), 30)
            self.assertEqual(learn._resume_stage_of(Path("s.txt"), "2m", "NQ"), 0)
            self.assertEqual(learn._resume_stage_of(Path("s.txt"), "2m", None), 365)
        with mock.patch.object(learn, "_resumable_roots", lambda path, timeframe: {}):
            self.assertEqual(learn._resume_stage_of(Path("s.txt"), "2m", "YM"), 0)


class ParkedReleaseTests(unittest.TestCase):
    def test_a_script_the_engine_could_not_finish_gets_its_turn_back_this_run(self):
        path = Path("C:/x/s.txt")
        with learn._held_lock:
            learn._held_back.clear()
            learn._engine_parked.clear()
        try:
            learn.park_engine_script(path, "2m", "YM")
            with learn._held_lock:
                held = set(learn._held_back) | set(learn._engine_parked)
            self.assertTrue(learn.is_held(held, path, "2m", "YM"))
            # Another chart's round does not release it.
            self.assertFalse(learn.release_retries("5m", {}, "YM"))
            # Its own chart's round does, and it is no longer parked.
            self.assertTrue(learn.release_retries("2m", {}, "YM"))
            with learn._held_lock:
                held = set(learn._held_back) | set(learn._engine_parked)
            self.assertFalse(learn.is_held(held, path, "2m", "YM"))
        finally:
            with learn._held_lock:
                learn._held_back.clear()
                learn._engine_parked.clear()


if __name__ == "__main__":
    unittest.main()

"""A filed script put back in the learning folder is studied again (owner, 2026-11-21)."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from futuresfund import learn


class _Board:
    def __init__(self):
        self.posts = []

    def post(self, author, text, kind="log", channel=None):
        self.posts.append(text)


class ReloadTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.learning, self.learned, self.notes = root / "learningStrategies", root / "learnedStrategies", root / "notes"
        self.unproven, self.cannot = root / "unprovenStrategies", root / "cannotRunStrategies"
        for item in (self.learning, self.learned, self.notes, self.unproven, self.cannot):
            item.mkdir()
        for name, value in (("LEARNING", self.learning), ("LEARNED", self.learned), ("NOTES", self.notes),
                            ("UNPROVEN", self.unproven), ("CANNOT_RUN", self.cannot)):
            patch = mock.patch.object(learn, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        forget = mock.patch.object(learn, "_forget_resume")
        self.forget = forget.start()
        self.addCleanup(forget.stop)
        self.board = _Board()

    def _script(self, name="ema_done.pine"):
        path = self.learning / name
        path.write_text('strategy("EMA done")', encoding="utf-8")
        return path

    def _finished(self, path, **extra):
        notes = {
            "file": path.name,
            "workflow": learn.WORKFLOW_VERSION,
            "instruments": {
                name: {"attempts": 1, "trials": [{"trades": 10, "net_profit": 1, "max_drawdown": 1}]}
                for name in learn.research_instruments()
            },
            **extra,
        }
        (self.notes / f"{path.stem}.json").write_text(json.dumps(notes), encoding="utf-8")
        return notes

    def _note(self, path):
        return json.loads((self.notes / f"{path.stem}.json").read_text(encoding="utf-8"))

    def test_filing_marks_the_note(self):
        path = self._script()
        self._finished(path)
        learn.file_completed_scripts(self.board)
        self.assertFalse(path.exists())
        self.assertTrue((self.learned / path.name).exists())
        self.assertTrue(self._note(path).get("filed_at"))

    def test_a_filed_script_put_back_runs_every_chart_again(self):
        path = self._script()
        self._finished(path)
        learn.file_completed_scripts(self.board)
        # The owner copies the script back into the learning folder.
        self._script()
        learn.file_completed_scripts(self.board)
        self.assertTrue(path.exists(), "a reloaded script stays in the learning folder")
        note = self._note(path)
        self.assertNotIn("instruments", note)
        self.assertNotIn("filed_at", note)
        self.assertEqual(note["reloaded"], 1)
        self.assertEqual(learn.pending_for_chart(note, learn.RESEARCH_CHARTS[0]), learn.research_instruments())
        kept = list((self.notes / learn.RELOADED_NOTES).glob("ema_done_*.json"))
        self.assertEqual(len(kept), 1)
        self.assertIn("instruments", json.loads(kept[0].read_text(encoding="utf-8")))
        self.forget.assert_called_once_with(path)
        self.assertIn("put back in the learning folder", self.board.posts[-1])

    def test_the_rerun_files_normally_and_a_second_reload_runs_again(self):
        path = self._script()
        self._finished(path)
        learn.file_completed_scripts(self.board)
        self._script()
        learn.file_completed_scripts(self.board)
        # The rerun finishes every chart: it is filed, not reloaded again.
        self._finished(path, reloaded=1, reloaded_at=self._note(path)["reloaded_at"])
        learn.file_completed_scripts(self.board)
        self.assertFalse(path.exists())
        self.assertTrue(self._note(path).get("filed_at"))
        # Put back once more: it runs again.
        self._script()
        learn.file_completed_scripts(self.board)
        self.assertTrue(path.exists())
        self.assertEqual(self._note(path)["reloaded"], 2)
        self.assertEqual(len(list((self.notes / learn.RELOADED_NOTES).glob("ema_done_*.json"))), 2)

    def test_a_script_filed_before_this_change_counts_its_learned_copy(self):
        path = self._script()
        notes = self._finished(path)
        (self.learned / "ema_done_1793000000.pine").write_text('strategy("EMA done")', encoding="utf-8")
        self.assertTrue(learn._filed_before(path, {key: value for key, value in notes.items() if key != "workflow"}))
        self.assertFalse(learn._filed_before(path, notes))

    def test_results_from_an_earlier_workflow_run_every_chart_again(self):
        path = self._script()
        notes = self._finished(path)
        notes.pop("workflow")
        notes["instruments"].pop(learn.research_instruments()[0])
        (self.notes / f"{path.stem}.json").write_text(json.dumps(notes), encoding="utf-8")
        learn.file_completed_scripts(self.board)
        self.assertTrue(path.exists())
        note = self._note(path)
        self.assertNotIn("instruments", note)
        self.assertEqual(note["workflow"], learn.WORKFLOW_VERSION)
        self.assertEqual(learn.pending_for_chart(note, learn.RESEARCH_CHARTS[0]), learn.research_instruments())
        self.assertEqual(len(list((self.notes / learn.WORKFLOW_NOTES).glob("ema_done_*.json"))), 1)
        self.assertIn("earlier research workflow", self.board.posts[-1])
        # Once on this workflow it is not set aside again.
        learn.file_completed_scripts(self.board)
        self.assertEqual(len(list((self.notes / learn.WORKFLOW_NOTES).glob("ema_done_*.json"))), 1)

    def test_a_chart_saved_on_an_earlier_workflow_note_sets_the_old_results_aside(self):
        path = self._script()
        notes = self._finished(path)
        notes.pop("workflow")
        (self.notes / f"{path.stem}.json").write_text(json.dumps(notes), encoding="utf-8")
        trials = [{"trades": 12, "net_profit": 50.0, "max_drawdown": 10.0}]
        first = learn.research_instruments()[0]
        learn._save_notes(path, {"title": "EMA done"}, trials, "", "", trials[0], first, learn.RESEARCH_CHARTS[0])
        note = self._note(path)
        self.assertEqual(sorted(note["instruments"]), [first])
        self.assertEqual(note["workflow"], learn.WORKFLOW_VERSION)
        self.assertEqual(len(list((self.notes / learn.WORKFLOW_NOTES).glob("ema_done_*.json"))), 1)

    def test_a_reload_is_remembered_through_every_chart_save(self):
        path = self._script()
        self._finished(path, reloaded=1, reloaded_at=123.0)
        trials = [{"trades": 12, "net_profit": 50.0, "max_drawdown": 10.0}]
        learn._save_notes(path, {"title": "EMA done"}, trials, "", "", trials[0], learn.research_instruments()[0], learn.RESEARCH_CHARTS[0])
        note = self._note(path)
        self.assertEqual((note["reloaded"], note["reloaded_at"], note["workflow"]), (1, 123.0, learn.WORKFLOW_VERSION))

    def test_a_created_script_outside_the_learning_folder_keeps_its_results(self):
        created = self.unproven.parent / "createdStrategies"
        created.mkdir()
        path = created / "made.pine"
        path.write_text('strategy("Made")', encoding="utf-8")
        notes = self._finished(path)
        notes.pop("workflow")
        (self.notes / f"{path.stem}.json").write_text(json.dumps(notes), encoding="utf-8")
        trials = [{"trades": 12, "net_profit": 50.0, "max_drawdown": 10.0}]
        learn._save_notes(path, {"title": "Made"}, trials, "", "", trials[0], learn.research_instruments()[0], learn.RESEARCH_CHARTS[0])
        self.assertEqual(sorted(self._note(path)["instruments"]), sorted(learn.research_instruments()))

    def test_a_new_script_is_filed_as_before(self):
        path = self._script("brand_new.pine")
        self._finished(path)
        learn.file_completed_scripts(self.board)
        self.assertFalse(path.exists())
        self.assertTrue((self.learned / "brand_new.pine").exists())

    def test_a_script_still_being_studied_is_left_alone(self):
        path = self._script()
        notes = self._finished(path, filed_at=1.0)
        first = learn.research_instruments()[0]
        notes["instruments"].pop(first)
        (self.notes / f"{path.stem}.json").write_text(json.dumps(notes), encoding="utf-8")
        learn.file_completed_scripts(self.board)
        self.assertEqual(sorted(self._note(path)["instruments"]), sorted(notes["instruments"]))

    def test_a_stage_that_resumes_holds_the_reload(self):
        path = self._script()
        self._finished(path, filed_at=1.0)
        with mock.patch.object(learn, "_resume_pending", return_value=True):
            learn.file_completed_scripts(self.board)
        self.assertIn("instruments", self._note(path))


if __name__ == "__main__":
    unittest.main()

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import learning_supply

EMPTY = [{"timeframe": "5m", "learning_done": 3, "learning_total": 3, "learning_open": 0}]
OPEN = [{"timeframe": "5m", "learning_done": 51, "learning_total": 60, "learning_open": 34}]


class Board:
    def __init__(self):
        self.posts = []

    def post(self, author, text, **_kw):
        self.posts.append((author, text))


class LearningSupplyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(learning_supply, "STATE", Path(folder.name) / "learning_empty.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        sender = mock.patch("futuresfund.mailer.send_report", return_value={"sent": True, "reason": "sent"})
        self.send = sender.start()
        self.addCleanup(sender.stop)

    def test_one_email_when_the_folder_runs_out(self):
        board = Board()
        learning_supply.check(board, EMPTY, force=True)
        learning_supply.check(board, EMPTY, force=True)
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(self.send.call_args[0][1], "Research needs more scripts")
        self.assertIn("learningStrategies", self.send.call_args[0][0])
        self.assertIn("Emailed", board.posts[0][1])

    def test_no_email_while_scripts_are_open(self):
        self.assertIsNone(learning_supply.check(None, OPEN, force=True))
        self.send.assert_not_called()

    def test_refill_rearms_the_email(self):
        learning_supply.check(None, EMPTY, force=True)
        learning_supply.check(None, OPEN, force=True)
        learning_supply.check(None, EMPTY, force=True)
        self.assertEqual(self.send.call_count, 2)

    def test_checks_are_spaced_out(self):
        learning_supply._last["at"] = 0.0
        learning_supply.check(None, EMPTY)
        self.assertIsNone(learning_supply.check(None, OPEN))  # within the minute: not even counted
        self.assertTrue(learning_supply.STATE.is_file())


if __name__ == "__main__":
    unittest.main()


class StuckScriptsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for target, value in ((learning_supply, "STATE"),):
            patcher = mock.patch.object(target, value, Path(folder.name) / "learning_empty.json")
            patcher.start()
            self.addCleanup(patcher.stop)
        sender = mock.patch("futuresfund.mailer.send_report", return_value={"sent": True, "reason": "sent"})
        self.send = sender.start()
        self.addCleanup(sender.stop)

    def test_open_scripts_that_do_not_compile_send_the_email_with_reasons(self):
        stuck = [("Squeeze.txt", "ta.dmi is not supported yet.")]
        with mock.patch.object(learning_supply, "stuck_scripts", return_value=stuck):
            learning_supply.check(None, OPEN, force=True)
            learning_supply.check(None, OPEN, force=True)
        self.assertEqual(self.send.call_count, 1)
        self.assertIn("Squeeze.txt: ta.dmi is not supported yet.", self.send.call_args[0][0])
        self.assertIn("does not compile", self.send.call_args[0][0])
        with mock.patch.object(learning_supply, "stuck_scripts", return_value=[]):
            learning_supply.check(None, OPEN, force=True)
        self.assertFalse(learning_supply.STATE.is_file())

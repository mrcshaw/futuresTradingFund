"""The acceptance criteria change only from the strategy library page (owner, 2026-11-26)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import acceptance_guard as guard
from futuresfund import book

OWNER = {"min_profit": 100000, "profit_factor": 1.3, "min_trades": 100, "win_rate": 40, "use_win_rate": True,
         "risk_cap": 5000, "max_fall": 25000, "drawdown_times": 4, "use_drawdown": True, "use_trades": True,
         "use_profit": True, "use_factor": True}


class GuardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "futures_fund.json"
        self.path.write_text(json.dumps({"positions": {}}), encoding="utf-8")
        self.sent = []
        for patch in (mock.patch.object(book, "BOOK_PATH", self.path),
                      mock.patch("futuresfund.mailer.send_report", side_effect=lambda body, subject="": self.sent.append((subject, body)) or {"ok": True}),
                      mock.patch.dict(guard.ENFORCE, {"on": True})):
            patch.start()
            self.addCleanup(patch.stop)

    def _log(self):
        return [json.loads(line) for line in guard.log_path().read_text(encoding="utf-8").splitlines()]

    def test_the_page_save_pins_the_numbers(self):
        saved = book.save_strategy_acceptance(OWNER)
        self.assertEqual(guard.pinned(), saved)
        self.assertEqual(saved["min_profit"], 100000.0)
        self.assertEqual(self._log()[-1]["kind"], "set on the page")
        self.assertEqual(self.sent, [])

    def test_desk_code_cannot_change_them_and_says_who_tried(self):
        saved = book.save_strategy_acceptance(OWNER)
        loaded = book.load()
        loaded["strategy_acceptance"] = {**saved, "min_profit": 3000.0}
        loaded["notices"] = ["kept"]
        book.save(loaded)
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["strategy_acceptance"], saved)
        self.assertEqual(on_disk["notices"], ["kept"])   # the rest of the save still happens
        event = self._log()[-1]
        self.assertIn("tried to change", event["kind"])
        self.assertIn("test_desk_code_cannot_change_them", event["why"])
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Why:", self.sent[0][1])

    def test_a_book_written_outside_the_desk_is_put_back_and_reported(self):
        saved = book.save_strategy_acceptance(OWNER)
        self.path.write_text(json.dumps({"positions": {}}), encoding="utf-8")   # another process drops them
        found = guard.check()
        self.assertIsNone(found["found"])
        self.assertIn("another process", found["why"])
        self.assertEqual(book.strategy_acceptance()["min_profit"], 100000.0)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["strategy_acceptance"], saved)
        self.assertEqual(len(self.sent), 1)
        self.assertIsNone(guard.check())   # nothing more to put back
        self.assertEqual(len(self.sent), 1)

    def test_outside_the_desk_nothing_is_enforced(self):
        book.save_strategy_acceptance(OWNER)
        with mock.patch.dict(guard.ENFORCE, {"on": False}):
            loaded = book.load()
            loaded["strategy_acceptance"] = {"min_profit": 1.0}
            book.save(loaded)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["strategy_acceptance"], {"min_profit": 1.0})


class DefaultTests(unittest.TestCase):
    def test_the_desk_defaults_are_the_owners_criteria(self):
        from tests import PRODUCTION_DEFAULTS as found

        self.assertEqual({k: found[k] for k in ("min_profit", "min_profit_micro", "profit_factor", "win_rate", "use_win_rate",
                                                 "min_trades", "risk_cap", "max_fall", "drawdown_times")},
                         {"min_profit": 100000.0, "min_profit_micro": 10000.0, "profit_factor": 1.3, "win_rate": 40.0,
                          "use_win_rate": True, "min_trades": 100, "risk_cap": 5000.0, "max_fall": 25000.0,
                          "drawdown_times": 4.0})


class MissingForAMomentTests(unittest.TestCase):
    """On the desk's shared folder a book being swapped in looks missing for a moment (2026-11-26)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "futures_fund.json"
        self.path.write_text(json.dumps({"positions": {}, "strategy_acceptance": {"min_profit": 100000}, "notices": ["a"]}), encoding="utf-8")
        patch = mock.patch.object(book, "BOOK_PATH", self.path)
        patch.start()
        self.addCleanup(patch.stop)
        book._GOOD.pop(str(self.path), None)

    def test_a_book_read_before_is_not_taken_as_gone(self):
        book.load()
        with mock.patch.object(book, "_present", return_value=False):
            found = book.load()
        self.assertEqual(found["strategy_acceptance"], {"min_profit": 100000})

    def test_an_empty_book_never_writes_over_the_real_one(self):
        # The book page's read got an empty book, seeded the default card and saved it (2026-11-26).
        fresh = book._fresh()
        fresh["notices"] = []
        fresh["active_strategies"] = ["default card"]
        book.save(fresh)
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["strategy_acceptance"], {"min_profit": 100000})
        self.assertEqual(on_disk["notices"], ["a"])                       # kept, not written over
        self.assertEqual(on_disk["active_strategies"], ["default card"])  # missing from the file, so added


if __name__ == "__main__":
    unittest.main()

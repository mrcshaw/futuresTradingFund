"""The acceptance criteria change only from the strategy library page (owner, 2026-11-26)."""

import json
import tempfile
import unittest
from datetime import datetime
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

        # The one-shot profile (owner, 2026-12-18): 43 percent won on a 2-to-1 bracket, 150 trades, the profit and
        # profit factor boxes off with their numbers kept behind them, a $1,000 stop ceiling, an average win at
        # least 1.7 times the average loss, and the shape of the trades on.
        self.assertEqual({k: found[k] for k in ("min_profit", "min_profit_micro", "profit_factor", "win_rate", "use_win_rate",
                                                 "min_trades", "risk_cap", "max_fall", "drawdown_times", "use_profit", "use_factor",
                                                 "bracket", "use_bracket", "stop_cap", "use_stop_cap", "realised", "use_realised",
                                                 "use_shape", "active_days", "use_active_days", "older_up", "use_older")},
                         {"min_profit": 100000.0, "min_profit_micro": 10000.0, "profit_factor": 1.3, "win_rate": 43.0,
                          "use_win_rate": True, "min_trades": 150, "risk_cap": 5000.0, "max_fall": 25000.0,
                          "drawdown_times": 4.0, "use_profit": False, "use_factor": False,
                          "bracket": 2.0, "use_bracket": True, "stop_cap": 1000.0, "use_stop_cap": True,
                          "realised": 1.7, "use_realised": True, "use_shape": True, "active_days": 40.0, "use_active_days": True,
                          "older_up": 2.0, "use_older": True})
        self.assertEqual(book.ACCEPTANCE_FLAGS, ("use_drawdown", "use_trades", "use_profit", "use_factor", "use_win_rate",
                                                 "use_bracket", "use_stop_cap", "use_realised", "use_shape", "use_active_days", "use_older"))

    def test_the_guard_names_the_one_shot_boxes_when_it_puts_them_back(self):
        words = guard._words({**OWNER, "bracket": 2.0, "use_bracket": True, "stop_cap": 1000.0, "use_stop_cap": True,
                              "realised": 1.7, "use_realised": True, "use_shape": True})
        for part in ("min_profit 100000", "use_profit True", "use_factor True", "win_rate 40", "min_trades 100", "bracket 2.0",
                     "use_bracket True", "stop_cap 1000.0", "use_stop_cap True", "realised 1.7", "use_realised True", "use_shape True"):
            self.assertIn(part, words)
        self.assertIn("none saved", guard._words(None))


class _Board:
    """A board that keeps what was posted."""

    def __init__(self):
        self.posts = []
        self.lines = []

    def post(self, author, text, kind="speech", channel=None):
        self.posts.append((author, text, kind, channel))
        return {}

    def log(self, agent, message):
        self.lines.append((agent, message))


# The live book as the page pinned it on 2026-12-16: the older profile, without the one-shot keys and without a stamp.
LIVE = {"min_profit": 50000.0, "profit_factor": 1.3, "win_rate": 43.0, "min_trades": 100, "goal": "min_profit",
        "use_drawdown": True, "use_trades": True, "use_profit": True, "use_factor": True, "use_win_rate": True,
        "drawdown_pct": 1.5, "drawdown_times": 4.0, "micro_commission": 1.0, "risk_cap": 3000.0, "max_fall": 12000.0,
        "max_micros": 10, "min_profit_micro": 5000.0}
ONE_SHOT = {"use_profit": False, "use_factor": False, "min_trades": 150, "win_rate": 43.0, "use_win_rate": True, "bracket": 2.0,
            "use_bracket": True, "stop_cap": 1000.0, "use_stop_cap": True, "realised": 1.7, "use_realised": True, "use_shape": True}


class ProfileMoveTests(unittest.TestCase):
    """A box the page saved before the one-shot profile is moved to it once, at startup, through the page's own path
    (owner, 2026-12-18): the changed keys take the defaults, every other saved number stays, and the board says so."""

    def setUp(self):
        from tests import PRODUCTION_DEFAULTS

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "futures_fund.json"
        self.sent = []
        for patch in (mock.patch.object(book, "BOOK_PATH", self.path),
                      mock.patch("futuresfund.mailer.send_report", side_effect=lambda body, subject="": self.sent.append((subject, body)) or {"ok": True}),
                      mock.patch.dict(guard.ENFORCE, {"on": True}),
                      mock.patch.dict(guard._BOARD, {"board": None}),
                      # The desk's own defaults, not the tests' fixture: the move writes them over the saved box.
                      mock.patch.dict(book.ACCEPTANCE_DEFAULTS, PRODUCTION_DEFAULTS)):
            patch.start()
            self.addCleanup(patch.stop)
        self.saved_as(LIVE)

    def saved_as(self, values: dict) -> None:
        """The book and the pin as the page left them."""
        self.path.write_text(json.dumps({"positions": {}, "notices": ["kept"], "strategy_acceptance": values}), encoding="utf-8")
        guard.pin(dict(values))

    def on_disk(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _log(self):
        return [json.loads(line) for line in guard.log_path().read_text(encoding="utf-8").splitlines()]

    def test_a_box_saved_before_the_profile_is_moved_once_and_said_on_the_board(self):
        board = _Board()
        move = guard.move_to_profile(board)
        self.assertEqual(move["changed"], {"use_profit": (True, False), "use_factor": (True, False), "min_trades": (100, 150)})
        saved = self.on_disk()["strategy_acceptance"]
        self.assertEqual(saved["profile"], "one-shot-2to1")
        self.assertEqual({key: saved[key] for key in ONE_SHOT}, ONE_SHOT)
        kept = ("min_profit", "profit_factor", "risk_cap", "max_fall", "drawdown_times", "drawdown_pct", "micro_commission", "max_micros",
                "use_drawdown", "use_trades", "min_profit_micro", "goal")
        self.assertEqual({key: saved[key] for key in kept}, {key: LIVE[key] for key in kept})
        self.assertEqual(self.on_disk()["notices"], ["kept"])   # the rest of the book is as it was
        self.assertEqual(guard.pinned(), saved)                  # pinned, so the guard keeps the moved numbers
        limits = book.strategy_acceptance()
        self.assertEqual((limits["use_profit"], limits["use_factor"], limits["min_trades"], limits["win_rate"], limits["risk_cap"], limits["profile"]),
                         (False, False, 150, 43.0, 3000.0, "one-shot-2to1"))
        self.assertEqual(len(board.posts), 1)
        author, text, kind, channel = board.posts[0]
        self.assertEqual((author, kind, channel), ("Systems Administrator", "info", "Systems Administrator"))
        today = datetime.now().strftime("%Y-%m-%d")
        for part in (f"moved to the one-shot-2to1 profile on {today}", "use_profit from True to False", "use_factor from True to False",
                     "min_trades from 100 to 150", "Every other saved number stayed", "risk_cap 3000.0", "max_fall 12000.0", "bracket 2.0"):
            self.assertIn(part, text)
        self.assertNotIn("win_rate from", text)   # 43 stayed 43
        self.assertEqual(self._log()[-1]["kind"], "moved to the one-shot-2to1 profile")
        self.assertEqual(self.sent, [])           # a move is not a put-back: nothing is emailed
        self.assertIsNone(guard.check())          # the book and the pin agree
        # Stamped now: the next start moves nothing and says nothing.
        self.assertIsNone(guard.move_to_profile(board))
        self.assertEqual(len(board.posts), 1)

    def test_a_page_save_after_the_move_keeps_the_stamp_and_the_owners_choice(self):
        guard.move_to_profile(_Board())
        saved = book.save_strategy_acceptance({**OWNER, "min_profit": 60000})   # the owner turns the profit box back on
        self.assertEqual((saved["profile"], saved["use_profit"], saved["min_profit"]), ("one-shot-2to1", True, 60000.0))
        self.assertEqual(book.strategy_acceptance(), saved)
        board = _Board()
        self.assertIsNone(guard.move_to_profile(board))   # his save stands: the move does not run again
        self.assertEqual(board.posts, [])
        self.assertIs(book.strategy_acceptance()["use_profit"], True)

    def test_a_stamped_box_is_untouched(self):
        self.saved_as({**LIVE, "profile": "one-shot-2to1"})   # the owner kept the older boxes on after the move
        before = self.path.read_text(encoding="utf-8")
        board = _Board()
        self.assertIsNone(guard.move_to_profile(board))
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(board.posts, [])
        self.assertIs(book.strategy_acceptance()["use_profit"], True)
        self.assertEqual(book.strategy_acceptance()["min_trades"], 100)

    def test_nothing_saved_is_nothing_to_move(self):
        self.path.write_text(json.dumps({"positions": {}}), encoding="utf-8")
        board = _Board()
        self.assertIsNone(guard.move_to_profile(board))
        self.assertNotIn("strategy_acceptance", self.on_disk())
        self.assertEqual(board.posts, [])
        # The defaults are the profile; a saved box reads its own stamp, or none.
        self.assertEqual(book.strategy_acceptance()["profile"], "one-shot-2to1")
        self.assertIsNone(book.strategy_acceptance({"strategy_acceptance": LIVE})["profile"])
        self.assertIsNone(book.acceptance_profile_move(None))

    def test_values_already_on_the_profile_only_get_the_stamp(self):
        self.saved_as({**LIVE, "use_profit": False, "use_factor": False, "min_trades": 150})
        board = _Board()
        move = guard.move_to_profile(board)
        self.assertEqual(move["changed"], {})
        self.assertEqual(board.posts, [])   # nothing moved in effect, so nothing to say
        saved = self.on_disk()["strategy_acceptance"]
        self.assertEqual((saved["profile"], saved["bracket"], saved["use_shape"], saved["min_profit"]), ("one-shot-2to1", 2.0, True, 50000.0))
        self.assertEqual(guard.pinned(), saved)

    def test_supervise_moves_the_box_once_at_startup(self):
        board = _Board()
        with mock.patch.dict(guard.ENFORCE, {"on": False}), mock.patch.object(guard, "threading") as threading_module:
            guard.supervise(board)
            guard.supervise(board)   # the desk starts the guard twice; the second call is quiet
        self.assertEqual(len(board.posts), 1)
        self.assertIn("moved to the one-shot-2to1 profile", board.posts[0][1])
        threading_module.Thread.return_value.start.assert_called_once()
        self.assertEqual(self.on_disk()["strategy_acceptance"]["min_trades"], 150)
        self.assertIs(book.strategy_acceptance()["use_profit"], False)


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

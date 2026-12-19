"""The acceptance boxes follow the page without a restart (owner, 2026-12-19).

The owner typed a new profit figure on the strategy library page and asked that everything reading it
move with it: "these should update as i update the profit as well, make sure that is the case".

book.strategy_acceptance keeps the parsed boxes because the research engines ask for them thousands of
times a minute, but it keys that on the book file's own stamp (its modification time in nanoseconds and
its size), so a save on the page drops the kept copy and the next read is the new figure. Nothing has to
be restarted. These tests hold that.
"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from futuresfund import book
from futuresfund.opening_alert import window_profit


class AcceptanceFollowsThePage(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = TemporaryDirectory()
        self.path = Path(self.temporary.name) / "futures_fund.json"
        self.patch = mock.patch.object(book, "BOOK_PATH", self.path)
        self.patch.start()
        book._ACCEPTANCE_SEEN.clear()

    def tearDown(self) -> None:
        self.patch.stop()
        book._ACCEPTANCE_SEEN.clear()
        self.temporary.cleanup()

    def write(self, profit: float) -> None:
        """Save the page's boxes the way the page saves them, with a stamp that differs from the last."""
        import os
        import time

        # The page saves them under "strategy_acceptance"; a key named "acceptance" is read by nothing.
        self.path.write_text(json.dumps({"strategy_acceptance": {"min_profit": profit, "use_profit": True,
                                                                 "min_trades": 150, "use_trades": True,
                                                                 "profit_factor": 1.3}}), encoding="utf-8")
        # Two writes in the same nanosecond would share a stamp; move it on so the test is not racing the clock.
        stamp = time.time() + profit
        os.utime(self.path, (stamp, stamp))

    def test_the_boxes_follow_a_save_with_no_restart(self) -> None:
        self.write(30000.0)
        self.assertEqual(book.strategy_acceptance()["min_profit"], 30000.0)
        self.write(50000.0)
        self.assertEqual(book.strategy_acceptance()["min_profit"], 50000.0)

    def test_the_email_bar_follows_the_same_save(self) -> None:
        self.write(30000.0)
        self.assertEqual(round(window_profit({}, 90)), 7385)
        self.write(50000.0)
        self.assertEqual(round(window_profit({}, 90), 2), 12307.69)
        self.assertEqual(round(window_profit({}, 7), 2), 961.54)
        self.assertEqual(round(window_profit({}, None), 2), 50000.0)

    def test_the_checks_follow_it_too(self) -> None:
        from futuresfund.objective import stage_bars

        self.write(30000.0)
        self.assertEqual(round(stage_bars(90)["profit"]), 7385)
        self.write(50000.0)
        self.assertEqual(round(stage_bars(90)["profit"], 2), 12307.69)

    def test_the_kept_copy_is_used_while_the_file_is_unchanged(self) -> None:
        # It is kept for speed, so a second read of an unchanged file is the same object's values.
        self.write(30000.0)
        first = book.strategy_acceptance()
        second = book.strategy_acceptance()
        self.assertEqual(first["min_profit"], second["min_profit"])
        self.assertIsNot(first, second)


if __name__ == "__main__":
    unittest.main()

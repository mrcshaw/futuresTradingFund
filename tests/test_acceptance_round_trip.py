"""The acceptance boxes survive the round trip from the page to every reader (owner, 2026-12-19).

"there should be a test for something as critical as the acceptance."

The failure this guards against is silent. The boxes are saved in the book under one key,
`strategy_acceptance`. Read them under any other name and `book._acceptance_of` hands back
`ACCEPTANCE_DEFAULTS` instead — a complete, plausible set of numbers that are not the owner's. Nothing
raises, nothing logs, and every check, filing, email and table then judges against figures the owner
never typed. A reader built against the wrong key, or a save that stopped writing that key, would look
exactly like a working desk.

So these tests save the boxes the way the page saves them and then assert that every reader shows the
saved figure and not the default: `book.strategy_acceptance`, `objective.stage_bars`,
`objective.acceptance_misses`, `objective.acceptance_line` and `opening_alert.window_profit`. The
defaults are deliberately set far from the figures saved here, so a reader that falls back to them
fails loudly.
"""

import json
import os
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from futuresfund import book
from futuresfund.objective import acceptance_line, acceptance_misses, stage_bars
from futuresfund.opening_alert import window_profit

# Nothing here matches ACCEPTANCE_DEFAULTS, so a reader that falls back to them cannot pass.
SAVED = {
    "min_profit": 50_000.0, "use_profit": True,
    "profit_factor": 1.3, "use_factor": False,
    "win_rate": 43.0, "use_win_rate": True,
    "min_trades": 150, "use_trades": True,
    "max_fall": 12_000.0, "use_drawdown": True,
    "risk_cap": 3_000.0, "bracket": 2.0, "stop_cap": 1_000.0, "realised": 1.7, "active_days": 40.0,
}


class AcceptanceRoundTrip(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = TemporaryDirectory()
        self.path = Path(self.temporary.name) / "futures_fund.json"
        self.patch = mock.patch.object(book, "BOOK_PATH", self.path)
        self.patch.start()
        book._ACCEPTANCE_SEEN.clear()
        book._GOOD.clear()

    def tearDown(self) -> None:
        self.patch.stop()
        book._ACCEPTANCE_SEEN.clear()
        book._GOOD.clear()
        self.temporary.cleanup()

    def write_book(self, payload: dict) -> None:
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        # Two writes inside one clock tick would share a stamp and keep the cached copy.
        stamp = time.time() + len(json.dumps(payload))
        os.utime(self.path, (stamp, stamp))

    def save_the_page(self, **changes) -> dict:
        """Save the boxes the way the strategy library page saves them."""
        self.write_book({"positions": {}, "orders": [], "chat": []})
        return book.save_strategy_acceptance({**SAVED, **changes})

    # ----- the key -----

    def test_the_page_saves_the_boxes_under_strategy_acceptance_and_nowhere_else(self) -> None:
        self.save_the_page()
        stored = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertIn("strategy_acceptance", stored)
        self.assertEqual(stored["strategy_acceptance"]["min_profit"], 50_000.0)
        # A second home for the boxes would be a copy that drifts. There is exactly one.
        others = [key for key in stored if key != "strategy_acceptance" and "accept" in key.lower()]
        self.assertEqual(others, [])

    def test_boxes_under_any_other_name_are_not_read(self) -> None:
        # The silent failure, pinned: a book whose boxes sit under the wrong key reads as the defaults.
        self.write_book({"acceptance": dict(SAVED)})
        limits = book.strategy_acceptance()
        self.assertEqual(limits["min_profit"], book.ACCEPTANCE_DEFAULTS["min_profit"])
        self.assertNotEqual(limits["min_profit"], SAVED["min_profit"])

    def test_a_book_with_nothing_saved_uses_the_defaults(self) -> None:
        self.write_book({"positions": {}})
        self.assertEqual(book.strategy_acceptance()["min_profit"], book.ACCEPTANCE_DEFAULTS["min_profit"])

    # ----- every reader shows what was saved -----

    def test_strategy_acceptance_returns_what_the_page_saved(self) -> None:
        self.save_the_page()
        limits = book.strategy_acceptance()
        for key, value in SAVED.items():
            self.assertEqual(limits[key], value, key)

    def test_stage_bars_pro_rates_what_was_saved(self) -> None:
        self.save_the_page()
        self.assertEqual(round(stage_bars(None)["profit"]), 50_000)
        self.assertEqual(round(stage_bars(90)["profit"], 2), round(50_000 * 64 / 260, 2))
        self.assertEqual(round(stage_bars(30)["profit"], 2), round(50_000 * 21 / 260, 2))
        self.assertEqual(round(stage_bars(7)["profit"], 2), round(50_000 * 5 / 260, 2))
        self.assertEqual(stage_bars(None)["min_trades"], 150)
        self.assertEqual(stage_bars(90)["min_trades"], 37)

    def test_the_email_bar_shows_what_was_saved(self) -> None:
        self.save_the_page()
        self.assertEqual(round(window_profit({}, None)), 50_000)
        self.assertEqual(round(window_profit({}, 90), 2), round(50_000 * 64 / 260, 2))

    def test_the_check_judges_against_what_was_saved(self) -> None:
        from futuresfund.objective import PROFIT_FLOOR_SHARE

        self.save_the_page()

        def year(profit, win=55.0):
            return {"net_profit": profit, "trades": 200, "win_rate": win, "max_drawdown": 5_000.0,
                    "profit_factor": 2.0, "instrument": "NQ1!"}

        # Over the box: through on the profit.
        self.assertNotIn("profit", acceptance_misses(year(51_000.0)))
        # Under the floor of the sliding scale, no win rate is enough. The floor moves with the box.
        floor = 50_000.0 * PROFIT_FLOOR_SHARE
        missed = acceptance_misses(year(floor - 1_000.0, win=95.0))
        self.assertEqual(missed.get("profit"), floor - 1_000.0)
        # Whatever the defaults happen to be, the saved box is what is judged against. (tests/__init__.py
        # replaces ACCEPTANCE_DEFAULTS for the suite and keeps the real ones in PRODUCTION_DEFAULTS, so
        # this is written to hold either way.)
        self.assertNotEqual(book.ACCEPTANCE_DEFAULTS["min_profit"], 50_000.0)
        self.assertIn("profit", acceptance_misses(year(1_000.0, win=95.0)))

    def test_the_sliding_scale_is_read_off_the_saved_box(self) -> None:
        # Between the box and three quarters of it, a run passes only on a higher win rate. Both ends of
        # that scale move when the owner changes the figure, so they are measured against it, not typed.
        self.save_the_page()

        def year(profit, win):
            return {"net_profit": profit, "trades": 200, "win_rate": win, "max_drawdown": 5_000.0,
                    "profit_factor": 2.0, "instrument": "NQ1!"}

        under = 50_000.0 * 0.9
        # High enough win rate: through, with nothing missed at all.
        self.assertEqual(acceptance_misses(year(under, win=95.0)), {})
        # Too low: the check records it as the win rate the scale asked for, not as the profit.
        self.assertEqual(acceptance_misses(year(under, win=20.0)), {"win_rate": 20.0})
        # At the box itself the scale does not apply, so the same low win rate is judged by the win box.
        self.assertEqual(acceptance_misses(year(51_000.0, win=20.0)), {"win_rate": 20.0})

    def test_the_line_states_what_was_saved(self) -> None:
        self.save_the_page()
        text = acceptance_line()
        self.assertIn("50,000", text)
        self.assertIn("150", text)

    # ----- a change on the page reaches every reader at once -----

    def test_a_change_on_the_page_reaches_every_reader(self) -> None:
        self.save_the_page()
        self.assertEqual(round(window_profit({}, 90), 2), round(50_000 * 64 / 260, 2))
        self.save_the_page(min_profit=30_000.0)
        self.assertEqual(book.strategy_acceptance()["min_profit"], 30_000.0)
        self.assertEqual(round(stage_bars(90)["profit"], 2), round(30_000 * 64 / 260, 2))
        self.assertEqual(round(window_profit({}, 90), 2), round(30_000 * 64 / 260, 2))
        self.assertIn("30,000", acceptance_line())

    def test_an_untickable_box_turns_its_rule_off_everywhere(self) -> None:
        self.save_the_page(use_profit=False)
        self.assertEqual(stage_bars(None)["profit"], 0.0)
        self.assertEqual(window_profit({}, 90), 0.0)
        thin = {"net_profit": 1.0, "trades": 200, "win_rate": 55.0, "max_drawdown": 5_000.0,
                "profit_factor": 2.0, "instrument": "NQ1!"}
        self.assertNotIn("profit", acceptance_misses(thin))


if __name__ == "__main__":
    unittest.main()

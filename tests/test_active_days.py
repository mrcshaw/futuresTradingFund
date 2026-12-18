"""Trades on at least 2 of every 5 trading days (owner, 2026-12-18: "there needs to be trades made daily or close to it,
we are accepting strategies without consideration for how often it trades. I want at least 2 out of 5 days a week on
average")."""

import unittest

from futuresfund import book, objective


def _limits(**changes):
    limits = dict(book.ACCEPTANCE_DEFAULTS)
    limits.update({"use_bracket": False, "use_stop_cap": False, "use_realised": False, "use_shape": False,
                   "use_active_days": True, "active_days": 40.0})
    limits.update(changes)
    return limits


def _row(traded_days, sessions):
    return {"shape": {"days": traded_days, "windows": [[570, 1020]]}, "days": sessions}


class ActiveDaysTests(unittest.TestCase):
    def test_the_desk_default_is_two_days_in_five_and_on(self):
        from tests import PRODUCTION_DEFAULTS

        self.assertEqual(PRODUCTION_DEFAULTS["active_days"], 40.0)
        self.assertTrue(PRODUCTION_DEFAULTS["use_active_days"])

    def test_a_year_that_trades_on_fewer_than_two_days_in_five_misses(self):
        bars = objective.stage_bars(None, _limits())
        self.assertEqual(objective.shape_misses(_row(90, 252), bars), {"active_days": 35.7})
        self.assertEqual(objective.shape_misses(_row(101, 252), bars), {})        # 40.1 percent
        self.assertEqual(objective.shape_misses(_row(252, 252), bars), {})

    def test_every_proving_stage_is_held_to_the_same_share(self):
        bars = objective.stage_bars(7, _limits())
        self.assertEqual(objective.shape_misses(_row(1, 5), bars), {"active_days": 20.0})
        self.assertEqual(objective.shape_misses(_row(2, 5), bars), {})

    def test_the_box_off_and_an_older_row_are_not_judged(self):
        self.assertEqual(objective.shape_misses(_row(10, 252), objective.stage_bars(None, _limits(use_active_days=False))), {})
        self.assertEqual(objective.shape_misses({"days": 252}, objective.stage_bars(None, _limits())), {})
        self.assertIsNone(objective.active_share({"shape": {"days": 3}}))

    def test_the_miss_has_words_for_the_tables_and_the_researchers(self):
        self.assertEqual(objective.MISS_NAMES["active_days"], "trades on too few days")
        text = " ".join(objective.stage_bars_text(None, _limits()) if isinstance(objective.stage_bars_text(None, _limits()), list) else [objective.stage_bars_text(None, _limits())])
        self.assertIn("40 percent of the trading days", text)

    def test_a_save_from_the_page_keeps_the_box(self):
        self.assertIn("use_active_days", book.ACCEPTANCE_FLAGS)
        self.assertEqual(book.SHAPE_NUMBERS["active_days"], (0.0, 100.0))


if __name__ == "__main__":
    unittest.main()

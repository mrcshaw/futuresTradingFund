"""A strategy is filed only when it also made money on years research never tuned on (owner, 2026-12-24)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import book, learn, library, older_years
from tests import PRODUCTION_DEFAULTS

DAY = 86400
NAMES = ("the year before", "two years before", "the older years")


def bars(days: int) -> list[dict]:
    return [{"t": 1_700_000_000 + n * DAY, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 1.0} for n in range(days)]


class Execute:
    """A study's execute: it reads the bars and the full mark from its source, as learn._engine_execute does."""

    def __init__(self, profits, **row):
        self.source = {"text": "strategy()", "sessions": 5, "bars": None, "full": False}
        self.profits, self.row, self.ran = list(profits), row, []

    def __call__(self, params):
        self.ran.append((len(self.source["bars"]), self.source["full"], self.source["sessions"], dict(params)))
        return {"net_profit": self.profits[len(self.ran) - 1], "trades": 60, "win_rate": 45.0, "max_drawdown": 100.0, **self.row}


class OlderYearsCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.limits = {"use_older": True, "older_up": 2.0}
        self.periods = [(name, 0, 1, bars(200)) for name in NAMES]
        for patcher in (
            mock.patch.object(library, "_NOTES", Path(folder.name)),
            mock.patch("futuresfund.book.strategy_acceptance", lambda *a: dict(self.limits)),
            mock.patch.object(older_years, "periods_of", lambda root, timeframe: self.periods),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def check(self, execute, name="one.pine"):
        return older_years.checker(execute, name, "NQ", "5m")

    def test_two_of_three_passes_and_one_of_three_does_not(self):
        self.assertTrue(self.check(Execute([500, -200, 300]))({"params": {"a": 1}})["passed"])
        seen = self.check(Execute([500, -200, -300]), "two.pine")({"params": {"a": 1}})
        self.assertFalse(seen["passed"])
        self.assertIn("1 of 3 older periods", seen["text"])

    def test_the_run_is_cold_on_the_older_bars_and_the_study_gets_its_chart_back(self):
        execute = Execute([1, 1, 1])
        self.check(execute)({"params": {"a": 1}})
        self.assertEqual(execute.ran, [(200, True, None, {"a": 1})] * 3)
        self.assertEqual((execute.source["bars"], execute.source["full"], execute.source["sessions"]), (None, False, 5))

    def test_the_same_settings_are_read_from_the_record_and_a_fourth_set_is_refused(self):
        execute = Execute([-1] * 20)
        check = self.check(execute)
        for value in (1, 1, 2, 3):
            check({"params": {"a": value}})
        self.assertEqual(len(execute.ran), 9)          # three sets of settings, three periods each
        self.assertTrue(older_years.spent("one.pine", "NQ", "5m"))
        self.assertFalse(older_years.spent("one.pine", "ES", "5m"))
        self.assertIn("used its 3 looks", check({"params": {"a": 4}})["text"])
        self.assertEqual(len(execute.ran), 9)

    def test_a_chart_without_enough_history_cannot_pass_and_uses_no_look(self):
        self.periods = self.periods[:1]
        execute = Execute([500])
        seen = self.check(execute)({"params": {}})
        self.assertFalse(seen["passed"])
        self.assertIn("The NQ chart has 1 older period with enough history", seen["text"])
        self.assertEqual((execute.ran, older_years.path().exists()), ([], False))
        self.limits["older_up"] = 1.0
        self.assertTrue(self.check(execute)({"params": {}})["passed"])

    def test_too_few_trades_or_a_run_that_failed_is_not_a_period_that_made_money(self):
        self.assertFalse(self.check(Execute([9, 9, 9], trades=older_years.MIN_TRADES - 1))({"params": {}})["passed"])
        self.assertFalse(self.check(Execute([9, 9, 9], error="broke"), "two.pine")({"params": {}})["passed"])

    def test_a_run_the_desk_stopped_is_not_a_look(self):
        seen = self.check(Execute([9, 9, 9], stopped=True))({"params": {}})
        self.assertFalse(seen["passed"])
        self.assertFalse(older_years.path().exists())

    def test_the_box_off_asks_nothing(self):
        self.limits["use_older"] = False
        execute = Execute([])
        self.assertTrue(self.check(execute)({"params": {}})["passed"])
        self.assertEqual(execute.ran, [])

    def test_a_damaged_record_files_nothing(self):
        older_years.path().write_text("{", encoding="utf-8")
        self.assertFalse(self.check(Execute([9, 9, 9]))({"params": {}})["passed"])

    def test_a_script_that_used_its_looks_is_not_studied_on_that_chart_again(self):
        script = Path("one.pine")
        with mock.patch.object(learn, "_pine_files", side_effect=lambda folder, skip: [script] if folder == learn.LEARNING else []), \
             mock.patch.object(learn, "_folder_views", return_value={}), mock.patch.object(learn, "_needs", return_value=True), \
             mock.patch.object(learn, "is_old_script", return_value=False), mock.patch.object(learn, "_resume_stage_of", return_value=0):
            self.assertEqual(learn.jobs_for_chart("5m", root="NQ"), [script])
            check = self.check(Execute([-1] * 9))
            for value in range(3):
                check({"params": {"a": value}})
            self.assertEqual(learn.jobs_for_chart("5m", root="NQ"), [])
            self.assertEqual(learn.jobs_for_chart("5m", root="ES"), [script])


class FilingCase(unittest.TestCase):
    """learn._offer_library asks the older years last, and only for a run the list would take."""

    def offer(self, seen, would=True):
        asked, filed = [], []
        row = {"engine": "pinets", "net_profit": 9000.0, "trades": 200, "params": {}, "instrument": "NQ", "timeframe": "5m"}
        learn._stage_gate.older = lambda item: asked.append(item) or seen
        self.addCleanup(setattr, learn._stage_gate, "older", None)
        with mock.patch.object(library, "library_ready", return_value=True), \
             mock.patch.object(library, "would_file_untested", return_value=would), \
             mock.patch.object(library, "record_profitable", return_value=False), \
             mock.patch.object(library, "record_untested", side_effect=lambda entry: filed.append(entry) or True):
            answer = learn._offer_library(None, {"title": "One"}, Path("one.pine"), row)
        return answer, asked, filed

    def test_a_run_that_lost_on_the_older_years_is_not_filed(self):
        answer, asked, filed = self.offer({"passed": False, "text": "", "periods": None, "up": 1})
        self.assertEqual((answer, len(asked), filed), (False, 1, []))

    def test_a_run_that_held_up_is_filed_with_its_periods(self):
        periods = {"the year before": {"net_profit": 5.0, "passed": True}}
        answer, _asked, filed = self.offer({"passed": True, "text": "", "periods": periods, "up": 3})
        self.assertTrue(answer)
        self.assertEqual((filed[0]["periods"], filed[0]["older_up"]), (periods, 3))

    def test_a_run_the_list_would_not_take_uses_no_look(self):
        answer, asked, filed = self.offer({"passed": True}, would=False)
        self.assertEqual((answer, asked, filed), (False, [], []))


class BoxCase(unittest.TestCase):
    def test_the_box_is_on_at_two_of_three_and_a_save_without_it_keeps_it(self):
        self.assertEqual((PRODUCTION_DEFAULTS["older_up"], PRODUCTION_DEFAULTS["use_older"]), (2.0, True))
        self.assertIn("use_older", book.SHAPE_FLAGS)
        self.assertEqual(book.SHAPE_NUMBERS["older_up"], (1.0, 3.0))
        self.assertEqual(older_years.needed({"use_older": True, "older_up": 2.0}), 2)
        self.assertEqual(older_years.needed({"use_older": False, "older_up": 2.0}), 0)


if __name__ == "__main__":
    unittest.main()

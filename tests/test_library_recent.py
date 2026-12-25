"""The recent market check of the library (owner, 2026-12-16): each row run again on the last 30 and 90 days."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import library


class RecentVerdictTest(unittest.TestCase):
    def test_both_windows_made_money_is_holding_up(self):
        self.assertEqual(library.recent_verdict({"30": {"net_profit": 500}, "90": {"net_profit": 2000}}), "Holding up")

    def test_a_losing_month_inside_a_winning_quarter_is_slipping(self):
        self.assertEqual(library.recent_verdict({"30": {"net_profit": -300}, "90": {"net_profit": 1200}}), "Slipping")

    def test_a_losing_quarter_is_failing(self):
        self.assertEqual(library.recent_verdict({"30": {"net_profit": 900}, "90": {"net_profit": -50}}), "Failing")

    def test_a_missing_window_is_not_measured(self):
        self.assertEqual(library.recent_verdict({"90": {"net_profit": 900}}), "Not measured")


class RecentOnRowsTest(unittest.TestCase):
    def test_a_checked_row_carries_its_result(self):
        recent = {"abc|NQ1!": {"verdict": "Failing", "30": {"net_profit": -1}, "90": {"net_profit": -2}}}
        row = library._with_recent({"id": "abc", "contract": "NQ1!", "title": "x"}, recent)
        self.assertEqual(row["recent"]["verdict"], "Failing")

    def test_an_unchecked_row_is_left_as_it_is(self):
        row = {"id": "abc", "contract": "GC1!"}
        self.assertEqual(library._with_recent(row, {}), row)

    def test_the_check_runs_each_row_on_both_windows_and_saves_the_verdict(self):
        rows = {"strategies": [{"id": "s1", "contract": "NQ1!", "timeframe": "5m", "title": "One"}], "untested": []}
        runs = []

        def fake_run(pine, bars, timeframe, inputs, cancel, root, label, slot, sessions=None):
            runs.append(sessions)
            return {"net_profit": -100.0 if sessions < 30 else 400.0, "max_drawdown": 50.0, "trades": 3, "win_rate": 33.3}

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        saved = Path(folder.name) / "library_recent.json"
        with mock.patch.object(library, "_shelves", return_value=[{"contract": "NQ1!"}]), \
             mock.patch.object(library, "search_library", return_value=rows), \
             mock.patch.object(library, "library_script", return_value={"pine": "strategy('x')"}), \
             mock.patch.object(library, "recent_results", return_value={}), \
             mock.patch("futuresfund.research_bars.research_series", return_value=[{"t": 1}]), \
             mock.patch("futuresfund.backtrader_engine.run_script", side_effect=fake_run), \
             mock.patch.object(library, "_recent_path", return_value=saved):
            counts = library.recheck_recent()
        self.assertEqual(len(runs), 2)
        self.assertEqual(counts["Slipping"], 1)
        self.assertIn('"verdict": "Slipping"', saved.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

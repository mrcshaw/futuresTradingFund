"""The first year run that passes acceptance goes on the Not tested list; a better run of the same script takes its place (owner, 2026-12-15: keep the best), and the one it replaces is archived."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import library


def _run(profit, drawdown, run_id):
    return {
        "id": run_id, "title": "S", "script": "S", "file": "S.txt", "contract": "YM1!", "timeframe": "2m",
        "net_profit": profit, "max_drawdown": drawdown, "trades": 190, "win_rate": 58.0, "profit_factor": 1.6,
        "days": 260,
    }


class BestRowTests(unittest.TestCase):
    def env(self, tmp):
        return (mock.patch.object(library, "_NOTES", Path(tmp)), mock.patch.object(library, "_has_script", lambda row: True),
                mock.patch.object(library, "library_ready", lambda row: True), mock.patch.object(library, "_limits", lambda: {}))

    def test_a_better_run_takes_the_place_of_the_same_strategy_and_a_worse_one_is_not_filed(self):
        with tempfile.TemporaryDirectory() as tmp:
            patches = self.env(tmp)
            for patch in patches:
                patch.start()
            try:
                self.assertTrue(library.record_untested(_run(9000.0, 3000.0, "first")))
                self.assertEqual([row["id"] for row in library._load_untested()], ["first"])

                # The same strategy with its take profit inched up: one version is kept, the better.
                self.assertTrue(library.record_untested(_run(22000.0, 6000.0, "better")))
                rows = library._load_untested()
                self.assertEqual([row["id"] for row in rows], ["better"])
                archived = library.deleted_rows()
                self.assertEqual([item["row"]["id"] for item in archived], ["first"])
                self.assertEqual(archived[0]["reason"], library._LOST_SLOT)

                # A worse one is not filed and takes nothing off.
                self.assertFalse(library.record_untested(_run(15000.0, 2000.0, "worse")))
                self.assertEqual([row["id"] for row in library._load_untested()], ["better"])

                # Another chart is another slot, and a strategy added by hand always stays.
                other = dict(_run(5000.0, 1000.0, "other chart"), timeframe="5m")
                self.assertTrue(library.record_untested(other))
                self.assertEqual(sorted(row["id"] for row in library._load_untested()), ["better", "other chart"])
            finally:
                for patch in patches:
                    patch.stop()

    def test_the_list_already_filed_keeps_one_version_of_each_and_archives_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            patches = self.env(tmp)
            for patch in patches:
                patch.start()
            try:
                rows = [library._stamp_untested(_run(p, 3000.0, f"v{p:.0f}")) for p in (9000.0, 12000.0, 11000.0)]
                rows.append(dict(library._stamp_untested(_run(1.0, 3000.0, "mine")), kind="Added"))
                library._write_untested(rows)
                with mock.patch.object(library, "_load_index_rows", lambda: []):
                    shown = library._untested_rows()
                self.assertEqual(sorted(row["id"] for row in shown), ["mine", "v12000"])
                self.assertEqual(sorted(item["row"]["id"] for item in library.deleted_rows()), ["v11000", "v9000"])
            finally:
                for patch in patches:
                    patch.stop()


if __name__ == "__main__":
    unittest.main()

"""The first year run that passes acceptance goes on the Not tested list; a better run of the same script replaces that row."""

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
    def test_a_better_run_replaces_the_row_and_a_worse_one_does_not(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(library, "_NOTES", Path(tmp)), \
                mock.patch.object(library, "_has_script", lambda row: True), \
                mock.patch.object(library, "library_ready", lambda row: True):
            self.assertTrue(library.record_untested(_run(9000.0, 3000.0, "first")))
            self.assertEqual([row["id"] for row in library._load_untested()], ["first"])

            self.assertTrue(library.record_untested(_run(22000.0, 6000.0, "better")))
            rows = library._load_untested()
            self.assertEqual([row["id"] for row in rows], ["better"])
            self.assertEqual(rows[0]["net_profit"], 22000.0)

            self.assertFalse(library.record_untested(_run(15000.0, 2000.0, "worse")))
            self.assertEqual([row["id"] for row in library._load_untested()], ["better"])


if __name__ == "__main__":
    unittest.main()

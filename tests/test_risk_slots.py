"""A strategy name keeps one row on a contract and timeframe, whatever its stop and contracts (owner, 2026-11-12).

The size is solved for every result, so the risk on one trade no longer splits a name's slot.
"""

import unittest
from unittest import mock

from futuresfund import library


def row(name, stop, contracts, profit, drawdown, timeframe="15m"):
    return {"id": name, "title": "EMA VWMA Cross", "script": "EMA VWMA Cross", "contract": "NQ1!", "timeframe": timeframe,
            "params": {"stop_dollars": stop, "trade_contracts": contracts}, "net_profit": profit, "max_drawdown": drawdown}


class RiskSlotTests(unittest.TestCase):
    def test_the_slot_is_the_name_the_contract_and_the_timeframe(self):
        self.assertEqual(library._shelf_key(row("a", 250, 2, 1.0, 1.0)), library._shelf_key(row("b", 700, 5, 1.0, 1.0)))
        self.assertNotEqual(library._shelf_key(row("a", 700, 1, 1.0, 1.0)), library._shelf_key(row("b", 700, 1, 1.0, 1.0, "5m")))

    def test_a_bigger_and_a_smaller_version_share_one_slot_and_the_more_profitable_stays(self):
        # Five contracts made the most money; the most profitable run is the best one (owner, 2026-11-12).
        big, small, worse = row("big", 700, 5, 140950.0, 34525.0), row("small", 700, 1, 31609.0, 4942.5), row("worse", 700, 1, 20000.0, 8000.0)
        other_chart = row("other", 700, 1, 9000.0, 6000.0, "5m")
        with mock.patch.object(library, "library_ready", return_value=True), mock.patch.object(library, "_limits", return_value={}):
            kept = {r["id"] for r in library._pick_best([big, small, worse, other_chart])}
        self.assertEqual(kept, {"big", "other"})


if __name__ == "__main__":
    unittest.main()

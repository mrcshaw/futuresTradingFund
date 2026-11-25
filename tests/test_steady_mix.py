"""The steady mix: blends ranked by profit / drawdown on micro contracts, drawdown counting open trades."""

from __future__ import annotations

import tempfile
import unittest
import unittest.mock
from datetime import date, timedelta
from pathlib import Path

from futuresfund import book as bookmod
from futuresfund import steady_mix


def trade(day: date, pnl: float, adverse: float = 0.0, hours: int = 1, gross: float | None = None) -> dict:
    stamp = day.isoformat()
    return {"in": f"{stamp} 10:00", "out": f"{stamp} {10 + hours:02d}:00", "pnl": pnl, "adverse": adverse,
            "gross": pnl + 11.0 if gross is None else gross}


START = date(2025, 11, 3)


def weekly(values: list[float], adverse: float = 0.0) -> list[dict]:
    """One trade on the Monday of each week."""
    return [trade(START + timedelta(weeks=i), v, min(adverse, v)) for i, v in enumerate(values)]


def row(name: str, contract: str) -> dict:
    return {"id": name, "title": name, "contract": contract, "timeframe": "15m", "params": {}}


class SteadyMixTests(unittest.TestCase):
    def setUp(self):
        # A book of the test's own: the sizing numbers are the defaults, not the owner's saved ones.
        self.tmp = tempfile.TemporaryDirectory()
        self.book = unittest.mock.patch.object(bookmod, "BOOK_PATH", Path(self.tmp.name) / "book.json")
        self.book.start()

    def tearDown(self):
        self.book.stop()
        self.tmp.cleanup()

    def test_open_loss_counts_in_the_drawdown(self):
        # Banked +100 then a trade that was down 300 before it won: closes alone show no drawdown.
        found = steady_mix.judge([[trade(START, 100.0), trade(START + timedelta(days=1), 50.0, -300.0)]])
        self.assertEqual(found["drawdown"], 300.0)

    def test_overlapping_trades_count_together(self):
        a = [trade(START, 100.0, -200.0, hours=4)]
        b = [trade(START, 100.0, -150.0, hours=2)]
        found = steady_mix.judge([a, b], START.isoformat(), START.isoformat())
        # When b closes, a is still open: both worst prices count at once.
        self.assertEqual(found["drawdown"], 350.0)

    def test_micro_is_a_tenth_of_the_move_at_the_micros_own_commission(self):
        # One NQ contract: a $1,000 move, $5.50 a side, at worst $500 against it.
        full = [{"in": "2026-01-05 10:00", "out": "2026-01-05 11:00", "pnl": 989.0, "gross": 1000.0, "adverse": -505.5}]
        micro = steady_mix.as_micro(full, "NQ", commission=1.0)[0]
        self.assertEqual(micro["pnl"], 100.0 - 2.0)
        self.assertEqual(micro["adverse"], -50.0 - 1.0)
        # With no commission given it is the saved micro commission ($1.00 a side in a new book).
        self.assertEqual(steady_mix.as_micro(full, "NQ")[0]["pnl"], 98.0)
        self.assertEqual(steady_mix.as_micro(full, "MNQ", commission=1.0)[0]["pnl"], 989.0)

    def test_a_script_that_trades_five_contracts_is_still_one_micro(self):
        # Five NQ contracts: five times the move and five times the commission of the trade above.
        full = [{"in": "2026-01-05 10:00", "out": "2026-01-05 11:00", "pnl": 4945.0, "gross": 5000.0, "adverse": -2527.5}]
        micro = steady_mix.as_micro(full, "NQ", contracts=5, commission=1.0)[0]
        self.assertEqual((micro["pnl"], micro["gross"], micro["adverse"]), (98.0, 100.0, -51.0))
        self.assertEqual(steady_mix.contracts_of({"params": {"trade_contracts": 5}}), 5.0)
        self.assertEqual(steady_mix.contracts_of({"unit_contracts": 2, "params": {"trade_contracts": 5}}), 2.0)
        self.assertEqual(steady_mix.contracts_of({"params": {}}), 1.0)

    def test_the_micro_list_is_the_desks_one_list(self):
        from futuresfund import micro_account

        self.assertEqual(steady_mix.MICRO, micro_account.MICRO_OF)

    def test_blend_of_opposite_weeks_ranks_above_either_alone(self):
        a = [300, 300, -200, -200] * 8
        b = [-200, -200, 300, 300] * 8
        rows = [row("A", "NQ1!"), row("B", "YM1!")]
        store = {steady_mix.row_key(rows[0]): {"trades": weekly(a)}, steady_mix.row_key(rows[1]): {"trades": weekly(b)}}
        with unittest.mock.patch.object(steady_mix, "as_micro", lambda trades, root, *size: [dict(t) for t in trades]):
            found = steady_mix.find(rows, store)
        best = found["top"][0]
        self.assertEqual(len(best["members"]), 2)
        self.assertEqual(best["up_share"], 100.0)
        self.assertGreater(best["ratio"], found["single_median_ratio"])
        text = steady_mix.lines(found)
        self.assertTrue(any("profit / drawdown" in line for line in text))
        self.assertIn("at one micro contract each and $1.00 a side", text[0])

    def test_one_strategy_per_market(self):
        rows = [row("A", "NQ1!"), row("B", "MNQ1!")]
        store = {steady_mix.row_key(r): {"trades": weekly([100, -50] * 15)} for r in rows}
        found = steady_mix.find(rows, store)
        self.assertTrue(all(len(mix["members"]) == 1 for mix in found["top"]))

    def test_missing_trades_are_listed(self):
        found = steady_mix.find([row("A", "NQ1!")], {})
        self.assertEqual(len(found["without_trades"]), 1)
        self.assertEqual(found["top"], [])

    def test_scale_fits_the_budget(self):
        sized = steady_mix.scale({"drawdown": 600.0, "profit": 3000.0, "worst_week": -250.0}, 2000.0)
        self.assertEqual(sized["contracts"], 3)
        self.assertEqual(sized["profit"], 9000.0)
        self.assertEqual(sized["worst_week"], -750.0)



if __name__ == "__main__":
    unittest.main()

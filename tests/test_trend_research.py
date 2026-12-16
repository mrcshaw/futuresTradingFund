"""Research follows the market's trend, and a losing owner's set is retired (owner, 2026-12-03)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import delta_core, learn, side_switch as ss, strategy_team, trend_blend as tb
from futuresfund.research_rules import chart_root

CROSS = """//@version=5
strategy("Cross", overlay=true)
fast = ta.ema(close, 9)
slow = ta.ema(close, 21)
if ta.crossover(fast, slow)
    strategy.entry("L", strategy.long)
if ta.crossunder(fast, slow)
    strategy.entry("S", strategy.short)
"""


def _trials(long_made, short_made):
    trials = type("T", (list,), {})()
    trials.append({"params": {"length": 10}, "trades": 20, "net_profit": long_made + short_made, "max_drawdown": 100.0,
                   "sides": {"long": [long_made, 10, 6], "short": [short_made, 10, 6]}})
    return trials


class TrendSideSearchTests(unittest.TestCase):
    def test_a_down_trend_tries_the_shorts_even_when_both_sides_made_money(self):
        with mock.patch("futuresfund.trend_blend.sides_in_use", return_value={"MBT": "short"}), chart_root("MBT"):
            plan, reason = learn._side_plan(_trials(500.0, 300.0), set(), CROSS)
        self.assertEqual(plan[ss.PARAM], "short")
        self.assertIn("trending down", reason)

    def test_without_a_trend_both_sides_making_money_tries_no_side(self):
        with mock.patch("futuresfund.trend_blend.sides_in_use", return_value={"GC": "short"}), chart_root("MBT"):
            self.assertIsNone(learn._side_plan(_trials(500.0, 300.0), set(), CROSS))

    def test_a_trend_side_that_lost_is_not_forced(self):
        # The shorts lost in a down trend: the winning longs are tried as before, the trend is not forced on them.
        with mock.patch("futuresfund.trend_blend.sides_in_use", return_value={"MBT": "short"}), chart_root("MBT"):
            plan, _reason = learn._side_plan(_trials(500.0, -300.0), set(), CROSS)
        self.assertEqual(plan[ss.PARAM], "long")


class CreationTargetTests(unittest.TestCase):
    def setUp(self):
        delta_core._rounds.clear()
        self.addCleanup(delta_core._rounds.clear)

    def test_every_other_turn_writes_for_a_trending_instrument(self):
        with mock.patch("futuresfund.delta_core.uncovered", return_value=["ES", "GC", "NQ"]), \
             mock.patch("futuresfund.learn.research_instruments", return_value=["ES", "GC", "NQ", "MBT"]), \
             mock.patch("futuresfund.trend_blend.sides_in_use", return_value={"MBT": "short"}):
            picks = [delta_core.next_target("5m") for _ in range(4)]
        self.assertEqual(picks[0], "MBT")
        self.assertEqual(picks[2], "MBT")
        self.assertNotEqual(picks[1], "MBT")

    def test_no_trend_keeps_the_old_turns(self):
        with mock.patch("futuresfund.delta_core.uncovered", return_value=["ES", "GC", "NQ"]), \
             mock.patch("futuresfund.learn.research_instruments", return_value=["ES", "GC", "NQ", "MBT"]), \
             mock.patch("futuresfund.trend_blend.sides_in_use", return_value={}):
            picks = [delta_core.next_target("5m") for _ in range(3)]
        self.assertEqual(sorted(picks), ["ES", "GC", "NQ"])

    def test_the_prompt_names_the_trend(self):
        with mock.patch("futuresfund.trend_blend.sides_in_use", return_value={"MBT": "short"}):
            self.assertIn("MBT is trending down now", strategy_team._trend_line("MBT"))
            self.assertEqual(strategy_team._trend_line("ES"), "")


class RetireTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name in ("losing", "winning"):
            path = self.root / name
            path.mkdir()
            (path / "a.pine").write_text("//@version=5\n", encoding="utf-8")
            (path / "set.json").write_text(json.dumps({"name": f"{name} set", "members": [
                {"file": "a.pine", "root": "GC", "timeframe": "5m", "title": "A"}]}), encoding="utf-8")

    def _row(self, name, weeks):
        return {"owner": name, "members": [{"title": "A"}],
                "weeks": [{"week": n + 1, "profit": p, "won": 1, "trades": 2} for n, p in enumerate(weeks)]}

    def test_a_set_that_lost_a_week_is_retired_and_kept(self):
        result = {"rows": [self._row("losing set", [-26910.0, 40625.0, 77870.0, -5154.0]),
                           self._row("winning set", [100.0, 200.0, 50.0, 10.0]), {"key": "researcher", "members": [1]}],
                  "owner_sets": 2}
        retired = tb.retire_losing_sets(result, self.root)
        self.assertEqual([r["name"] for r in retired], ["losing set"])
        self.assertIn("-$26,910", retired[0]["weeks"])
        self.assertEqual([row.get("owner") or row.get("key") for row in result["rows"]], ["winning set", "researcher"])
        self.assertEqual(result["owner_sets"], 1)
        self.assertFalse((self.root / "losing").exists())
        kept = list((self.root / tb.RETIRED_DIR).iterdir())
        self.assertEqual(len(kept), 1)
        self.assertTrue((kept[0] / "a.pine").is_file())
        # A retired set is no longer one of the owner's sets.
        from futuresfund import weekly_blend as wb
        self.assertEqual([found["name"] for found in wb.owner_sets(self.root)], ["winning set"])

    def test_nothing_is_retired_while_every_week_made_money(self):
        result = {"rows": [self._row("winning set", [100.0, 200.0, 50.0, 0.0])], "owner_sets": 1}
        self.assertEqual(tb.retire_losing_sets(result, self.root), [])
        self.assertTrue((self.root / "losing").exists())


if __name__ == "__main__":
    unittest.main()

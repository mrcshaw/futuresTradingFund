"""Trend blends like the owner's hand-made set (owner, 2026-11-25): each member's shorts-only copy, checked week by week
over the last 4 weeks, ranked by profit and a very high win rate, all on the trend's side first."""

import json
import unittest

from futuresfund import trend_blend as tb
from futuresfund import weekly_blend as wb
from tests.test_trend_blend import entry_of, falling, hours, micro, sided
from tests.test_weekly_blend import LIMITS, NotesHome

# The trend's side now, in every week (the "current" side mode; With the trend is in tests/test_side_switch.py).
CHOSEN = {"indicator": "ema_slope", "timeframe": "1h", "sides": "current"}


class WeekByWeekTests(unittest.TestCase):
    def test_each_week_stands_on_its_own_newest_first(self):
        trades = [t for t in sided(70, 0, 30) if t["side"] == "short"]
        end = wb.session_day(trades[-1]["out"])
        found = tb.weekly(trades, end)
        self.assertEqual([w["week"] for w in found], [1, 2, 3, 4])
        self.assertEqual([w["trades"] for w in found], [5, 5, 5, 5])
        self.assertEqual(found[0], {"week": 1, "profit": 150.0, "won": 5, "trades": 5})
        self.assertTrue(tb.no_losing_week(found))
        found[2]["profit"] = -1.0
        self.assertFalse(tb.no_losing_week(found))
        self.assertFalse(tb.no_losing_week([{"profit": 0.0}] * 4))

    def test_a_very_high_win_rate_beats_a_little_more_money(self):
        self.assertGreater(tb.week_score(1000.0, 90.0), tb.week_score(1500.0, 55.0))
        self.assertEqual(tb.week_score(1000.0, None), 0.0)

    def test_a_blend_that_lost_money_in_one_of_the_last_four_weeks_is_left_out(self):
        gold = micro("G", root="MGC")
        trades = sided(70, 0, 30)
        end = wb.session_day(trades[-1]["out"])
        for t in trades:
            if t["side"] == "short" and (end - wb.session_day(t["out"])).days // 7 == 2:
                t["pnl"] = -40.0   # week 3 loses $200; the 8, 4 and 2 weeks still make money
        store = {gold["key"]: entry_of(trades)}
        result = tb.compute(store, [gold], LIMITS, CHOSEN, {"MGC": hours(80, falling, -3)})
        self.assertEqual(result["rows"], [])
        steady = {gold["key"]: entry_of(sided(70, 0, 30))}
        shown = tb.compute(steady, [gold], LIMITS, CHOSEN, {"MGC": hours(80, falling, -3)})["rows"][0]
        self.assertEqual(len(shown["weeks"]), 4)
        self.assertTrue(all(w["profit"] > 0 for w in shown["weeks"]))

    def test_the_last_shorts_only_run_counts_while_the_daily_rerun_is_newer(self):
        gold = micro("G", root="MGC")
        entry = entry_of(sided(70, 50, 30))
        shorts = [dict(t, pnl=t["pnl"] * 2) for t in entry["trades"] if t["side"] == "short"]
        entry[tb.SIDE_RUN] = {"side": "short", "trades": shorts, "through_epoch": entry["through_epoch"] - 86400}
        top = tb.compute({gold["key"]: entry}, [gold], LIMITS, CHOSEN, {"MGC": hours(80, falling, -3)})["rows"][0]
        self.assertEqual(top["members"][0]["side_run"], "short")
        entry[tb.SIDE_RUN]["through_epoch"] = entry["through_epoch"] - (tb.FRESH_DAYS + 1) * 86400
        top = tb.compute({gold["key"]: entry}, [gold], LIMITS, CHOSEN, {"MGC": hours(80, falling, -3)})["rows"][0]
        self.assertIsNone(top["members"][0]["side_run"])
        # The side reruns still redo it: it is older than the daily rerun.
        self.assertIsNone(tb.side_run(entry, "short"))

    def test_a_side_run_on_newer_bars_counts_and_is_not_redone(self):
        # The side rerun runs after the daily rerun and sees a few more bars (owner, 2026-11-25: every side run was
        # being thrown away and redone).
        gold = micro("G", root="MGC")
        entry = entry_of(sided(70, 50, 30))
        entry[tb.SIDE_RUN] = {"side": "short", "trades": [], "through_epoch": entry["through_epoch"] + 1800}
        self.assertIsNotNone(tb.side_run(entry, "short"))
        store = {gold["key"]: entry}
        from unittest import mock
        with mock.patch.object(tb, "trend_candidates", return_value=[gold]), \
                mock.patch.object(tb, "load_trades", side_effect=lambda: store), \
                mock.patch.object(wb, "_write"), mock.patch.object(tb, "rerun") as rerun, \
                mock.patch.object(tb, "settings", return_value=tb.clean_settings(CHOSEN)):
            done = tb.rerun_sides(threads=1, sides={"MGC": "short"})
        self.assertEqual(done["rerun"], 0)
        rerun.assert_not_called()


SHORT_ONLY = """//@version=5
strategy("Mine", overlay=true, initial_capital=50000, commission_value=5.50)
stop_dollars = input.int(3000, "Stop ($)")
if bar_index % 2 == 1
    strategy.entry("Short", strategy.short)
"""


class OwnerSetTests(NotesHome):
    """The owner's own set (owner, 2026-11-25): run as written, shown first at full size, ranked on the large charts."""

    def _set(self, members=(("MGC", "G"),)):
        folder = wb.owner_dir() / "my set"
        folder.mkdir(parents=True)
        rows = []
        for root, name in members:
            (folder / f"{name}.pine").write_text(SHORT_ONLY.replace("Mine", name), encoding="utf-8")
            rows.append({"file": f"{name}.pine", "root": root, "timeframe": "15m", "title": name})
        (folder / "set.json").write_text(json.dumps({"name": "My set", "members": rows}), encoding="utf-8")

    def test_the_scripts_are_candidates_that_run_as_written(self):
        self._set()
        found = wb.owner_candidates()
        self.assertEqual(len(found), 1)
        mine = found[0]
        self.assertTrue(mine["as_written"])
        self.assertEqual((mine["root"], mine["owner_set"], mine["params"]), ("MGC", "My set", {}))
        self.assertTrue(mine["source"].startswith("Owner's set"))
        self.assertEqual(wb._script_for(mine), SHORT_ONLY.replace("Mine", "G"))
        self.assertEqual(wb.run_text(mine), SHORT_ONLY.replace("Mine", "G"))
        # The desk measures with an account that cannot run out; only the size of the account changes.
        measured = wb.measure_text(mine, side="short")
        self.assertIn(f"initial_capital={wb.MEASURE_CAPITAL}", measured)
        self.assertNotIn("initial_capital=50000", measured)
        self.assertTrue(measured.rstrip().endswith("strategy.risk.allow_entry_in(strategy.direction.short)"))
        view = wb.script_view(mine, "short")
        self.assertIn("initial_capital=50000", view["pine"])
        self.assertIn("your script", view["title"])
        self.assertEqual(wb.candidates()[0]["key"], mine["key"])
        self.assertEqual(wb.stop_risk(mine), 3000.0)

    def test_an_edited_script_is_a_new_candidate(self):
        self._set()
        before = wb.owner_candidates()[0]["key"]
        path = wb.owner_dir() / "my set" / "G.pine"
        path.write_text(path.read_text(encoding="utf-8") + "// edited\n", encoding="utf-8")
        self.assertNotEqual(wb.owner_candidates()[0]["key"], before)

    def test_the_set_is_shown_first_even_when_it_misses_the_screen(self):
        self._set()
        mine = wb.owner_candidates()[0]
        other = micro("N")
        trades = sided(70, 0, 30)
        end = wb.session_day(trades[-1]["out"])
        for t in trades:
            if t["side"] == "short" and (end - wb.session_day(t["out"])).days // 7 == 2:
                t["pnl"] = -40.0
        store = {mine["key"]: entry_of(trades), other["key"]: entry_of(sided(70, 0, 30))}
        hourly = {"MGC": hours(80, falling, -3), "MNQ": hours(80, falling, -3)}
        result = tb.compute(store, [mine, other], LIMITS, CHOSEN, hourly)
        first = result["rows"][0]
        self.assertEqual(first["owner"], "My set")
        self.assertEqual(result["owner_sets"], 1)
        self.assertFalse(first["checks"]["no_losing_week"])
        self.assertEqual([m["pick"] for m in first["members"]], ["full"])
        self.assertEqual(first["members"][0]["size"], "1 GC")
        self.assertTrue(all("owner" not in row for row in result["rows"][1:]))

    def test_a_set_not_run_yet_says_so(self):
        self._set()
        mine = wb.owner_candidates()[0]
        other = micro("N")
        store = {other["key"]: entry_of(sided(70, 0, 30))}
        result = tb.compute(store, [mine, other], LIMITS, CHOSEN, {"MNQ": hours(80, falling, -3)})
        self.assertEqual(result["rows"][0]["owner"], "My set")
        self.assertEqual(result["rows"][0]["waiting"], ["MGC 15m"])

    def test_two_scripts_with_the_same_trades_are_blended_once(self):
        self._set()
        mine = wb.owner_candidates()[0]
        export = micro("Desk export", root="MGC")
        same = sided(70, 0, 30)
        store = {mine["key"]: entry_of(same), export["key"]: entry_of([dict(t) for t in same])}
        result = tb.compute(store, [mine, export], LIMITS, CHOSEN, {"MGC": hours(80, falling, -3)})
        self.assertEqual(result["pool"], 1)
        shown = [m["title"] for row in result["rows"] for m in row["members"]]
        self.assertNotIn("Desk export", shown)

    def test_only_the_library_and_the_owners_sets_are_blended(self):
        self._set()
        mine = wb.owner_candidates()[0]
        shelf = {**micro("On the shelf"), "source": "One-year list"}
        filed = {**micro("Filed"), "source": "Strategy library"}
        note = {**micro("Only a note"), "source": "Research notes"}
        from unittest import mock
        with mock.patch.object(wb, "candidates", return_value=[mine, shelf, filed, note]):
            titles = [row["title"] for row in tb.trend_candidates()]
        self.assertEqual(titles, ["G", "On the shelf", "Filed"])

    def test_the_score_counts_the_full_size_profit(self):
        gold = micro("G", root="MGC")
        store = {gold["key"]: entry_of(sided(70, 0, 30))}
        top = tb.compute(store, [gold], LIMITS, CHOSEN, {"MGC": hours(80, falling, -3)})["rows"][0]
        self.assertEqual(top["score"], round(tb.week_score(top["full4"], top["win4"]), 2))
        self.assertGreater(top["full4"], top["micro4"])
        self.assertEqual(sum(w["profit"] for w in top["weeks"]), top["full4"])


if __name__ == "__main__":
    unittest.main()

"""Trend blends trade only the trend's side, and the trend turns only when the new reading holds (owner, 2026-11-21)."""

from __future__ import annotations

import shutil
import unittest
import unittest.mock
from datetime import datetime
from zoneinfo import ZoneInfo

from futuresfund import trend
from futuresfund import trend_blend as tb
from futuresfund import weekly_blend as wb
from tests.test_trend_blend import entry_of, falling, hours, micro, sided
from tests.test_weekly_blend import LIMITS

# A long on every even bar and a short on every odd bar, from the 2nd bar.
FLIP = '''//@version=5
strategy("Flip", overlay=true, process_orders_on_close=true, commission_value=0, slippage=0)
if bar_index > 0 and bar_index % 2 == 0
    strategy.entry("Long", strategy.long)
if bar_index % 2 == 1
    strategy.entry("Short", strategy.short)
'''


class HoldTests(unittest.TestCase):
    def test_a_down_trend_holds_through_two_bars_the_other_way(self):
        states = [-1, -1, 1, 1, -1, 0, 0, -1]
        out, _ = trend.held(states, [""] * len(states), 3)
        self.assertEqual(out, [-1] * len(states))

    def test_it_turns_on_the_third_bar_in_a_row(self):
        states = [-1, -1, 1, 1, 1, 1]
        out, notes = trend.held(states, ["n"] * len(states), 3)
        self.assertEqual(out, [-1, -1, -1, -1, 1, 1])
        self.assertIn("2 of 3 bars in a row to turn, so the trend stays down", notes[3])

    def test_ranging_must_also_hold_before_both_sides_are_taken(self):
        out, _ = trend.held([1, 0, 0, 0, 0], [""] * 5, 3)
        self.assertEqual(out, [1, 1, 1, 0, 0])

    def test_the_warm_up_is_kept_and_the_first_reading_is_taken(self):
        out, _ = trend.held([None, None, -1, 1], [""] * 4, 3)
        self.assertEqual(out, [None, None, -1, -1])

    def test_series_uses_the_held_reading(self):
        found = trend.series("MGC", "1h", "ema_slope", None, hours(80, falling, -3))
        raw, _ = trend.readings(trend.fold(hours(80, falling, -3), "1h"), "ema_slope")
        self.assertEqual(found["state"], trend.held(raw, [""] * len(raw))[0])


class SideTextTests(unittest.TestCase):
    def test_the_rule_goes_last_and_takes_one_side(self):
        out = wb.on_side(FLIP, "short")
        self.assertTrue(out.startswith(FLIP.rstrip("\n")))
        self.assertTrue(out.rstrip().endswith("strategy.risk.allow_entry_in(strategy.direction.short)"))
        self.assertIn("allow_entry_in(strategy.direction.long)", wb.on_side(FLIP, "long"))

    def test_no_side_leaves_the_script_as_it_is(self):
        self.assertEqual(wb.on_side(FLIP, None), FLIP)
        self.assertEqual(wb.on_side(FLIP, "both"), FLIP)

    def test_the_trend_copy_names_its_side(self):
        gold = micro("G", root="MGC")
        with unittest.mock.patch.object(wb, "_script_for", return_value=FLIP):
            view = wb.script_view(gold, "short")
            plain = wb.script_view(gold)
        self.assertIn("shorts only", view["title"])
        # The copy carries the desk side switch set to Shorts only (owner, 2026-11-28).
        self.assertIn('desk_side = input.string("Shorts only"', view["pine"])
        self.assertIn("Trade side is Shorts only", view["pine"])
        self.assertNotIn("allow_entry_in", plain["pine"])
        self.assertNotIn("DESK SIDE SWITCH", plain["pine"])


class SideRunTests(unittest.TestCase):
    def _gold(self):
        gold = micro("G", root="MGC")
        entry = entry_of(sided(70, 50, 30))
        return gold, entry

    def test_the_blend_counts_the_side_run_once_it_is_in(self):
        gold, entry = self._gold()
        shorts = [dict(t, pnl=t["pnl"] * 2, gross=t["gross"] * 2) for t in entry["trades"] if t["side"] == "short"]
        entry[tb.SIDE_RUN] = {"side": "short", "trades": shorts, "through_epoch": entry["through_epoch"]}
        plain = entry_of(sided(70, 50, 30))
        hourly = {"MGC": hours(80, falling, -3)}
        chosen = {"indicator": "ema_slope", "timeframe": "1h", "sides": "current"}
        sided_result = tb.compute({gold["key"]: entry}, [gold], LIMITS, chosen, hourly)
        filtered = tb.compute({gold["key"]: plain}, [gold], LIMITS, chosen, hourly)
        top, before = sided_result["rows"][0], filtered["rows"][0]
        self.assertEqual(top["members"][0]["side_run"], "short")
        self.assertIsNone(before["members"][0]["side_run"])
        self.assertGreater(top["p8"], before["p8"])
        self.assertEqual(top["sides"]["8"]["long"], [0.0, 0])

    def test_a_side_run_for_older_bars_or_the_other_side_is_not_used(self):
        _gold, entry = self._gold()
        entry[tb.SIDE_RUN] = {"side": "short", "trades": [], "through_epoch": entry["through_epoch"] - 86400}
        self.assertIsNone(tb.side_run(entry, "short"))
        entry[tb.SIDE_RUN]["through_epoch"] = entry["through_epoch"]
        self.assertIsNotNone(tb.side_run(entry, "short"))
        self.assertIsNone(tb.side_run(entry, "long"))
        self.assertIsNone(tb.side_run(entry, None))

    def test_the_sides_come_from_the_last_trend_blends(self):
        result = {"markets": [{"root": "SI", "in_use": -1}, {"root": "NG", "in_use": 1}, {"root": "ES", "in_use": 0}]}
        self.assertEqual(tb.sides_in_use(result), {"SI": "short", "NG": "long"})

    def test_only_strategies_on_trending_instruments_rerun_and_only_once(self):
        gold, entry = self._gold()
        other = micro("N", root="MNQ")
        store = {gold["key"]: entry, other["key"]: entry_of(sided(70, 50, 30))}
        calls = []

        def fake_rerun(row, frames, side, setting=None):
            calls.append((row["root"], side))
            return {"side": side, "trades": [], "through_epoch": store[row["key"]]["through_epoch"]}

        with unittest.mock.patch.object(tb, "trend_candidates", return_value=[gold, other]), \
                unittest.mock.patch.object(tb, "load_trades", side_effect=lambda: store), \
                unittest.mock.patch.object(wb, "_write"), \
                unittest.mock.patch.object(tb, "rerun", side_effect=fake_rerun), \
                unittest.mock.patch.object(tb, "settings", return_value=tb.clean_settings({"sides": "current"})):
            first = tb.rerun_sides(threads=1, sides={"MGC": "short"})
            again = tb.rerun_sides(threads=1, sides={"MGC": "short"})
            turned = tb.rerun_sides(threads=1, sides={"MGC": "long"})
        self.assertEqual((first["rerun"], again["rerun"], turned["rerun"]), (1, 0, 1))
        self.assertEqual(calls, [("MGC", "short"), ("MGC", "long")])


@unittest.skipUnless(shutil.which("node"), "PineTS needs node")
class SideEngineTests(unittest.TestCase):
    def test_shorts_only_takes_no_long_and_a_long_signal_closes_the_short(self):
        from futuresfund.backtrader_engine import Bar
        from futuresfund.pinets_engine import run_pinets

        ny = ZoneInfo("America/New_York")
        rows = [Bar(int(datetime(2026, 11, 12, 9, 0, tzinfo=ny).timestamp()) + 900 * i, 100 + i, 100.5 + i, 99.5 + i, 100 + i, 10)
                for i in range(9)]
        both = run_pinets(FLIP, rows, "15m", "ES")
        self.assertEqual({t["side"] for t in both}, {"long", "short"})
        shorts = run_pinets(wb.on_side(FLIP, "short"), rows, "15m", "ES")
        self.assertTrue(shorts)
        self.assertEqual({t["side"] for t in shorts}, {"short"})
        # Each short opens on an odd bar and is closed by the next bar's long signal, which opens nothing.
        ends = {(t["entry_time"], t["exit_time"]) for t in shorts}
        self.assertIn(("2026-11-12 09:15", "2026-11-12 09:30"), ends)
        self.assertEqual(len(shorts), 4)


if __name__ == "__main__":
    unittest.main()

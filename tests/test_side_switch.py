"""The desk side switch (owner, 2026-11-28): one input sets which side a script trades, and the chart shows the change.

"have the researchers consider dividing the scripts up into ones that only take shorts or only take longs for the
weekly blends and the trend blends ... perhaps a mechanism within the scripts to switch from longs only to shorts only
with an indication added to the script to show the change."
"""

from __future__ import annotations

import math
import shutil
import unittest
import unittest.mock
from datetime import datetime

from futuresfund import side_switch as ss
from futuresfund import trend
from futuresfund import trend_blend as tb
from futuresfund import weekly_blend as wb
from futuresfund.backtrader_engine import Bar
from futuresfund.pine_check import tv_problems
from futuresfund.pine_runtime import run_pine, supported
from tests.test_trend_blend import entry_of, falling, hours, micro, sided
from tests.test_weekly_blend import LIMITS

CROSS = '''//@version=5
strategy("Cross", overlay=true, process_orders_on_close=true, commission_value=0, slippage=0)
fast = ta.ema(close, 5)
slow = ta.ema(close, 13)
if ta.crossover(fast, slow)
    strategy.entry("Long", strategy.long)
if ta.crossunder(fast, slow)
    strategy.entry("Short", strategy.short)
'''

# What TradingView's strategy.risk.allow_entry_in does to CROSS: the forbidden signal only closes the open trade.
SHORTS_BY_HAND = CROSS.replace(
    '    strategy.entry("Long", strategy.long)\n',
    '    if strategy.position_size < 0\n        strategy.close_all()\n')
LONGS_BY_HAND = CROSS.replace(
    '    strategy.entry("Short", strategy.short)\n',
    '    if strategy.position_size > 0\n        strategy.close_all()\n')

ONE_LINE = '''//@version=5
strategy("One line", overlay=true)
go() => strategy.entry("Long", strategy.long)
if close > open
    go()
'''

PICKED = '''//@version=5
strategy("Picked", overlay=true, process_orders_on_close=true, commission_value=0, slippage=0)
dir = close > open ? strategy.long : strategy.short
if bar_index % 5 == 0
    strategy.entry("Go", dir)
'''

START = int(datetime(2026, 9, 6, 18, tzinfo=trend.NEW_YORK).timestamp())
WIDTH = 300
COUNT = 20 * 24 * 12      # twenty days of 5-minute bars


def price(i: int) -> float:
    """Falling for the first half, rising for the second, with a wave that crosses the EMAs all along."""
    middle = COUNT // 2
    drift = -0.6 * i if i < middle else -0.6 * middle + 0.6 * (i - middle)
    return 20000 + drift + 25 * math.sin(i / 9.0)


def _open(epoch: int) -> bool:
    """The futures market: closed 17:00-18:00 New York and from Friday 17:00 to Sunday 18:00."""
    moment = datetime.fromtimestamp(epoch, trend.NEW_YORK)
    if moment.hour == 17 or moment.weekday() == 5:
        return False
    if moment.weekday() == 4 and moment.hour >= 17 or moment.weekday() == 6 and moment.hour < 18:
        return False
    return True


def bars() -> list[Bar]:
    out = []
    for i in range(COUNT):
        epoch = START + i * WIDTH
        if not _open(epoch):
            continue
        close, before = price(i), price(i - 1) if i else price(0)
        out.append(Bar(epoch, before, max(before, close) + 1, min(before, close) - 1, close, 100))
    return out


def hourly(chart: list[Bar]) -> list[dict]:
    out = []
    for bar in chart:
        start = bar.epoch - bar.epoch % 3600
        if out and out[-1]["t"] == start:
            last = out[-1]
            last["h"], last["l"], last["c"] = max(last["h"], bar.h), min(last["l"], bar.l), bar.c
        else:
            out.append({"t": start, "o": bar.o, "h": bar.h, "l": bar.l, "c": bar.c})
    return out


def trades(text: str, chart: list[Bar]) -> list[tuple]:
    return [(t["entry_ms"], t["exit_ms"], t["size"], round(t["pnl"], 2)) for t in run_pine(text, chart, {}, root="NQ", timeframe="5m")]


FAST_TREND = {"indicator": "ema_slope", "timeframe": "1h", "length": 20, "hold": 3}


class SwitchTextTests(unittest.TestCase):
    def test_the_switch_goes_after_the_declaration_and_guards_every_entry(self):
        text = ss.add(CROSS, "short")
        self.assertTrue(ss.has(text))
        self.assertLess(text.index("strategy(\"Cross\""), text.index(ss.MARK))
        self.assertLess(text.index(ss.END_MARK), text.index("if ta.crossover"))
        self.assertIn('desk_side = input.string("Shorts only", "Trade side"', text)
        self.assertIn("    if desk_long_ok\n        strategy.entry(\"Long\", strategy.long)\n    else if strategy.position_size < 0\n", text)
        self.assertIn("    if desk_short_ok\n        strategy.entry(\"Short\", strategy.short)\n    else if strategy.position_size > 0\n", text)

    def test_the_chart_shows_the_side_and_marks_each_change(self):
        text = ss.add(CROSS, "trend", FAST_TREND)
        self.assertIn('text="Shorts only"', text)
        self.assertIn('text="Longs only"', text)
        self.assertIn("table.new(position.bottom_right", text)
        self.assertIn('"Trade side: " + desk_side', text)

    def test_tradingview_and_both_engines_take_it(self):
        for side in ss.SIDES:
            text = ss.add(CROSS, side, FAST_TREND)
            with self.subTest(side=side):
                self.assertEqual(tv_problems(text), [])
                self.assertTrue(supported(text))

    def test_the_trend_setting_is_written_into_the_inputs(self):
        text = ss.add(CROSS, "trend", {"indicator": "supertrend", "timeframe": "1D", "length": 10, "hold": 2})
        self.assertIn('desk_trend_tf = input.timeframe("D"', text)
        self.assertIn('desk_trend_ind = input.string("Supertrend"', text)
        self.assertIn("desk_trend_len = input.int(10,", text)
        self.assertIn("desk_trend_hold = input.int(2,", text)

    def test_the_side_can_be_read_set_and_taken_out_again(self):
        text = ss.add(CROSS, "short")
        self.assertEqual(ss.side_in(text), "short")
        self.assertEqual(ss.side_in(ss.set_side(text, "trend")), "trend")
        self.assertEqual(ss.side_in(ss.add(text, "long")), "long")
        self.assertIsNone(ss.side_in(CROSS))
        self.assertEqual(ss.remove(text), CROSS)
        self.assertEqual(ss.remove(ss.add(PICKED, "long")), PICKED)

    def test_an_entry_the_guard_cannot_reach_is_refused(self):
        with self.assertRaises(ss.SwitchError):
            ss.add(ONE_LINE, "short")
        text, why = ss.try_add(ONE_LINE, "short")
        self.assertEqual(text, ONE_LINE)
        self.assertIn("cannot take the side guard", why)

    def test_an_entry_with_a_chosen_direction_is_guarded_by_that_direction(self):
        text = ss.add(PICKED, "short")
        self.assertIn("if ((dir) == strategy.long ? desk_long_ok : desk_short_ok)", text)
        self.assertIn("else if strategy.position_size * ((dir) == strategy.long ? 1 : -1) < 0", text)

    def test_the_words_for_each_side(self):
        self.assertEqual(ss.describe("short"), "shorts only")
        self.assertEqual(ss.describe("trend", {"indicator": "adx", "timeframe": "4h", "length": 14}),
                         "with the trend (ADX / DMI 14 on the 4-hour chart)")


class SwitchTradeTests(unittest.TestCase):
    """On the desk's Python runtime, which every researched script must compile on (pine_runtime)."""

    @classmethod
    def setUpClass(cls):
        cls.chart = bars()
        cls.plain = trades(CROSS, cls.chart)

    def test_both_sides_trades_exactly_as_written(self):
        self.assertGreater(len(self.plain), 100)
        self.assertEqual(trades(ss.add(CROSS, "both"), self.chart), self.plain)

    def test_shorts_only_takes_the_shorts_and_a_long_signal_only_closes_them(self):
        shorts = trades(ss.add(CROSS, "short"), self.chart)
        self.assertTrue(shorts and all(size < 0 for _i, _o, size, _p in shorts))
        # What TradingView's allow_entry_in does: the long signal closes the short and opens nothing.
        self.assertEqual(shorts, trades(SHORTS_BY_HAND, self.chart))

    def test_longs_only_takes_the_longs(self):
        longs = trades(ss.add(CROSS, "long"), self.chart)
        self.assertTrue(longs and all(size > 0 for _i, _o, size, _p in longs))
        self.assertEqual(longs, trades(LONGS_BY_HAND, self.chart))

    def test_with_the_trend_takes_the_side_the_desk_reads(self):
        found = trend.series("TEST", "1h", "ema_slope", 20, hourly(self.chart))
        taken = trades(ss.add(CROSS, "trend", FAST_TREND), self.chart)
        sides = {"long" if size > 0 else "short" for _i, _o, size, _p in taken}
        self.assertEqual(sides, {"long", "short"})   # shorts while it fell, longs once it rose
        for entry_ms, _out, size, _pnl in taken:
            state = trend.state_at(found, entry_ms // 1000)
            with self.subTest(entry=entry_ms):
                self.assertTrue(trend.allowed(state, "long" if size > 0 else "short"))
        # The falling half is shorts only, the rising half longs only, once the trend has turned.
        middle = (START + COUNT // 2 * WIDTH) * 1000
        early = [size for entry_ms, _o, size, _p in taken if entry_ms < middle and entry_ms > (START + 3 * 86400) * 1000]
        late = [size for entry_ms, _o, size, _p in taken if entry_ms > middle + 2 * 86400 * 1000]
        self.assertTrue(early and all(size < 0 for size in early))
        self.assertTrue(late and all(size > 0 for size in late))


@unittest.skipUnless(shutil.which("node"), "PineTS needs Node")
class PineTSTests(unittest.TestCase):
    """On PineTS, the engine research and the blends run: the switch takes exactly the trades TradingView's own
    one-side rule takes (the trend blends' copies until now), and Both sides exactly the script's own."""

    @classmethod
    def setUpClass(cls):
        cls.chart = bars()
        cls.plain = cls.taken(CROSS)

    @classmethod
    def taken(cls, text):
        from futuresfund.pinets_engine import run_pinets

        return [(x["entry_time"], x["exit_time"], x["side"], round(float(x["pnl"]), 2))
                for x in run_pinets(text, cls.chart, "5m", "NQ")]

    def test_both_sides_is_the_script_as_written(self):
        self.assertEqual(self.taken(ss.add(CROSS, "both")), self.plain)

    def test_one_side_is_tradingviews_rule_and_the_scripts_own_trades_on_that_side(self):
        for side in ("long", "short"):
            with self.subTest(side=side):
                mine = self.taken(ss.add(CROSS, side))
                self.assertEqual(mine, self.taken(wb.on_side(CROSS, side)))
                self.assertEqual(mine, [t for t in self.plain if t[2] == side])


class WeeklySideCopyTests(unittest.TestCase):
    def _store(self, long_pnl, short_pnl):
        gold = micro("G", root="MGC")
        return gold, {gold["key"]: entry_of(sided(30, long_pnl, short_pnl))}

    def test_the_side_that_made_money_gets_its_own_copy_when_the_other_lost(self):
        gold, store = self._store(-20, 40)
        copies = wb.side_copies([gold], store)
        self.assertEqual(len(copies), 1)
        copy = copies[0]
        self.assertEqual(copy["side"], "short")
        self.assertEqual(copy["key"], wb.side_copy_key(gold["key"], "short"))
        self.assertEqual(copy["side_of"], gold["key"])
        self.assertIn("(shorts only)", copy["title"])

    def test_no_copy_when_both_sides_made_money_or_the_trades_have_no_side(self):
        gold, store = self._store(20, 40)
        self.assertEqual(wb.side_copies([gold], store), [])
        bare = {gold["key"]: entry_of([{k: v for k, v in t.items() if k != "side"} for t in sided(30, -20, 40)])}
        self.assertEqual(wb.side_copies([gold], bare), [])

    def test_a_side_copy_is_measured_and_handed_out_on_its_side(self):
        gold, store = self._store(-20, 40)
        copy = wb.side_copies([gold], store)[0]
        with unittest.mock.patch.object(wb, "_script_for", return_value=CROSS):
            measured = wb.measure_text(copy)
            view = wb.script_view(copy)
            plain = wb.script_view(gold)
        self.assertEqual(ss.side_in(measured), "short")
        self.assertEqual(ss.side_in(view["pine"]), "short")
        self.assertIn("Trade side is Shorts only", view["pine"])
        self.assertFalse(ss.has(plain["pine"]))

    def test_a_script_the_switch_cannot_take_falls_back_to_tradingviews_rule(self):
        text, why = wb.with_side(ONE_LINE, "short")
        self.assertTrue(text.rstrip().endswith("strategy.risk.allow_entry_in(strategy.direction.short)"))
        self.assertIn("cannot take the side guard", why)
        with self.assertRaises(ss.SwitchError):
            wb.with_side(ONE_LINE, "trend")
        self.assertEqual(wb.with_side(CROSS, None), (CROSS, None))


class TrendBlendSwitchTests(unittest.TestCase):
    def test_with_the_trend_is_the_default(self):
        self.assertEqual(tb.clean_settings({})["sides"], "trend")
        self.assertEqual(tb.clean_settings({"sides": "current"})["sides"], "current")
        self.assertEqual(tb.clean_settings({"sides": "sideways"})["sides"], "trend")

    def test_which_run_each_strategy_needs(self):
        gold = micro("G", root="MGC")
        mine = {**micro("Mine", root="MNQ"), "as_written": True}
        self.assertEqual(tb.wanted_side(gold, "trend", {"MGC": "short"}, {}), "trend")
        self.assertEqual(tb.wanted_side(gold, "current", {"MGC": "short"}, {}), "short")
        self.assertIsNone(tb.wanted_side(gold, "current", {}, {}))
        # The owner's hand-set trend and the owner's own scripts take the side set.
        self.assertEqual(tb.wanted_side(gold, "trend", {}, {"MGC": "up"}), "long")
        self.assertIsNone(tb.wanted_side(gold, "trend", {}, {"MGC": "range"}))
        self.assertEqual(tb.wanted_side(mine, "trend", {"MNQ": "short"}, {}), "short")

    def test_a_trend_run_counts_only_for_its_trend_setting(self):
        entry = entry_of(sided(10, 50, 30))
        setting = {"indicator": "adx", "timeframe": "4h", "length": 14, "hold": 3}
        entry[tb.SIDE_RUN] = {"side": "trend", "setting": tb.setting_key(setting), "trades": [],
                              "through_epoch": entry["through_epoch"]}
        self.assertIsNotNone(tb.side_run(entry, "trend", setting=setting))
        self.assertIsNone(tb.side_run(entry, "trend", setting={**setting, "timeframe": "1h"}))
        self.assertIsNone(tb.side_run(entry, "short", setting=setting))

    def test_a_script_the_switch_refuses_trades_the_trends_side_now(self):
        gold = micro("G", root="MGC")
        entry = entry_of(sided(10, 50, 30))
        store = {gold["key"]: entry}
        calls = []

        def fake_rerun(row, frames, side, setting=None):
            calls.append(side)
            if side == "trend":
                return {"side": side, "refused": "1 of 1 strategy.entry calls cannot take the side guard."}
            return {"side": side, "trades": [], "through_epoch": entry["through_epoch"]}

        with unittest.mock.patch.object(tb, "trend_candidates", return_value=[gold]), \
                unittest.mock.patch.object(tb, "load_trades", side_effect=lambda: store), \
                unittest.mock.patch.object(wb, "_write"), \
                unittest.mock.patch.object(tb, "rerun", side_effect=fake_rerun), \
                unittest.mock.patch.object(tb, "settings", return_value=tb.clean_settings({})):
            tb.rerun_sides(threads=1, sides={"MGC": "short"})
            tb.rerun_sides(threads=1, sides={"MGC": "short"})
            tb.rerun_sides(threads=1, sides={"MGC": "short"})
        self.assertEqual(calls, ["trend", "short"])
        self.assertIn("cannot take the side guard", entry[tb.TREND_REFUSED])
        self.assertEqual(entry[tb.SIDE_RUN]["side"], "short")

    def test_the_trend_run_counts_its_trades_as_the_script_took_them(self):
        gold = micro("G", root="MGC")
        entry = entry_of(sided(70, 50, 30))
        hourly_bars = {"MGC": hours(80, falling, -3)}
        chosen = {"indicator": "ema_slope", "timeframe": "1h"}
        setting = {"indicator": "ema_slope", "timeframe": "1h", "length": trend.INDICATORS["ema_slope"]["length"],
                   "hold": trend.CONFIRM_BARS}
        # The script switched by itself: a few weeks of longs while it rose earlier, then shorts.
        entry[tb.SIDE_RUN] = {"side": "trend", "setting": tb.setting_key(setting), "trades": list(entry["trades"]),
                              "through_epoch": entry["through_epoch"]}
        with_trend = tb.compute({gold["key"]: entry}, [gold], LIMITS, chosen, hourly_bars)
        now_side = tb.compute({gold["key"]: entry}, [gold], LIMITS, {**chosen, "sides": "current"}, hourly_bars)
        top, old = with_trend["rows"][0], now_side["rows"][0]
        self.assertEqual(top["members"][0]["side_run"], "trend")
        self.assertEqual(top["members"][0]["copy_side"], "trend")
        self.assertGreater(top["sides"]["8"]["long"][1], 0)     # counted as the script took them
        self.assertEqual(old["sides"]["8"]["long"], [0.0, 0])    # the trend's side now, in every week
        self.assertEqual(old["members"][0]["copy_side"], "short")


if __name__ == "__main__":
    unittest.main()


class ResearchSideTests(unittest.TestCase):
    """The researchers decide the side from their backtests (owner, 2026-11-28)."""

    @staticmethod
    def engine(calls):
        def execute(params):
            calls.append(dict(params))
            side = params.get(ss.PARAM)
            bump = float(params.get("length", 10))
            longs, shorts, n_long, n_short = 500.0 + bump, -300.0, 10, 10
            if side == "long":
                shorts, n_short = 0.0, 0
            elif side == "short":
                longs, n_long = 0.0, 0
            elif side == "trend":
                longs, shorts = 400.0, 50.0
            return {"net_profit": longs + shorts, "max_drawdown": 100.0, "trades": n_long + n_short, "win_rate": 60.0,
                    "profit_factor": 2.0, "sides": {"long": [longs, n_long, 6], "short": [shorts, n_short, 4]}}
        return execute

    def test_the_winning_side_is_tried_and_kept_when_it_ranks_higher(self):
        from futuresfund import learn

        calls = []
        trials = learn._search({"length": 10}, self.engine(calls), 50000, 12, None, None, None, extras=False)
        sides = [row["params"].get(ss.PARAM) for row in trials]
        self.assertIn("long", sides)
        self.assertNotIn("short", sides)        # the losing side is never tried
        best = max(trials, key=learn._rank)
        self.assertEqual(best["params"].get(ss.PARAM), "long")
        # Once the longs-only run is the best, the later attempts keep the side on.
        after = sides[sides.index("long") + 1:]
        self.assertTrue(after and all(side == "long" for side in after))
        self.assertLessEqual(getattr(trials, "side_tries", 0), learn.SIDE_TRIES)

    def test_no_side_is_tried_when_both_sides_make_money(self):
        from futuresfund import learn

        def execute(params):
            return {"net_profit": 800.0, "max_drawdown": 100.0, "trades": 20, "win_rate": 60.0, "profit_factor": 2.0,
                    "sides": {"long": [500.0, 10, 6], "short": [300.0, 10, 6]}}

        trials = learn._search({"length": 10}, execute, 50000, 8, None, None, None, extras=False)
        self.assertFalse(any(row["params"].get(ss.PARAM) for row in trials))

    def test_the_side_plan_names_the_split_and_tries_the_trend_next(self):
        from futuresfund import learn

        trials = learn._Trials() if hasattr(learn, "_Trials") else type("T", (list,), {})()
        trials.append({"params": {"length": 10}, "trades": 20, "net_profit": 200.0, "max_drawdown": 100.0,
                       "sides": {"long": [-300.0, 10, 3], "short": [500.0, 10, 7]}})
        plan, reason = learn._side_plan(trials, set(), CROSS)
        self.assertEqual(plan[ss.PARAM], "short")
        self.assertIn("longs lost $300", reason)
        self.assertIn("shorts made $500", reason)
        plan, _reason = learn._side_plan(trials, {learn._key(plan)}, CROSS)
        self.assertEqual(plan[ss.PARAM], "trend")
        self.assertIsNotNone(ss.parse_trend(plan[ss.TREND_PARAM]))
        self.assertIsNone(learn._side_plan(trials, set(), CROSS))   # two side attempts in one search

    def test_a_chosen_side_is_in_every_copy_built_from_its_settings(self):
        from futuresfund.backtrader_engine import script_as_run
        from futuresfund.proving import _pine

        params = {ss.PARAM: "short"}
        self.assertEqual(ss.side_in(script_as_run(CROSS, params, "NQ")), "short")
        self.assertEqual(ss.side_in(_pine(CROSS, params, "NQ")), "short")
        trend = _pine(CROSS, {ss.PARAM: "trend", ss.TREND_PARAM: "supertrend/1D/10/2"}, "NQ")
        self.assertEqual(ss.side_in(trend), "trend")
        self.assertIn('desk_trend_tf = input.timeframe("D"', trend)
        self.assertFalse(ss.has(_pine(CROSS, {}, "NQ")))
        # A script the switch cannot take gets TradingView's own rule for a fixed side, and nothing for the trend.
        self.assertIn("allow_entry_in(strategy.direction.short)", ss.apply_param(ONE_LINE, params))
        self.assertEqual(ss.apply_param(ONE_LINE, {ss.PARAM: "trend"}), ONE_LINE)

    def test_a_resumed_stage_keeps_its_side(self):
        from futuresfund import learn
        from futuresfund.pine_report import pine_facts

        script = CROSS.replace("fast = ta.ema(close, 5)", 'fast_len = input.int(5, "Fast")\nfast = ta.ema(close, fast_len)')
        facts = pine_facts(script)
        settings = learn._resume_settings({"fast_len": 5}, {"fast_len": 7, ss.PARAM: "short"}, facts)
        self.assertEqual((settings["fast_len"], settings[ss.PARAM]), (7, "short"))

    def test_each_backtest_says_what_each_side_made(self):
        split = ss.side_split([{"side": "long", "pnl": 100.0, "exit_time": "x"}, {"side": "long", "pnl": -40.0, "exit_time": "x"},
                               {"side": "short", "pnl": 25.0, "exit_time": "x"}])
        self.assertEqual(split, {"long": [60.0, 2, 1], "short": [25.0, 1, 1]})


class TrendLastWeekTests(unittest.TestCase):
    def test_a_trend_blend_needs_five_trades_in_the_last_seven_days(self):
        self.assertEqual(tb.MIN_LAST_WEEK_TRADES, 5)
        gold = micro("G", root="MGC")
        entry = entry_of(sided(70, 50, 30))
        hourly_bars = {"MGC": hours(80, falling, -3)}
        chosen = {"indicator": "ema_slope", "timeframe": "1h", "sides": "current"}
        kept = tb.compute({gold["key"]: entry}, [gold], LIMITS, chosen, hourly_bars)
        self.assertTrue(kept["rows"])
        last = kept["rows"][0]["wins"]["1"][1]
        with unittest.mock.patch.object(tb, "MIN_LAST_WEEK_TRADES", last + 1):
            quiet = tb.compute({gold["key"]: entry}, [gold], LIMITS, chosen, hourly_bars)
        self.assertEqual(quiet["rows"], [])
        self.assertGreaterEqual(quiet["quiet_last_week"], 1)

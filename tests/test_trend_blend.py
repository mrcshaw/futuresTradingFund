"""Trend blends and the long vs short report (owner, 2026-11-19)."""

import math
import unittest
from datetime import datetime, timedelta
from unittest import mock

from futuresfund import trend
from futuresfund import trend_blend as tb
from futuresfund import weekly_blend as wb
from tests.test_weekly_blend import LIMITS, START, NotesHome


def hours(days, price, step):
    """Hourly bars from START's 6:00pm session open: price(i) closes the i-th hour, the market moving step an hour."""
    first = int(datetime(START.year, START.month, START.day, 18, tzinfo=trend.NEW_YORK).timestamp()) - 86400
    out = []
    for i in range(days * 24):
        close = price(i)
        out.append({"t": first + 3600 * i, "o": close - step, "h": close + abs(step) + 2, "l": close - abs(step) - 2, "c": close})
    return out


def falling(i):
    return 20000 - 3 * i + 10 * math.sin(i / 3)


def rising(i):
    return 18000 + 3 * i + 10 * math.sin(i / 3)


def flat(i):
    return 19000 + 40 * math.sin(i / 2)


def sided(days, long_pnl, short_pnl, first_day=None):
    """A long at 10:00 and a short at 13:00 every weekday."""
    out, day = [], first_day or START
    for _ in range(days):
        if day.weekday() < 5:
            for side, hour, pnl in (("long", "10", long_pnl), ("short", "13", short_pnl)):
                out.append({"in": f"{day} {hour}:00", "out": f"{day} {hour}:30", "side": side, "pnl": float(pnl),
                            "gross": float(pnl) + 2.0, "adverse": min(0.0, float(pnl)), "favorable": max(0.0, float(pnl))})
        day += timedelta(days=1)
    return out


def entry_of(trades):
    last = trades[-1]["out"]
    return {"trades": trades, "from": trades[0]["in"], "through": last, "through_epoch": trend.epoch_of(last)}


def micro(name, root="MNQ"):
    return wb._candidate(name, f"{name}.txt", root, "15m", {"stop_dollars": 100}, name, "", "", 1000, "test")


class TrendTests(unittest.TestCase):
    def test_each_indicator_reads_a_falling_market_as_down_and_a_rising_one_as_up(self):
        down, up = hours(60, falling, -3), hours(60, rising, 3)
        for indicator in trend.INDICATORS:
            for timeframe in trend.TIMEFRAMES:
                with self.subTest(indicator=indicator, timeframe=timeframe):
                    found = trend.series("TEST", timeframe, indicator, None, down)
                    if timeframe == "1D" and found["state"][-1] is None:
                        continue  # too few days to warm up a daily reading
                    self.assertEqual(trend.current(found)["state"], -1)
                    self.assertEqual(trend.current(trend.series("TEST", timeframe, indicator, None, up))["state"], 1)

    def test_a_flat_market_is_ranging_except_for_supertrend(self):
        found = trend.series("FLAT", "1h", "adx", None, hours(30, flat, 1))
        self.assertEqual(trend.current(found)["state"], 0)
        self.assertEqual(trend.current(found)["word"], "Ranging")

    def test_a_trade_is_judged_by_the_last_bar_closed_before_it(self):
        bars = hours(5, falling, -3)
        found = trend.series("CLOSED", "4h", "ema_slope", 5, bars)
        first_close = found["close_at"][0]
        self.assertIsNone(trend.state_at(found, first_close - 1))
        # A 4-hour bar opening at 6:00pm closes at 10:00pm: an entry at 9:59pm still reads the bar before.
        self.assertEqual(datetime.fromtimestamp(first_close, trend.NEW_YORK).hour, 22)

    def test_four_hour_and_daily_bars_start_at_the_six_pm_session_open(self):
        bars = trend.fold(hours(2, flat, 1), "4h")
        opens = [datetime.fromtimestamp(b["t"], trend.NEW_YORK).hour for b in bars[:6]]
        self.assertEqual(opens, [18, 22, 2, 6, 10, 14])
        self.assertEqual(len(trend.fold(hours(3, flat, 1), "1D")), 3)

    def test_with_the_trend_means_long_up_short_down_both_ranging(self):
        self.assertTrue(trend.allowed(1, "long"))
        self.assertFalse(trend.allowed(1, "short"))
        self.assertTrue(trend.allowed(-1, "short"))
        self.assertFalse(trend.allowed(-1, "long"))
        self.assertTrue(trend.allowed(0, "long") and trend.allowed(0, "short") and trend.allowed(None, "long"))

    def test_the_score_rewards_skipping_the_trades_against_the_trend(self):
        trades = sided(60, -40, 90)
        rows = trend.score({"MNQ": trades}, {"MNQ": hours(70, falling, -3)}, [("ema_slope", "1h", None), ("adx", "1h", None)])
        for row in rows:
            self.assertGreater(row["change"], 0)
            self.assertTrue(row["helps_both_halves"])
            self.assertLess(row["against_avg"], 0)
        self.assertEqual([row["rank"] for row in rows], [1, 2])


class LongShortTests(unittest.TestCase):
    def test_the_windows_split_longs_from_shorts(self):
        trades = sided(70, -40, 90)
        end = wb.session_day(trades[-1]["out"])
        found = tb.split(trades, end)
        self.assertEqual(found["2"]["short"][1], 10)
        self.assertEqual(found["2"]["short"][0], 900.0)
        self.assertEqual(found["2"]["long"][0], -400.0)
        self.assertGreater(found["year"]["short"][1], found["8"]["short"][1])
        self.assertEqual(tb.lately(found), "Shorts carry it")

    def test_a_blend_size_is_read_from_its_member_size(self):
        full = micro("F", root="NQ")
        self.assertEqual(tb._size_base(full, "3 MNQ"), ("micro", 3))
        self.assertEqual(tb._size_base(full, "2 NQ"), ("full", 2))
        self.assertEqual(tb._size_base(micro("M"), "4 MNQ"), ("own", 4))
        self.assertIsNone(tb._size_base(full, "garbage"))

    def test_the_trend_column(self):
        self.assertEqual(tb.blend_trend(["Short", "Short"]), "Short")
        self.assertEqual(tb.blend_trend(["Long"]), "Long")
        self.assertEqual(tb.blend_trend(["Short", "Both"]), "Mixed")
        self.assertEqual(tb.blend_trend(["Short", "Long"]), "Mixed")
        self.assertEqual(tb._type({"long", "short"}, -1), "Short")
        self.assertEqual(tb._type({"long", "short"}, 0), "Both")
        self.assertEqual(tb._type({"short"}, 0), "Short")

    def test_a_trade_across_a_feed_hole_is_found(self):
        holes = [(1000, 5000)]
        self.assertTrue(tb._spans_hole(900, 1200, holes))
        self.assertFalse(tb._spans_hole(5000, 6000, holes))
        self.assertFalse(tb._spans_hole(100, 900, holes))


class PatternTests(unittest.TestCase):
    def test_the_pace_must_rise_from_eight_weeks_to_four_to_two(self):
        self.assertTrue(tb.improving({8: 800.0, 4: 600.0, 2: 400.0}))
        self.assertFalse(tb.improving({8: 2000.0, 4: 600.0, 2: 200.0}))
        self.assertFalse(tb.improving({8: 800.0, 4: 600.0, 2: -10.0}))
        self.assertEqual(tb.weighted({8: 800.0, 4: 600.0, 2: 400.0}), 1800.0)

    def test_the_windows_end_on_the_newest_day(self):
        trades = sided(70, 0, 10)
        end = wb.session_day(trades[-1]["out"])
        found = tb.pattern(trades, end)
        self.assertEqual(found[2], 100.0)
        self.assertEqual(found[4], 200.0)
        self.assertEqual(found[8], 400.0)

    def test_the_trades_agree_with_the_trend(self):
        rising = {"short": {"8": 10.0, "4": 20.0, "2": 40.0}, "long": {"8": -5.0, "4": -6.0, "2": -9.0}}
        self.assertEqual(tb.confirms(-1, rising), "Shorts confirm it")
        self.assertEqual(tb.confirms(1, rising), "Longs do not confirm it yet")
        self.assertEqual(tb.confirms(0, rising), "Shorts are rising")


class SettingsTests(NotesHome):
    def test_unknown_settings_fall_back_and_are_saved(self):
        saved = tb.save_settings({"indicator": "magic", "timeframe": "4h", "length": "1",
                                  "overrides": {"MGC": "down", "MNQ": "auto", "NQ": "sideways", "x-y": "up"}})
        self.assertEqual(saved, {"indicator": "best", "timeframe": "4h", "length": None, "overrides": {"MGC": "down"},
                                 "sides": "trend"})
        self.assertEqual(tb.settings(), saved)

    def test_best_takes_the_top_score(self):
        scores = [{"indicator": "adx", "timeframe": "4h"}, {"indicator": "ema_slope", "timeframe": "1h"}]
        used = tb.resolve(tb.clean_settings({}), scores)
        self.assertEqual((used["indicator"], used["timeframe"], used["length"], used["auto"]), ("adx", "4h", 14, True))
        used = tb.resolve(tb.clean_settings({"indicator": "ema_slope", "length": 30}), scores)
        self.assertEqual((used["indicator"], used["timeframe"], used["length"]), ("ema_slope", "1h", 30))


class TrendBlendTests(NotesHome):
    def test_a_falling_market_gives_short_blends(self):
        nasdaq, gold = micro("N"), micro("G", root="MGC")
        store = {nasdaq["key"]: entry_of(sided(70, -40, 90)), gold["key"]: entry_of(sided(70, -30, 60))}
        hourly = {"MNQ": hours(80, falling, -3), "MGC": hours(80, falling, -3)}
        result = tb.compute(store, [nasdaq, gold], LIMITS, {"indicator": "ema_slope", "timeframe": "1h"}, hourly)
        self.assertEqual({m["root"]: m["state"] for m in result["markets"]}, {"MGC": -1, "MNQ": -1})
        self.assertTrue(result["rows"])
        top = result["rows"][0]
        self.assertEqual(top["trend"], "Short")
        self.assertEqual(len(top["members"]), 2)
        self.assertTrue(all(m["type"] == "Short" for m in top["members"]))
        self.assertEqual(top["sides"]["2"]["long"], [0.0, 0])
        self.assertGreater(top["sides"]["2"]["short"][0], 0)
        self.assertTrue(top["improving"])
        # Ten weekdays of a $90 and a $60 short in the last two weeks: $1,500 at one micro each. The blend fits a trail at
        # full size (NQ and GC), so both members trade full size, ten times that.
        self.assertEqual(top["micro2"], 1500.0)
        self.assertEqual(top["p2"], 15000.0)
        self.assertEqual({m["pick"] for m in top["members"]}, {"full"})
        self.assertEqual({m["size"] for m in top["members"]}, {"1 NQ", "1 GC"})
        self.assertEqual(result["markets"][0]["confirms"], "Shorts confirm it")
        self.assertEqual(result["used"]["label"], "EMA slope")
        self.assertEqual({row["lately"] for row in result["strategies"]}, {"Shorts carry it"})

    def test_a_down_trend_takes_no_longs_in_any_window(self):
        gold = micro("G", root="MGC")
        store = {gold["key"]: entry_of(sided(70, 50, 30))}
        result = tb.compute(store, [gold], LIMITS, {"indicator": "ema_slope", "timeframe": "1h"}, {"MGC": hours(80, falling, -3)})
        top = result["rows"][0]
        self.assertEqual(top["trend"], "Short")
        for weeks in ("8", "4", "2", "1"):
            self.assertEqual(top["sides"][weeks]["long"], [0.0, 0])
        shorts = sum(1 for t in store[gold["key"]]["trades"] if t["side"] == "short")
        self.assertTrue(0 < top["since_trades"] <= shorts)
        self.assertTrue(top["since"])
        self.assertEqual(top["since_win"], 100.0)
        self.assertEqual((top["win8"], top["win1"]), (100.0, 100.0))
        self.assertEqual(top["wins"]["1"], [5, 5])
        # Every short won, so no window has a drop from its high.
        self.assertEqual((top["dd8"], top["dd1"]), (0.0, 0.0))

    def test_each_member_shows_its_risk_and_worst_trade(self):
        gold = micro("G", root="MGC")
        store = {gold["key"]: entry_of(sided(70, 50, -20))}
        store[gold["key"]]["trades"][-1]["pnl"] = 80.0
        result = tb.compute(store, [gold], LIMITS, {"indicator": "ema_slope", "timeframe": "1h", "overrides": {"MGC": "up"}},
                            {"MGC": hours(80, rising, 3)})
        member = result["rows"][0]["members"][0]
        self.assertEqual(member["risk"], 100)          # its $100 dollar stop on its own micro chart
        self.assertEqual(member["full_risk"], 1000)    # ten micros
        self.assertEqual(member["worst_trade"], 0.0)   # longs only, and every long won
        self.assertEqual(member["win"], 100.0)
        check = result["rows"][0]["accounts"]
        self.assertTrue(check["50k"]["fits"])
        self.assertEqual(check["50k"]["trail"], 2000.0)

    def test_silver_is_traded_on_sil_a_fifth_of_si(self):
        silver = micro("S", root="SI")
        trades = [{"in": "2026-01-05 10:00", "out": "2026-01-05 11:00", "side": "short", "pnl": 989.0, "gross": 1000.0,
                   "adverse": -500.0, "favorable": 1200.0}]
        unit = tb.unit_trades(silver, {"trades": trades}, 1.0)
        self.assertEqual(unit[0]["gross"], 200.0)
        self.assertEqual(unit[0]["pnl"], 198.0)
        self.assertEqual(tb._unit_text(silver), "1 SIL")
        self.assertEqual(tb._full_size(silver, {"trades": trades}, unit, 1.0), trades)
        self.assertEqual(tb.micro_of("CL"), ("MCL", 0.1))

    def test_blends_that_would_breach_every_trail_are_dropped(self):
        gold = micro("G", root="MGC")
        big = sided(70, 0, 30)
        for t in big:
            if t["side"] == "short":
                t["adverse"] = -4000.0
        store = {gold["key"]: entry_of(big)}
        result = tb.compute(store, [gold], LIMITS, {"indicator": "ema_slope", "timeframe": "1h"}, {"MGC": hours(80, falling, -3)})
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["dropped_for_trail"], 1)

    def test_a_member_steps_down_to_its_micro_when_full_size_would_breach(self):
        gold = micro("G", root="MGC")
        big = sided(70, 0, 30)
        for t in big:
            if t["side"] == "short":
                t["adverse"] = -300.0   # -$3,000 at full size, past the 50k trail but not on the micro
        store = {gold["key"]: entry_of(big)}
        result = tb.compute(store, [gold], LIMITS, {"indicator": "ema_slope", "timeframe": "1h"}, {"MGC": hours(80, falling, -3)})
        top = result["rows"][0]
        self.assertTrue(top["accounts"]["100k"]["fits"])
        self.assertEqual(top["members"][0]["pick"], "full")
        big_more = sided(70, 0, 30)
        for t in big_more:
            if t["side"] == "short":
                t["adverse"] = -380.0   # -$3,800 at full size: past both trails, so the micro
        store = {gold["key"]: entry_of(big_more)}
        result = tb.compute(store, [gold], LIMITS, {"indicator": "ema_slope", "timeframe": "1h"}, {"MGC": hours(80, falling, -3)})
        self.assertEqual(result["rows"][0]["members"][0]["pick"], "micro")
        self.assertEqual(result["rows"][0]["members"][0]["size"], "1 MGC")

    def test_a_blend_with_no_trade_in_the_last_week_is_left_out(self):
        gold = micro("G", root="MGC")
        trades = sided(60, 0, 30)
        store = {gold["key"]: entry_of(trades)}
        other = micro("N")
        store[other["key"]] = entry_of(sided(70, 0, 30))
        # Gold's chart is current; its strategy just has not traded for the last ten days.
        store[gold["key"]]["through_epoch"] = store[other["key"]]["through_epoch"]
        result = tb.compute(store, [gold, other], LIMITS, {"indicator": "ema_slope", "timeframe": "1h"},
                            {"MGC": hours(80, falling, -3), "MNQ": hours(80, falling, -3)})
        self.assertTrue(all(any(m["root"] == "MNQ" for m in row["members"]) for row in result["rows"]))
        self.assertGreater(result["quiet_last_week"], 0)

    def test_a_blend_that_would_breach_is_marked(self):
        found = tb.account_check(1800.0, -400.0, -300.0)
        self.assertFalse(found["50k"]["fits"])
        self.assertTrue(found["100k"]["fits"])
        self.assertEqual(found["50k"]["used"], 2100.0)

    def test_each_window_has_its_own_drawdown(self):
        trades = sided(70, 0, 10)
        trades[-1] = {**trades[-1], "pnl": -35.0}
        end = wb.session_day(trades[-1]["out"])
        found = tb.drawdowns([t for t in trades if t["side"] == "short"], end)
        self.assertEqual(found[1], 35.0)
        self.assertEqual(found[8], 35.0)

    def test_the_owner_can_set_gold_down_by_hand(self):
        gold = micro("G", root="MGC")
        store = {gold["key"]: entry_of(sided(70, 50, 30))}
        hourly = {"MGC": hours(80, rising, 3)}
        auto = tb.compute(store, [gold], LIMITS, {"indicator": "ema_slope", "timeframe": "1h"}, hourly)
        self.assertEqual(auto["rows"][0]["trend"], "Long")
        manual = tb.compute(store, [gold], LIMITS, {"indicator": "ema_slope", "timeframe": "1h", "overrides": {"MGC": "down"}}, hourly)
        self.assertEqual(manual["markets"][0]["override"], "down")
        self.assertEqual(manual["markets"][0]["in_use"], -1)
        top = manual["rows"][0]
        self.assertEqual(top["trend"], "Short")
        self.assertIn("set by hand", top["members"][0]["trend"])
        self.assertEqual(top["sides"]["8"]["long"], [0.0, 0])

    def test_a_chart_whose_data_stopped_is_left_out(self):
        nasdaq, gold = micro("N"), micro("G", root="MGC")
        late = sided(70, -40, 90)
        early = sided(50, -30, 60)
        store = {nasdaq["key"]: entry_of(late), gold["key"]: entry_of(early)}
        hourly = {"MNQ": hours(80, falling, -3), "MGC": hours(80, falling, -3)}
        result = tb.compute(store, [nasdaq, gold], LIMITS, {"indicator": "ema_slope", "timeframe": "1h"}, hourly)
        self.assertEqual(result["left_out"], ["MGC"])
        self.assertTrue(all(m["root"] == "MNQ" for row in result["rows"] for m in row["members"]))

    def test_the_view_carries_the_choices_and_settings(self):
        found = tb.view()
        self.assertIn("adx", found["choices"]["indicators"])
        self.assertEqual(found["saved_settings"]["indicator"], "best")


class WiringTests(unittest.TestCase):
    def test_the_pages_and_the_routes_exist(self):
        from pathlib import Path

        from futuresfund import server

        static = Path(server.__file__).resolve().parent / "static"
        html = (static / "index.html").read_text(encoding="utf-8")
        app = (static / "app.js").read_text(encoding="utf-8")
        for name in ('id="sides"', 'id="sides-table"', 'id="trends"', 'id="trends-table"', 'id="trends-markets"', 'id="trends-scores"'):
            self.assertIn(name, html)
        self.assertIn('{ name: "Trend blends", id: "trends"', app)
        self.assertIn('{ name: "Long vs short", id: "sides"', app)
        paths = {route.path for route in server.app.routes}
        self.assertTrue({"/api/trend-blends", "/api/trend-blends/settings", "/api/trend-blends/refresh"} <= paths)


class RosterTests(unittest.TestCase):
    def test_the_trend_researcher_is_on_the_roster(self):
        from futuresfund.roster import ROSTER

        self.assertIn("Trend researcher", {agent["name"] for agent in ROSTER})


class SilverTests(unittest.TestCase):
    def test_the_si_chart_takes_the_sil_alert_candles(self):
        from futuresfund import research_bars

        rows = {"SIL": [{"timeframe": "1m", "epoch": 60000, "o": 1, "h": 2, "l": 0.5, "c": 1.5, "v": 3}],
                "SI": [{"timeframe": "1m", "epoch": 120000, "o": 4, "h": 4, "l": 4, "c": 4, "v": 1}]}
        with mock.patch("futuresfund.chart_feed.archived_bars", lambda name: []), \
                mock.patch("futuresfund.chart_feed.live_bars", lambda name: rows.get(name, [])):
            self.assertEqual(research_bars._live("SI"), {60: (1.0, 2.0, 0.5, 1.5, 3.0), 120: (4.0, 4.0, 4.0, 4.0, 1.0)})
            self.assertEqual(research_bars._live("GC"), {})

if __name__ == "__main__":
    unittest.main()

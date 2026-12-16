"""Weekly blends: profitable backtested strategies run together, kept when every week made money (owner, 2026-11-16)."""

import json
import tempfile
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from futuresfund import learn
from futuresfund import weekly_blend as wb

START = date(2025, 11, 17)  # a Monday
LIMITS = {"micro_commission": 1.0}


def trade(day, pnl, adverse=None, favorable=None, hour="10:00"):
    return {"in": f"{day} {hour}", "out": f"{day} 11:00", "pnl": float(pnl), "gross": float(pnl) + 11.0,
            "adverse": float(min(0.0, pnl) if adverse is None else adverse),
            "favorable": float(max(0.0, pnl) if favorable is None else favorable)}


def weekly(weeks, pattern):
    """Three trades a week, Monday to Wednesday; pattern(week, k) gives each profit for one contract."""
    out = []
    for w in range(weeks):
        for k in range(3):
            out.append(trade(START + timedelta(weeks=w, days=k), pattern(w, k)))
    return out


def candidate(name, root, timeframe="15m"):
    return wb._candidate(name, f"{name}.txt", root, timeframe, {"length": 10, "stop_dollars": 400}, name, "", "", 1000, "test")


def entry(trades, weeks=40):
    return {"trades": trades, "count": len(trades), "from": f"{START} 00:00", "through": f"{START + timedelta(weeks=weeks) - timedelta(days=1)} 16:00"}


class NotesHome(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        patcher = mock.patch.object(learn, "NOTES", self.home)
        patcher.start()
        self.addCleanup(patcher.stop)


class TimeTests(unittest.TestCase):
    def test_the_session_day_starts_at_six_in_the_evening(self):
        self.assertEqual(wb.session_day("2026-11-15 18:30"), date(2026, 11, 16))
        self.assertEqual(wb.session_day("2026-11-16 17:59"), date(2026, 11, 16))
        # Sunday evening's trades belong to Monday's week.
        self.assertEqual(wb.week_of(wb.session_day("2026-11-15 19:00")), date(2026, 11, 16))


class SizeTests(unittest.TestCase):
    def test_a_full_size_trade_on_its_micro(self):
        one = wb.as_micro([{"in": "a", "out": "b", "pnl": 489.0, "gross": 500.0, "adverse": -205.5, "favorable": 594.5}], fee=1.0)[0]
        self.assertAlmostEqual(one["gross"], 50.0)
        self.assertAlmostEqual(one["pnl"], 48.0)        # a tenth of the move less $1 a side
        self.assertAlmostEqual(one["adverse"], -21.0)   # (-205.5 + 5.5) / 10 - 1
        self.assertAlmostEqual(one["favorable"], 59.0)  # (594.5 + 5.5) / 10 - 1

    def test_every_instrument_steps_from_micros_to_full_size(self):
        with mock.patch.object(wb, "max_contracts", lambda account: 4 if account == "50k" else 6):
            gold = wb.rungs(candidate("G", "GC"), "50k")
            self.assertEqual([r[0] for r in gold[:2]], ["1 MGC", "2 MGC"])
            self.assertEqual([r[0] for r in gold[9:]], ["1 GC", "2 GC", "3 GC", "4 GC"])
            self.assertEqual(gold[8][3], 0.9)
            micro = wb.rungs(candidate("M", "MNQ"), "100k")
            self.assertEqual(len(micro), 60)
            self.assertEqual(micro[-1][0], "60 MNQ")


class BlendTests(unittest.TestCase):
    def test_weeks_profit_drawdown_and_the_worst_day(self):
        trades = [trade(START, 300, adverse=-100), trade(START + timedelta(days=1), -200, adverse=-250), trade(START + timedelta(days=7), 150)]
        blend = wb.Blend([candidate("A", "MNQ")], [{"own": trades}])
        found = blend.measure(blend.vector([("own", 2)]))
        self.assertEqual(found["weeks"], 2)
        self.assertTrue(found["every_week"])          # +200 and +300
        self.assertAlmostEqual(found["profit"], 500.0)
        self.assertAlmostEqual(found["worst_day"], -500.0)
        self.assertAlmostEqual(found["drawdown"], 500.0)  # from the +600 peak to the -250 open loss at two contracts

    def test_the_50k_trail_counts_open_profit_and_the_100k_trail_moves_at_the_close(self):
        trades = [trade(START, 2800, favorable=2800), trade(START + timedelta(days=1), -2300)]
        blend = wb.Blend([candidate("A", "MNQ")], [{"own": trades}])
        vec = blend.vector([("own", 1)])
        fifty = blend.breaches(vec, "50k")
        hundred = blend.breaches(vec, "100k")
        # 50k: the floor rose to +$600 (it stops there), and +$2,800 less $2,300 is +$500. A start on the second day breaches too.
        self.assertEqual((fifty["starts"], fifty["breaches"]), (2, 2))
        # 100k: the floor after the first close is -$700; +$500 never reaches it.
        self.assertEqual(hundred["breaches"], 0)

    def test_the_100k_target_is_counted_in_session_days(self):
        trades = [trade(START + timedelta(days=d), 2000) for d in range(4)]
        blend = wb.Blend([candidate("A", "MNQ")], [{"own": trades}])
        found = blend.breaches(blend.vector([("own", 1)]), "100k")
        self.assertEqual(found["to_target"][0], 2)  # +$6,000 on the third day from the first start

    def test_sizing_stops_at_the_account_limits(self):
        gold = weekly(30, lambda w, k: 600 if k == 0 else -150)
        nasdaq = weekly(30, lambda w, k: 40 if k else -10)
        members = [candidate("G", "GC"), candidate("N", "MNQ")]
        member_bases = [wb.bases(members[0], gold, 1.0), wb.bases(members[1], nasdaq, 1.0)]
        blend = wb.Blend(members, member_bases)
        with mock.patch.object(wb, "max_contracts", lambda account: 4):
            ladders = [wb.rungs(m, "50k") for m in members]
            sized = wb.size_blend(blend, ladders, "50k")
        self.assertIsNotNone(sized)
        found = sized["found"]
        self.assertTrue(found["every_week"])
        self.assertLessEqual(found["drawdown"], wb.ACCOUNTS["50k"]["drawdown"])
        self.assertIsNone(wb.ACCOUNTS["50k"]["worst_day"])   # removed by the owner, 2026-11-28
        used = sum(ladders[i][sized["steps"][i]][3] for i in range(2))
        self.assertLessEqual(used, 4)
        self.assertGreater(sum(sized["steps"]), 0)  # it grew past one micro each
        self.assertEqual(sized["checked"]["breaches"], 0)


class SearchTests(NotesHome):
    def setUp(self):
        super().setUp()
        # The made-up strategies here make far less than the owner's $3,000 a week; FloorTests checks that floor.
        patch = mock.patch.object(wb, "MIN_PER_WEEK", 0.0)
        patch.start()
        self.addCleanup(patch.stop)
        # These check the blend search on many weeks; RecentWeeksTests checks the 4-week window the desk uses.
        for name, value in (("WINDOW_WEEKS", 0), ("MIN_WEEKS", 26)):
            held = mock.patch.object(wb, name, value)
            held.start()
            self.addCleanup(held.stop)

    def _pool(self):
        specs = {
            "A": ("GC", lambda w, k: 900 if k == 0 else -150),        # +$600 a week on GC
            "B": ("NQ", lambda w, k: (-400 if w % 2 else 600) if k == 0 else 0),  # alternates
            "C": ("YM", lambda w, k: -30),                             # loses every week
            "D": ("MGC", lambda w, k: 20 if k == 0 else 0),            # gold again: never in a blend with A
        }
        pool, store = [], {}
        for name, (root, pattern) in specs.items():
            row = candidate(name, root)
            pool.append(row)
            store[row["key"]] = entry(weekly(40, pattern))
        return pool, store

    def test_one_member_goes_for_big_wins_and_the_others_are_steady(self):
        steady = {"average_win": 100.0, "average_loss": -90.0}
        big = {"average_win": 900.0, "average_loss": -150.0}
        self.assertEqual(wb.roles([steady, big, steady]), ["steady", "big wins", "steady"])
        self.assertEqual(wb.roles([steady, None]), ["", ""])
        self.assertEqual(wb.roles([big]), [""])

class CandidateTests(NotesHome):
    def test_research_notes_give_their_profitable_year_results(self):
        notes = {
            "file": "S.txt", "title": "S",
            "instruments": {
                "ES": {"charts": {
                    "15m": {"stages": {"365": {"used": 300}}, "best": {"net_profit": 5000, "days": 250, "params": {"a": 1}, "contract": "ES1!", "source_sha": "abc"}},
                    "5m": {"stages": {"7": {}}, "best": {"net_profit": 900, "days": 5, "params": {"a": 2}}},          # a 7-day stage only
                    "1h": {"stages": {"365": {}}, "best": {"net_profit": -50, "days": 250, "params": {"a": 3}}},       # lost money
                }},
            },
        }
        (self.home / "S.json").write_text(json.dumps(notes), encoding="utf-8")
        (self.home / "list.json").write_text("[]", encoding="utf-8")
        found = wb.note_candidates(self.home, "Research notes")
        self.assertEqual([(row["root"], row["timeframe"]) for row in found], [("ES", "15m")])
        self.assertEqual(found[0]["source_sha"], "abc")
        self.assertEqual(found[0]["market"], "S&P 500")


class FloorTests(NotesHome):
    _pool = SearchTests._pool

class DrawdownSettingTests(unittest.TestCase):
    """The owner sets each account's drawdown on the Weekly blends page (2026-11-28)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        from futuresfund import book

        patch = mock.patch.object(book, "BOOK_PATH", Path(folder.name) / "futures_fund.json")
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(wb.apply_settings)   # back to the built-in drawdowns once the file is gone
        wb._SETTINGS_CACHE.clear()

    def test_a_saved_drawdown_is_used_by_the_next_run(self):
        self.assertEqual(wb.blend_settings()["drawdown"], {"100k": 2000.0, "50k": 2000.0})
        saved = wb.save_settings({"100k": 4500})
        self.assertEqual(saved["drawdown"], {"100k": 4500.0, "50k": 2000.0})
        self.assertEqual(wb.ACCOUNTS["100k"]["drawdown"], 4500.0)
        self.assertEqual(json.loads(wb.settings_path().read_text(encoding="utf-8"))["drawdown"]["100k"], 4500.0)
        wb.ACCOUNTS["100k"]["drawdown"] = 2000.0
        wb.apply_settings()                  # what compute does first
        self.assertEqual(wb.ACCOUNTS["100k"]["drawdown"], 4500.0)
        self.assertEqual(wb.view()["settings"]["drawdown"]["100k"], 4500.0)

    def test_a_wrong_drawdown_is_refused(self):
        for bad in ({"100k": 5}, {"100k": "lots"}, {"200k": 3000}):
            with self.assertRaises(ValueError):
                wb.save_settings(bad)
        self.assertEqual(wb.blend_settings()["drawdown"]["100k"], 2000.0)


class WiringTests(unittest.TestCase):
    def test_the_5pm_email_carries_the_blends_and_the_8am_does_not(self):
        from futuresfund import mailer

        bodies = []

        def send(body, subject="Futures desk report"):
            bodies.append(body)
            return {"sent": False, "reason": "not sent in a test"}

        with mock.patch.object(mailer, "write_report", lambda facts: "Report."), \
                mock.patch.object(mailer, "send_report", send), \
                mock.patch("futuresfund.live_report.section", lambda: "LIVE ACCOUNTS"), \
                mock.patch("futuresfund.weekly_blend.lines", lambda: ["Weekly blends: test line."]), \
                mock.patch("futuresfund.eval_blend.lines", lambda: ["Evaluation blends: test line."]), \
                mock.patch("futuresfund.book.load", lambda: {}), \
                mock.patch("futuresfund.lab.load_report", lambda: {}):
            mailer.deliver_report("5:00pm")
            mailer.deliver_report("8:00am")
        self.assertTrue(bodies[0].endswith("WEEKLY BLENDS\nWeekly blends: test line.\n\nEVALUATION BLENDS\nEvaluation blends: test line."), bodies[0][-200:])
        self.assertNotIn("WEEKLY BLENDS", bodies[1])
        self.assertNotIn("EVALUATION BLENDS", bodies[1])

    def test_any_strategy_in_the_blend_tables_opens_its_script(self):
        from futuresfund import server

        pine = '//@version=5\nstrategy("A")\nlength = input.int(10, "Length")\n'
        cand = candidate("A", "MNQ")
        with mock.patch.object(wb, "_script_for", lambda c: pine), \
                mock.patch.object(wb, "candidates", lambda *_a, **_k: [cand]):
            shown = wb.script_for_key(cand["key"])
            self.assertIsNone(wb.script_for_key("missing"))
        self.assertTrue(shown["pine"].startswith("// Desk export"))
        self.assertIn('strategy("A"', shown["pine"])
        # How to check it on TradingView (owner, 2026-12-07: a 5m copy on a 15m chart with Last 7 days showed no trades).
        self.assertIn(f"// TradingView check: MNQ1! on the {cand['timeframe']} chart only, Last 7 days", shown["pine"])
        self.assertIn("Last 7 days: the desk measures last week the same way", shown["pine"])
        self.assertIn("the way TradingView's Last 7 days range shows it", shown["note"])
        static = Path(server.__file__).resolve().parent / "static"
        app = (static / "app.js").read_text(encoding="utf-8")
        self.assertIn('data-blend-script="${escapeHtml(member.key)}"', app)
        self.assertIn('data-blend-script="${escapeHtml(row.key)}"', app)
        self.assertNotIn("/static/blend-scripts/", app)
        self.assertIn("/api/weekly-blends/script", {route.path for route in server.app.routes})

    def test_the_page_and_the_routes_exist(self):
        from futuresfund import server

        static = Path(server.__file__).resolve().parent / "static"
        html = (static / "index.html").read_text(encoding="utf-8")
        app = (static / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="blends"', html)
        self.assertIn('id="blends-table"', html)
        self.assertIn('{ name: "Weekly blends", id: "blends"', app)
        self.assertIn('"chart", "live", "blends", "singles", "streaks", "news", "evals", "sides", "trends", "notifications"]', app)
        self.assertIn('id="streaks-table"', html)                  # the Win streaks tab (owner, 2026-12-06)
        self.assertIn('{ name: "Win streaks", id: "streaks"', app)
        self.assertIn("/api/weekly-blends", app)
        paths = {route.path for route in server.app.routes}
        self.assertTrue({"/api/weekly-blends", "/api/weekly-blends/refresh", "/api/weekly-blends/delete"} <= paths)


if __name__ == "__main__":
    unittest.main()


class NotInBlendsTest(unittest.TestCase):
    def test_aio_toolkit_is_kept_out(self):
        from unittest import mock
        from futuresfund import weekly_blend as wb

        rows = [{"title": "AIO Toolkit", "file": "AIO_Toolkit.pine", "contract": "NQ", "timeframe": "5m", "net_profit": 10},
                {"title": "Other", "file": "Other.pine", "contract": "NQ", "timeframe": "5m", "net_profit": 10}]
        with mock.patch("futuresfund.library._rows", return_value=rows), \
             mock.patch("futuresfund.library._untested_rows", return_value=[]), \
             mock.patch.object(wb, "note_candidates", return_value=[]),              mock.patch.object(wb, "owner_candidates", return_value=[]):
            titles = [row["title"] for row in wb.candidates()]
        self.assertEqual(titles, ["Other"])


class LookbackLimitTest(unittest.TestCase):
    def test_lookbacks_past_tradingview_are_capped_and_kept_out(self):
        from unittest import mock
        from futuresfund import weekly_blend as wb
        from futuresfund.research_rules import hold_reward, over_lookback

        capped = hold_reward({"length": 15228, "atrPeriod": 62100, "stop_dollars": 500, "tp_dollars": 1000, "cooldown_bars": 100})
        self.assertEqual((capped["length"], capped["atrPeriod"], capped["cooldown_bars"]), (5000, 5000, 100))
        self.assertEqual(capped["stop_dollars"], 500)
        self.assertEqual(over_lookback({"length": 15228, "tp_dollars": 9000}), {"length": 15228})
        rows = [{"title": "Long SMA", "file": "a.pine", "contract": "MBT", "timeframe": "15m", "net_profit": 10, "params": {"length": 15228}},
                {"title": "Short SMA", "file": "b.pine", "contract": "MBT", "timeframe": "15m", "net_profit": 10, "params": {"length": 200}}]
        with mock.patch("futuresfund.library._rows", return_value=rows), \
             mock.patch("futuresfund.library._untested_rows", return_value=[]), \
             mock.patch.object(wb, "note_candidates", return_value=[]),              mock.patch.object(wb, "owner_candidates", return_value=[]):
            self.assertEqual([row["title"] for row in wb.candidates()], ["Short SMA"])


class KeepUpTest(unittest.TestCase):
    """Owner, 2026-12-02: the blends and the weekly strategies keep improving with new backtests and price data."""

    def test_research_notes_behind_the_newest_bars_are_rerun_and_the_library_is_left_to_the_trend_researcher(self):
        def cand(name, source):
            return wb._candidate(name, f"{name}.txt", "MGC", "5m", {}, name, "", "", 1000, source)

        old = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 2 * 86400))
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        note, fresh, library, new, failed = (cand("N", "Research notes"), cand("F", "Research notes"),
                                             cand("L", "One-year list"), cand("W", "Research notes"), cand("X", "Research notes"))
        trades = [{"in": "2026-11-02 10:00", "out": "2026-11-02 11:00", "pnl": 10.0}]
        known = {note["key"]: {"at": old, "trades": trades, "through": "2026-11-03 16:00"},
                 fresh["key"]: {"at": now, "trades": trades, "through": "2026-11-03 16:00"},
                 library["key"]: {"at": old, "trades": trades, "through": "2026-11-03 16:00"},
                 failed["key"]: {"at": now, "error": "no trades"}}
        with mock.patch("futuresfund.trend_blend._latest", return_value=int(time.time())):
            todo = wb.todo_rows([note, fresh, library, new, failed], known)
        # Behind and a day old: rerun. Measured today, in the library, or failed today: left alone. Never measured: measured.
        self.assertEqual([row["key"] for row in todo], [note["key"], new["key"]])


class FreshDistinctCapTest(unittest.TestCase):
    def test_newer_trend_rerun_wins_and_duplicates_and_caps(self):
        from unittest import mock
        from futuresfund import weekly_blend as wb

        old = {"through": "2026-10-30 16:00", "trades": [{"in": "a", "out": "b", "pnl": 1}]}
        new = {"through": "2026-11-17 16:00", "trades": [{"in": "a", "out": "c", "pnl": 2}]}
        with mock.patch.object(wb, "load_trades", return_value={"k": old, "j": new}), \
             mock.patch("futuresfund.trend_blend.load_trades", return_value={"k": new, "j": old, "e": {"error": "x"}}):
            fresh = wb.fresh_trades()
        self.assertIs(fresh["k"], new)
        self.assertIs(fresh["j"], new)
        self.assertNotIn("e", fresh)

        rows = [{"key": "k", "root": "GC", "timeframe": "5m"}, {"key": "j", "root": "GC", "timeframe": "5m"},
                {"key": "x", "root": "GC", "timeframe": "5m"}]
        self.assertEqual([r["key"] for r in wb.distinct(rows, {"k": new, "j": new})], ["k", "x"])

        blends = [{"members": [{"key": "a"}, {"key": b}]} for b in "bcde"]
        self.assertEqual([r["members"][1]["key"] for r in wb.capped(blends, 2)], ["b", "c"])
        self.assertEqual(len(wb.capped(blends, 9, limit=3)), 3)


class RecentWeeksTests(unittest.TestCase):
    """Weekly blends read only the last 4 weeks (owner, 2026-11-28: "no weekly blend should be testing an entire year")."""

    def _entry(self, days, through="2026-11-27 15:00"):
        from datetime import date, timedelta

        end = date(2026, 11, 27)
        trades = [{"in": f"{end - timedelta(days=d)} 10:00", "out": f"{end - timedelta(days=d)} 10:30", "pnl": 100.0,
                   "gross": 102.0, "adverse": -20.0, "favorable": 120.0, "side": "short"} for d in days]
        return {"trades": trades, "from": "2025-11-27 18:00", "through": through}

    def test_only_the_last_four_weeks_are_kept(self):
        store = {"a": self._entry([1, 10, 27, 29, 60, 300])}
        recent = wb.recent_store(store)["a"]
        self.assertEqual([t["in"][:10] for t in recent["trades"]], ["2026-11-26", "2026-11-17", "2026-10-31"])
        self.assertTrue(recent["from"].startswith("2026-10-30"))

    def test_a_rerun_that_stopped_days_ago_is_left_out_with_the_reason(self):
        store = {"new": self._entry([1]), "old": self._entry([20], through="2026-11-10 15:00")}
        recent = wb.recent_store(store)
        self.assertIn("before the last 4 weeks", recent["old"]["error"])
        self.assertFalse(recent["new"].get("error"))

    def test_no_trades_in_the_window_says_so(self):
        store = {"new": self._entry([1]), "quiet": self._entry([200], through="2026-11-27 14:00")}
        self.assertIn("no trades in the last 4 weeks", wb.recent_store(store)["quiet"]["error"])

    def test_the_worst_day_counts_an_open_loss(self):
        trades = [{"out": "2026-11-26 10:30", "pnl": 50.0, "adverse": -900.0}, {"out": "2026-11-25 10:30", "pnl": -100.0, "adverse": -150.0}]
        self.assertEqual(wb._worst_day(trades), -900.0)


class LastWeekTests(unittest.TestCase):
    """Each blend and strategy shows what it made over the last week, and a blend needs a trade day in it (owner, 2026-11-28)."""

    def test_the_last_week_counts_only_the_last_seven_days_at_the_sizes(self):
        trades = [{"in": f"2026-11-{d:02d} 10:00", "out": f"2026-11-{d:02d} 10:30", "pnl": p, "adverse": -10.0, "favorable": 20.0}
                  for d, p in ((10, 100.0), (17, -40.0), (24, 50.0), (26, 80.0))]
        blend = wb.Blend([{"key": "a"}], [{"own": trades}], (date(2026, 10, 30), date(2026, 11, 27)))
        last = blend.last_week(blend.vector([("own", 2)]))
        self.assertEqual(last, {"profit": 260.0, "trades": 2, "won": 2, "days": 2})

    def test_no_trade_in_the_last_week_is_zero_days(self):
        trades = [{"in": "2026-11-10 10:00", "out": "2026-11-10 10:30", "pnl": 100.0, "adverse": -10.0, "favorable": 20.0}]
        blend = wb.Blend([{"key": "a"}], [{"own": trades}], (date(2026, 10, 30), date(2026, 11, 27)))
        self.assertEqual(blend.last_week(blend.vector([("own", 1)]))["days"], 0)


class LastWeekPurposeTests(unittest.TestCase):
    """The weekly blends' purpose (owner, 2026-11-29): a high win rate in the market as it is now, from strategies that
    made money on their year. Last week's win rate is the test; older weeks are gauges and never disqualify."""

    END = date(2026, 11, 27)

    def _trades(self, plan, side="short"):
        """plan: (days before the end, profit) for each trade."""
        return [{"in": f"{self.END - timedelta(days=d)} 10:00", "out": f"{self.END - timedelta(days=d)} 10:30", "pnl": float(p),
                 "gross": float(p) + 2.0, "adverse": min(0.0, float(p)) - 5.0, "favorable": max(0.0, float(p)) + 5.0, "side": side}
                for d, p in plan]

    def _entry(self, plan, side="short"):
        return {"trades": self._trades(plan, side), "from": "2025-11-27 18:00", "through": f"{self.END} 13:10"}

    def _cand(self, name, root):
        return wb._candidate(name, f"{name}.txt", root, "5m", {"stop_dollars": 100}, name, "", "", 1000, "One-year list")

    def test_the_version_that_won_the_most_last_week_is_picked(self):
        both = self._entry([(1, 500), (2, -400), (3, 500), (4, -400), (1, 500), (2, 500)])
        shorts = self._entry([(1, 500), (2, 500), (3, 500)])
        longs = self._entry([(1, -400), (2, 500), (3, -400)], side="long")
        side, week = wb.pick_version({"both": both, "short": shorts, "long": longs})
        self.assertEqual((side, week["win"], week["trades"]), ("short", 100.0, 3))
        # Too few trades, or a losing week, never wins; with nothing that qualifies it stays both sides.
        thin = self._entry([(1, 500)])
        self.assertEqual(wb.pick_version({"both": both, "short": thin})[0], "both")
        self.assertEqual(wb.pick_version({"both": self._entry([(1, -5)])})[0], "both")

    def test_runs_come_from_the_trend_researcher_when_they_are_current(self):
        gold = self._cand("G", "MGC")
        entry = self._entry([(1, 100)])
        trend_entry = {"trend_side": {"side": "trend", **self._entry([(1, 100)])},
                       "side_runs": {"short": self._entry([(1, 100)]), "long": {"error": "no bars"}}}
        self.assertEqual(sorted(wb.version_runs(gold, entry, trend_entry)), ["both", "short", "trend"])
        old = {"side_runs": {"short": {**self._entry([(1, 100)]), "through": "2026-11-10 13:10"}}}
        self.assertEqual(sorted(wb.version_runs(gold, entry, old)), ["both"])
        self.assertEqual(sorted(wb.version_runs({**gold, "as_written": True}, entry, trend_entry)), ["both"])

    def _desk(self):
        gold, oil = self._cand("G", "MGC"), self._cand("O", "MCL")
        # Gold: a bad week three weeks ago, then 100% last week. Oil: both sides 50% last week, shorts only 100%.
        store = {gold["key"]: self._entry([(20, -3000), (19, -3000), (1, 400), (2, 400), (3, 400)]),
                 oil["key"]: self._entry([(1, 300), (1, -200), (2, 300), (2, -200), (3, 300), (3, -200)])}
        trend_store = {oil["key"]: {"side_runs": {"short": self._entry([(1, 300), (2, 300), (3, 300)])}}}
        return gold, oil, store, trend_store

    def test_a_bad_week_three_weeks_ago_does_not_keep_a_strategy_out(self):
        gold, oil, store, trend_store = self._desk()
        with mock.patch.object(wb, "MIN_PER_WEEK", 0.0), mock.patch.object(wb, "deleted", return_value=[]):
            found = wb.compute(store, [gold, oil], LIMITS, trend_store)
        by_key = {row["key"]: row for row in found["strategies"]}
        self.assertTrue(by_key[gold["key"]]["in_week"])
        self.assertLess(by_key[gold["key"]]["profit"], 0)          # it lost over the 4 weeks, and that is only a gauge
        short_key = wb.side_copy_key(oil["key"], "short")
        self.assertEqual(by_key[short_key]["version"], "short")
        self.assertEqual(by_key[short_key]["versions"]["both"]["win"], 50.0)
        self.assertEqual(found["versions_picked"]["short"], 1)
        row = found["accounts"]["100k"][0]
        self.assertEqual(sorted(m["key"] for m in row["members"]), sorted([gold["key"], short_key]))
        self.assertEqual(row["last_week_win"], 100.0)
        self.assertEqual(row["trades4"], row["last_week_trades"] + 2)   # the gauge still shows the bad week
        self.assertLess(row["win4"], 100.0)
        self.assertGreater(row["at_risk"], 0)
        self.assertIn("(shorts only)", next(m["title"] for m in row["members"] if m["key"] == short_key))
        # The Win streaks tab (owner, 2026-12-06): wins in a row on the version shown, after gold's two losses.
        self.assertEqual(by_key[gold["key"]]["streak"]["wins"], 3)
        self.assertEqual(by_key[short_key]["streak"]["wins"], 3)
        self.assertEqual(by_key[short_key]["streak"]["days"], 3)
        self.assertTrue(by_key[gold["key"]]["through"])

    def test_under_the_win_line_or_under_3000_last_week_is_not_listed(self):
        gold, oil, store, trend_store = self._desk()
        with mock.patch.object(wb, "MIN_PER_WEEK", 0.0), mock.patch.object(wb, "deleted", return_value=[]):
            plain = wb.compute(store, [gold, oil], LIMITS, {})
        self.assertEqual(plain["in_week"], 1)                      # oil at 50% both sides is not in without its shorts run
        self.assertEqual(plain["accounts"]["100k"], [])
        with mock.patch.object(wb, "MIN_PER_WEEK", 10_000_000.0), mock.patch.object(wb, "deleted", return_value=[]):
            floored = wb.compute(store, [gold, oil], LIMITS, trend_store)
        self.assertEqual(floored["accounts"]["100k"], [])
        self.assertGreaterEqual(floored["summary"]["100k"]["below_per_week"], 1)

    def test_a_blend_holds_different_strategies_and_the_best_values_of_each(self):
        def cand(name, root, stop, timeframe="5m"):
            return wb._candidate(name, f"{name}.txt", root, timeframe, {"stop_dollars": stop}, f"{name}{stop}", "", "", 1000, "One-year list")
        weak, strong = cand("Breakout", "MGC", 100), cand("Breakout", "MGC", 200, "15m")
        oil, nasdaq = cand("Pivot", "MCL", 100), cand("Breakout", "MNQ", 100)
        measured = [(weak, self._entry([(1, 100), (2, -50)]), self._trades([(1, 100), (2, -50)])),
                    (strong, self._entry([(1, 100), (2, 100)]), self._trades([(1, 100), (2, 100)])),
                    (oil, self._entry([(1, 100)]), self._trades([(1, 100)])),
                    (nasdaq, self._entry([(1, 300)]), self._trades([(1, 300)]))]
        groups, _tried = wb.week_groups(measured, set())
        names = [[measured[i][0]["key"] for i in g] for g in groups]
        # Breakout on gold with other values is offered once, the higher one; Breakout never sits twice in a blend.
        self.assertEqual(sorted(map(sorted, names)), sorted([sorted([strong["key"], oil["key"]]), sorted([oil["key"], nasdaq["key"]])]))
        self.assertEqual(wb.strategy_name(wb.as_version(oil, "short")), "pivot")

    def test_blends_rank_by_last_weeks_win_rate_then_profit(self):
        rows = [{"last_week_win": 90.0, "last_week": 9000.0}, {"last_week_win": 100.0, "last_week": 4000.0},
                {"last_week_win": 100.0, "last_week": 5000.0}]
        self.assertEqual([r["last_week"] for r in sorted(rows, key=wb._rank)], [5000.0, 4000.0, 9000.0])

    def test_a_versions_key_opens_its_script_with_the_side_set(self):
        gold = self._cand("G", "MGC")
        script = ("//@version=5\nstrategy(\"G\", overlay=true)\nif close > open\n    strategy.entry(\"L\", strategy.long)\n"
                  "if close < open\n    strategy.entry(\"S\", strategy.short)\n")
        wb.remember([gold])
        with mock.patch.object(wb, "_script_for", return_value=script):
            view = wb.script_for_key(wb.side_copy_key(gold["key"], "short"))
        self.assertIn('desk_side = input.string("Shorts only"', view["pine"])


class WeeklyStrategiesTabTests(unittest.TestCase):
    """The Weekly strategies tab (owner, 2026-11-30): one strategy at a time, by instrument, and no report column."""

    def test_the_tab_is_wired_and_the_report_column_is_gone(self):
        root = Path(__file__).resolve().parents[1] / "futuresfund" / "static"
        html = (root / "index.html").read_text(encoding="utf-8")
        app = (root / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="singles"', html)
        self.assertIn('id="singles-market"', html)
        self.assertNotIn("Latest report", html)
        self.assertIn('{ name: "Weekly strategies", id: "singles"', app)
        self.assertIn("function renderSingles()", app)
        # Sortable like every other table (owner, 2026-11-30): each column but none hidden from the click.
        head = html[html.index('<table id="singles-table">'):html.index("</thead>", html.index('<table id="singles-table">'))]
        self.assertEqual(head.count("<th>") + head.count("<th "), head.count("<th data-sort="))
        self.assertIn('markSorted("#singles-table", singlesState.sort)', app)

    def test_a_strategy_in_for_the_week_is_sized_alone_on_each_account(self):
        case = LastWeekPurposeTests()
        gold, oil, store, trend_store = case._desk()
        with mock.patch.object(wb, "MIN_PER_WEEK", 0.0), mock.patch.object(wb, "deleted", return_value=[]):
            found = wb.compute(store, [gold, oil], LIMITS, trend_store)
        row = next(r for r in found["strategies"] if r["key"] == gold["key"])
        self.assertEqual(row["market"], gold["market"])
        self.assertEqual(row["chart_week"], 1200.0)                 # one contract of its own chart
        self.assertEqual(sorted(row["accounts"]), ["100k", "50k"])
        self.assertGreater(row["accounts"]["50k"]["last_week"], 0)
        self.assertGreater(row["accounts"]["50k"]["at_risk"], 0)


class OffDeskTest(unittest.TestCase):
    def test_markets_taken_off_the_desk_are_in_no_blend(self):
        from unittest import mock
        from futuresfund import weekly_blend as wb

        rows = [wb._candidate("Gas", "gas.txt", root, "5m", {}, "sha" + root, None, None, 100.0, "One-year list")
                for root in ("NG1!", "LE1!", "GF1!", "HG1!", "PL1!")]
        with mock.patch.object(wb, "owner_candidates", return_value=rows), \
                mock.patch("futuresfund.library._rows", return_value=[]), \
                mock.patch("futuresfund.library._untested_rows", return_value=[]), \
                mock.patch.object(wb, "note_candidates", return_value=[]):
            roots = sorted(row["root"] for row in wb.candidates(with_sides=False))
        self.assertEqual(roots, ["HG", "PL"])


class WinStreakTest(unittest.TestCase):
    def test_a_day_is_the_day_the_trade_was_placed(self):
        # Owner, 2026-12-06: a day won is a day a trade was placed; days without a trade are neither. The GC 5m case:
        # a loss placed Sep 7 and closed at 18:00 belongs to Sep 7, not to Sep 8's winning day.
        trades = [{"in": "2026-09-07 11:00", "out": "2026-09-07 18:00", "pnl": -31.0},
                  {"in": "2026-09-08 08:00", "out": "2026-09-08 15:55", "pnl": 4269.0},
                  {"in": "2026-09-23 13:10", "out": "2026-09-23 13:15", "pnl": 69.0},
                  {"in": "2026-12-02 08:55", "out": "2026-12-02 15:55", "pnl": 139.0}]
        streak = wb.win_streak(trades)
        self.assertEqual((streak["wins"], streak["days"]), (3, 3))
        self.assertEqual((streak["first"], streak["day_first"], streak["last"]), ("2026-09-08", "2026-09-08", "2026-12-02"))
        broken = wb.win_streak(trades + [{"in": "2026-12-03 09:00", "out": "2026-12-03 09:30", "pnl": -50.0}])
        self.assertEqual((broken["wins"], broken["days"], broken["last"]), (0, 0, None))


class WeekHoleTests(unittest.TestCase):
    def test_a_week_with_stopped_alerts_has_a_hole_and_a_full_week_has_none(self):
        # Owner, 2026-12-11: the alerts stopped Dec 7 to Dec 10 and the week still ranked strategies on Dec 3-4 alone.
        from datetime import datetime
        from zoneinfo import ZoneInfo

        et = ZoneInfo("America/New_York")
        first = int(datetime(2026, 12, 6, 18, 0, tzinfo=et).timestamp())
        stop = int(datetime(2026, 12, 8, 3, 0, tzinfo=et).timestamp())
        back = int(datetime(2026, 12, 9, 12, 0, tzinfo=et).timestamp())
        last = int(datetime(2026, 12, 10, 12, 0, tzinfo=et).timestamp())
        minutes = [m for m in range(first, last + 60, 60)
                   if datetime.fromtimestamp(m, et).hour != 17 and not stop < m < back]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "MNQ_2026-12.jsonl"
            path.write_text("\n".join(json.dumps({"epoch": m * 1000}) for m in minutes), encoding="utf-8")
            with mock.patch("futuresfund.chart_feed._archive_dir", return_value=Path(folder)):
                holes = wb.week_holes("NQ", "2026-12-10 12:00", days=3)
                self.assertEqual(len(holes), 1)
                self.assertTrue(holes[0].startswith("2026-12-08 03:01"))
                self.assertEqual(wb.week_holes("MNQ", "2026-12-08 02:00", days=1), [])


class OneVersionTests(unittest.TestCase):
    def test_only_the_best_version_of_a_strategy_on_a_market_is_kept(self):
        # Owner, 2026-12-11: nine copies of Alpha Signal Engine on MNQ, each slightly changed, filled the week.
        rows = [{"key": f"a{i}", "title": "Alpha Signal Engine", "market": "Nasdaq", "in_week": True, "win1": 100.0,
                 "chart_week": 872.5, "profit": 3100.0 + i} for i in range(9)]
        rows += [{"key": "b", "title": "Range Breakout", "market": "Nasdaq", "in_week": True, "win1": 83.0,
                  "chart_week": 900.0, "profit": 1.0},
                 {"key": "c", "title": "Alpha Signal Engine", "market": "Gold", "in_week": False, "win1": 50.0,
                  "chart_week": 10.0, "profit": 1.0}]
        measured = [({"key": row["key"]}, {}, []) for row in rows if row["in_week"]]
        kept, kept_measured = wb.one_version_each(rows, measured)
        self.assertEqual(sorted(row["key"] for row in kept), ["a8", "b", "c"])
        self.assertEqual(sorted(item[0]["key"] for item in kept_measured), ["a8", "b"])
        self.assertEqual(next(row for row in kept if row["key"] == "a8")["hidden_versions"], 8)


class TradingViewWeekTests(unittest.TestCase):
    # Owner, 2026-12-11: "TradingView is the validation". Its Last 7 days starts the script cold at midnight on the day
    # 7 days back; Delta Volume Breakout NQ 15m showed +$2,674 on the desk and -$36 in TradingView until then.
    def test_the_week_starts_at_midnight_seven_days_before_the_last_bar(self):
        self.assertEqual(wb.week_start("2026-12-11 14:15"), "2026-12-04 00:00")

    def test_the_cold_week_replaces_the_history_run_from_its_session_day(self):
        history = [{"in": "2026-12-01 10:00", "out": "2026-12-01 10:15", "pnl": 100.0},
                   {"in": "2026-12-03 21:00", "out": "2026-12-03 21:15", "pnl": 734.0},     # session day Dec 4: out
                   {"in": "2026-12-08 23:45", "out": "2026-12-09 00:15", "pnl": 734.0}]
        cold = [{"in": "2026-12-04 10:45", "out": "2026-12-04 11:00", "pnl": -721.0}]
        run = {"through": "2026-12-11 14:15", "trades": history,
               "week": {"from": "2026-12-04 00:00", "through": "2026-12-11 14:15", "trades": cold}}
        shown = wb.tv_week(run)
        self.assertEqual([t["pnl"] for t in shown["trades"]], [100.0, -721.0])
        self.assertEqual(shown["week_from"], "2026-12-04 00:00")
        week = wb.window_stats(shown["trades"], shown["through"], wb.LAST_WEEK_DAYS)
        self.assertEqual((week["trades"], week["profit"]), (1, -721.0))
        # A run whose week is from older bars, or missing, is shown with its history.
        stale = {**run, "week": {**run["week"], "through": "2026-12-10 14:15"}}
        self.assertNotIn("week_from", wb.tv_week(stale))
        self.assertFalse(wb.has_week(stale))
        self.assertNotIn("week_from", wb.tv_week({"through": "2026-12-11 14:15", "trades": history}))

    def test_the_cold_week_runs_the_script_from_the_week_start_only(self):
        class Bar:
            def __init__(self, epoch):
                self.epoch = epoch
        start = wb._epoch_of("2026-12-04 00:00")
        bars = [Bar(start - 900), Bar(start), Bar(start + 900)]
        seen = {}

        def fake(text, run, timeframe, root):
            seen["bars"] = [b.epoch for b in run]
            return [{"side": "short", "entry_time": "2026-12-04 10:45", "exit_time": "2026-12-04 11:00", "pnl": -721.0,
                     "entry_price": 26942.0, "exit_price": 26977.5, "size": -1}]
        with mock.patch("futuresfund.pinets_engine.run_pinets", fake):
            week = wb.cold_week("//", bars, "15m", "NQ", "2026-12-11 14:15")
        self.assertEqual(seen["bars"], [start, start + 900])
        self.assertEqual(week["from"], "2026-12-04 00:00")
        self.assertEqual([(t["in"], t["pnl"], t["side"]) for t in week["trades"]], [("2026-12-04 10:45", -721.0, "short")])

    def test_yahoo_filled_bars_in_the_week_are_named(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        et = ZoneInfo("America/New_York")
        first = int(datetime(2026, 12, 7, 0, 4, tzinfo=et).timestamp())
        rows = [json.dumps({"epoch": (first + 60 * i) * 1000, "source": "yahoo"}) for i in range(120)]
        rows.append(json.dumps({"epoch": (first + 60 * 10) * 1000, "source": "tradingview"}))   # one minute replaced
        rows += [json.dumps({"epoch": (first + 86400 + 60 * i) * 1000}) for i in range(5)]   # alert candles
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "NQ_2026-12.jsonl").write_text("\n".join(rows), encoding="utf-8")
            with mock.patch("futuresfund.chart_feed._archive_dir", return_value=Path(folder)):
                spans = wb.filled_spans("MNQ", "2026-12-11 14:15")
        self.assertEqual(spans, ["2026-12-07 00:04 → 2026-12-07 02:04"])


class StoreTests(unittest.TestCase):
    # Owner, 2026-12-11: "storing the trades has to take up a lot of space ... the scripts take a really long time to load".
    def test_a_store_is_parsed_once_until_it_changes_and_old_entries_are_archived(self):
        import gzip

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "store.json"
            path.write_text(json.dumps({"a": {"trades": [1]}, "b": {"trades": [2]}}), encoding="utf-8")
            with mock.patch("json.loads", wraps=json.loads) as parsed:
                first = wb._read(path, {})
                second = wb._read(path, {})
                self.assertEqual(parsed.call_count, 1)
                self.assertEqual(first, second)
                self.assertIsNot(first, second)   # each caller's own top level
            wb._write(path, {"a": {"trades": [1]}, "b": {"trades": [2]}, "c": {"trades": [3]}})
            self.assertEqual(sorted(wb._read(path, {})), ["a", "b", "c"])
            found = wb.prune_store(path, {"a"}, "test_store")
            self.assertEqual((found["kept"], found["archived"]), (1, 2))
            self.assertEqual(list(wb._read(path, {})), ["a"])
            with gzip.open(found["file"], "rt", encoding="utf-8") as handle:
                self.assertEqual(sorted(json.load(handle)), ["b", "c"])
            self.assertEqual(wb.prune_store(path, {"a"}, "test_store")["archived"], 0)

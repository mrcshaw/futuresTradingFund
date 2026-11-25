"""Weekly blends: profitable backtested strategies run together, kept when every week made money (owner, 2026-11-16)."""

import json
import tempfile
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
        self.assertLessEqual(-found["worst_day"], wb.ACCOUNTS["50k"]["worst_day"])
        used = sum(ladders[i][sized["steps"][i]][3] for i in range(2))
        self.assertLessEqual(used, 4)
        self.assertGreater(sum(sized["steps"]), 0)  # it grew past one micro each
        self.assertEqual(sized["checked"]["breaches"], 0)


class SearchTests(NotesHome):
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

    def test_blends_are_kept_when_every_two_week_stretch_made_money_and_one_per_instrument(self):
        pool, store = self._pool()
        with mock.patch.object(wb, "max_contracts", lambda account: 4 if account == "50k" else 6):
            found = wb.compute(store, pool, LIMITS)
        self.assertEqual([row["title"] for row in found["losing"]], ["C"])
        kept = {tuple(sorted(m["title"] for m in row["members"])) for row in found["accounts"]["100k"]}
        # A + B: up every week at one micro each. B + D: B loses $40 a micro in odd weeks and one MGC of D makes $20, so
        # every other week loses, but every two weeks in a row make money (owner, 2026-11-16). A + D share gold.
        self.assertEqual(kept, {("A", "B"), ("B", "D")})
        self.assertEqual(found["kept_count"], 2)
        # Consistency first: the blend up every week ranks above the one up every two weeks.
        row = found["accounts"]["100k"][0]
        self.assertEqual(sorted(m["title"] for m in row["members"]), ["A", "B"])
        self.assertTrue(row["every_week"])
        self.assertEqual(row["weeks"], 40)
        self.assertEqual(row["weeks_up"], 40)
        # B + D was kept on its two-week stretches at one micro each; sized up, every stretch still makes money.
        second = found["accounts"]["100k"][1]
        self.assertEqual(second["periods_up"], second["periods"])
        self.assertEqual(row["breaches"], 0)
        self.assertGreaterEqual(row["average_per_strategy"], 0)
        self.assertEqual(found["summary"]["100k"]["blends"], 2)
        # Expectancy: the blend's profit over the trades its sizes take, and each strategy's at its smallest size.
        self.assertAlmostEqual(row["expectancy"], round(row["profit"] / row["trades"], 2))
        self.assertEqual(row["trades"], 240)
        a = next(s for s in found["strategies"] if s["title"] == "A")
        self.assertAlmostEqual(a["expectancy"], round(a["profit"] / a["trades"], 2))
        self.assertAlmostEqual(a["win_rate"], 33.3)
        # In R, 1R is the stop on one contract of its own chart: (900 - 150 - 150) / 3 = $200 a trade over a $400 stop.
        self.assertEqual(a["risk"], 400.0)
        self.assertAlmostEqual(a["expectancy_r"], 0.5)
        # The blend's R is its members' R weighted by the trades each takes: both take 120 here.
        b = next(s for s in found["strategies"] if s["title"] == "B")
        self.assertAlmostEqual(row["expectancy_r"], (a["expectancy_r"] + b["expectancy_r"]) / 2, places=2)
        self.assertIn("expectancy $", " ".join(wb.lines(found)))

    def test_one_strategy_for_each_instrument_and_the_account_limits_are_the_blends(self):
        # Two strategies on Nasdaq (NQ and MNQ are one instrument) and one on gold.
        specs = {"N1": ("NQ", 600), "N2": ("MNQ", 400), "G": ("GC", 500)}
        pool, store = [], {}
        for name, (root, win) in specs.items():
            row = candidate(name, root)
            pool.append(row)
            store[row["key"]] = entry(weekly(40, lambda w, k, win=win: win if k == 0 else -100))
        with mock.patch.object(wb, "max_contracts", lambda account: 6):
            found = wb.compute(store, pool, LIMITS)
        for account in ("100k", "50k"):
            for row in found["accounts"][account]:
                roots = [m["root"] for m in row["members"]]
                markets = [wb.MARKETS[r] for r in roots]
                self.assertEqual(len(markets), len(set(markets)), roots)
                self.assertGreaterEqual(len(roots), 2)
        kept = {tuple(sorted(m["title"] for m in row["members"])) for row in found["accounts"]["100k"]}
        self.assertEqual(kept, {("G", "N1"), ("G", "N2")})
        # A strategy alone is checked only on what it does by itself; the worst week, the worst day, the
        # drawdown and the trail are judged on the blend as one account.
        alone = next(s for s in found["strategies"] if s["title"] == "G")
        self.assertNotIn("drawdown", alone["checks"])
        self.assertNotIn("no_breach", alone["checks"])
        self.assertNotIn("worst_day", alone["checks"])
        self.assertNotIn("accounts", alone)
        self.assertEqual(alone["in_blends"]["100k"], 2)

    def test_a_deleted_blend_is_hidden_and_not_computed_again(self):
        pool, store = self._pool()
        with mock.patch.object(wb, "max_contracts", lambda account: 6):
            found = wb.compute(store, pool, LIMITS)
            key = found["accounts"]["100k"][0]["key"]
            wb._write(wb.result_path(), found)
            self.assertTrue(wb.delete_blend(key))
            self.assertNotIn(key, [row["key"] for row in wb.view()["accounts"]["100k"]])
            again = wb.compute(store, pool, LIMITS)
        self.assertEqual(again["kept_count"], 1)
        self.assertNotIn(key, [row["key"] for row in again["accounts"]["100k"]])
        self.assertEqual(json.loads(wb.deleted_path().read_text(encoding="utf-8")), [key])

    def test_two_losing_weeks_in_a_row_are_not_kept_but_one_covered_by_the_next_is(self):
        def run(bad_weeks):
            gold = [trade(START + timedelta(weeks=w), -300 if w in bad_weeks else 300) for w in range(40)]
            nasdaq = [trade(START + timedelta(weeks=w, days=1), 100) for w in range(40)]
            pool = [candidate("G", "GC"), candidate("N", "NQ")]
            store = {pool[0]["key"]: entry(gold), pool[1]["key"]: entry(nasdaq)}
            with mock.patch.object(wb, "max_contracts", lambda account: 6):
                return wb.compute(store, pool, LIMITS)

        # One losing week, then a winning one: every two weeks in a row still made money.
        self.assertEqual(run({10})["kept_count"], 1)
        # Two losing weeks in a row: that two-week stretch lost, so the blend is not kept as it is.
        self.assertEqual(run({10, 11})["kept_count"], 0)

    def test_a_near_miss_is_kept_at_another_size_mix(self):
        # At one micro each, week 20 loses enough that two stretches lose. Two MNQ to one MGC covers it.
        gold = [trade(START + timedelta(weeks=w), -500 if w == 20 else 100) for w in range(40)]
        nasdaq = [trade(START + timedelta(weeks=w, days=1), 200 if w == 20 else 40) for w in range(40)]
        pool = [candidate("G", "GC"), candidate("N", "NQ")]
        store = {pool[0]["key"]: entry(gold), pool[1]["key"]: entry(nasdaq)}
        with mock.patch.object(wb, "max_contracts", lambda account: 6):
            found = wb.compute(store, pool, LIMITS)
        self.assertEqual(found["kept_count"], 0)
        self.assertEqual(found["mixed_count"], 1)
        row = found["accounts"]["100k"][0]
        self.assertTrue(row["mixed"])
        self.assertEqual(row["periods_up"], row["periods"])
        sizes = {m["title"]: m["size"] for m in row["members"]}
        self.assertNotEqual(sizes["G"].split()[0], sizes["N"].split()[0])

    def test_one_member_goes_for_big_wins_and_the_others_are_steady(self):
        steady = {"average_win": 100.0, "average_loss": -90.0}
        big = {"average_win": 900.0, "average_loss": -150.0}
        self.assertEqual(wb.roles([steady, big, steady]), ["steady", "big wins", "steady"])
        self.assertEqual(wb.roles([steady, None]), ["", ""])
        self.assertEqual(wb.roles([big]), [""])

    def test_the_blend_researcher_runs_it_and_says_what_it_found(self):
        from futuresfund.board import Board
        from futuresfund.roster import ROSTER

        self.assertIn("Blend researcher", {agent["name"] for agent in ROSTER})
        pool, store = self._pool()
        board = Board()
        with mock.patch.object(wb, "_BOARD", {"board": board}), \
                mock.patch.object(wb, "candidates", lambda: pool), \
                mock.patch.object(wb, "load_trades", lambda: store), \
                mock.patch.object(wb, "measure_missing", lambda: {"measured": 0}), \
                mock.patch.object(wb, "max_contracts", lambda account: 6), \
                mock.patch.object(wb, "_micro_fee", lambda limits=None: 1.0):
            result = wb.refresh()
        self.assertEqual(result["kept"], 2)
        said = [m["text"] for m in board.snapshot()["messages"] if m.get("author") == "Blend researcher"]
        self.assertTrue(any("2-week stretch" in line for line in said), said)
        # Each line once, and the researcher is idle again once the run ends.
        self.assertEqual(len(said), len(set(said)), said)
        self.assertEqual(board.snapshot()["agent_status"]["Blend researcher"], "idle")
        self.assertTrue(json.loads(wb.result_path().read_text(encoding="utf-8"))["computed_at"])

    def test_a_week_nobody_traded_is_quiet_not_a_loss(self):
        quiet = {str(START + timedelta(weeks=5, days=k)) for k in range(7)}
        a = [t for t in weekly(40, lambda w, k: 900 if k == 0 else -150) if t["in"][:10] not in quiet]
        b = [t for t in weekly(40, lambda w, k: 200 if k == 1 else 0) if t["in"][:10] not in quiet]
        pool = [candidate("A", "GC"), candidate("B", "NQ")]
        store = {pool[0]["key"]: entry(a), pool[1]["key"]: entry(b)}
        with mock.patch.object(wb, "max_contracts", lambda account: 6):
            found = wb.compute(store, pool, LIMITS)
        row = found["accounts"]["100k"][0]
        self.assertEqual(row["weeks"], 39)
        self.assertEqual(row["quiet_weeks"], 1)

    def test_the_email_lines_name_the_best_blends_for_each_account(self):
        pool, store = self._pool()
        with mock.patch.object(wb, "max_contracts", lambda account: 6):
            found = wb.compute(store, pool, LIMITS)
        text = "\n".join(wb.lines(found))
        self.assertIn("made money in every 2-week stretch", text)
        self.assertIn("100k:", text)
        self.assertIn("50k:", text)
        self.assertIn("A GC 15m", text)
        self.assertIn("$250 a week for each strategy", text)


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
                mock.patch.object(wb, "candidates", lambda: [cand]):
            shown = wb.script_for_key(cand["key"])
            self.assertIsNone(wb.script_for_key("missing"))
        self.assertTrue(shown["pine"].startswith("// Desk export"))
        self.assertIn('strategy("A"', shown["pine"])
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
        self.assertIn('"chart", "live", "blends", "evals", "sides", "trends"]', app)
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

"""Every test needs the library boxes pro-rated to its share of a 260-session year, and the page shows the week."""

import inspect
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import objective

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "futuresfund" / "static"

LIMITS = {
    "min_profit": 6000.0, "profit_factor": 1.1, "win_rate": 40.0, "min_trades": 60, "drawdown_pct": 2.0,
    "goal": "profit_factor",
    "use_drawdown": True, "use_trades": True, "use_profit": True, "use_factor": True, "use_win_rate": True,
}


def _limits(test, **values):
    """The acceptance boxes for this test only. The desk's saved book is never read."""
    limits = {**LIMITS, **values}
    patcher = mock.patch("futuresfund.book.strategy_acceptance", lambda *args, **kwargs: dict(limits))
    patcher.start()
    test.addCleanup(patcher.stop)
    return limits


def _row(profit, trades, drawdown=100.0, days=None, **values):
    row = {"net_profit": profit, "trades": trades, "max_drawdown": drawdown, "profit_factor": 1.5, "win_rate": 50.0, "biggest_loser": -150.0,
           "biggest_winner": 300.0}
    if days is not None:
        row["days"] = days
    row.update(values)
    return row


class StageBarTests(unittest.TestCase):
    def setUp(self):
        _limits(self)

    def test_a_test_is_its_sessions_out_of_260(self):
        self.assertEqual(objective.STAGE_SESSIONS, {7: 5, 30: 21, 90: 64, 180: 130, 365: 260})
        self.assertEqual(objective.stage_share(None), 1.0)
        self.assertAlmostEqual(objective.stage_share(7), 5 / 260)
        self.assertAlmostEqual(objective.stage_share(90), 64 / 260)
        # Another day count is its trading days, five in every seven.
        self.assertAlmostEqual(objective.stage_sessions(14), 10.0)
        self.assertAlmostEqual(objective.stage_share(14), 10 / 260)

    def test_6000_and_60_trades_are_115_and_2_on_the_7_day_test(self):
        bars = {days: objective.stage_bars(days, LIMITS) for days in (7, 30, 90, 365)}
        self.assertEqual([round(bars[days]["profit"]) for days in bars], [115, 485, 1477, 6000])
        self.assertEqual([bars[days]["min_trades"] for days in bars], [2, 5, 15, 60])
        # The 600-a-year band is no longer a rule (owner, 2026-11-12): the key stays for old readers and holds nothing.
        self.assertEqual([bars[days]["max_trades"] for days in bars], [None, None, None, None])
        year = objective.stage_bars(None, LIMITS)
        self.assertEqual(year["min_trades"], 60)
        self.assertEqual(year["monthly_profit"], 500.0)
        self.assertAlmostEqual(year["weekly_profit"], 6000 / 52, places=2)
        self.assertAlmostEqual(year["weekly_trades"], 60 / 52, places=3)

    def test_100_trades_a_year_is_2_9_25_and_100(self):
        limits = {**LIMITS, "min_trades": 100}
        self.assertEqual([objective.stage_bars(days, limits)["min_trades"] for days in (7, 30, 90, None)], [2, 9, 25, 100])

    def test_the_drawdown_the_risk_and_the_ratios_are_not_scaled(self):
        week, year = objective.stage_bars(7, LIMITS), objective.stage_bars(None, LIMITS)
        for name in ("risk_cap", "max_fall", "max_micros", "micro_commission", "trade_loss", "profit_factor", "goal_ratio", "weeks_down_max"):
            self.assertEqual(week[name], year[name], name)
        self.assertEqual(week["max_fall"], 1000.0)
        self.assertEqual((week["risk_cap"], week["trade_loss"]), (500.0, 500.0))
        # A 7-day window is held to the year's drawdown limit, so a $1,100 dip on a $400 week fails.
        self.assertIn("drawdown", objective.acceptance_misses(_row(400, 3, drawdown=1100), days=7, limits=LIMITS))
        self.assertNotIn("drawdown", objective.acceptance_misses(_row(400, 3, drawdown=900), days=7, limits=LIMITS))

    def test_a_box_that_is_off_asks_for_nothing_but_a_profit_and_four_trades_a_year(self):
        off = {**LIMITS, "use_profit": False, "use_trades": False}
        week = objective.stage_bars(7, off)
        self.assertEqual(week["profit"], 0.0)
        self.assertEqual(week["min_trades"], 1)
        self.assertEqual(objective.stage_bars(None, off)["min_trades"], objective.MIN_TRADES)
        self.assertNotIn("trades", objective.acceptance_misses(_row(50, 1), days=7, limits=off))
        self.assertIn("trades", objective.acceptance_misses(_row(9000, 3, days=260), limits=off))


class StageCheckTests(unittest.TestCase):
    def setUp(self):
        _limits(self)

    def test_the_stage_profit_is_the_year_times_its_share(self):
        # The sliding scale (owner, 2026-11-13): the profit misses only at or under 75% of the stage's share,
        # $86.54 of $115.38 on the 7-day test and $363.46 of $484.62 on the 30-day test.
        self.assertIn("profit", objective.acceptance_misses(_row(86, 3, days=5), days=7))
        self.assertNotIn("profit", objective.acceptance_misses(_row(87, 3, days=5, win_rate=65.0), days=7))
        self.assertNotIn("profit", objective.acceptance_misses(_row(116, 3, days=5), days=7))
        self.assertIn("profit", objective.acceptance_misses(_row(363, 6, days=21), days=30))
        self.assertNotIn("profit", objective.acceptance_misses(_row(364, 6, days=21, win_rate=65.0), days=30))
        self.assertNotIn("profit", objective.acceptance_misses(_row(485, 6, days=21), days=30))
        # Just under the share the 40 percent box is no longer enough: $115 needs a little more.
        self.assertEqual(objective.acceptance_misses(_row(115, 3, days=5, win_rate=40.0), days=7), {"win_rate": 40.0})

    def test_the_stage_trade_count_comes_from_the_library_only(self):
        self.assertTrue(objective.stage_passed(_row(300, 2, days=5), 7))
        self.assertFalse(objective.stage_passed(_row(300, 1, days=5), 7))
        self.assertTrue(objective.stage_passed(_row(1500, 15, days=64), 90))
        self.assertFalse(objective.stage_passed(_row(1500, 14, days=64), 90))

    def test_the_600_a_year_band_is_not_a_rule_at_any_stage(self):
        # 12 trades in 5 sessions is 624 a year. The pace band left acceptance (owner, 2026-11-12).
        self.assertTrue(objective.stage_passed(_row(300, 11, days=5), 7))
        self.assertTrue(objective.stage_passed(_row(300, 12, days=5), 7))
        self.assertNotIn("pace", objective.acceptance_misses(_row(300, 500, days=5), days=7))

    def test_the_year_needs_the_library_count_and_no_hidden_weekly_floor(self):
        # 60 trades on 260 sessions is about 1.2 a week. The old rule asked for 156.
        self.assertTrue(objective.passes_acceptance(_row(9000, 60, days=260)))
        self.assertIn("trades", objective.acceptance_misses(_row(9000, 59, days=260)))
        with mock.patch.object(objective, "STAGE_TRADES_PER_WEEK", 3):
            self.assertIn("trades", objective.acceptance_misses(_row(9000, 155, days=260)))
            self.assertTrue(objective.passes_acceptance(_row(9000, 156, days=260)))

    def test_the_biggest_loss_may_not_be_bigger_than_the_biggest_win(self):
        # Owner, 2026-11-13: every window, the year included.
        for days in (7, None):
            row = _row(9000, 60, days=260) if days is None else _row(300, 3, days=5)
            self.assertEqual(objective.acceptance_misses({**row, "biggest_loser": -301.0}, days=days), {"loss_win": -301.0})
            self.assertNotIn("loss_win", objective.acceptance_misses({**row, "biggest_loser": -300.0}, days=days))
            self.assertIn("loss_win", objective.acceptance_misses({**row, "biggest_winner": None}, days=days))
        self.assertEqual(objective.MISS_NAMES["loss_win"], "biggest loss bigger than the biggest win")
        self.assertEqual(
            objective._weekly_lines({"loss_win": -301.0}, _row(9000, 60, days=260)),
            ["The biggest losing trade was -$301, bigger than the biggest winning trade ($300), so it was not filed."],
        )
        self.assertIn("The biggest losing trade may not be bigger than the biggest winning trade.", objective.acceptance_line())

    def test_the_year_profit_is_at_least_the_drawdown_times_box(self):
        # Owner, 2026-11-13: the year's profit at least four times its drawdown; stages are not held to it.
        limits = _limits(self, drawdown_times=4.0, use_drawdown=False)
        self.assertEqual(objective.acceptance_misses(_row(9000, 60, drawdown=2251.0, days=260), limits=limits), {"drawdown_times": 4.0})
        self.assertNotIn("drawdown_times", objective.acceptance_misses(_row(9000, 60, drawdown=2250.0, days=260), limits=limits))
        self.assertNotIn("drawdown_times", objective.acceptance_misses(_row(300, 3, drawdown=200.0, days=5), days=7, limits=limits))
        self.assertNotIn("drawdown_times", objective.acceptance_misses(_row(9000, 60, drawdown=9000.0, days=260), limits={**limits, "drawdown_times": 0.0}))
        self.assertIn("4 times its drawdown", objective.acceptance_line())

    def test_research_ranks_by_the_profit_less_the_drawdowns(self):
        # A wider stop that adds profit with a much deeper drawdown ranks below the steadier run.
        _limits(self, drawdown_times=4.0, use_drawdown=False)
        steady, wide = _row(9000, 60, drawdown=1000.0, days=260), _row(12000, 60, drawdown=3000.0, days=260)
        self.assertGreater(objective.research_rank(steady), objective.research_rank(wide))
        self.assertEqual(objective.goal_distance(steady, 0), 7500.0)  # (9,000 - 4 x 1,000) x 1.5
        # The same profit and drawdown with a higher profit factor ranks higher (owner, 2026-11-13).
        self.assertGreater(objective.research_rank({**steady, "profit_factor": 1.6}), objective.research_rank(steady))
        _limits(self, drawdown_times=0.0)
        self.assertGreater(objective.research_rank(wide), objective.research_rank(steady))

    def test_a_row_is_judged_on_the_window_the_caller_names(self):
        # A stage row judged without days is a year, so the scan and the created-script check keep the year bar.
        row = _row(300, 3, days=5, stage_days=7)
        self.assertFalse(objective.acceptance_misses(row, days=7))
        self.assertIn("profit", objective.acceptance_misses(row))
        self.assertNotIn("stage_days", inspect.getsource(objective.acceptance_misses).split('"""')[-1])

    def test_the_email_ratio_counts_trades_by_the_library_number(self):
        # 100 trades a year is under the old 130 band but over the library's 60.
        row = {"net_profit": 9000.0, "max_drawdown": 2000.0, "trades": 100, "days": 260}
        self.assertTrue(objective.ratio_success(row))
        self.assertFalse(objective.ratio_success({**row, "trades": 59}))
        self.assertFalse(objective.ratio_success({**row, "trades": 700}))


class StageWordsTests(unittest.TestCase):
    def setUp(self):
        _limits(self)

    def test_a_missed_stage_says_which_bar_with_the_stage_numbers(self):
        row = _row(80, 1, days=5)
        lines = objective.stage_miss_lines(row, 7)
        self.assertIn("The 7-day test needs at least 2 trades in 7 days (60 a year at a steady pace). This run took 1.", lines)
        self.assertIn("The 7-day test needs more than $115 profit in 7 days (a $6,000 year at a steady pace). This run made $80.", lines)
        self.assertEqual(objective.acceptance_reason(_row(80, 3, days=5), 7), lines[1])

    def test_the_stage_reasons_name_the_risk_the_drawdown_and_the_ratios(self):
        # 14 trades in 7 days was over the old 600-a-year band. It is no reason now.
        self.assertEqual(objective.acceptance_reason(_row(300, 14, days=5), 7), "")
        deep = objective.acceptance_reason(_row(300, 3, drawdown=3000, days=5), 30)
        self.assertEqual(deep, "The drawdown is $3,000, more than the $1,000 limit, the same as the year, so it did not pass the 30-day test.")
        risky = objective.acceptance_reason(_row(300, 3, days=5, stop_dollars=650.0), 30)
        self.assertEqual(risky, "The risk on one trade is $650, more than the $500 limit, so it did not pass the 30-day test.")
        thin = objective.acceptance_reason(_row(900, 9, days=21, profit_factor=1.0), 30)
        self.assertIn("The 30-day test needs a profit factor above 1.1, the same as the year", thin)

    def test_the_year_reason_names_the_library_count(self):
        reason = objective.acceptance_reason(_row(9000, 50, days=260))
        self.assertEqual(reason, "The library keeps a strategy after at least 60 trades. This run has 50, so it was not filed.")
        self.assertEqual(objective.acceptance_reason(_row(9000, 60, days=260)), "")

    def test_the_acceptance_line_gives_each_chart_box_and_the_pro_rated_tests(self):
        _limits(self, min_profit_micro=12000.0)
        line = objective.acceptance_line()
        # The line names the year's box on each kind of chart and says the tests are pro-rated (owner, 2026-11-12);
        # the week and each test's numbers are in stage_bars_text and the stage reasons.
        self.assertIn("The 7, 30, 90 and 180-day tests need the year's profit pro-rated to their sessions.", line)
        self.assertNotIn("at least 3 times a week", line)
        self.assertNotIn("600 times a year", line)
        self.assertIn(
            "the year's profit is above $6,000 on a full-size chart (ES, NQ, YM, GC) or above $12,000 on a micro chart "
            "(MES, MNQ, MYM, MGC, M2K), the stop on one trade is at or under $500, the drawdown is at or under $1,000", line,
        )
        self.assertIn("On the year, at least 60 percent of the months must make money.", line)
        self.assertNotIn("45 percent", line)
        self.assertIn("in the chart's own dollars", line)
        with mock.patch.object(objective, "STAGE_TRADES_PER_WEEK", 3):
            self.assertIn("trade at least 3 times a week", objective.acceptance_line())

    def test_the_bars_sentence_for_a_post(self):
        _limits(self, min_profit_micro=12000.0)
        text = objective.stage_bars_text(7)
        # The profit is pro-rated on both kinds of chart: $6,000 and $12,000 a year are $115 and $231 in 7 days.
        # The win rate box is on at 40 percent, so the sentence names it.
        self.assertIn(
            "The 7-day test needs more than $115 profit on a full-size chart ($231 on a micro chart), at least 2 trades, "
            "a profit factor above 1.1, and at least 40 percent of the trades winning, and a biggest loss no bigger than its biggest win.", text,
        )
        # The risk and drawdown sentence left the post with the solved size (owner, 2026-11-12).
        self.assertNotIn("solved size", text)
        self.assertNotIn("weeks", text)
        self.assertIn("On the year, at least 60 percent of the months must make money.", objective.stage_bars_text(None))


class SearchPostTests(unittest.TestCase):
    def setUp(self):
        _limits(self)
        from futuresfund import learn

        patcher = mock.patch.object(learn, "_ensure_worker", lambda: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(learn.drain_decisions)

    def test_the_stage_post_names_the_missed_bar(self):
        from futuresfund import learn
        from futuresfund import script_diagnosis as diagnosis
        from futuresfund.board import Board

        board = Board()

        def execute(params):
            return {"net_profit": 70.0 + float(params.get("length", 0)), "max_drawdown": 50.0, "trades": 3, "days": 5, "profit_factor": 1.5, "win_rate": 50.0}

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            script = folder / "s.pine"
            script.write_text('//@version=5\nstrategy("S")\n', encoding="utf-8")
            with mock.patch.object(diagnosis, "HOME", folder / "d"), mock.patch.object(learn, "LEARNING", folder), \
                    mock.patch.object(learn, "NOTES", folder / "notes"), \
                    mock.patch("futuresfund.attempt_reason.reasoned_change", lambda *args, **kwargs: None):
                learn._search({"length": 10}, execute, 50000, 2, board, script, None, stage_days=7)
                learn.drain_decisions()
        posts = [message["text"] for message in board.messages if "did not pass the 7-day stage" in message["text"]]
        self.assertTrue(posts)
        self.assertIn("needs more than $115 profit in 7 days (a $6,000 year at a steady pace)", posts[0])
        # Between 75% of that bar and the bar the post names the win rate the scale asks for instead.
        self.assertEqual(
            objective.stage_miss_lines(_row(100, 3, days=5), 7),
            ["At $100 the 7-day test needs a win rate of at least 53.33 percent. This run's win rate is 50.0 percent."],
        )


class GapReportTests(unittest.TestCase):
    def test_a_stage_trial_is_held_to_its_own_stage(self):
        from futuresfund.acceptance_gaps import measure

        limits = {**LIMITS, "min_profit": 8000.0, "min_trades": 80, "profit_factor": 1.05}
        trials = [
            # Passes the 7-day test ($154 and 2 trades), though it would miss the year by far.
            *[{**_row(200, 5, days=5), "stage_days": 7} for _ in range(3)],
            *[{**_row(100, 5, days=5), "stage_days": 7} for _ in range(2)],
            {**_row(9000, 160, days=260)},
        ]
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "sample.json").write_text(json.dumps({"trials": trials}), encoding="utf-8")
            report = measure(Path(folder), limits, 2_500.0)
        self.assertEqual(report["trials"], 6)
        self.assertEqual(report["passed"], 4)
        self.assertEqual(report["rows"][0]["reason"], "Profit on the 7-day test")
        self.assertEqual(report["rows"][0]["acceptance"], "Above $154 in 7 days (a $8,000 year)")
        self.assertEqual(report["rows"][0]["misses"], "2 of 5")
        self.assertIn("2 of 5 7-day tests miss it.", report["lines"][0])


class LibraryPageTests(unittest.TestCase):
    def test_the_book_sends_what_each_test_needs(self):
        from futuresfund import book

        view = book.acceptance_view({"strategy_acceptance": LIMITS})
        self.assertEqual([bar["days"] for bar in view["acceptance_stages"]], [7, 30, 90, 180, 365])
        self.assertEqual([bar["min_trades"] for bar in view["acceptance_stages"]], [2, 5, 15, 30, 60])
        rules = view["acceptance_rules"]
        self.assertEqual(rules["stage_sessions"], {"7": 5.0, "30": 21.0, "90": 64.0, "180": 130.0, "365": 260.0})
        self.assertEqual((rules["weeks_per_year"], rules["research_sessions"]), (52, 260))
        self.assertEqual(rules["trades_per_week_floor"], 0.0)
        # The most-trades band is gone. The page reads the sizing limits, the weekly rule and the one-month aim.
        self.assertNotIn("trades_year_max", rules)
        self.assertEqual((rules["risk_cap"], rules["max_fall"], rules["max_micros"], rules["micro_commission"]), (500.0, 1000.0, 10, 1.0))
        self.assertEqual((rules["weeks_down_max"], rules["goal_ratio"]), (45.0, 18.0))
        self.assertEqual(view["acceptance_stages"][-1]["monthly_profit"], 500.0)
        self.assertIn("**acceptance_view(book)", inspect.getsource(book.snapshot))

    def test_the_page_uses_the_same_formula_as_python(self):
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        python = inspect.getsource(objective.stage_bars)
        for formula in ("math.ceil(library_count * share - 1e-9)", "math.ceil(MIN_TRADES * share - 1e-9)",
                        "math.ceil(floor_week * sessions / 5 - 1e-9)", "min_profit * share"):
            self.assertIn(formula, python)
        for formula in ("const share = count / yearSessions;", "Math.ceil(minTrades * share - 1e-9)", "Math.ceil(least * share - 1e-9)",
                        "Math.ceil(floorWeek * count / 5 - 1e-9)", "minProfit * share"):
            self.assertIn(formula, js)
        # The most-trades pace band is no longer a rule (owner, 2026-11-12), so the page has no copy of it.
        self.assertNotIn("max_trades", js)
        self.assertIn('acceptanceForm.addEventListener("input", () => renderAcceptancePace(acceptanceForm));', js)
        self.assertIn("state.book.acceptance_rules", js)

    @unittest.skipUnless(shutil.which("node"), "the page formula runs in Node")
    def test_the_page_formula_gives_the_python_numbers(self):
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        start = js.index("const ACCEPTANCE_STAGE_DAYS")
        end = js.index("function renderAcceptancePace")
        code = js[start:end]
        from futuresfund import book

        cases = [(6000, 60, True, True, 0), (20000, 100, True, True, 0), (5000, 60, False, False, 0), (6000, 60, True, True, 3), (1234.5, 7, True, True, 1.5)]
        for profit, trades, use_profit, use_trades, floor in cases:
            limits = {**LIMITS, "min_profit": profit, "min_trades": trades, "use_profit": use_profit, "use_trades": use_trades}
            with self.subTest(profit=profit, trades=trades, floor=floor), mock.patch.object(objective, "STAGE_TRADES_PER_WEEK", floor):
                view = book.acceptance_view({"strategy_acceptance": limits})
                form = {"min_profit": {"value": str(profit)}, "min_trades": {"value": str(trades)},
                        "use_profit": {"checked": use_profit}, "use_trades": {"checked": use_trades}}
                script = code + f"\nconsole.log(JSON.stringify(acceptanceBars({json.dumps(form)}, {json.dumps(view['acceptance_rules'])})));\n"
                done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr)
                page = json.loads(done.stdout)
                for shown, bar in zip(page, view["acceptance_stages"]):
                    self.assertEqual(shown["days"], bar["days"])
                    self.assertEqual(shown["min_trades"], bar["min_trades"])
                    self.assertNotIn("max_trades", shown)
                    self.assertAlmostEqual(shown["profit"], bar["profit"], places=1)

    def test_the_library_page_shows_the_pace_and_the_table(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-pace="min_profit"', html)
        self.assertIn('data-pace="min_trades"', html)
        self.assertIn('id="acceptance-stages"', html)
        self.assertIn("What each test needs", html)
        for header in ("7 days", "30 days", "90 days", "1 year"):
            self.assertIn(f"<th scope=\"col\">{header}</th>", html)
        library = html[html.index('id="library"'):html.index('id="untested-table"')]
        self.assertNotIn("3 times a week", library)
        self.assertNotIn("900 trades is not saved", library)
        self.assertNotIn("there is no drawdown limit until the profit reaches 5 percent", library)
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        for label in ('"Profit"', '"Fewest trades"', '"Risk on one trade"', '"Drawdown"', '"Profit factor"', '"Losing weeks"', '"Size"', '"One-month aim"'):
            self.assertIn(label, js)
        # The rules the owner dropped on 2026-11-12 have no row and no box.
        for gone in ('"Most trades"', "\"One trade's loss\""):
            self.assertNotIn(gone, js)
        form = html[html.index('id="acceptance-rules"'):html.index('id="acceptance-stages"')]
        for name in ("min_profit", "profit_factor", "min_trades", "risk_cap", "max_fall", "micro_commission", "max_micros",
                     "use_profit", "use_factor", "use_trades", "use_drawdown", "win_rate", "use_win_rate",
                     # The one-shot 2-to-1 rules (owner, 2026-12-18), named exactly as the book's keys.
                     "bracket", "use_bracket", "stop_cap", "use_stop_cap", "realised", "use_realised", "use_shape"):
            self.assertIn(f'name="{name}"', form)
        for name in ("goal", "drawdown_pct"):
            self.assertNotIn(f'name="{name}"', form)
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".acceptance-stages", css)
        self.assertIn(".rules-form .rule-pace", css)

    def test_the_workflow_mission_bar_says_the_weekly_pace(self):
        js = (STATIC / "workflow.js").read_text(encoding="utf-8")
        self.assertIn("function weeklyPace()", js)
        self.assertIn("ui.live.book?.acceptance_stages", js)
        hud = js[js.index("function renderHud()"):]
        self.assertIn("weeklyPace()", hud[: hud.index("setHtml(ui.els.objectives")])
        self.assertNotIn("N/365", js)
        self.assertRegex(js, re.compile(r'\["stage_trades_per_week", "[^"]+", "goal", "float", 0, 10, 0\.5, "trades a week", 0,'))


if __name__ == "__main__":
    unittest.main()

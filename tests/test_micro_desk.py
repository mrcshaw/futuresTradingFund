"""The desk after the micro workflow (owner, 2026-11-12).

Eight chart engines (ES, GC, NQ, YM on the 5-minute and 15-minute charts) and the creation engine at 4.
The stop on the full-size chart opens at $500 (owner, 2026-11-13) and may go up to $5,000; the live cap stays $700.
A script's own maxval is lifted in the run copy and nothing else in it changes. The contract count is
not searched on a chart whose trades are counted on its micro. The developers are told the new workflow.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


class EngineTests(unittest.TestCase):
    def test_there_are_eight_chart_engines_and_the_creation_engine_is_4(self):
        from futuresfund import roster

        # Fourteen chart engines since 2026-11-14: the owner put MNQ, MES and M2K back in research. The 1-hour
        # chart came on 2026-11-15 as its own block, engines 16-22, so engines 1-15 kept their numbers.
        # SI, CL and NG joined on 2026-11-17 with their own block, engines 23-31. NG, LE and GF came back on
        # 2026-12-18 (the one-shot plan: every chartData root is in the instrument round) with engines 41-49.
        self.assertEqual(roster.ENGINE_ROOTS, ("ES", "GC", "NQ", "YM", "MNQ", "MES", "M2K", "SI", "CL", "HG", "MBT", "PA", "PL", "NG", "LE", "GF"))
        self.assertEqual(roster.ENGINE_TIMEFRAMES, ("5m", "15m", "1h"))
        self.assertEqual(roster.CREATION_ENGINE_ID, 4)
        self.assertEqual(len(roster.ENGINE_DESKS), 48)
        self.assertEqual(roster.ENGINE_COUNT, 49)
        self.assertEqual(
            [(desk["engine"], desk["root"], desk["timeframe"]) for desk in roster.ENGINE_DESKS],
[(1, "ES", "5m"), (2, "ES", "15m"), (3, "GC", "5m"), (5, "GC", "15m"),
             (6, "NQ", "5m"), (7, "NQ", "15m"), (8, "YM", "5m"), (9, "YM", "15m"),
             (10, "MNQ", "5m"), (11, "MNQ", "15m"), (12, "MES", "5m"), (13, "MES", "15m"),
             (14, "M2K", "5m"), (15, "M2K", "15m"),
             (16, "ES", "1h"), (17, "GC", "1h"), (18, "NQ", "1h"), (19, "YM", "1h"), (20, "MNQ", "1h"), (21, "MES", "1h"), (22, "M2K", "1h"),
             (23, "SI", "5m"), (24, "SI", "15m"), (25, "SI", "1h"), (26, "CL", "5m"), (27, "CL", "15m"), (28, "CL", "1h"),
             (29, "HG", "5m"), (30, "HG", "15m"), (31, "HG", "1h"),
             (32, "MBT", "5m"), (33, "MBT", "15m"), (34, "MBT", "1h"),
             (35, "PA", "5m"), (36, "PA", "15m"), (37, "PA", "1h"), (38, "PL", "5m"), (39, "PL", "15m"), (40, "PL", "1h"),
             (41, "NG", "5m"), (42, "NG", "15m"), (43, "NG", "1h"), (44, "LE", "5m"), (45, "LE", "15m"), (46, "LE", "1h"),
             (47, "GF", "5m"), (48, "GF", "15m"), (49, "GF", "1h")],
        )
        # No chart engine takes the creation engine's number.
        self.assertIsNone(roster.chart_engine(4))
        self.assertEqual(roster.engine_name(4), "Engine 4 (creation)")
        self.assertEqual(roster.engine_name(5), "Engine 5 (GC 15m)")
        self.assertEqual(roster.engine_for("ym", "15m")["engine"], 9)
        self.assertEqual(roster.engine_for("MNQ", "5m")["engine"], 10)
        self.assertEqual(roster.engine_for("M2K", "15m")["engine"], 15)
        self.assertIsNone(roster.engine_for("ES", "2m"))
        self.assertEqual(roster.engine_for("ES", "1h")["engine"], 16)
        self.assertEqual(roster.engine_name(22), "Engine 22 (M2K 1h)")

    def test_the_two_minute_desk_is_gone_and_each_developer_owns_four_engines(self):
        from futuresfund import roster

        self.assertEqual([desk["timeframe"] for desk in roster.CHART_DESKS], ["5m", "15m", "1h"])
        self.assertEqual(roster.engines_of("5 min chart developer"), [1, 3, 6, 8, 10, 12, 14, 23, 26, 29, 32, 35, 38, 41, 44, 47])
        self.assertEqual(roster.engines_of("15 min chart developer"), [2, 5, 7, 9, 11, 13, 15, 24, 27, 30, 33, 36, 39, 42, 45, 48])
        self.assertEqual(roster.engines_of("1 hour chart developer"), [16, 17, 18, 19, 20, 21, 22, 25, 28, 31, 34, 37, 40, 43, 46, 49])
        # The 1-hour chart is researched only: no strategy developer writes 1-hour scripts.
        self.assertEqual([desk["timeframe"] for desk in roster.creation_desks()], ["5m", "15m"])
        self.assertEqual(roster.engines_of("2min chart developer"), [])
        # A chart the desk does not study falls back to the first desk, which is the 5-minute one.
        self.assertEqual(roster.chart_desk("2m")["timeframe"], "5m")
        # Every chart developer and strategy developer a desk names is still on the roster.
        names = {agent["name"] for agent in roster.ROSTER}
        for desk in roster.CHART_DESKS:
            self.assertIn(desk["developer"], names)
            self.assertIn(desk["strategy_developer"], names)

    def test_the_layout_sentence_and_the_roles_name_the_engines_that_exist(self):
        from futuresfund import roster

        self.assertEqual(
            roster.engine_layout(),
            "Each instrument has 3 chart engines, the 5-minute, 15-minute and 1-hour charts: "
            "engines 1, 2 and 16 are ES, 3, 5 and 17 are GC, 6, 7 and 18 are NQ, 8, 9 and 19 are YM, 10, 11 and 20 are MNQ, "
            "12, 13 and 21 are MES, 14, 15 and 22 are M2K, 23, 24 and 25 are SI, 26, 27 and 28 are CL, "
            "29, 30 and 31 are HG, 32, 33 and 34 are MBT, 35, 36 and 37 are PA, 38, 39 and 40 are PL, 41, 42 and 43 are NG, "
            "44, 45 and 46 are LE, 47, 48 and 49 are GF. Engine 4 is the creation engine.",
        )
        roles = {agent["name"]: agent["role"] for agent in roster.ROSTER}
        self.assertIn("on engines 1, 3, 6, 8, 10, 12, 14, 23, 26, 29, 32, 35, 38, 41, 44 and 47", roles["5 min chart developer"])
        self.assertIn("on engines 2, 5, 7, 9, 11, 13, 15, 24, 27, 30, 33, 36, 39, 42, 45 and 48", roles["15 min chart developer"])
        self.assertIn("on engines 16 to 22, 25, 28, 31, 34, 37, 40, 43, 46 and 49", roles["1 hour chart developer"])
        for name in ("5 min chart developer", "15 min chart developer", "1 hour chart developer"):
            self.assertIn("ES, GC, NQ, YM, MNQ, MES, M2K, SI, CL, HG, MBT, PA, PL, NG, LE and GF", roles[name])
        self.assertIn("profit / drawdown", roles["Chart researcher"])
        for name, role in roles.items():
            self.assertNotIn("engines 1, 5, 8, 11", role, name)
            self.assertNotIn("engines 22", role, name)
        self.assertNotIn("2-minute", roster.TASKS["Chart researcher"])

    def test_the_other_copies_of_the_chart_list_follow(self):
        from futuresfund import instrument_round, strategy_team, workflow_design

        self.assertEqual(strategy_team.CREATION_CHART, "5m")
        self.assertEqual(strategy_team.CONFIRM_CHARTS, ("15m",))
        self.assertEqual(strategy_team.CREATION_ENGINE, 3)
        # The round's tie-break (instrument_round.CHART_TURN, 2026-12-18): two writers starting together on charts
        # nothing else separates take different instruments.
        self.assertEqual(sorted(instrument_round.CHART_TURN), ["15m", "1h", "5m"])
        self.assertEqual(len(set(instrument_round.CHART_TURN.values())), 3)
        knobs = {knob["key"]: knob for knob in workflow_design.KNOBS}
        # A script is studied on 48 charts (NG, LE and GF back since 2026-12-18), and no more backtests run at once
        # than there are engines.
        self.assertEqual(knobs["empty_charts"]["max"], 48)
        self.assertEqual(knobs["stage_reviews"]["max"], 48)
        self.assertEqual(knobs["engines_at_once"]["max"], 49)
        self.assertIn("The 48 chart engines (3 per instrument)", knobs["engines_at_once"]["help"])
        self.assertLessEqual(workflow_design.defaults()["engines_at_once"], 31)
        for knob in workflow_design.KNOBS:
            self.assertNotIn("14 chart engines", knob["help"], knob["key"])

    def test_a_draft_queued_for_a_chart_that_is_not_studied_is_developed_on_es_5m(self):
        from futuresfund import strategy_team

        targets = {
            "old_micro.pine": {"root": "QO", "timeframe": "2m"},
            "micro.pine": {"root": "mnq", "timeframe": "15m"},
            "kept.pine": {"root": "ym", "timeframe": "15m"},
        }
        with mock.patch.object(strategy_team, "_read_targets", return_value=targets):
            self.assertEqual(strategy_team.target_for("old_micro.pine"), ("ES", "5m"))
            self.assertEqual(strategy_team.target_for("kept.pine"), ("YM", "15m"))
            self.assertEqual(strategy_team.target_for("micro.pine"), ("MNQ", "15m"))
            self.assertEqual(strategy_team.target_for("never_queued.pine"), ("ES", "5m"))


class StopTests(unittest.TestCase):
    def test_the_ladder_and_the_caps(self):
        from futuresfund import research_rules, risk_style

        # The ladder of pairs (owner, 2026-12-18): the stop up to $1,000 and no further, the take profit 2.0, 2.5 or 3.0 times it.
        self.assertEqual(research_rules.STOP_LADDER, (100.0, 250.0, 500.0, 750.0, 1000.0))
        # A micro chart uses a tenth of every full-size dollar (owner, 2026-11-14).
        self.assertEqual(research_rules.MICRO_STOP_LADDER, (10.0, 25.0, 50.0, 75.0, 100.0))
        self.assertEqual(risk_style.STOP_CAP, 1000.0)
        self.assertEqual(risk_style.STOP_PCT_CAP, 2.0)
        self.assertEqual(risk_style.RISK_DEFAULTS["stop_dollars"], 500.0)
        self.assertEqual(risk_style.RISK_DEFAULTS["tp_dollars"], 1000.0)
        self.assertEqual(research_rules.exit_cap("stop_dollars"), 1000.0)
        self.assertEqual(research_rules.exit_cap("stop_pct"), 2.0)
        self.assertEqual(research_rules.exit_cap("tp_dollars"), 3000.0)
        # The top rung is the cap, and the percent ladder is the same dollars of a $50,000 account.
        self.assertEqual(research_rules.STOP_LADDER[-1], risk_style.STOP_CAP)
        self.assertEqual(research_rules.exit_ladder("stop_dollars"), [100.0, 250.0, 500.0, 750.0, 1000.0])
        self.assertEqual(research_rules.exit_ladder("stop_pct"), [0.2, 0.5, 1.0, 1.5, 2.0])
        self.assertEqual(research_rules.next_rung("stop_dollars", 500), 750.0)
        self.assertEqual(research_rules.next_rung("stop_dollars", 750), 1000.0)
        self.assertIsNone(research_rules.next_rung("stop_dollars", 1000))
        self.assertEqual(research_rules.opening_target("ES"), 200.0)
        self.assertEqual(research_rules.opening_target("MES"), 20.0)

    def test_a_dollar_stop_above_the_cap_opens_at_the_first_rung_and_one_inside_keeps_its_value(self):
        from futuresfund.research_rules import chart_root, opening_stop_value

        with chart_root("ES"):
            # A stop inside the $1,000 cap stands; one above it opens at the $100 rung (owner, 2026-12-18).
            self.assertEqual(opening_stop_value("stop_dollars", 250), 250)
            self.assertEqual(opening_stop_value("stop_dollars", 700.0), 700.0)
            self.assertEqual(opening_stop_value("stop_dollars", 4400), 100)
            self.assertEqual(opening_stop_value("stop_dollars", 1000), 1000)
            self.assertEqual(opening_stop_value("stop_dollars", 100), 100)
            self.assertEqual(opening_stop_value("sl_dollars", 1400.0), 100.0)
            # A whole-number input stays a whole number.
            self.assertIsInstance(opening_stop_value("stop_dollars", 4400), int)
            # A percent stop is judged on the same dollars as a percent of the account.
            self.assertEqual(opening_stop_value("stop_pct", 0.5), 0.5)
            self.assertEqual(opening_stop_value("stop_pct", 5.0), 0.2)
            self.assertEqual(opening_stop_value("stop_pct", 2.0, 100_000.0), 2.0)
            self.assertEqual(opening_stop_value("stop_pct", 5.0, 100_000.0), 0.1)
            # With the run's settings the pair decides: a take profit under 2.0 times the stop opens the first pair.
            self.assertEqual(opening_stop_value("stop_dollars", 700, params={"stop_dollars": 700, "tp_dollars": 900}), 100)

    def test_what_is_not_a_dollar_stop_is_never_raised(self):
        from futuresfund.research_rules import chart_root, opening_stop_value

        with chart_root("NQ"):
            # Off, under $50, a multiple, points, a trail, a take profit, a switch: all kept.
            for name, value in (
                ("stop_dollars", 0), ("stop_dollars", 30), ("stop_pct", 0.0), ("stop_mult", 2.0), ("sl_mult", 1.5),
                ("stop_loss", 40.0), ("sl_points", 40), ("stop_pts", 12), ("trail_stop", 9), ("tp_dollars", 500),
                ("take_profit", 250.0), ("use_stop", True), ("length", 20),
            ):
                self.assertEqual(opening_stop_value(name, value), value, name)
            # A stop above the first rung is still lowered to it, whatever its name.
            self.assertEqual(opening_stop_value("stop_loss", 2500.0), 100.0)

    def test_a_micro_chart_keeps_its_own_ladder(self):
        from futuresfund.research_rules import chart_root, exit_ladder, opening_stop_value

        with chart_root("MES"):
            self.assertEqual(exit_ladder("stop_dollars"), [10.0, 25.0, 50.0, 75.0, 100.0])
            # The micro cap is $100: a stop above it opens at the $10 rung.
            self.assertEqual(opening_stop_value("stop_dollars", 250), 10)
            self.assertEqual(opening_stop_value("stop_dollars", 10), 10)
            self.assertEqual(opening_stop_value("stop_dollars", 100), 100)
            # A take profit alone keeps its value; with the run's settings the pair opens at $10 and $20.
            self.assertEqual(opening_stop_value("tp_dollars", 500), 500)
            self.assertEqual(opening_stop_value("tp_dollars", 500, params={"stop_dollars": 250, "tp_dollars": 500}), 20)

    def test_the_cap_holds_in_the_search_and_on_every_engine_run(self):
        from futuresfund.learn import _clamp_plan, _start_on_the_ladder
        from futuresfund.research_rules import hold_reward, prepare_research
        from futuresfund.risk_style import merge_risk

        # A stop above the cap comes down to $1,000 and keeps the bracket it asked for, snapped to 2.0, 2.5 or 3.0.
        held = hold_reward({"stop_dollars": 6400, "tp_dollars": 7000, "stop_pct": 12.0})
        self.assertEqual((held["stop_dollars"], held["tp_dollars"], held["stop_pct"]), (1000, 2000, 2.0))
        self.assertEqual(hold_reward({"stop_dollars": 4400, "tp_dollars": 13200}), {"stop_dollars": 1000, "tp_dollars": 3000})
        # prepare_research leaves the caps to the opening rule and the plans, so the opening can read the stop the script wrote.
        raised = prepare_research({"stop_dollars": 5000, "tp_dollars": 500})
        self.assertEqual((raised["stop_dollars"], raised["tp_dollars"]), (5000, 10000))
        self.assertEqual(_start_on_the_ladder(raised), {"stop_dollars": 100, "tp_dollars": 200})
        self.assertEqual(_clamp_plan(raised, {}), {"stop_dollars": 1000, "tp_dollars": 2000})
        self.assertEqual(merge_risk({"stop_dollars": 6400}, "ES")["stop_dollars"], 1000.0)
        self.assertEqual(merge_risk({"stop_dollars": 900}, "ES")["stop_dollars"], 900)
        self.assertEqual(merge_risk({"stop_dollars": 400}, "MES")["stop_dollars"], 100.0)
        filled = merge_risk({}, "YM")
        self.assertEqual((filled["stop_dollars"], filled["tp_dollars"], filled["pv"]), (500.0, 1000.0, 5.0))
        self.assertEqual(merge_risk({"stop_pct": 12}, "ES")["stop_dollars"], 1000.0)

    def test_the_live_cap_is_still_700(self):
        from futuresfund import live_trading, risk_style

        self.assertEqual(risk_style.LIVE_STOP_CAP, 700.0)
        self.assertEqual(live_trading._loss_cap(), 700.0)
        self.assertLess(live_trading._loss_cap(), risk_style.STOP_CAP)
        # _loss_cap is the only line of live_trading that reads a stop cap.
        source = ROOT.joinpath("futuresfund", "live_trading.py").read_text(encoding="utf-8")
        self.assertNotIn("import STOP_CAP", source)
        self.assertEqual(source.count("LIVE_STOP_CAP"), 3)

    def test_the_ladder_sentence_says_the_new_rungs(self):
        from futuresfund.research_rules import ladder_text

        text = ladder_text("ES")
        self.assertIn("any other opens at $100 with a $200 take profit", text)
        self.assertIn("$100, $250, $500, $750, and $1,000", text)
        self.assertIn("2.0, 2.5, and 3.0 times the stop", text)
        self.assertNotIn("$700", text)
        self.assertIn("$10, $25, $50, $75, and $100", ladder_text("MNQ"))

    def test_the_desks_own_opening_take_profit_passes_its_own_check(self):
        from futuresfund.research_rules import risk_problems

        block = 'pv = input.float({pv}, "Point Value ($)")\nstop_dollars = input.int(500, "Stop ($)", minval=10, maxval=5000)\ntp_dollars = input.int({tp}, "Take Profit ($)", minval=10)\n'
        # $750 on YM is 150 points; it is the desk's own template, so the draft is not sent back for it.
        self.assertEqual(risk_problems(block.format(pv=5, tp=750)), [])
        # Up to the $25,000 top of the take-profit ladder is never sent back: $2,000 on YM is 400 points and passes; $30,000 does not.
        self.assertEqual(risk_problems(block.format(pv=5, tp=2000)), [])
        self.assertTrue(any("tp_dollars" in line for line in risk_problems(block.format(pv=5, tp=30000))))
        self.assertEqual(risk_problems(block.format(pv=50, tp=750)), [])


OWN_EXIT = (
    '//@version=5\n'
    'strategy("Own exit", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, default_qty_value=1)\n'
    '// The desk template wrote maxval=700 on this stop.\n'
    'pv = input.float(50, "Point Value ($)")\n'
    'stop_dollars = input.int(250, "Stop ($)", minval=10, maxval=700, step=10)\n'
    'tp_dollars   = input.int(500, "Take Profit ($)", minval=10)\n'
    'sl_mult      = input.float(2.0, "Stop multiple", minval=0.5, maxval=10)\n'
    'len          = input.int(20, "Length", minval=2, maxval=700)\n'
    'my_stop = strategy.position_avg_price - stop_dollars / pv\n'
    'if ta.crossover(close, ta.sma(close, len))\n'
    '    strategy.entry("L", strategy.long)\n'
    'strategy.exit("X", "L", stop=my_stop, limit=close + tp_dollars / pv)\n'
)


class MaxvalLiftTests(unittest.TestCase):
    def test_only_the_maxval_of_the_dollar_stop_changes(self):
        from futuresfund.strategy import lift_stop_maxval

        lifted = lift_stop_maxval(OWN_EXIT)
        before, after = OWN_EXIT.split("\n"), lifted.split("\n")
        self.assertEqual(len(before), len(after))
        changed = [index for index, (old, new) in enumerate(zip(before, after)) if old != new]
        self.assertEqual(changed, [4])
        self.assertEqual(after[4], 'stop_dollars = input.int(250, "Stop ($)", minval=10, maxval=1000, step=10)')
        # Byte for byte, the rest of the script is what was written: the comment, the spacing, the other maxvals.
        self.assertEqual(lifted, OWN_EXIT.replace("minval=10, maxval=700, step=10", "minval=10, maxval=1000, step=10"))
        self.assertEqual(lift_stop_maxval(lifted), lifted)

    def test_windows_line_ends_and_a_call_on_two_lines_are_kept(self):
        from futuresfund.strategy import lift_stop_maxval

        windows = OWN_EXIT.replace("\n", "\r\n")
        self.assertEqual(lift_stop_maxval(windows), windows.replace("maxval=700, step=10", "maxval=1000, step=10"))
        split = 'stop_dollars = input.int(250, "Stop ($)",\n     minval = 50, maxval = 700)\nplot(close)\n'
        self.assertEqual(lift_stop_maxval(split), 'stop_dollars = input.int(250, "Stop ($)",\n     minval = 50, maxval = 1000)\nplot(close)\n')

    def test_what_is_left_as_written(self):
        from futuresfund.strategy import fit_stop_maxval, lift_stop_maxval

        for line in (
            'stop_dollars = input.int(900, "Stop ($)", minval=10, maxval=1000)\n',      # at the cap
            'stop_dollars = input.float(2.0, "Stop", minval=0.5, maxval=10)\n',         # a multiple, not dollars
            'stop_loss = input.int(40, "Stop Loss (points)", minval=5, maxval=200)\n',  # its title does not say dollars
            'stop_pct = input.float(1.0, "Stop (%)", minval=0.1, maxval=1.4)\n',        # a percent stop
            'tp_dollars = input.int(500, "Take Profit ($)", minval=10, maxval=25000)\n',  # a take profit above 3.0 times the cap stays
            'tp_dollars = input.int(500, "Take Profit ($)", minval=10)\n',              # a take profit is not given a maxval
            'my_stop_dollars = input.int(250, "Stop ($)", minval=10, maxval=700)\n',    # another input's name
        ):
            self.assertEqual(lift_stop_maxval(line), line, line)
        self.assertEqual(lift_stop_maxval(""), "")
        # A stop maxval above the $1,000 cap is lowered to it (the owner's cap, 2026-12-18), and a missing one is written.
        self.assertEqual(fit_stop_maxval('stop_dollars = input.int(900, "Stop ($)", minval=50, maxval=6000)\n'), 'stop_dollars = input.int(900, "Stop ($)", minval=50, maxval=1000)\n')
        self.assertEqual(fit_stop_maxval('stop_dollars = input.int(900, "Stop ($)", minval=10, maxval=5000)\n'), 'stop_dollars = input.int(900, "Stop ($)", minval=10, maxval=1000)\n')
        self.assertEqual(fit_stop_maxval('stop_dollars = input.int(900, "Stop ($)", minval=50)\n'), 'stop_dollars = input.int(900, "Stop ($)", minval=50, maxval=1000)\n')
        # A dollar stop under another known name is lifted when its title says dollars.
        named = 'stop_loss = input.float(300, "Stop Loss ($)", minval=10, maxval=700)\n'
        self.assertEqual(lift_stop_maxval(named), named.replace("maxval=700", "maxval=1000"))
        # A take profit's maxval goes up to 3.0 times the cap, so it can follow the stop up the ladder.
        target = 'tp_dollars = input.int(500, "Take Profit ($)", minval=10, maxval=2000)\n'
        self.assertEqual(lift_stop_maxval(target), target.replace("maxval=2000", "maxval=3000"))

    def test_the_stop_never_ends_up_at_or_above_the_take_profit(self):
        import re

        from futuresfund.strategy import _apply_inputs

        script = ('//@version=5\nstrategy("T", overlay=true)\n'
                  'stop_dollars = input.int(700, "Stop ($)", minval=50, maxval=1500)\n'
                  'tp_dollars = input.int(1250, "Take Profit ($)", minval=10, maxval=2000)\n'
                  'if close > open\n    strategy.entry("L", strategy.long)\n')

        def values(text):
            return [int(value) for value in re.findall(r"_dollars = input\.int\((\d+),", text)]

        # The stop is held at the $1,000 cap and the take profit's maxval is lifted to 3.0 times it, so the handout
        # never carries a stop above the cap or a take profit held under the stop.
        self.assertEqual(values(_apply_inputs(script, {"stop_dollars": 3000, "tp_dollars": 3250})), [1000, 3000])
        self.assertEqual(values(_apply_inputs(script, {"stop_dollars": 5000, "tp_dollars": 4000})), [1000, 3000])
        # A stop sent at or above the take profit comes down to three quarters of it.
        self.assertEqual(values(_apply_inputs(script, {"stop_dollars": 900, "tp_dollars": 800})), [600, 800])
        # Values inside the rules are written as given: the search's own plans already hold the pair.
        self.assertEqual(values(_apply_inputs(script, {"stop_dollars": 500, "tp_dollars": 750})), [500, 750])

    def test_a_stop_above_the_old_maxval_is_written_and_one_above_the_cap_is_held_at_it(self):
        from futuresfund.strategy import _apply_inputs

        text = _apply_inputs(OWN_EXIT, {"stop_dollars": 900})
        self.assertIn('stop_dollars = input.int(900, "Stop ($)", minval=10, maxval=1000, step=10)', text)
        # The script that is handed out is legal in TradingView and inside the owner's cap: a stop above $1,000 is written at $1,000.
        self.assertIn('input.int(1000, "Stop ($)", minval=10, maxval=1000, step=10)', _apply_inputs(OWN_EXIT, {"stop_dollars": 4400}))
        self.assertIn('input.int(1000, "Stop ($)"', _apply_inputs(OWN_EXIT, {"stop_dollars": 6400}))
        # Another input's own maxval still holds its value.
        self.assertIn('input.int(700, "Length"', _apply_inputs(OWN_EXIT, {"len": 900}))

    def test_the_run_copy_of_a_script_with_its_own_exit_is_lifted_and_keeps_that_exit(self):
        from futuresfund.strategy_team import prepare_backtest

        prepared = prepare_backtest(OWN_EXIT, "ES")
        self.assertIn('stop_dollars = input.int(250, "Stop ($)", minval=10, maxval=1000, step=10)', prepared)
        self.assertIn('strategy.exit("X", "L", stop=my_stop, limit=close + tp_dollars / pv)', prepared)
        self.assertIn("my_stop = strategy.position_avg_price - stop_dollars / pv", prepared)
        self.assertIn('sl_mult      = input.float(2.0, "Stop multiple", minval=0.5, maxval=10)', prepared)
        self.assertEqual(prepare_backtest(prepared, "ES"), prepared)

    def test_the_desks_templates_say_maxval_1000(self):
        from futuresfund import strategy_team

        self.assertIn('stop_dollars      = input.int(500, "Stop ($)", minval=10, maxval=1000)', strategy_team.RISK_BLOCK)
        self.assertIn('tp_dollars        = input.int(1000, "Take Profit ($)", minval=10)', strategy_team.RISK_BLOCK)
        self.assertEqual(strategy_team.risk_block(5).splitlines()[1], 'pv                = input.float(5, "Point Value ($)")')
        declared = strategy_team._declare_dollar_exit('//@version=5\nstrategy("A")\nplot(close)\n', 50.0, 500, 750, True)
        self.assertIn('stop_dollars = input.int(500, "Stop ($)", minval=10, maxval=1000, step=10)', declared)
        source = ROOT.joinpath("futuresfund", "strategy_team.py").read_text(encoding="utf-8")
        self.assertNotIn("maxval=700", source)


CONTRACTS = (
    '//@version=5\n'
    'strategy("Sized", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, default_qty_value=1)\n'
    'fast = input.int(9, "Fast")\n'
    'if ta.crossover(close, ta.sma(close, fast))\n'
    '    strategy.entry("L", strategy.long)\n'
)


class ContractLimitTests(unittest.TestCase):
    def test_the_count_is_not_searched_on_a_chart_counted_on_its_micro(self):
        from futuresfund import contract_size, micro_account

        for root in micro_account.MICRO_OF:
            self.assertEqual(contract_size.contract_limit(root), 1, root)
        self.assertEqual(contract_size.contract_limit("NQ1!"), 1)
        self.assertEqual(contract_size.contract_limit("MES"), contract_size.MICRO_LIMIT)
        self.assertEqual(contract_size.contract_limit("CL"), contract_size.FULL_LIMIT)
        text = contract_size.promote_contracts(CONTRACTS, "YM")
        self.assertIn('trade_contracts = input.int(1, "Contracts", minval=1, maxval=1,', text)

    def test_a_script_keeps_its_own_written_count(self):
        from futuresfund import contract_size
        from futuresfund.strategy import _apply_inputs

        three = CONTRACTS.replace("default_qty_value=1", "default_qty_value=3")
        text = contract_size.promote_contracts(three, "ES")
        self.assertIn('trade_contracts = input.int(3, "Contracts", minval=1, maxval=3,', text)
        self.assertEqual(contract_size.contracts_of(text), 3)
        self.assertIn("default_qty_value=3)", text)
        # An older setting above the script's own count is not run.
        self.assertIn("default_qty_value=3)", _apply_inputs(text, {"trade_contracts": 5}))
        self.assertIn("default_qty_value=1)", _apply_inputs(contract_size.promote_contracts(CONTRACTS, "ES"), {"trade_contracts": 5}))

    def test_old_diagnosis_records_are_measured_again(self):
        from futuresfund import script_diagnosis

        self.assertEqual(script_diagnosis.RECORD_VERSION, 5)


class _EmptyBook(unittest.TestCase):
    """An empty book holds the default limits ($500 risk, $1,000 drawdown, 10 micros), so the owner's book is not read."""

    def setUp(self):
        from futuresfund import book as bookmod

        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        patcher = mock.patch.object(bookmod, "BOOK_PATH", Path(self.folder.name) / "book.json")
        patcher.start()
        self.addCleanup(patcher.stop)


# One MES for each ES contract: $102 at risk on a trade, so four MES fit the $500 limit.
FILED = {
    "id": "micro-desk-test-row", "title": "POC breakout", "file": "poc_breakout.pine", "contract": "ES1!", "timeframe": "5m",
    "instrument": "ES", "signals_on": "ES", "trades_on": "MES", "unit_contracts": 1, "unit_risk": 102.0, "stop_dollars": 1000.0,
    "net_profit": 360.0, "max_drawdown": 90.0, "trades": 61, "profit_factor": 1.6,
}


class TextTests(_EmptyBook):
    def test_a_filed_row_is_shown_at_its_solved_size(self):
        from futuresfund import strategy_team

        self.assertEqual(strategy_team._result_words(FILED), "profit 1440.0 and drawdown 360.0 at 4 MES")
        # A row on its own contract reads as it stands.
        self.assertEqual(
            strategy_team._result_words({"net_profit": 900.0, "max_drawdown": 250.0, "trades": 40, "contract": "MNQ1!"}),
            "profit 900.0, drawdown 250.0",
        )
        self.addCleanup(strategy_team._LIBRARY_SEEN.discard, FILED["id"])
        with mock.patch("futuresfund.library._rows", return_value=[]), \
                mock.patch("futuresfund.library._load_untested", return_value=[dict(FILED)]), \
                mock.patch.object(strategy_team, "team_wrote", return_value=False):
            text, ids = strategy_team.new_library_lines()
        self.assertEqual(ids, [FILED["id"]])
        self.assertIn("- POC breakout: profit 1440.0 and drawdown 360.0 at 4 MES, trades 61 on 5m", text)
        self.assertIn("at its solved size", text)
        self.assertNotIn("profit 360.0", text)

    def test_a_row_filed_before_the_change_is_shown_on_the_micro_too(self):
        from futuresfund import strategy_team

        old = {"title": "Old", "contract": "ES1!", "net_profit": 9000.0, "max_drawdown": 2500.0, "trades": 100, "stop_dollars": 700}
        # A tenth of the dollars, $1.00 a side: $72 at risk and $250 of drawdown on one MES, so four MES.
        self.assertEqual(strategy_team._result_words(old), "profit 3240.0 and drawdown 1000.0 at 4 MES")

    def test_a_lesson_keeps_the_size_beside_its_result(self):
        from futuresfund import strategy_team

        kept = strategy_team._lesson_size(FILED)
        self.assertEqual(kept, {"size": "4 MES", "sized": {"net_profit": 1440.0, "max_drawdown": 360.0}})
        lesson = {"title": "POC breakout", "net_profit": 360.0, "max_drawdown": 90.0, "trades": 61, "instrument": "ES", "timeframe": "5m", "accepted": True, **kept}
        self.assertIn("profit 1440.0 and drawdown 360.0 at 4 MES, trades 61 on the 5m ES chart", strategy_team.lesson_text(lesson))
        self.assertEqual(strategy_team._lesson_size({"net_profit": 10.0, "max_drawdown": 5.0, "instrument": "MNQ"}), {})

    def test_the_developers_are_told_the_new_workflow(self):
        from futuresfund import strategy_team

        with mock.patch("futuresfund.exemplars.NOTES", Path(self.folder.name) / "notes"), \
                mock.patch("futuresfund.delta_core.coverage", return_value={}), \
                mock.patch("futuresfund.learn.research_instruments", return_value=["ES", "GC", "NQ", "YM", "MNQ", "MES", "M2K"]), \
                mock.patch("futuresfund.golden.active", return_value=None), \
                mock.patch("futuresfund.library._rows", return_value=[]), \
                mock.patch("futuresfund.indicators.creation_context", return_value=""), \
                mock.patch.object(strategy_team, "_input_effect_lines", return_value=[]):
            text = strategy_team.prompt_for([], chart="15-minute", target="YM")
        self.assertIn("runs on the full-size YM chart, where its signals are written, and its trades are counted on MYM at $1 a side", text)
        self.assertIn("MES for ES, MGC for GC, MNQ for NQ, MYM for YM", text)
        self.assertIn("the risk on one trade at or under $500 and the drawdown at or under $1,000, never more than 10", text)
        self.assertIn("Results are ranked by profit / drawdown, highest first.", text)
        self.assertIn("on each of ES, GC, NQ, YM, MNQ, MES, M2K, SI, CL, HG, MBT, PA, PL, NG, LE, and GF, on at least one of the 5-minute, 15-minute and 1-hour charts", text)
        self.assertIn('stop_dollars = input.int(500, "Stop ($)", minval=10, maxval=1000).', text)
        self.assertIn('tp_dollars = input.int(1000, "Take Profit ($)", minval=10).', text)
        self.assertIn("The search measures stops of $100, $250, $500, $750, and $1,000", text)
        self.assertIn("On one micro those stops are $10, $25, $50, $75, and $100, plus the commission.", text)
        self.assertIn("On ES that is at most 20 points.", text)
        self.assertIn("On YM that is at most 200 points.", text)
        self.assertIn("The instrument roots are ES, GC, NQ, YM, MNQ, MES, M2K, SI, CL, HG, MBT, PA, PL, NG, LE, and GF.", text)
        self.assertIn("MNQ is $2 a point.", text)
        self.assertIn("so the stop is at most $100: on MNQ 50 points. on MES 20 points. on M2K 20 points.", text)
        # The rules the design drops are not given as rules.
        for gone in ("600 trades a year", "1.5 percent", "1.4 percent", "2-minute", "steady track", "$700"):
            self.assertNotIn(gone, text, gone)
        # $750 is a rung of the stop ladder now (owner, 2026-11-13) and is named only in its lists of stops.
        rungs = "$100, $250, $500, $750, and $1,000"
        self.assertEqual(text.count("$750"), text.count(rungs))
        # The months rule is 60 percent of the months making money (owner, 2026-11-13), not every month.
        self.assertIn("On the year, at least 60 percent of the months must make money.", text)
        self.assertNotIn("every month", text)
        # A win rate is named only in the acceptance line's sliding scale (owner, 2026-11-13), never as its own rule.
        from futuresfund import objective

        scale = objective.scale_text().strip()
        self.assertIn("rises from 0 percent at $3,000 ($300 on a micro chart) to 65 percent at $2,250 ($225)", scale)
        self.assertIn(scale, text)
        self.assertNotIn("win rate", text.replace(scale, ""))
        # M2K is researched on its own chart again (owner, 2026-11-14).
        self.assertIn("M2K is $5 a point.", text)
        self.assertIn("or above $300 on a micro chart (MES, MNQ, MYM, MGC, M2K)", text)
        # The filing cap and the four profitable windows of a created script are kept.
        self.assertIn("more than 900 trades is never filed", text)
        self.assertIn("profitable on the last 7 days, the last 30 days, the last 90 days, and the last 365 days", text)

    def test_the_creation_target_says_micros_and_no_pace_band(self):
        from futuresfund import exemplars

        text = exemplars.target_text()
        self.assertIn("its trades are counted on that chart's micro", text)
        self.assertIn("at or under $500", text)
        self.assertIn("at or under $1,000", text)
        self.assertIn("the higher profit / drawdown wins", text)
        for gone in ("130", "600", "2-minute", "profit target"):
            self.assertNotIn(gone, text, gone)

    def test_the_researcher_is_told_the_new_ladder_and_reads_the_size_on_each_attempt(self):
        from futuresfund import attempt_reason

        ladder = attempt_reason._ladder_line()
        self.assertIn("otherwise it opens at $100", ladder)
        self.assertIn("opens at the script's own value when it is at or under $1,000 and the take profit is at least 2 times it", ladder)
        self.assertIn("each with a take profit of 2, 2.5 and 3 times the stop", ladder)
        self.assertIn("$100, $250, $500, $750, and $1,000, the largest stop (maxval=1000)", ladder)
        self.assertIn("$10, $25, $50, $75, and $100 on one micro", ladder)
        self.assertEqual(
            attempt_reason._roots_line(),
            "The instrument roots are ES, GC, NQ, YM, MNQ, MES, M2K, SI, CL, HG, MBT, PA, PL, NG, LE, and GF. ES is $50 a point. GC is $100 a point. NQ is $20 a point. "
            "YM is $5 a point. MNQ is $2 a point. MES is $5 a point. M2K is $5 a point. SI is $5000 a point. CL is $1000 a point. "
            "HG is $25000 a point. MBT is $0.1 a point. PA is $100 a point. PL is $50 a point. NG is $10000 a point. LE is $400 a point. GF is $500 a point. Gold is GC. Never write GOLD.",
        )
        row = {"change": "len 20 to 30", "net_profit": 360.0, "max_drawdown": 90.0, "trades": 61, "win_rate": 44.0,
               "profit_factor": 1.6, "biggest_loser": -102.0, "trades_on": "MES", "micros": 4, "ratio": 4.0}
        line = attempt_reason._attempt_line(row)
        self.assertIn("profit 360.0, drawdown 90.0 on one MES (solved size 4 MES), profit / drawdown 4.0, trades 61", line)
        self.assertEqual(attempt_reason._miss(row), "The last run measured profit / drawdown 4.0, profit factor 1.6, profit 360.0 on one MES.")
        source = ROOT.joinpath("futuresfund", "attempt_reason.py").read_text(encoding="utf-8")
        for gone in ("$700", "$750", "600 trades a year", "A win rate under the line", "MNQ, MES, M2K"):
            self.assertNotIn(gone, source, gone)


class RiskManagerTests(_EmptyBook):
    def test_a_run_is_judged_on_the_micro_at_its_solved_size(self):
        from futuresfund.risk_style import _issues, _stats

        # $1,500 of stop on ES is $152 on one MES: three MES fit, the drawdown at that size is $900.
        fits = {"instrument": "ES", "trades_on": "MES", "unit_risk": 152.0, "net_profit": 400.0, "max_drawdown": 300.0, "trades": 50, "days": 260}
        self.assertEqual(_issues(_stats(fits, "a.pine", "A")), [])
        # One MES already falls $1,100: no size keeps the drawdown inside $1,000.
        deep = {**fits, "max_drawdown": 1100.0}
        self.assertEqual(_issues(_stats(deep, "a.pine", "A")), ["drawdown-before-profit"])
        # One MES already risks $620 on a trade.
        wide = {**fits, "unit_risk": 620.0}
        self.assertEqual(_issues(_stats(wide, "a.pine", "A")), ["loss-past-stop"])
        # The keys that say what the dollars are counted on stay on the remembered run.
        self.assertEqual(_stats(fits, "a.pine", "A")["trades_on"], "MES")

    def test_the_suggestions_name_the_new_stops(self):
        from futuresfund import risk_style

        for sentence in risk_style._PROPOSED.values():
            self.assertNotIn("$700", sentence)
            self.assertNotIn("1.4 percent", sentence)
            self.assertNotIn("1.5 percent", sentence)
        self.assertIn("starts at $500 and rises to $1,000", risk_style._PROPOSED["loss-past-stop"])
        self.assertIn("caps at $1,000", risk_style._proposed("drawdown-before-profit"))



# Counting on the micro is switched off on the desk (micro_account.COUNT_ON_MICRO, owner 2026-11-12).
# These tests keep checking that switchable workflow, so they turn it on for this module.
_SAVED_SWITCH = None


def setUpModule():
    global _SAVED_SWITCH
    from futuresfund import micro_account

    _SAVED_SWITCH = micro_account.COUNT_ON_MICRO
    micro_account.COUNT_ON_MICRO = True


def tearDownModule():
    from futuresfund import micro_account

    micro_account.COUNT_ON_MICRO = _SAVED_SWITCH


if __name__ == "__main__":
    unittest.main()

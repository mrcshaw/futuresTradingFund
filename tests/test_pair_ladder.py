"""The ladder of pairs, the $1,000 cap on every path, the opening-run rule and the window clock moves
(docs/one_shot_2to1_implementation_spec.md, section 5)."""

import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import learn
from futuresfund import research_rules as rr
from futuresfund import risk_style

SPANS = [(9 * 60 + 30, 10 * 60 + 30), (18 * 60, 19 * 60)]   # 09:30-10:30 and 18:00-19:00, as volume_clock.hours gives them
# The owner's one-shot boxes (spec 1.2): the profit and profit factor boxes off, 43 percent won, 150 trades, the
# bracket, the stop ceiling, the realised ratio and the shape on. Written into the test's own book, because
# tests/__init__.py keeps the older numbers (the profit box on) as the fixture behind book.ACCEPTANCE_DEFAULTS.
ONE_SHOT_BOXES = {
    "use_profit": False, "use_factor": False, "use_win_rate": True, "win_rate": 43.0, "use_trades": True, "min_trades": 150,
    "use_drawdown": True, "risk_cap": 5000.0, "max_fall": 25000.0, "max_micros": 10, "micro_commission": 1.0,
    "use_bracket": True, "bracket": 2.0, "use_stop_cap": True, "stop_cap": 1000.0, "use_realised": True, "realised": 1.7,
    "use_shape": True, "drawdown_times": 4.0,
}


@contextlib.contextmanager
def _book_with(acceptance: dict):
    """A temporary book holding these acceptance boxes, so neither the owner's saved boxes nor the test fixture's
    defaults decide the pass."""
    from futuresfund import book as bookmod

    folder = tempfile.TemporaryDirectory()
    try:
        path = Path(folder.name) / "book.json"
        path.write_text(json.dumps({"strategy_acceptance": acceptance}), encoding="utf-8")
        with mock.patch.object(bookmod, "BOOK_PATH", path):
            yield
    finally:
        folder.cleanup()


class PairLadderTests(unittest.TestCase):
    def test_the_ladder_and_its_order(self):
        self.assertEqual(rr.STOP_LADDER, (100.0, 250.0, 500.0, 750.0, 1000.0))
        self.assertEqual(rr.TARGET_MULTIPLES, (2.0, 2.5, 3.0))
        self.assertEqual(rr.PAIR_LADDER[:4], ((100.0, 2.0), (100.0, 2.5), (100.0, 3.0), (250.0, 2.0)))
        self.assertEqual(len(rr.PAIR_LADDER), 15)
        self.assertEqual(rr.PAIR_LADDER[-1], (1000.0, 3.0))
        self.assertEqual(rr.STOP_LADDER[-1], risk_style.STOP_CAP)
        self.assertEqual(rr.targets_for(250), (500.0, 625.0, 750.0))
        self.assertEqual((rr.TARGET_LADDER[0], rr.TARGET_LADDER[-1]), (200.0, 3000.0))
        # A micro chart's stops are a tenth; the $10 stop pairs with $20, so no micro take profit is filtered away.
        self.assertEqual(rr.MICRO_STOP_LADDER, (10.0, 25.0, 50.0, 75.0, 100.0))
        self.assertEqual(rr.pair_ladder("MNQ")[:3], ((10.0, 2.0), (10.0, 2.5), (10.0, 3.0)))
        self.assertEqual(rr.MICRO_TARGET_LADDER[0], 20.0)
        self.assertEqual(rr.opening_target("ES"), 200.0)
        self.assertEqual(rr.opening_target("MES"), 20.0)
        # Crude has no wider cap any more.
        self.assertEqual(rr.WIDE_STOP_CAPS, {})
        self.assertIsNone(rr.wide_stop_cap("CL"))
        self.assertEqual(rr.stop_ladder("CL"), rr.STOP_LADDER)
        self.assertEqual(rr.exit_ladder("stop_dollars"), [100.0, 250.0, 500.0, 750.0, 1000.0])
        self.assertEqual(rr.exit_ladder("w2_stop_dollars"), [100.0, 250.0, 500.0, 750.0, 1000.0])
        self.assertEqual(rr.exit_ladder("tp_dollars", stop=500), [1000.0, 1250.0, 1500.0])
        self.assertEqual(rr.exit_ladder("stop_pct"), [0.2, 0.5, 1.0, 1.5, 2.0])
        self.assertEqual(rr.exit_ladder("tp_pct", stop=0.2), [0.4, 0.5, 0.6])
        self.assertEqual(rr.exit_ladder("target_mult"), [2.0, 2.5, 3.0])
        self.assertEqual(rr.exit_ladder("stop_pts"), [])
        self.assertEqual(rr.next_rung("stop_dollars", 750), 1000.0)
        self.assertIsNone(rr.next_rung("stop_dollars", 1000))
        self.assertEqual([rr.snap_multiple(ratio) for ratio in (1.2, 2.2, 2.3, 2.25, 2.75, 4.0)], [2.0, 2.0, 2.5, 2.0, 2.5, 3.0])
        self.assertEqual((rr.next_multiple(2.0), rr.next_multiple(3.0), rr.previous_multiple(2.0), rr.previous_multiple(3.0)), (2.5, None, None, 2.5))
        text = rr.ladder_text("ES")
        self.assertIn("$100, $250, $500, $750, and $1,000", text)
        self.assertIn("2.0, 2.5, and 3.0 times the stop", text)
        self.assertIn("$10, $25, $50, $75, and $100", rr.ladder_text("MNQ"))

    def test_the_cap_on_every_path(self):
        from futuresfund.strategy import fit_stop_maxval, lift_stop_maxval

        self.assertEqual(risk_style.STOP_CAP, 1000.0)
        self.assertEqual(risk_style.STOP_PCT_CAP, 2.0)
        for root in ("ES", "CL", "GC", "NQ", "SI", "NG", "CL1!", "NYMEX:CL1!"):
            self.assertEqual(risk_style.stop_cap(root), 1000.0, root)
        for root in ("MES", "MNQ", "M2K", "MNQ1!"):
            self.assertEqual(risk_style.stop_cap(root), 100.0, root)
        with risk_style.live_copy():
            self.assertEqual(risk_style.stop_cap("CL"), risk_style.LIVE_STOP_CAP)
        self.assertEqual(rr.exit_cap("stop_dollars"), 1000.0)
        self.assertEqual(rr.exit_cap("w2_stop_dollars"), 1000.0)
        self.assertEqual(rr.exit_cap("stop_pct"), 2.0)
        self.assertEqual(rr.exit_cap("target_mult"), 3.0)
        self.assertIsNone(rr.exit_cap("ev_stop_ceiling"))
        with mock.patch("futuresfund.session_reach.session_reach", return_value=None):
            with rr.chart_root("CL"):
                self.assertEqual(rr.exit_cap("stop_dollars"), 1000.0)
                self.assertEqual(rr.exit_cap("tp_dollars"), 3000.0)
                capped = rr._cap_dollars({"stop_dollars": 12000, "w2_stop_dollars": 2500, "ev_stop_ceiling": 8000, "tp_dollars": 9000})
                self.assertEqual((capped["stop_dollars"], capped["w2_stop_dollars"], capped["ev_stop_ceiling"]), (1000, 1000, 1000))
                # A ceiling of 0 means no ceiling and is left alone.
                self.assertEqual(rr._cap_dollars({"ev_stop_ceiling": 0})["ev_stop_ceiling"], 0)
            with rr.chart_root("MES"):
                self.assertEqual(rr.exit_cap("stop_dollars"), 100.0)
                self.assertEqual(rr.exit_cap("tp_dollars"), 300.0)
                self.assertEqual(rr._cap_dollars({"stop_dollars": 250})["stop_dollars"], 100)
        # Every engine run: merge_risk clamps the stop at the cap of the chart it runs on and leaves the take profit.
        self.assertEqual(risk_style.merge_risk({"stop_dollars": 6400}, "ES")["stop_dollars"], 1000.0)
        self.assertEqual(risk_style.merge_risk({"stop_dollars": 900}, "ES")["stop_dollars"], 900)
        self.assertEqual(risk_style.merge_risk({"stop_dollars": 400}, "MES")["stop_dollars"], 100.0)
        self.assertEqual(risk_style.merge_risk({"stop_pct": 12}, "ES")["stop_dollars"], 1000.0)
        self.assertEqual(risk_style.merge_risk({"stop_dollars": 1000, "tp_dollars": 9000}, "ES")["tp_dollars"], 9000)
        # A percent stop on a micro chart is held at the micro cap too: 2 percent of $50,000 is $1,000, ten times the
        # $100 a micro may risk, and the percent follows the dollars down.
        micro_pct = risk_style.merge_risk({"stop_pct": 2.0}, "MES")
        self.assertEqual((micro_pct["stop_dollars"], micro_pct["stop_pct"]), (100.0, 0.2))
        self.assertEqual(risk_style.merge_risk({"stop_pct": 1.0}, "MES")["stop_dollars"], 100.0)
        self.assertEqual(risk_style.merge_risk({"stop_pct": 1.5}, "ES")["stop_dollars"], 750.0)
        # The run copy and the handout: a stop maxval above the cap is lowered, a missing or lower one raised.
        self.assertEqual(fit_stop_maxval('stop_dollars = input.int(100, "Stop ($)", minval=10, maxval=5000)\n'), 'stop_dollars = input.int(100, "Stop ($)", minval=10, maxval=1000)\n')
        self.assertEqual(fit_stop_maxval('stop_dollars = input.int(100, "Stop ($)", minval=10, maxval=10000)\n', "CL"), 'stop_dollars = input.int(100, "Stop ($)", minval=10, maxval=1000)\n')
        self.assertEqual(fit_stop_maxval('stop_dollars = input.int(250, "Stop ($)", minval=10, maxval=700, step=10)\n'), 'stop_dollars = input.int(250, "Stop ($)", minval=10, maxval=1000, step=10)\n')
        self.assertEqual(fit_stop_maxval('stop_dollars = input.int(900, "Stop ($)", minval=50)\n'), 'stop_dollars = input.int(900, "Stop ($)", minval=50, maxval=1000)\n')
        self.assertEqual(fit_stop_maxval('w2_stop_dollars = input.int(500, "Stop ($), window 2", minval=10, maxval=5000, step=10)\n'), 'w2_stop_dollars = input.int(500, "Stop ($), window 2", minval=10, maxval=1000, step=10)\n')
        # A default above the lowered maxval comes down with it, so the script stays legal in TradingView.
        self.assertEqual(fit_stop_maxval('stop_dollars = input.int(1250, "Stop ($)", minval=10, maxval=5000)\n'), 'stop_dollars = input.int(1000, "Stop ($)", minval=10, maxval=1000)\n')
        # A written-in maxval lowers a default above the cap too, and the defval= form is read: the default never
        # sits above the maxval, which TradingView refuses.
        self.assertEqual(fit_stop_maxval('stop_dollars = input.int(1250, "Stop ($)", minval=10)\n'), 'stop_dollars = input.int(1000, "Stop ($)", minval=10, maxval=1000)\n')
        self.assertEqual(fit_stop_maxval('stop_dollars = input.int(defval=1250, title="Stop ($)", minval=10, maxval=5000)\n'), 'stop_dollars = input.int(defval=1000, title="Stop ($)", minval=10, maxval=1000)\n')
        self.assertEqual(fit_stop_maxval('stop_dollars = input.int(defval=1250, title="Stop ($)", minval=10)\n'), 'stop_dollars = input.int(defval=1000, title="Stop ($)", minval=10, maxval=1000)\n')
        self.assertEqual(fit_stop_maxval('stop_dollars = input.int(defval=500, title="Stop ($)", minval=10)\n'), 'stop_dollars = input.int(defval=500, title="Stop ($)", minval=10, maxval=1000)\n')
        # On a micro chart the cap is $100.
        self.assertEqual(fit_stop_maxval('stop_dollars = input.int(50, "Stop ($)", minval=10, maxval=5000)\n', "MES"), 'stop_dollars = input.int(50, "Stop ($)", minval=10, maxval=100)\n')
        # A take profit's maxval is lifted to 3.0 times the cap so it can follow the stop; a higher one stays.
        self.assertEqual(fit_stop_maxval('tp_dollars = input.int(500, "Take Profit ($)", minval=10, maxval=2000)\n'), 'tp_dollars = input.int(500, "Take Profit ($)", minval=10, maxval=3000)\n')
        for line in (
            'tp_dollars = input.int(500, "Take Profit ($)", minval=10, maxval=25000)\n',
            'tp_dollars = input.int(500, "Take Profit ($)", minval=10)\n',
            'stop_dollars = input.float(2.0, "Stop", minval=0.5, maxval=10)\n',          # a multiple, not dollars
            'stop_loss = input.int(40, "Stop Loss (points)", minval=5, maxval=200)\n',   # its title does not say dollars
            'stop_pct = input.float(1.0, "Stop (%)", minval=0.1, maxval=1.4)\n',
            'ev_stop_ceiling = input.int(800, "Evening stop ceiling ($)", minval=0, maxval=10000)\n',  # capped by the search, not rewritten
            'stop_dollars = input.int(900, "Stop ($)", minval=10, maxval=1000)\n',
        ):
            self.assertEqual(fit_stop_maxval(line), line, line)
        self.assertEqual(lift_stop_maxval('stop_dollars = input.int(100, "Stop ($)", minval=10, maxval=5000)\n'), 'stop_dollars = input.int(100, "Stop ($)", minval=10, maxval=1000)\n')
        # The live copy carries the research cap in its text too: the trader runs the copy research proved, text for
        # text, and the live values are held by merge_risk (live_trading.live_script), not by the input's maxval.
        with risk_style.live_copy():
            self.assertEqual(fit_stop_maxval('stop_dollars = input.int(100, "Stop ($)", minval=10, maxval=5000)\n'), 'stop_dollars = input.int(100, "Stop ($)", minval=10, maxval=1000)\n')

    def test_hold_reward_keeps_every_plan_a_pair(self):
        self.assertEqual(rr.hold_reward({"stop_dollars": 1000, "tp_dollars": 900}), {"stop_dollars": 1000, "tp_dollars": 2000})
        self.assertEqual(rr.hold_reward({"stop_dollars": 1000, "tp_dollars": 3500}), {"stop_dollars": 1000, "tp_dollars": 3000})
        self.assertEqual(rr.hold_reward({"stop_dollars": 1000, "tp_dollars": 2500}), {"stop_dollars": 1000, "tp_dollars": 2500})
        # A stop above the cap comes down to it and keeps the bracket it asked for: 6,400 with 7,000 is under 2-to-1, so 2.0.
        self.assertEqual(rr.hold_reward({"stop_dollars": 6400, "tp_dollars": 7000}), {"stop_dollars": 1000, "tp_dollars": 2000})
        self.assertEqual(rr.hold_reward({"stop_dollars": 5000, "tp_dollars": 12500}), {"stop_dollars": 1000, "tp_dollars": 2500})
        self.assertEqual(rr.hold_reward({"stop_dollars": 100.0, "tp_dollars": 100.0}), {"stop_dollars": 100.0, "tp_dollars": 200.0})
        self.assertEqual(rr.hold_reward({"stop_pct": 0.1, "tp_pct": 1.0}), {"stop_pct": 0.1, "tp_pct": 0.3})
        self.assertEqual(rr.hold_reward({"stop_pct": 12.0, "tp_pct": 1.0}), {"stop_pct": 2.0, "tp_pct": 4.0})
        self.assertEqual(rr.hold_reward({"stop_points": 10, "take_profit_points": 80}), {"stop_points": 10, "take_profit_points": 30})
        self.assertEqual(rr.hold_reward({"stop_dollars": 500, "target_mult": 2.2}), {"stop_dollars": 500, "target_mult": 2.0})
        self.assertEqual(rr.hold_reward({"stop_dollars": 500, "target_mult": 3.7}), {"stop_dollars": 500, "target_mult": 3.0})
        held = rr.hold_reward({"stop_dollars": 1500, "target_mult": 1.0, "w2_stop_dollars": 1200, "ev_stop_ceiling": 8000, "length": 10})
        self.assertEqual(held, {"stop_dollars": 1000, "target_mult": 2.0, "w2_stop_dollars": 1000, "ev_stop_ceiling": 1000, "length": 10})
        self.assertIsInstance(rr.hold_reward({"stop_dollars": 250, "tp_dollars": 300})["tp_dollars"], int)
        # The session reach: the multiple comes down first, then the stop, and the pair stays a pair.
        with mock.patch("futuresfund.session_reach.session_reach", return_value=1200.0), rr.chart_root("SI"):
            self.assertEqual(rr.hold_reward({"stop_dollars": 500.0, "tp_dollars": 1500.0}), {"stop_dollars": 500.0, "tp_dollars": 1000.0})
            self.assertEqual(rr.hold_reward({"stop_dollars": 750.0, "tp_dollars": 1500.0}), {"stop_dollars": 500.0, "tp_dollars": 1000.0})
            self.assertEqual(rr.exit_cap("tp_dollars"), 1200.0)
            # A template pair walks the reach the same way: $1,000 at 3.0 is $3,000, so the multiple comes down to 2.0,
            # then the stop to $500, the highest rung whose 2.0 pair the session can reach.
            self.assertEqual(rr.hold_reward({"stop_dollars": 1000, "target_mult": 3.0}), {"stop_dollars": 500, "target_mult": 2.0})
            self.assertEqual(rr.hold_reward({"stop_dollars": 500, "target_mult": 3.0}), {"stop_dollars": 500, "target_mult": 2.0})
            self.assertEqual(rr.hold_reward({"stop_dollars": 250, "target_mult": 3.0}), {"stop_dollars": 250, "target_mult": 3.0})
            # exit_cap reads the multiple's reach from the pair's dollar stop; a percent stop has no dollars to measure.
            self.assertEqual((rr.exit_cap("target_mult"), rr.exit_cap("target_mult", stop=250), rr.exit_cap("target_mult", stop=500), rr.exit_cap("target_mult", stop=1000)), (3.0, 3.0, 2.0, 2.0))
            self.assertEqual(rr.hold_reward({"stop_pct": 2.0, "target_mult": 3.0}), {"stop_pct": 2.0, "target_mult": 3.0})
        with mock.patch("futuresfund.session_reach.session_reach", return_value=1200.0) as reach:
            self.assertEqual(rr.hold_reward({"stop_dollars": 750.0, "tp_dollars": 1500.0}), {"stop_dollars": 750.0, "tp_dollars": 1500.0})
            self.assertEqual(rr.hold_reward({"stop_dollars": 1000, "target_mult": 3.0}), {"stop_dollars": 1000, "target_mult": 3.0})
            self.assertEqual(rr.exit_cap("target_mult", stop=1000), 3.0)
        reach.assert_not_called()
        clamped = learn._clamp_plan({"stop_dollars": 5600.0, "tp_dollars": 6000.0, "length": 10}, {})
        self.assertEqual(clamped, {"stop_dollars": 1000.0, "tp_dollars": 2000.0, "length": 10})
        # A pair with a stop of nothing is refused: there is no bracket to hold, so no mover takes it as held. The
        # readers that need a plan back get the settings as written, and the opening rule puts the stop on the ladder.
        self.assertIsNone(rr.hold_reward({"stop_dollars": 0, "tp_dollars": 100}))
        self.assertIsNone(rr.hold_reward({"stop_pct": 0, "tp_pct": 0}))
        self.assertEqual(rr.prepare_research({"stop_dollars": 0, "tp_dollars": 100, "length": 5}), {"stop_dollars": 0, "tp_dollars": 100, "length": 5})
        self.assertEqual(learn._clamp_plan({"stop_dollars": 0, "tp_dollars": 100}, {}), {"stop_dollars": 0, "tp_dollars": 100})
        self.assertEqual(learn._start_on_the_ladder({"stop_dollars": 0, "tp_dollars": 100}), {"stop_dollars": 100, "tp_dollars": 200})

    def test_the_opening_run_rule(self):
        opened = learn._start_on_the_ladder
        # A script's own pair stands when its stop is at or under the cap and its take profit at least twice the stop.
        self.assertEqual(opened({"stop_dollars": 1000.0, "tp_dollars": 2000.0, "length": 20}), {"stop_dollars": 1000.0, "tp_dollars": 2000.0, "length": 20})
        self.assertEqual(opened({"stop_dollars": 500, "tp_dollars": 1250}), {"stop_dollars": 500, "tp_dollars": 1250})
        self.assertEqual(opened({"stop_dollars": 1000, "tp_dollars": 2200}), {"stop_dollars": 1000, "tp_dollars": 2000})
        # Any other pair opens at the first rung.
        self.assertEqual(opened({"stop_dollars": 4000.0, "tp_dollars": 5000.0}), {"stop_dollars": 100.0, "tp_dollars": 200.0})
        self.assertEqual(opened({"stop_dollars": 300.0, "tp_dollars": 400.0}), {"stop_dollars": 100.0, "tp_dollars": 200.0})
        self.assertEqual(opened({"stop_dollars": 500, "target_mult": 1.5}), {"stop_dollars": 100, "target_mult": 2.0})
        self.assertEqual(opened({"stop_pct": 5.0, "tp_pct": 6.0}), {"stop_pct": 0.2, "tp_pct": 0.4})
        self.assertEqual(opened({"stop_pct": 0.5, "tp_pct": 1.0}), {"stop_pct": 0.5, "tp_pct": 1.0})
        with rr.chart_root("MES"):
            self.assertEqual(opened({"stop_dollars": 250, "tp_dollars": 500, "length": 14}), {"stop_dollars": 10, "tp_dollars": 20, "length": 14})
            self.assertEqual(opened({"stop_dollars": 50, "tp_dollars": 100}), {"stop_dollars": 50, "tp_dollars": 100})
        # A second window's stop keeps its value under the cap and opens at the first rung above it.
        self.assertEqual(opened({"stop_dollars": 500, "w2_stop_dollars": 1200, "target_mult": 2.0}), {"stop_dollars": 500, "w2_stop_dollars": 100, "target_mult": 2.0})
        self.assertEqual(opened({"stop_dollars": 1500, "w2_stop_dollars": 500, "target_mult": 2.0}), {"stop_dollars": 100, "w2_stop_dollars": 500, "target_mult": 2.0})
        # The evening script's ceiling is not a stop on the ladder: kept under the cap, capped above it.
        self.assertEqual(opened({"stop_dollars": 1000, "tp_dollars": 2000, "ev_stop_ceiling": 800}), {"stop_dollars": 1000, "tp_dollars": 2000, "ev_stop_ceiling": 800})
        self.assertEqual(opened({"stop_dollars": 1000, "tp_dollars": 2000, "ev_stop_ceiling": 8000})["ev_stop_ceiling"], 1000)
        # A stop with no take profit keeps its value under the cap.
        self.assertEqual(opened({"stop_dollars": 2500.0, "length": 10}), {"stop_dollars": 100.0, "length": 10})
        self.assertEqual(opened({"stop_dollars": 700.0, "length": 10}), {"stop_dollars": 700.0, "length": 10})
        with rr.chart_root("ES"):
            self.assertEqual(rr.opening_stop_value("stop_dollars", 4400), 100)
            self.assertEqual(rr.opening_stop_value("stop_dollars", 700), 700)
            self.assertEqual(rr.opening_stop_value("sl_dollars", 1400.0), 100.0)
            self.assertEqual(rr.opening_stop_value("tp_dollars", 500), 500)
            self.assertEqual(rr.opening_stop_value("ev_stop_ceiling", 800), 800)
            self.assertEqual(rr.opening_stop_value("stop_pct", 5.0), 0.2)
            self.assertEqual(rr.opening_stop_value("stop_dollars", 700, params={"stop_dollars": 700, "tp_dollars": 900}), 100)

    def test_the_stop_and_target_movers_keep_the_pair(self):
        first = learn._raise_stop_hundred({"stop_dollars": 500.0, "tp_dollars": 1500.0}, "stop_dollars", set(), 50000)
        self.assertEqual(first, {"stop_dollars": 750.0, "tp_dollars": 2250.0})
        self.assertIsNone(learn._raise_stop_hundred({"stop_dollars": 1000.0, "tp_dollars": 2000.0}, "stop_dollars", set(), 50000))
        self.assertEqual(learn._raise_stop_hundred({"stop_dollars": 500, "target_mult": 2.5}, "stop_dollars", set(), 50000), {"stop_dollars": 750, "target_mult": 2.5})
        self.assertEqual(learn._raise_stop_hundred({"stop_dollars": 500, "w2_stop_dollars": 250, "target_mult": 2.0}, "w2_stop_dollars", set(), 50000)["w2_stop_dollars"], 500)
        self.assertIsNone(learn._raise_stop_hundred({"stop_dollars": 500, "tp_dollars": 1000, "ev_stop_ceiling": 800}, "ev_stop_ceiling", set(), 50000))
        self.assertEqual(learn._raise_target_hundred({"stop_dollars": 500.0, "tp_dollars": 1000.0}, "tp_dollars", set(), 50000)["tp_dollars"], 1250.0)
        self.assertEqual(learn._raise_target_hundred({"stop_dollars": 500.0, "tp_dollars": 1250.0}, "tp_dollars", set(), 50000)["tp_dollars"], 1500.0)
        self.assertIsNone(learn._raise_target_hundred({"stop_dollars": 500.0, "tp_dollars": 1500.0}, "tp_dollars", set(), 50000))
        self.assertEqual(learn._raise_target_hundred({"stop_dollars": 500, "target_mult": 2.0}, "target_mult", set(), 50000), {"stop_dollars": 500, "target_mult": 2.5})
        self.assertIsNone(learn._raise_target_hundred({"stop_dollars": 500, "tp_dollars": 1000, "ev_target_mult": 2.0}, "ev_target_mult", set(), 50000))
        self.assertEqual(learn._lower_exit({"stop_dollars": 500, "tp_dollars": 1500}, "tp_dollars", set()), {"stop_dollars": 500, "tp_dollars": 1250})
        self.assertIsNone(learn._lower_exit({"stop_dollars": 500, "tp_dollars": 1000}, "tp_dollars", set()))
        self.assertEqual(learn._raise_exit({"stop_dollars": 500, "tp_dollars": 1000}, "stop_dollars", set()), {"stop_dollars": 750, "tp_dollars": 1500})
        self.assertEqual(rr.focus_keys({"stop_dollars": 500, "tp_dollars": 1000}, {"stop_dollars": 750, "tp_dollars": 1500}), ["stop_dollars"])
        self.assertEqual(rr.focus_keys({"stop_dollars": 500, "tp_dollars": 1500}, {"stop_dollars": 750, "tp_dollars": 2250}), ["stop_dollars"])
        self.assertEqual(rr.focus_keys({"stop_dollars": 500, "tp_dollars": 1000}, {"stop_dollars": 500, "tp_dollars": 1250}), ["tp_dollars"])
        self.assertEqual(rr.focus_keys({"stop_dollars": 500, "target_mult": 2.0}, {"stop_dollars": 750, "target_mult": 2.5}), ["stop_dollars", "target_mult"])

    @staticmethod
    def _walk(opening: dict, best: dict | None = None) -> list[dict]:
        """Every plan the sweep gives after the opening, fed back as _exit_phase_plan feeds it: the runs so far as history."""
        history = [dict(opening)]
        seen = {learn._key(opening)}
        while True:
            plan = learn._next_sweep(history[-1], seen, None, 50000, best=best, history=history)
            if plan is None:
                return history[1:]
            seen.add(learn._key(plan))
            history.append(plan)

    def test_the_sweep_walks_the_fifteen_pairs_and_leaves_the_evening_inputs_alone(self):
        opening = {"stop_dollars": 1000, "tp_dollars": 2000, "ev_stop_ceiling": 800, "ev_target_mult": 2.0, "ev_stop_pct": 10.0, "length": 5}
        with mock.patch("futuresfund.session_reach.session_reach", return_value=None):
            walk = self._walk(opening)
        for plan in walk:
            self.assertEqual((plan["ev_stop_ceiling"], plan["ev_target_mult"], plan["ev_stop_pct"], plan["length"]), (800, 2.0, 10.0, 5))
        # The opening pair ($1,000 at 2.0) was measured already, so fourteen more, in ladder order.
        self.assertEqual([(plan["stop_dollars"], plan["tp_dollars"]) for plan in walk],
                         [(100, 200), (100, 250), (100, 300), (250, 500), (250, 625), (250, 750), (500, 1000), (500, 1250), (500, 1500),
                          (750, 1500), (750, 1875), (750, 2250), (1000, 2500), (1000, 3000)])
        # A pair the session cannot reach is skipped.
        with mock.patch("futuresfund.session_reach.session_reach", return_value=1200.0), rr.chart_root("SI"):
            reached = self._walk({"stop_dollars": 100, "tp_dollars": 200})
        self.assertEqual([(plan["stop_dollars"], plan["tp_dollars"]) for plan in reached],
                         [(100, 250), (100, 300), (250, 500), (250, 625), (250, 750), (500, 1000)])
        # A template pair the session cannot reach is skipped the same way: no engine attempt on $500 at 2.5 and up.
        with mock.patch("futuresfund.session_reach.session_reach", return_value=1200.0), rr.chart_root("SI"):
            template = self._walk({"stop_dollars": 100, "target_mult": 2.0})
        self.assertEqual([(plan["stop_dollars"], plan["target_mult"]) for plan in template],
                         [(100, 2.5), (100, 3.0), (250, 2.0), (250, 2.5), (250, 3.0), (500, 2.0)])
        # A template script: target_mult walks the multiples, then the second window's stop walks the rungs on the best pair.
        opening = {"stop_dollars": 500, "w2_stop_dollars": 500, "target_mult": 2.0, "length": 5}
        with mock.patch("futuresfund.session_reach.session_reach", return_value=None):
            walk = self._walk(opening, best=dict(opening))
        pairs = [(plan["stop_dollars"], plan["target_mult"]) for plan in walk if plan["w2_stop_dollars"] == 500]
        seconds = [plan for plan in walk if plan["w2_stop_dollars"] != 500]
        self.assertEqual(len(pairs), 14)
        self.assertEqual(pairs[:3], [(100, 2.0), (100, 2.5), (100, 3.0)])
        self.assertEqual([plan["w2_stop_dollars"] for plan in seconds], [100, 250, 750, 1000])
        self.assertTrue(all((plan["stop_dollars"], plan["target_mult"]) == (500, 2.0) for plan in seconds))
        # The pairs come first, the second stop after them.
        self.assertEqual(walk[:14], [plan for plan in walk if plan["w2_stop_dollars"] == 500])

    def test_the_search_measures_the_opening_pair_then_every_pair_of_the_ladder(self):
        seen = []

        def execute(params):
            seen.append((params.get("stop_dollars"), params.get("tp_dollars"), params.get("length")))
            # The result answers both the stop and the take profit, so no exit move is set aside as one that changes nothing.
            return {"net_profit": -float(params["stop_dollars"]) + float(params["tp_dollars"]) / 10.0, "max_drawdown": 200.0, "trades": 8, "days": 20}

        with mock.patch("futuresfund.session_reach.session_reach", return_value=None):
            learn._search({"stop_dollars": 250, "tp_dollars": 3000, "length": 20}, execute, 50000, 18, None, None, None, extras=False)
        # The script's own pair stands at the opening, its 12-to-1 take profit snapped to 3.0 times the stop.
        self.assertEqual(seen[0], (250, 750, 20))
        measured = {(stop, tp) for stop, tp, _length in seen[:15]}
        self.assertEqual(measured, {(int(stop), int(stop * times)) for stop, times in rr.PAIR_LADDER})
        self.assertTrue(all(length == 20 for _stop, _tp, length in seen[:15]))
        self.assertTrue(all(stop <= 1000 and tp <= 3 * stop + 1e-9 and tp >= 2 * stop - 1e-9 for stop, tp, _length in seen))

    def test_probe_steps_and_step_one_keep_the_pair(self):
        anchor = {"stop_dollars": 500, "tp_dollars": 1250, "length": 10}
        self.assertEqual(learn._probe_steps("stop_dollars", 500, anchor=anchor), [{"stop_dollars": 750, "tp_dollars": 1875}, {"stop_dollars": 250, "tp_dollars": 625}])
        self.assertEqual(learn._probe_steps("stop_dollars", 500, anchor=anchor, dramatic=True), [{"stop_dollars": 1000, "tp_dollars": 2500}, {"stop_dollars": 100, "tp_dollars": 250}])
        self.assertEqual(learn._probe_steps("tp_dollars", 1250, anchor=anchor), [1500, 1000])
        self.assertEqual(learn._probe_steps("target_mult", 2.5, anchor={"stop_dollars": 500, "target_mult": 2.5}), [3.0, 2.0])
        self.assertEqual(learn._probe_steps("w2_stop_dollars", 500, anchor={"stop_dollars": 500, "w2_stop_dollars": 500, "target_mult": 2.0}), [750, 250])
        self.assertEqual(learn._probe_steps("stop_dollars", 1000, anchor={"stop_dollars": 1000, "tp_dollars": 3000}), [{"stop_dollars": 750, "tp_dollars": 2250}])
        # A stop alone, with no pair, still walks its rungs.
        self.assertEqual(learn._probe_steps("stop_dollars", 500), [750, 250])
        # _step_one takes the two-key plan: the stop and the take profit that follows it.
        plan = learn._step_one(anchor, "stop_dollars", None, None, 1, set())
        self.assertEqual(plan, {"stop_dollars": 750, "tp_dollars": 1875, "length": 10})
        onward = learn._step_one(plan, "stop_dollars", 500, 750, 1, {learn._key(plan)})
        self.assertEqual(onward, {"stop_dollars": 1000, "tp_dollars": 2500, "length": 10})
        back = learn._step_one(anchor, "stop_dollars", 500, 750, -1, {learn._key(plan), learn._key(anchor)})
        self.assertEqual(back, {"stop_dollars": 250, "tp_dollars": 625, "length": 10})
        self.assertEqual(learn._step_one(anchor, "tp_dollars", None, None, 1, set()), {"stop_dollars": 500, "tp_dollars": 1500, "length": 10})
        self.assertEqual(learn._step_one(anchor, "tp_dollars", 1000, 1250, -1, set()), {"stop_dollars": 500, "tp_dollars": 1000, "length": 10})
        # The one changed key the climb reads is the stop.
        self.assertEqual(learn._focus_name({"params": anchor}, {"params": plan}), "stop_dollars")
        # A multiple the session cannot reach is not offered for a template pair.
        with mock.patch("futuresfund.session_reach.session_reach", return_value=1200.0), rr.chart_root("SI"):
            self.assertEqual(learn._probe_steps("target_mult", 2.0, anchor={"stop_dollars": 500, "target_mult": 2.0}), [])
            self.assertEqual(learn._probe_steps("target_mult", 2.0, anchor={"stop_dollars": 250, "target_mult": 2.0}), [2.5])
            self.assertEqual(learn._probe_steps("target_mult", 2.5, anchor={"stop_dollars": 250, "target_mult": 2.5}), [3.0, 2.0])
            self.assertIsNone(learn._step_one({"stop_dollars": 500, "target_mult": 2.0, "length": 10}, "target_mult", None, None, 1, set()))

    def test_a_passing_opening_keeps_its_pair_with_the_profit_box_off(self):
        from futuresfund.book import strategy_acceptance
        from futuresfund.objective import acceptance_misses

        origin = {"stop_dollars": 500, "tp_dollars": 1000, "length": 20}
        passing = {"params": dict(origin), "net_profit": 30000.0, "max_drawdown": 5000.0, "trades": 200, "win_rate": 50.0,
                   "profit_factor": 1.8, "stop_dollars": 500, "days": 250}
        failing = {**passing, "net_profit": -400.0}
        with _book_with(ONE_SHOT_BOXES):
            # The one-shot desk's boxes: the profit box is off, so the gate is the window's pass.
            self.assertFalse(strategy_acceptance()["use_profit"])
            self.assertEqual(acceptance_misses(passing), {})
            self.assertTrue(learn._meets_profit_acceptance(passing))
            self.assertFalse(learn._meets_profit_acceptance(failing))
            self.assertTrue(learn._opening_is_best([passing]))
            self.assertFalse(learn._opening_is_best([failing]))
            self.assertIsNone(learn._exit_phase_plan([passing], set(), None, None, 50000))
            kept = learn.next_plan(origin, [passing])
            walked = learn._exit_phase_plan([failing], set(), None, None, 50000)
        # A passing opening keeps its stop and take profit and moves another input; a failing one walks the ladder.
        self.assertEqual((kept["stop_dollars"], kept["tp_dollars"]), (500, 1000))
        self.assertNotEqual(kept["length"], 20)
        self.assertEqual((walked["stop_dollars"], walked["tp_dollars"]), (100, 200))

    def test_the_trade_loss_step_halves_the_stop_and_the_target_follows(self):
        with mock.patch("futuresfund.objective.trade_loss_ok", return_value=False):
            halved = learn._plan_inside_trade_loss([{"params": {"stop_dollars": 500, "tp_dollars": 1000, "length": 10}, "net_profit": 100.0}], set(), None, None)
            off_ladder = learn._plan_inside_trade_loss([{"params": {"stop_dollars": 750, "tp_dollars": 2250}, "net_profit": 100.0}], set(), None, None)
            template = learn._plan_inside_trade_loss([{"params": {"stop_dollars": 500, "target_mult": 2.5}, "net_profit": 100.0}], set(), None, None)
            alone = learn._plan_inside_trade_loss([{"params": {"stop_dollars": 500, "length": 10}, "net_profit": 100.0}], set(), None, None)
        # The stop is halved and the take profit follows at the pair's multiple, so the bracket stays what it was.
        self.assertEqual(halved, {"stop_dollars": 250, "tp_dollars": 500, "length": 10})
        self.assertEqual(off_ladder, {"stop_dollars": 375, "tp_dollars": 1125})
        self.assertEqual(template, {"stop_dollars": 250, "target_mult": 2.5})
        self.assertEqual(alone, {"stop_dollars": 250, "length": 10})
        self.assertEqual(rr.pair_multiple(off_ladder), 3.0)
        self.assertEqual(learn._clamp_plan(halved, {}), halved)

    def test_an_int_percent_pair_never_sweeps_to_a_zero_stop(self):
        # A percent pair declared as input.int: the $100 and $250 rungs (0.2 and 0.5 percent) round to 0 and are skipped.
        with mock.patch("futuresfund.session_reach.session_reach", return_value=None):
            walk = self._walk({"stop_pct": 1, "tp_pct": 2})
        self.assertTrue(walk)
        self.assertTrue(all(plan["stop_pct"] > 0 and plan["tp_pct"] > 0 for plan in walk), walk)
        self.assertEqual(walk[0], {"stop_pct": 1, "tp_pct": 3})
        self.assertEqual(walk[1], {"stop_pct": 2, "tp_pct": 4})


class NamesTests(unittest.TestCase):
    def test_a_name_is_a_stop_or_target_only_by_its_exact_name(self):
        for name in ("stop_dollars", "sl_dollars", "stop_loss", "stop_pct", "stop_pts", "w2_stop_dollars"):
            self.assertEqual(rr._exit_kind(name), "stop", name)
            self.assertTrue(learn._is_stop_name(name), name)
        for name in ("tp_dollars", "take_profit", "tp_pct", "tp_pts", "target_mult"):
            self.assertEqual(rr._exit_kind(name), "target", name)
            self.assertTrue(learn._is_target_name(name), name)
        for name in ("ev_stop_pct", "ev_stop_ceiling", "ev_target_mult", "stop_mult", "trail_stop", "max_stop", "tp_sl_ratio", "hard_tp_dollars", "stop_atr"):
            self.assertIsNone(rr._exit_kind(name), name)
            self.assertFalse(learn._is_exit_name(name), name)
        self.assertEqual(rr.exit_step("w2_stop_dollars"), 50.0)
        self.assertIsNone(rr.exit_step("target_mult"))
        self.assertIsNone(rr.exit_step("ev_target_mult"))
        self.assertIsNone(rr.exit_step("ev_stop_ceiling"))
        self.assertIsNone(rr.exit_step("stop_pts"))
        order = learn._adjustment_order({"length": 5, "ev_target_mult": 2.0, "target_mult": 2.0, "w2_stop_dollars": 500, "stop_dollars": 500, "ev_stop_ceiling": 800})
        self.assertEqual(order[:3], ["stop_dollars", "w2_stop_dollars", "target_mult"])

    def test_reward_pair_reads_target_mult_and_the_bracket_is_exact(self):
        self.assertEqual(rr.reward_pair({"stop_dollars": 500, "target_mult": 2.5}), ("stop_dollars", "target_mult"))
        self.assertEqual(rr.reward_pair({"stop_dollars": 500, "tp_dollars": 1250, "target_mult": 2.0}), ("stop_dollars", "tp_dollars"))
        self.assertEqual(rr.reward_pair({"stop_dollars": 500, "w2_stop_dollars": 500}), None)
        self.assertEqual(rr.pair_values({"stop_dollars": 500, "target_mult": 2.5}), (500.0, 1250.0))
        self.assertEqual(rr.bracket({"stop_dollars": 500, "target_mult": 2.5}), 2.5)
        self.assertEqual(rr.bracket({"stop_dollars": 500, "tp_dollars": 1100}), 2.2)
        self.assertEqual(rr.pair_multiple({"stop_dollars": 500, "tp_dollars": 1100}), 2.0)
        self.assertIsNone(rr.bracket({"stop_dollars": 0, "tp_dollars": 1100}))
        self.assertIsNone(rr.bracket({"length": 5}))

    def test_input_bounds_give_the_dollar_floor_to_every_stop_and_leave_the_multiple_its_own(self):
        facts = {"inputs": [
            {"name": "stop_dollars", "min": 250, "max": 1000, "default": 500},
            {"name": "w2_stop_dollars", "min": 250, "max": 1000, "default": 500},
            {"name": "target_mult", "min": 2.0, "max": 3.0, "default": 2.0},
            {"name": "w1_start", "min": 0, "max": 2359, "default": 930},
            {"name": "w1_minutes", "min": 5, "max": 720, "default": 60},
        ]}
        bounds = learn._input_bounds(facts)
        self.assertEqual(bounds["stop_dollars"], (10, 1000))
        self.assertEqual(bounds["w2_stop_dollars"], (10, 1000))
        self.assertEqual(bounds["target_mult"], (2.0, 3.0))
        self.assertEqual(bounds["w1_minutes"], (5, 720))


class WindowClockTests(unittest.TestCase):
    def test_clock_arithmetic_and_names(self):
        self.assertEqual((rr.clock_minutes(930), rr.clock_minutes(1800), rr.clock_minutes(2359)), (570, 1080, 1439))
        self.assertEqual((rr.clock_hhmm(570), rr.clock_hhmm(1440), rr.clock_hhmm(1435)), (930, 0, 2355))
        for name in ("w1_start", "w2_start", "flat_at", "eve_hhmm"):
            self.assertTrue(rr.is_clock_name(name), name)
        for name in ("w1_minutes", "sess_start_hr", "mid_mn", "exit_minutes"):
            self.assertFalse(rr.is_clock_name(name), name)
        self.assertTrue(rr.is_window_length("w1_minutes") and rr.is_window_length("w2_minutes"))
        self.assertFalse(rr.is_window_length("exit_minutes") or rr.is_window_length("ev_entry_minutes"))

    def test_a_window_start_never_leaves_the_clocks_hours(self):
        with mock.patch("futuresfund.volume_clock.hours", return_value=SPANS) as hours, rr.chart_root("NQ1!"):
            self.assertEqual(rr.window_spans(), SPANS)
            hours.assert_called_with("NQ")
            self.assertEqual(learn._clamp("w1_start", 930), 930)
            self.assertEqual(learn._clamp("w1_start", 932), 930)
            self.assertEqual(learn._clamp("w1_start", 1030), 1025)
            self.assertEqual(learn._clamp("w1_start", 1045), 1025)
            self.assertEqual(learn._clamp("w1_start", 1700), 1800)
            self.assertEqual(learn._clamp("w2_start", 2200), 1855)
            self.assertEqual(learn._clamp("w1_start", 700), 930)
            self.assertEqual(rr.clock_steps("w1_start", 930), [935, 940, 945])
            self.assertEqual(learn._probe_steps("w1_start", 1000), [1005, 955, 1010, 950, 1015, 945])
            self.assertEqual(rr.clock_steps("w1_start", 1000, dramatic=True), [1025, 930, 1800])
            self.assertEqual(learn._continue_step("w1_start", 950, 955), 1000)
            self.assertEqual(learn._continue_step("w1_start", 950, 955, dramatic=True), 1025)
            self.assertEqual(learn._reverse_step("w1_start", 950, 1000), 940)
            # A start the plan put outside the hours is pulled back inside by _clamp_plan, like every other plan.
            self.assertEqual(learn._clamp_plan({"w1_start": 1200, "length": 5}, {"w1_start": (0, 2359)})["w1_start"], 1025)
        # An unmeasured clock: the start stays where the script put it and the stepper offers nothing.
        with mock.patch("futuresfund.volume_clock.hours", return_value=[]), rr.chart_root("CL"):
            self.assertEqual(learn._clamp("w1_start", 1700), 1700)
            self.assertEqual(learn._clamp("w1_start", 1702), 1700)
            self.assertEqual(rr.clock_steps("w1_start", 930), [])
            self.assertEqual(learn._probe_steps("w1_start", 930), [])
        self.assertEqual(rr.window_spans(), [])

    def test_flat_at_stays_between_1600_and_1655_in_5_minute_steps(self):
        self.assertEqual(learn._clamp("flat_at", 1500), 1600)
        self.assertEqual(learn._clamp("flat_at", 1700), 1655)
        self.assertEqual(learn._clamp("flat_at", 1632), 1630)
        self.assertEqual(learn._clamp("flat_at", 1600), 1600)
        self.assertEqual(rr.clock_steps("flat_at", 1600), [1605, 1610, 1615])
        self.assertEqual(rr.clock_steps("flat_at", 1655), [1650, 1645, 1640])
        self.assertEqual(learn._probe_steps("flat_at", 1630), [1635, 1625, 1640, 1620, 1645, 1615])
        self.assertEqual(learn._clamp_plan({"flat_at": 1720}, {"flat_at": (1600, 1655)})["flat_at"], 1655)

    def test_the_hhmm_stepper_moves_in_5_minute_steps_and_carries_the_hour(self):
        with mock.patch("futuresfund.volume_clock.hours", return_value=[(9 * 60, 11 * 60)]), rr.chart_root("GC"):
            steps = rr.clock_steps("w1_start", 955)
            self.assertEqual(steps, [1000, 950, 1005, 945, 1010, 940])
            self.assertTrue(all(step % 100 < 60 and step % 5 == 0 for step in steps))
            self.assertEqual(learn._continue_step("w1_start", 945, 955), 1005)
            self.assertEqual(learn._reverse_step("w1_start", 945, 955), 935)
            self.assertEqual(learn._clamp("w1_start", 960), 1000)
            self.assertEqual(learn._clamp("w1_start", 1058), 1055)

    def test_window_lengths_move_in_15_minute_steps_inside_their_own_bounds(self):
        self.assertEqual(rr.length_steps("w1_minutes", 60), [75, 45, 90, 30, 105, 15])
        self.assertEqual(rr.length_steps("w2_minutes", 30), [45, 15, 60, 0, 75])
        self.assertEqual(rr.length_steps("w1_minutes", 30), [45, 15, 60, 75])
        self.assertEqual(rr.length_steps("w2_minutes", 0), [15, 30, 45])
        self.assertEqual(rr.length_steps("w2_minutes", 360, dramatic=True), [420, 300, 480, 240])
        self.assertEqual(learn._probe_steps("w1_minutes", 60), [75, 45, 90, 30, 105, 15])
        self.assertEqual(learn._continue_step("w1_minutes", 60, 75), 90)
        self.assertEqual(learn._continue_step("w1_minutes", 60, 75, dramatic=True), 135)
        self.assertEqual(learn._reverse_step("w1_minutes", 60, 75), 45)
        self.assertEqual(learn._reverse_step("w2_minutes", 30, 45), 15)
        self.assertEqual(learn._clamp_plan({"w1_minutes": 800}, {"w1_minutes": (5, 720)})["w1_minutes"], 720)
        self.assertEqual(learn._clamp_plan({"w2_minutes": 0}, {"w2_minutes": (0, 900)})["w2_minutes"], 0)

    def test_window_lengths_stay_on_the_grid_through_widen_and_force_new(self):
        # _clamp snaps a length to the 15-minute grid: w2_minutes may fall to 0, any other length is at least 15.
        self.assertEqual((learn._clamp("w1_minutes", 47), learn._clamp("w1_minutes", 59), learn._clamp("w1_minutes", 7)), (45, 60, 15))
        self.assertEqual((learn._clamp("w2_minutes", 343), learn._clamp("w2_minutes", 7), learn._clamp("w2_minutes", 0)), (345, 0, 0))
        self.assertEqual((rr.hold_length("w1_minutes", 60), rr.hold_length("w2_minutes", 352), rr.hold_length("w1_minutes", "x")), (60, 345, "x"))
        self.assertEqual(learn._limit_value("w1_minutes", 41, {"w1_minutes": (5, 720)}), 45)
        self.assertEqual(learn._clamp("exit_minutes", 47), 47)
        # The paths that leave the steppers behind (_widen, _force_new, _from_best) all pass through _clamp.
        origin = {"w1_minutes": 60, "w2_minutes": 360, "length": 20}
        bounds = {"w1_minutes": (5, 720), "w2_minutes": (0, 900), "length": (2, 200)}
        for offset in range(1, 30):
            plan = learn._clamp_plan(learn._widen(origin, dict(origin), set(), offset, extras=False), bounds)
            self.assertEqual(plan["w1_minutes"] % 15, 0, (offset, plan))
            self.assertGreaterEqual(plan["w1_minutes"], 15, (offset, plan))
            self.assertEqual(plan["w2_minutes"] % 15, 0, (offset, plan))
        for offset in range(1, 61):
            self.assertEqual(learn._widened_value("w1_minutes", 60, offset) % 15, 0, offset)
            self.assertEqual(learn._widened_value("w2_minutes", 360, offset) % 15, 0, offset)
        anchor = {"w1_minutes": 60, "w2_minutes": 360}
        forced = learn._force_new(anchor, {learn._key(anchor)})
        self.assertEqual((forced["w1_minutes"] % 15, forced["w2_minutes"] % 15), (0, 0))
        self.assertNotEqual(forced, anchor)
        best = learn._from_best([{"params": anchor, "net_profit": 10.0, "max_drawdown": 1.0}], bounds, {learn._key(anchor)})
        self.assertEqual((learn._clamp_plan(best, bounds)["w1_minutes"] % 15, learn._clamp_plan(best, bounds)["w2_minutes"] % 15), (0, 0))

    def test_the_clock_stepper_accepts_midnight(self):
        # A span that ends at midnight: the step from 23:55 lands on 00:00, which is a time, not nothing.
        with mock.patch("futuresfund.volume_clock.hours", return_value=[(0, 60), (23 * 60, 24 * 60)]), rr.chart_root("NQ"):
            self.assertEqual(learn._clamp("w2_start", 0), 0)
            self.assertIn(0, rr.clock_steps("w2_start", 2355))
            self.assertEqual(learn._continue_step("w2_start", 2350, 2355), 0)
            self.assertEqual(learn._reverse_step("w2_start", 5, 10), 0)
            self.assertIsNone(learn._continue_step("w1_minutes", 30, 15))

    def test_the_59_cap_is_gone_for_lengths_and_hours_and_minutes_of_the_hour_keep_theirs(self):
        self.assertEqual(learn._clamp("exit_minutes", 90), 90)
        self.assertEqual(learn._clamp("wait_minutes", 120), 120)
        self.assertEqual(learn._clamp("ev_entry_minutes", 360), 360)
        self.assertEqual(learn._clamp("w1_minutes", 90), 90)
        self.assertEqual(learn._clamp("sess_start_mn", 65), 59)
        self.assertEqual(learn._clamp("w1_start_mn", -3), 0)
        self.assertEqual(learn._clamp("sess_start_hr", 30), 23)
        self.assertEqual(learn._clamp("mid_hr", -1), 0)
        self.assertIn(135, learn._probe_steps("exit_minutes", 90))
        self.assertEqual(learn._clamp_plan({"exit_minutes": 90, "sess_end_mn": 75}, {})["exit_minutes"], 90)
        self.assertEqual(learn._clamp_plan({"exit_minutes": 90, "sess_end_mn": 75}, {})["sess_end_mn"], 59)

    def test_a_full_search_keeps_every_window_start_inside_the_spans(self):
        calls = []

        def execute(params):
            calls.append(dict(params))
            # The result moves with the window start, so the search keeps moving it.
            return {"net_profit": float(params["w1_start"] % 97) - 40.0, "max_drawdown": 200.0, "trades": 12, "days": 20}

        execute.source = {"text": "", "stamp": 0, "sessions": None, "root": "NQ", "timeframe": "5m"}
        base = {"w1_start": 930, "w1_minutes": 60, "w2_start": 1800, "w2_minutes": 360, "flat_at": 1600,
                "stop_dollars": 500, "w2_stop_dollars": 500, "target_mult": 2.0, "length": 20}
        bounds = {"inputs": [
            {"name": "w1_start", "kind": "int", "min": 0, "max": 2359, "default": 930},
            {"name": "w2_start", "kind": "int", "min": 0, "max": 2359, "default": 1800},
            {"name": "w1_minutes", "kind": "int", "min": 5, "max": 720, "default": 60},
            {"name": "w2_minutes", "kind": "int", "min": 0, "max": 900, "default": 360},
            {"name": "flat_at", "kind": "int", "min": 1600, "max": 1655, "default": 1600},
            {"name": "stop_dollars", "kind": "int", "min": 10, "max": 1000, "default": 500},
            {"name": "w2_stop_dollars", "kind": "int", "min": 10, "max": 1000, "default": 500},
            {"name": "target_mult", "kind": "float", "min": 2.0, "max": 3.0, "default": 2.0},
            {"name": "length", "kind": "int", "min": 2, "max": 200, "default": 20},
        ]}
        with mock.patch("futuresfund.volume_clock.hours", return_value=SPANS), mock.patch("futuresfund.session_reach.session_reach", return_value=None):
            learn._search(dict(base), execute, 50000, 45, None, None, None, bounds, extras=False)
        self.assertGreater(len(calls), 20)
        for params in calls:
            for name in ("w1_start", "w2_start"):
                minute = rr.clock_minutes(params[name])
                self.assertTrue(rr.inside_spans(minute, SPANS), (name, params[name]))
                self.assertEqual(minute % 5, 0, (name, params[name]))
            self.assertTrue(1600 <= params["flat_at"] <= 1655 and params["flat_at"] % 5 == 0, params["flat_at"])
            self.assertLessEqual(params["stop_dollars"], 1000)
            self.assertLessEqual(params["w2_stop_dollars"], 1000)
            self.assertIn(params["target_mult"], (2.0, 2.5, 3.0))
            self.assertEqual(params["w1_minutes"] % 15, 0)
            self.assertEqual(params["w2_minutes"] % 15, 0)
        self.assertGreater(len({params["w1_start"] for params in calls}), 1)


if __name__ == "__main__":
    unittest.main()


class FlatAtBoundsTests(unittest.TestCase):
    """flat_at is held inside the bounds the template writes for the chart: 16:00 to 16:55 on a Globex market, the last
    hour before the session end on a day-session market, so a step the search proposes is never outside the input's own
    range (PineTS refuses a default outside minval and maxval)."""

    def test_flat_at_is_held_to_the_charts_own_bounds(self):
        from futuresfund.research_rules import hold_clock

        self.assertEqual(hold_clock("flat_at", 1700, "NQ"), 1655)
        self.assertEqual(hold_clock("flat_at", 1530, "NQ"), 1600)
        self.assertEqual(hold_clock("flat_at", 1600, "LE"), 1405)
        self.assertEqual(hold_clock("flat_at", 1200, "GF"), 1310)
        self.assertEqual(hold_clock("flat_at", 1345, "LE"), 1345)

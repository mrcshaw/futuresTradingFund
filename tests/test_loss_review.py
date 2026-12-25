"""The loss review: where a draft's losses sit, the questions it raises, and one revision (owner, 2026-12-07)."""

import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import book, creation_template, loss_review, strategy_team
from futuresfund.backtrader_engine import Bar
from futuresfund.board import Board

ET = ZoneInfo("America/New_York")
START = int(datetime(2026, 6, 1, 0, 0, tzinfo=ET).astimezone(timezone.utc).timestamp())


def rising_bars(count: int = 3000) -> list[Bar]:
    """A steady 5 minute uptrend: two points a bar with a small wiggle, so every entry has an up trend behind it."""
    bars = []
    for index in range(count):
        close = 20000.0 + 2.0 * index + (3.0 if index % 2 else -3.0)
        bars.append(Bar(START + 300 * index, close - 1, close + 4, close - 4, close, 100.0))
    return bars


def stamp(index: int) -> str:
    return datetime.fromtimestamp(START + 300 * index, timezone.utc).astimezone(ET).strftime("%Y-%m-%d %H:%M")


def trades_on(bars: list[Bar]) -> list[dict]:
    """Longs with the trend win; shorts against it lose."""
    rows = []
    for number, index in enumerate(range(600, 2900, 40)):
        long = number % 3 != 0
        rows.append({"side": "long" if long else "short", "pnl": 400.0 if long else -300.0,
                     "entry_time": stamp(index), "exit_time": stamp(index + 6)})
    return rows


class LossReviewTests(unittest.TestCase):
    def test_the_states_find_the_trades_taken_against_the_trend(self):
        bars = rising_bars()
        found = loss_review.states(trades_on(bars), bars, "5m")
        against = found["trend"]["against"]
        self.assertEqual(against[1], 20)                      # every short
        self.assertEqual(against[2], 0)
        self.assertLess(against[3], 0)                        # lost in the first half
        self.assertLess(against[4], 0)                        # and in the second
        self.assertEqual(found["trend"]["with"][2], found["trend"]["with"][1])
        review = loss_review.findings(found, "5m")
        self.assertEqual(review[0]["key"], "trend")
        self.assertTrue(review[0]["steady"])
        self.assertIn("against the 40-hour trend", review[0]["finding"])
        self.assertIn("in both halves of the run", review[0]["finding"])
        self.assertIn("480 bars", review[0]["guard"])
        line = loss_review.lines(review)[0]
        self.assertTrue(line.startswith("Does it lose when the trade goes against the bigger trend?"))

    def test_a_small_run_and_a_run_with_no_losing_state_raise_nothing(self):
        bars = rising_bars()
        self.assertEqual(loss_review.states(trades_on(bars)[:5], bars, "5m"), {})
        winners = [{**trade, "pnl": 100.0} for trade in trades_on(bars)]
        self.assertEqual(loss_review.findings(loss_review.states(winners, bars, "5m"), "5m"), [])

    def test_a_state_reads_only_bars_up_to_the_entry(self):
        bars = rising_bars()
        trades = trades_on(bars)
        cut = [trade for trade in trades if trade["entry_time"] <= stamp(1500)]
        early = loss_review.states(cut, bars[:1502], "5m")
        whole = loss_review.states(cut, bars, "5m")
        self.assertEqual(early, whole)

    def test_a_guard_that_leaves_too_few_trades_is_not_asked_for(self):
        found = [{"of": 150, "trades": 30}, {"of": 110, "trades": 30}]
        self.assertEqual(loss_review.affordable(found, 100), found[:1])

    def test_the_setups_that_lost_and_too_few_trades_are_said_first(self):
        setups = {"Setup A: Opening candle": [9000.0, 60, 30], "Setup B: Band edge": [-2500.0, 25, 5], "Setup C: Ride": [-100.0, 3, 1]}
        lines = loss_review.setup_lines(setups, 88, 100)
        self.assertEqual(len(lines), 2)   # three trades of setup C say nothing
        self.assertIn("It traded 88 times and needs 100. Add a setup that trades at another time", lines[0])
        self.assertIn("Setup B: Band edge lost $2,500 in 25 trades, 20% won.", lines[1])
        self.assertEqual(loss_review.setup_lines({}, 120, 100), [])

    def test_the_fill_is_read_back_from_a_built_script(self):
        script = creation_template.template("T", "lib", "a = input.int(1, 'A', minval=1, maxval=5)\nlong_signal = a > 0\nshort_signal = false")
        self.assertEqual(creation_template.fill_of(script).splitlines()[0], "a = input.int(1, 'A', minval=1, maxval=5)")
        self.assertEqual(creation_template.fill_of("//@version=5\nstrategy('x')"), "")


class RevisionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        for name, value in (("REVISIONS_PATH", root / "revisions.json"), ("TARGETS_PATH", root / "targets.json"),
                            ("QUEUE_PATH", root / "queue.json"), ("LESSONS_PATH", root / "lessons.json")):
            patch = mock.patch.object(strategy_team, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        limits = {**book.strategy_acceptance(), "use_trades": True, "min_trades": 100}
        patch = mock.patch.object(book, "strategy_acceptance", lambda *a, **k: dict(limits))
        patch.start()
        self.addCleanup(patch.stop)
        bars = rising_bars()
        self.states = loss_review.states(trades_on(bars), bars, "5m")
        self.fill = "a = input.int(1, 'A', minval=1, maxval=5)\nlong_signal = a > 0\nshort_signal = false"
        self.source = creation_template.template("T", "lib", self.fill)

    def trial(self, profit: float) -> dict:
        return {"net_profit": profit, "max_drawdown": 3000.0, "trades": 58, "win_rate": 65.5, "states": self.states}

    def test_a_profitable_draft_under_the_bar_goes_back_once(self):
        board = Board()
        review, asked = strategy_team._review_draft(board, "created_a.pine", "NQ", "5m", "5-minute", [self.trial(9200.0)], self.source)
        self.assertTrue(asked)
        self.assertIn("It traded 58 times and needs", review[0])
        texts = [m["text"] for m in board.snapshot()["messages"]]
        self.assertTrue(any(text.startswith("Review of created_a.pine") for text in texts))
        self.assertIsNone(strategy_team.take_revision("15m"))
        request = strategy_team.take_revision("5m")
        self.assertEqual((request["name"], request["root"], request["fill"]), ("created_a.pine", "NQ", self.fill))
        self.assertIn("$9,200 profit", request["result"])
        self.assertIsNone(strategy_team.take_revision("5m"))

    def test_a_draft_that_passed_and_a_revision_are_not_sent_back(self):
        board = Board()
        review, asked = strategy_team._review_draft(board, "created_a.pine", "NQ", "5m", "5-minute", [self.trial(9200.0)], self.source, passed=True)
        self.assertTrue(review)
        self.assertFalse(asked)
        strategy_team.enqueue_script("created_a_2.pine", target={"root": "NQ", "timeframe": "5m", "revision_of": "created_a.pine"}, front=True)
        self.assertTrue(strategy_team.is_revision("created_a_2.pine"))
        _review, asked = strategy_team._review_draft(board, "created_a_2.pine", "NQ", "5m", "5-minute", [self.trial(9200.0)], self.source)
        self.assertFalse(asked)

    def test_a_losing_draft_goes_back_when_some_of_its_setups_made_money(self):
        row = {"net_profit": -500.0, "max_drawdown": 3000.0, "trades": 180, "win_rate": 35.0, "states": {},
               "setups": {"Setup A: Opening candle": [4000.0, 90, 40], "Setup B: Band edge": [-4500.0, 90, 23]}}
        review, asked = strategy_team._review_draft(Board(), "created_a.pine", "NQ", "5m", "5-minute", [row], self.source)
        self.assertTrue(asked)
        self.assertIn("Setup B: Band edge lost $4,500", review[0])
        self.assertIn("By setup: Setup A: Opening candle $4,000 in 90 trades", strategy_team.take_revision("5m")["result"])
        hopeless = {**row, "setups": {"Setup A: Opening candle": [-100.0, 90, 30], "Setup B: Band edge": [-400.0, 90, 23]}}
        _review, asked = strategy_team._review_draft(Board(), "created_b.pine", "NQ", "5m", "5-minute", [hopeless], self.source)
        self.assertFalse(asked)

    def test_a_revision_for_an_instrument_nothing_can_be_filed_on_is_dropped(self):
        board = Board()
        strategy_team.request_revision("created_a.pine", "CL", "5m", ["Guard: G."], "result", self.fill)
        desk = {"timeframe": "5m", "label": "5-minute", "strategy_developer": "5 min strategy developer"}
        waits = []

        def sleep(board_, pause, seconds):
            waits.append(seconds)
            board_.cancel.set()
            return False

        with mock.patch.object(strategy_team, "_read_queue", return_value=["d.pine"] * strategy_team.QUEUE_LIMIT), \
                mock.patch("futuresfund.older_years.can_file", return_value=False), \
                mock.patch("futuresfund.learn._sleep", sleep), \
                mock.patch.object(strategy_team, "handoff", side_effect=AssertionError("must not be written")):
            strategy_team.run_chart_creation(board, threading.Event(), desk)
        self.assertTrue(waits)
        self.assertIsNone(strategy_team.take_revision("5m"))

    def test_a_revision_is_next_in_engine_4s_queue(self):
        strategy_team.enqueue_script("created_old.pine", target={"root": "ES", "timeframe": "5m"})
        strategy_team.enqueue_script("created_a_2.pine", target={"root": "NQ", "timeframe": "5m", "revision_of": "created_a.pine"}, front=True)
        self.assertEqual(strategy_team.take_queued_script(), "created_a_2.pine")
        self.assertEqual(strategy_team.target_for("created_a_2.pine"), ("NQ", "5m"))
        self.assertFalse(strategy_team.is_revision("created_old.pine"))

    def test_the_developer_revises_before_it_waits_on_the_backlog(self):
        board = Board()
        strategy_team.request_revision("created_a.pine", "NQ", "5m", ["Guard: G."], "result", self.fill)
        calls = []

        def handoff(board_, cards, source_name, desk, library_note="", target=None, revise=None):
            calls.append((source_name, target, (revise or {}).get("name")))
            board_.cancel.set()
            return "queued"

        desk = {"timeframe": "5m", "label": "5-minute", "strategy_developer": "5 min strategy developer"}
        with mock.patch.object(strategy_team, "_read_queue", return_value=["d.pine"] * strategy_team.QUEUE_LIMIT), \
                mock.patch("futuresfund.older_years.can_file", return_value=True), \
                mock.patch.object(strategy_team, "handoff", handoff):
            strategy_team.run_chart_creation(board, threading.Event(), desk)
        self.assertEqual(calls, [("a review", "NQ", "created_a.pine")])

    def test_the_next_drafts_on_the_chart_read_the_review(self):
        strategy_team.record_lesson({"name": "a", "title": "A", "instrument": "NQ", "timeframe": "5m", "review": ["Q? F. Guard: G."]})
        strategy_team.record_lesson({"name": "b", "title": "B", "instrument": "ES", "timeframe": "5m", "review": ["Q2? F2. Guard: G2."]})
        strategy_team.record_lesson({"name": "c", "title": "C", "instrument": "NQ", "timeframe": "5m"})
        self.assertEqual([row["name"] for row in strategy_team.review_lessons("NQ", "5m")], ["a"])
        self.assertEqual([row["name"] for row in strategy_team.review_lessons("GC", "5m")], ["a", "b"])
        self.assertEqual(strategy_team.review_lessons("NQ", "15m"), [])


if __name__ == "__main__":
    unittest.main()

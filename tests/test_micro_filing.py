"""Filing and the texts of the micro workflow (owner, 2026-11-12).

A year that passes acceptance at its solved size is filed on the Not tested list. The filed row keeps
what says which dollars it holds (micro_account.ROW_KEYS) and its weeks. A row that fails is not filed,
and the reason names the rule it missed at the solved size. Every post and email that reports a result
names the chart the signals come from, the micro the orders go on and the number of micros, and says
what the TradingView Strategy Tester shows for the script on that chart. The library email goes out
for a one-month candidate: a filed row whose profit / drawdown reaches micro_account.goal_ratio().

Every test points book.BOOK_PATH, the library's notes folder and learn.NOTES at a temporary folder, so
the owner's saved book and notes are never read or written. No email is sent: mailer.send_report is replaced.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import book, learn, library, micro_account
from futuresfund.board import Board

LIMITS = {"micro_commission": 1.0, "risk_cap": 500.0, "max_fall": 1000.0, "max_micros": 10}
SAVED = {
    "min_profit": 3000.0, "profit_factor": 1.1, "win_rate": 0.0, "min_trades": 50, "drawdown_pct": 1.5,
    "goal": "min_profit",
    "use_drawdown": True, "use_trades": True, "use_profit": True, "use_factor": True, "use_win_rate": False,
    **LIMITS,
}
# 52 weeks, and every one of the year's twelve months made money.
GOOD_WEEKS = {
    "weeks": 52, "weeks_up": 30, "up_share": 57.7, "weeks_down": 15, "down_share": 28.8,
    "worst_week": -40.0, "median_week": 10.0, "best_week": 90.0, "top_share": 30.0,
    "by_month": {f"2026-{month:02d}": 80.0 for month in range(1, 13)},
}
# The same year with four months down still has 8 of 12 up (66.7 percent) and files; a fifth month down leaves 7 of
# 12 (58.3 percent), under the 60 percent rule, and keeps it off the list.
EIGHT_UP_WEEKS = {**GOOD_WEEKS, "by_month": {**GOOD_WEEKS["by_month"], "2026-03": -25.0, "2026-05": -25.0, "2026-07": -25.0, "2026-09": -25.0}}
BAD_WEEKS = {**EIGHT_UP_WEEKS, "by_month": {**EIGHT_UP_WEEKS["by_month"], "2026-11": -25.0}}
SPANS = {
    "7": {"net_profit": 10.0, "trades": 3}, "30": {"net_profit": 80.0, "trades": 9},
    "90": {"net_profit": 240.0, "trades": 20}, "365": {"net_profit": 1000.0, "trades": 60},
}


def _micro_row(profit: float, drawdown: float, *, trades: int = 60, stop: float = 1000.0, **more) -> dict:
    """A year on the ES 5-minute chart counted on one MES: one-micro dollars, as the engine stores it."""
    row = {
        "engine": "pinets", "runner": "pinets",
        "net_profit": profit, "max_drawdown": drawdown, "trades": trades, "profit_factor": 1.8, "win_rate": 55.0,
        "profit_ratio": 1.3, "stop_dollars": stop, "instrument": "ES", "contract": "ES1!", "timeframe": "5m", "days": 260,
        "params": {"stop_dollars": stop, "tp_dollars": 2000.0},
        "signals_on": "ES", "trades_on": "MES", "unit_contracts": 1,
        "unit_risk": micro_account.unit_risk(stop), "micro_commission": 1.0,
        "full_size": {"net_profit": profit * 10, "max_drawdown": drawdown * 10},
        "weekly": dict(GOOD_WEEKS), "spans": {key: dict(value) for key, value in SPANS.items()},
    }
    row.update(more)
    at = micro_account.sized(row, LIMITS)
    row.update({
        "micros": at["micros"], "risk": at["risk"],
        "sized": {"net_profit": at["net_profit"], "max_drawdown": at["max_drawdown"]},
        "ratio": micro_account.ratio_of(row, LIMITS),
    })
    return row


class _Immediate:
    """Stands in for the crew: the Portfolio Manager's mail job runs at once."""

    def submit(self, agent, message, work, **kwargs):
        work()


class _Desk(unittest.TestCase):
    """A temporary book with the design's boxes, an empty library, and a mailbox that only records."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.book_path = self.folder / "book.json"
        self.save(SAVED)
        self.sent: list[tuple[str, str]] = []

        def record(body, subject="Futures desk report"):
            self.sent.append((subject, body))
            return {"sent": True, "to": "owner@example.com"}

        notes = self.folder / "notes"
        notes.mkdir()
        saved_cache = dict(library._CACHE)
        self.addCleanup(lambda: (library._CACHE.clear(), library._CACHE.update(saved_cache)))
        library._CACHE.clear()
        library._CACHE.update({"stamp": None, "rows": [], "index_mtime": None, "index_path": None})
        for patcher in (
            mock.patch.object(book, "BOOK_PATH", self.book_path),
            mock.patch.object(library, "_NOTES", notes),
            mock.patch.object(learn, "NOTES", notes),
            mock.patch("futuresfund.strategy.pine_text", return_value='//@version=5\nstrategy("Kept Run")\n'),
            mock.patch("futuresfund.mailer.send_report", record),
            mock.patch("futuresfund.crew.get_crew", lambda _board: _Immediate()),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def save(self, saved: dict) -> None:
        self.book_path.write_text(json.dumps({"strategy_acceptance": saved}), encoding="utf-8")

    def offer(self, row: dict, board=None, title: str = "Kept Run", **more) -> bool:
        return learn._offer_library(board, {"title": title}, Path("kept_run.pine"), row, **more)

    @staticmethod
    def posts(board) -> list[str]:
        return [item["text"] for item in board.snapshot()["messages"]]


class EntryTests(_Desk):
    def test_the_filed_entry_keeps_the_micro_keys_and_its_weeks(self):
        row = _micro_row(1000.0, 200.0)
        self.assertTrue(self.offer(row))
        stored = library._load_untested()
        self.assertEqual(len(stored), 1)
        entry = stored[0]
        for key in micro_account.ROW_KEYS:
            self.assertEqual(entry[key], row[key], key)
        self.assertEqual(entry["weekly"], GOOD_WEEKS)
        # The row stays under the chart its signals come from and says where its trades are counted.
        self.assertEqual(entry["contract"], "ES1!")
        self.assertEqual(entry["trades_on"], "MES")
        # Its own dollars are one micro's; the stop is the script's setting on the full-size chart.
        self.assertEqual(entry["net_profit"], 1000.0)
        self.assertEqual(entry["max_drawdown"], 200.0)
        self.assertEqual(entry["stop_dollars"], 1000.0)

    def test_the_id_is_still_made_from_the_contract_chart_settings_profit_and_trades(self):
        row = _micro_row(1000.0, 200.0)
        self.assertTrue(self.offer(row))
        fingerprint = json.dumps(["ES1!", "5m", row["params"], 1000.0, 60], sort_keys=True, default=str)
        expected = f"kept_run-{hashlib.sha1(fingerprint.encode()).hexdigest()[:12]}"
        self.assertEqual(library._load_untested()[0]["id"], expected)

    def test_a_row_on_its_own_contract_gains_no_micro_keys(self):
        row = {
            # A micro chart's year has to clear the micro box, $12,000.
            "engine": "pinets", "runner": "pinets", "net_profit": 12500.0, "max_drawdown": 500.0, "trades": 60,
            "profit_factor": 1.8, "stop_dollars": 100.0, "instrument": "MES", "timeframe": "5m", "days": 260,
            "params": {"stop_dollars": 100.0}, "weekly": dict(GOOD_WEEKS),
        }
        self.assertTrue(self.offer(row))
        entry = library._load_untested()[0]
        self.assertEqual(entry["contract"], "MES1!")
        for key in micro_account.ROW_KEYS:
            self.assertNotIn(key, entry)

    def test_the_list_can_judge_the_stored_row_on_its_months(self):
        self.assertTrue(self.offer(_micro_row(1000.0, 200.0)))
        entry = library._load_untested()[0]
        self.assertTrue(library.library_ready(entry))
        self.assertTrue(library.library_ready({**entry, "weekly": dict(EIGHT_UP_WEEKS)}))
        self.assertFalse(library.library_ready({**entry, "weekly": dict(BAD_WEEKS)}))


class GateTests(_Desk):
    def refused(self, row: dict, **more) -> str:
        """The row is offered as the opening run and is not filed. Returns what the desk posted."""
        board = Board()
        self.assertFalse(self.offer(row, board, opening=True, **more))
        self.assertEqual(library._load_untested(), [])
        return " ".join(self.posts(board))

    def test_a_profit_under_the_bar_at_the_solved_size_is_not_filed_and_the_reason_says_the_size(self):
        # $400 on one MES is $1,600 at the 4 MES a $1,000 stop allows: under the $3,000 a year.
        row = _micro_row(400.0, 80.0)
        said = self.refused(row)
        self.assertIn("$3,000 a year", said)
        self.assertIn("This run made $1,600 at 4 MES", said)
        self.assertIn("This run made $1,600 at 4 MES", learn._left_off(row, False, "Kept Run", "ES1!"))

    def test_one_micro_that_risks_more_than_the_cap_is_not_filed(self):
        row = _micro_row(5000.0, 300.0, stop=6000.0)
        said = self.refused(row)
        self.assertIn("The risk on one trade is $602 at 1 MES, the smallest size, more than the $500 limit", said)

    def test_one_micro_past_the_drawdown_limit_is_not_filed(self):
        said = self.refused(_micro_row(5000.0, 1200.0))
        self.assertIn("The drawdown is $1,200 at 1 MES, the smallest size, more than the $1,000 limit", said)

    def test_a_year_with_under_60_percent_of_its_months_up_is_not_filed(self):
        said = self.refused(_micro_row(1000.0, 200.0, weekly=dict(BAD_WEEKS)))
        self.assertIn("a strategy that makes money in at least 60 percent of its months", said)
        self.assertIn("This run lost money in 5 of 12 months (2026-03, 2026-05, 2026-07, 2026-09, 2026-11)", said)

    def test_a_year_with_8_of_12_months_up_is_filed(self):
        self.assertTrue(self.offer(_micro_row(1000.0, 200.0, weekly=dict(EIGHT_UP_WEEKS))))
        self.assertEqual(len(library._load_untested()), 1)

    def test_more_than_900_trades_is_never_filed(self):
        board = Board()
        self.assertFalse(self.offer(_micro_row(1000.0, 200.0, trades=901), board))
        self.assertEqual(library._load_untested(), [])
        self.assertIn("more than 900 trades is never filed", " ".join(self.posts(board)))
        self.assertTrue(self.offer(_micro_row(1000.0, 200.0, trades=900), board))

    def test_the_dropped_rules_do_not_keep_a_row_off_the_list(self):
        # A low win rate and more than 600 trades a year were rules once. Neither is one now.
        self.assertTrue(self.offer(_micro_row(1000.0, 200.0, trades=700, win_rate=12.0)))

    def test_a_created_script_must_make_money_on_every_window(self):
        created = self.folder / "createdStrategies"
        created.mkdir()
        path = created / "created_run.pine"
        path.write_text('//@version=5\nstrategy("Created Run")\n', encoding="utf-8")
        losing_month = {**SPANS, "30": {"net_profit": -5.0, "trades": 9}}
        board = Board()
        with mock.patch("futuresfund.pine_check.tv_problems", lambda text: []):
            filed = learn._offer_library(board, {"title": "Created Run"}, path, _micro_row(1000.0, 200.0, spans=losing_month))
            self.assertFalse(filed)
            self.assertIn("not profitable on every window of 7, 30, 90, and 365 days", " ".join(self.posts(board)))
            self.assertEqual(library._load_untested(), [])
            self.assertTrue(learn._offer_library(board, {"title": "Created Run"}, path, _micro_row(1000.0, 200.0)))

    def test_the_two_minute_desk_files_nothing(self):
        self.assertEqual(learn._BACKTEST_DEVELOPERS, {"5 min chart developer", "15 min chart developer", "1 hour chart developer"})
        self.assertFalse(self.offer(_micro_row(1000.0, 200.0), developer="2min chart developer"))
        self.assertEqual(library._load_untested(), [])
        for function in (learn._offer_library, learn._document):
            default = inspect.signature(function).parameters["developer"].default
            self.assertIn(default, learn._BACKTEST_DEVELOPERS)


class ResultTextTests(_Desk):
    SIZE = "Signals on the ES chart, orders on 4 MES: $408 at risk on a trade, $4,000 profit and $800 drawdown at that size, profit / drawdown 4.9."
    TESTER = "on the ES 5m chart the Strategy Tester shows this script, at 1 ES contract, with $10,000.00 profit and $2,000.00 drawdown."

    def test_the_result_text_names_the_signal_chart_the_micro_and_the_size(self):
        text = learn._result_text(_micro_row(1000.0, 200.0))
        self.assertIn(self.SIZE, text)
        self.assertIn("Trades 60.", text)
        self.assertIn(self.TESTER, text)
        # A stage post leaves the TradingView sentence out.
        self.assertNotIn("Strategy Tester", learn._result_text(_micro_row(1000.0, 200.0), tester=False))

    def test_the_size_follows_the_limits_saved_now(self):
        self.save({**SAVED, "max_fall": 500.0})
        self.assertIn("orders on 2 MES", learn._result_text(_micro_row(1000.0, 200.0)))

    def test_a_result_on_its_own_contract_names_that_contract_and_no_tester_line(self):
        row = {"net_profit": 4000.0, "max_drawdown": 500.0, "trades": 60, "stop_dollars": 100.0, "instrument": "MES", "timeframe": "5m"}
        text = learn._result_text(row)
        self.assertIn("Signals and orders on MES: $100 at risk on a trade, $4,000 profit and $500 drawdown", text)
        self.assertNotIn("Strategy Tester", text)
        self.assertEqual(learn._unit_words(row), "")

    def test_a_run_with_no_result_says_so(self):
        self.assertEqual(learn._result_text({"error": "stopped", "net_profit": None, "trades": None}), "No result was measured.")

    def test_a_row_stored_in_full_size_dollars_says_its_micro_figures_are_worked_out(self):
        old = {"net_profit": 20000.0, "max_drawdown": 3000.0, "trades": 100, "stop_dollars": 700.0, "contract": "ES1!", "timeframe": "5m"}
        text = learn._result_text(old)
        self.assertIn("Signals on the ES chart, orders on", text)
        self.assertIn("with $20,000.00 profit and $3,000.00 drawdown", text)
        self.assertIn("stored in full-size dollars", text)

    def test_a_figure_taken_straight_from_the_row_says_it_is_for_one_micro(self):
        self.assertEqual(learn._unit_words(_micro_row(1000.0, 200.0)), " at 1 MES")
        self.assertEqual(learn._unit_words(_micro_row(1000.0, 200.0, unit_contracts=2)), " at 2 MES")
        before = _micro_row(900.0, 200.0, params={"stop_dollars": 1000.0, "length": 10})
        after = _micro_row(1000.0, 180.0, params={"stop_dollars": 1000.0, "length": 12})
        self.assertIn("Profit moved 100 and drawdown moved -20 at 1 MES.", learn._impact(before, after))

    def test_the_pass_text_is_at_the_solved_size(self):
        self.assertEqual(
            learn._pass_text(_micro_row(1000.0, 200.0)),
            "signals on the ES chart, orders on 4 MES: $408 at risk on a trade, $4,000 profit and $800 drawdown at that size, "
            "profit / drawdown 4.9, trades 60",
        )

    def test_the_filing_post_gives_the_result_at_its_size(self):
        board = Board()
        self.assertTrue(self.offer(_micro_row(1000.0, 200.0), board))
        filed = [text for text in self.posts(board) if text.startswith("Filed ")]
        self.assertEqual(len(filed), 1)
        self.assertIn("on the Not tested on the full dataset list", filed[0])
        self.assertIn(self.SIZE, filed[0])
        self.assertIn(self.TESTER, filed[0])

    def test_the_library_notice_gives_the_result_at_its_size(self):
        board = Board()
        learn._library_notice(board, {"title": "Kept Run"}, Path("kept_run.pine"), _micro_row(1000.0, 200.0))
        said = " ".join(self.posts(board))
        self.assertIn("Kept Run is in the ES strategy library, on the 5m chart.", said)
        self.assertIn(self.SIZE, said)
        self.assertIn(self.TESTER, said)

    def test_each_attempt_post_gives_the_result_at_its_size(self):
        board = Board()
        row = _micro_row(1000.0, 200.0, change="length 10 to 12", impact="length 10 to 12 moved toward the goal", take_profit=2000.0)
        with mock.patch("futuresfund.lab.record_trial", mock.Mock()), mock.patch(
            "futuresfund.strategy.remember_research", mock.Mock()
        ), mock.patch.object(learn, "_remember_chart_attempt", mock.Mock()), mock.patch.object(
            learn, "_remember_measured_lesson", mock.Mock()
        ), mock.patch.object(learn, "_offer_library", mock.Mock()), mock.patch(
            "futuresfund.risk_style.note_risk", lambda *args, **kwargs: None
        ):
            learn._document(board, {"title": "Kept Run"}, Path("kept_run.pine"), row, 3, limit=300)
        by_author = {}
        for item in board.snapshot()["messages"]:
            by_author.setdefault(item["author"], []).append(item["text"])
        for author in ("Chart researcher", "Risk Manager", "5 min chart developer"):
            said = " ".join(by_author[author])
            self.assertIn("Attempt 3 of 300", said)
            self.assertIn(self.SIZE, said)
            self.assertIn(self.TESTER, said)
            self.assertNotIn("$750", said)
            self.assertNotIn("Profit 1000.0", said)
        self.assertIn("Take profit $2,000 on the full-size chart.", " ".join(by_author["5 min chart developer"]))

    def test_the_result_facts_say_where_it_trades_and_whether_it_is_filed(self):
        row = _micro_row(1000.0, 200.0)
        facts = learn._result_facts({"title": "Kept Run"}, Path("kept_run.pine"), row, "ES", 12)
        self.assertIn("Chart tested: 5-minute ES (ES1!).", facts)
        self.assertIn(self.SIZE, facts)
        self.assertIn(self.TESTER, facts)
        self.assertIn("On the strategy library: no. This result was not filed in the strategy library.", facts)
        self.assertIn("A dollar setting is in the full-size chart's own dollars, not the micro's.", facts)
        self.assertNotIn("four numbers", facts)
        self.assertTrue(self.offer(row))
        facts = learn._result_facts({"title": "Kept Run"}, Path("kept_run.pine"), row, "ES", 12)
        self.assertIn("On the strategy library: yes, on the not-tested list for ES.", facts)

    def test_the_facts_of_a_failing_result_keep_the_phrase_the_mailer_looks_for(self):
        from futuresfund.mailer import write_result

        facts = learn._result_facts({"title": "Kept Run"}, Path("kept_run.pine"), _micro_row(400.0, 80.0), "ES", 12)
        self.assertIn("on the strategy library: no", facts.lower())
        self.assertIn("This run made $1,600 at 4 MES", facts)
        # A reply that files what the facts left off is discarded and the facts go out instead.
        sent = write_result(facts, lambda prompt: "Filed in the ES strategy library.")
        self.assertEqual(sent, facts)

    def test_the_email_results_are_at_the_solved_size_and_the_stop_is_the_charts(self):
        text = learn._mail_results(_micro_row(1000.0, 200.0, biggest_winner=120.0, biggest_loser=-102.0))
        self.assertIn(self.SIZE, text)
        self.assertIn(self.TESTER, text)
        for line in (
            "Net profit: $4,000.00 at 4 MES.",
            "Max drawdown: $800.00 at 4 MES.",
            "Trades: 60.",
            "Biggest winner: $480.00 at 4 MES.",
            "Biggest loser: -$408.00 at 4 MES.",
            "Stop: $1,000.00 on the ES chart, the script's own setting. One MES risks a tenth of it plus its commissions.",
            "Profit by window at 4 MES: 7 days $40.00 on 3 trades, 30 days $320.00 on 9 trades, 90 days $960.00 on 20 trades, 365 days $4,000.00 on 60 trades.",
        ):
            self.assertIn(line, text)

    def test_the_email_results_of_a_row_on_its_own_contract_are_its_own(self):
        row = {"net_profit": 4000.0, "max_drawdown": 500.0, "trades": 60, "stop_dollars": 100.0, "instrument": "MES", "timeframe": "5m"}
        text = learn._mail_results(row)
        self.assertIn("Net profit: $4,000.00.", text)
        self.assertIn("Stop: $100.00.", text)

    def test_the_emailed_script_says_which_chart_to_run_it_on_and_what_to_trade(self):
        source = 'strategy("Kept Run")\nstop_dollars = input.int(250, "Stop ($)")\n'
        with mock.patch("futuresfund.library._measured_script", return_value=source):
            text = learn._mail_script(Path("kept_run.pine"), {**_micro_row(1000.0, 200.0), "source_sha": "abc"})
        self.assertIn("Run this script on the ES 5m chart: the signals come from that chart.", text)
        self.assertIn("Place the orders on 4 MES (micros), not on ES.", text)
        self.assertIn("on the chart it trades 1 ES contract", text)
        self.assertLess(text.index("Place the orders on 4 MES"), text.index("----- Pine script start -----"))
        # The script itself is the one for the signal chart, with the run's inputs, and the stop's maxval at the owner's cap.
        self.assertIn('stop_dollars = input.int(1000, "Stop ($)", maxval=1000)', text)


class SameResultTests(_Desk):
    def test_the_same_result_is_matched_on_its_one_micro_profit_and_trades_whatever_the_size(self):
        row = _micro_row(1000.0, 200.0)
        self.assertTrue(self.offer(row))
        filed = library.versions_filed("Kept Run", "ES1!", "5m")
        self.assertTrue(learn._same_result(filed, row))
        self.assertFalse(learn._same_result(filed, _micro_row(1000.5, 200.0)))
        self.assertFalse(learn._same_result(filed, _micro_row(1000.0, 200.0, trades=61)))
        # Half the drawdown limit halves the solved size. It is still the same result.
        self.save({**SAVED, "max_fall": 500.0})
        self.assertTrue(learn._same_result(library.versions_filed("Kept Run", "ES1!", "5m"), row))

    def test_a_row_stored_in_full_size_dollars_still_matches_itself(self):
        old = {
            "id": "old", "script": "Old Run", "title": "Old Run", "file": "old.pine", "contract": "ES1!", "timeframe": "5m",
            "net_profit": 20000.0, "max_drawdown": 3000.0, "trades": 100, "days": 260,
            "kind": "Not tested on the full dataset", "full_dataset": False, "window": "one year",
        }
        library._write_untested([old])
        best = {"net_profit": 20000.0, "max_drawdown": 3000.0, "trades": 100, "timeframe": "5m", "instrument": "ES", "contract": "ES1!"}
        self.assertTrue(learn._same_result(library.versions_filed("Old Run", "ES1!", "5m"), best))

    def test_a_refusal_for_a_stronger_version_gives_both_with_ratio_and_size(self):
        self.assertTrue(self.offer(_micro_row(3000.0, 200.0)))
        reason = learn._left_off(_micro_row(1000.0, 200.0), False, "Kept Run", "ES1!")
        self.assertIn("A stronger version of this name is already on this contract and timeframe: its profit / drawdown is higher.", reason)
        self.assertIn("That version: Signals on the ES chart, orders on 4 MES: $408 at risk on a trade, $12,000 profit and $800 drawdown at that size, profit / drawdown 14.7.", reason)
        self.assertIn("This run: Signals on the ES chart, orders on 4 MES: $408 at risk on a trade, $4,000 profit and $800 drawdown at that size, profit / drawdown 4.9.", reason)

    def test_a_weaker_version_on_file_is_not_called_stronger(self):
        self.assertTrue(self.offer(_micro_row(1000.0, 200.0)))
        reason = learn._left_off(_micro_row(3000.0, 200.0), False, "Kept Run", "ES1!")
        self.assertNotIn("A stronger version", reason)
        self.assertIn("The version on file: Signals on the ES chart, orders on 4 MES", reason)
        self.assertIn("No stronger version is on this contract and timeframe.", reason)

    def test_an_empty_library_holds_no_version(self):
        reason = learn._left_off(_micro_row(1000.0, 200.0), False, "Kept Run", "ES1!")
        self.assertEqual(reason, "No version of this name is on this contract and timeframe.")


class RatioMailTests(_Desk):
    def test_the_gate_is_the_goal_ratio_under_the_limits_saved_now(self):
        self.assertEqual(micro_account.goal_ratio(LIMITS), 18.0)
        # $3,672 over the $204 floor of a $1,000 stop is exactly 18.
        self.assertTrue(learn._one_month_candidate(_micro_row(3672.0, 100.0)))
        self.assertFalse(learn._one_month_candidate(_micro_row(3600.0, 100.0)))
        self.assertFalse(learn._one_month_candidate(_micro_row(1000.0, 200.0)))
        self.assertFalse(learn._one_month_candidate(None))
        # The ratio stored on the row is not trusted: the row is read under the limits saved now. With a
        # $1,000 risk on one trade the floor under the drawdown is $102, so $3,600 over it is 35.
        self.save({**SAVED, "risk_cap": 1000.0})
        self.assertTrue(learn._one_month_candidate(_micro_row(3600.0, 100.0)))
        self.assertFalse(learn._one_month_candidate(_micro_row(1000.0, 200.0)))

    def test_a_filed_one_month_candidate_is_emailed_with_what_that_means(self):
        self.assertTrue(self.offer(_micro_row(4000.0, 100.0), Board()))
        self.assertEqual(len(self.sent), 1)
        subject, body = self.sent[0]
        self.assertEqual(subject, "Futures fund library: Kept Run")
        self.assertIn("Profit / drawdown is 19.6.", body)
        self.assertIn(
            "The one-month aim is 18 or more on a year: 4 scripts like that, each inside a $1,000 drawdown, "
            "make the evaluation's $6,000 in one month.",
            body,
        )
        self.assertIn("it is a one-month candidate", body)
        self.assertIn("not a pass or fail rule", body)
        self.assertIn("4 scripts like it need about 1.1 months", body)
        self.assertIn("Net profit: $16,000.00 at 4 MES.", body)
        self.assertIn("It has not been tested on the full dataset.", body)
        self.assertIn("Place the orders on 4 MES (micros), not on ES.", body)
        self.assertLess(body.index("Backtest results:"), body.index("----- Pine script start -----"))
        for wrong in ("1.5 or more", "above 1.12"):
            self.assertNotIn(wrong, body)

    def test_a_filed_row_under_the_goal_is_not_emailed(self):
        self.assertTrue(self.offer(_micro_row(1000.0, 200.0), Board()))
        self.assertEqual(self.sent, [])

    def test_a_candidate_that_is_not_filed_is_not_emailed(self):
        # The same result offered twice is filed once, so it is emailed once.
        board = Board()
        self.assertTrue(self.offer(_micro_row(4000.0, 100.0), board))
        self.assertFalse(self.offer(_micro_row(4000.0, 100.0), board))
        self.assertEqual(len(self.sent), 1)

    def test_the_firm_ratio_email_is_no_longer_sent(self):
        self.assertTrue(callable(learn._mail_firm_ratio))
        with mock.patch("futuresfund.library.record_profitable", lambda entry: True), mock.patch.object(
            learn, "_mail_firm_ratio", mock.Mock()
        ) as firm:
            self.offer(_micro_row(4000.0, 100.0), Board())
        firm.assert_not_called()
        self.assertNotIn("firm_ratio(", inspect.getsource(learn._offer_library))


class RuleTextTests(unittest.TestCase):
    def test_the_old_rules_are_not_typed_into_the_texts(self):
        source = inspect.getsource(learn)
        for gone in (
            "each of the three charts", "those four numbers", "the four numbers", "1.5 percent of the account",
            "one trade down more than $750", "inside the pro account rule", "A profitable run at 1.5 or more counts",
            "A higher share of winning weeks is kept first",
        ):
            self.assertNotIn(gone, source, gone)
        # The library email states no number its gate does not test. (_mail_firm_ratio is kept as it was and is not sent.)
        self.assertNotIn("above 1.12", inspect.getsource(learn._mail_ratio))

    def test_the_research_intro_reads_the_rules_from_their_builders(self):
        source = inspect.getsource(learn)
        start = source.index("    intro = (")
        intro = source[start:source.index("board.post(CHART_DESKS[0][\"researcher\"], intro", start)]
        for built in ("{acceptance_line()}", "{goal_line()}", "{STOP_CAP:,.0f}", "{chart_names}", "({instruments})"):
            self.assertIn(built, intro, built)
        for typed in ("$700", "$500", "$1,000", "130", "600", "win rate"):
            self.assertNotIn(typed, intro, typed)

    def test_an_attempt_note_states_the_goal_and_no_old_rule(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "book.json"
        path.write_text(json.dumps({"strategy_acceptance": SAVED}), encoding="utf-8")
        with mock.patch.object(book, "BOOK_PATH", path):
            note = learn._attempt_note(_micro_row(1000.0, 200.0))
            self.assertIn("More profit. That is the goal on the scale", note)
            self.assertNotIn("profit / drawdown", note)
            self.assertIn("The take profit stays larger than the stop.", note)
            self.assertNotIn("$750", note)
            self.assertEqual(
                learn._attempt_note({"net_profit": 0.0, "max_drawdown": 0.0, "trades": 0}),
                "This setting did not trade. The search keeps looking for a result that trades.",
            )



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

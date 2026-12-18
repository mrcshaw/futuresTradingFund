"""The weekly re-measure of the library on the newest year, the re-opened search of a row under the bar, the keep-both
filing and the email that names both rows (owner's one-shot 2-to-1 plan, 2026-12-18)."""

import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import book as bookmod
from futuresfund import learn, library
from futuresfund import library_week as lw

NY = ZoneInfo("America/New_York")
PINE = '//@version=5\nstrategy("EMA Cross", overlay=true)\nlength = input.int(20, "Length")\n'
ROW = {
    "id": "ema_cross-abc123456789", "title": "EMA Cross", "script": "EMA Cross", "file": "ema_cross.pine",
    "contract": "NQ1!", "contract_label": "Nasdaq", "timeframe": "5m", "net_profit": 12000.0, "max_drawdown": 2500.0,
    "trades": 180, "win_rate": 48.0, "profit_factor": 1.3, "profit_ratio": 1.4, "params": {"length": 20}, "days": 259,
    "full_dataset": False, "window": "one year", "kind": "Not tested on the full dataset", "primary": True,
    "added_at": "2026-11-01 10:00", "engine": "pinets", "runner": "pinets", "source_sha": "",
}
KEY = f"{ROW['id']}|{ROW['contract']}"


def _reset_state() -> None:
    lw._STATE.update({"running": False, "done": 0, "total": 0, "under_bar": 0, "reopened": [], "started_at": "", "finished_at": "", "error": ""})
    with lw._CACHE_LOCK:
        lw._CACHE.update({"checked": 0.0, "stamp": None, "data": {}})


class WeekTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.notes, self.learning, self.learned = root / "notes", root / "learning", root / "learned"
        for folder in (self.notes, self.learning, self.learned):
            folder.mkdir()
        for patch in (
            mock.patch.object(library, "_NOTES", self.notes),
            mock.patch.object(learn, "NOTES", self.notes),
            mock.patch.object(learn, "LEARNING", self.learning),
            mock.patch.object(learn, "LEARNED", self.learned),
            mock.patch.object(bookmod, "BOOK_PATH", root / "book.json"),
            mock.patch.object(library, "library_script", lambda strategy_id, contract=None: {"id": strategy_id, "title": "EMA Cross", "pine": PINE}),
            mock.patch("futuresfund.research_bars.research_series", lambda root, timeframe, **kwargs: [{"t": 1}, {"t": 2}]),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        library._CACHE.update({"stamp": None, "rows": [], "index_mtime": None, "index_path": None})
        _reset_state()
        self.addCleanup(_reset_state)

    def _remeasure(self, measured: dict, misses: dict, rows=None, filed: dict | None = None, board=None):
        """remeasure_all with a fake engine. `misses` is what the newest-year judgement returns; `filed` what the stored
        row's own judgement returns (empty by default: the row passed today's bar when it was filed)."""
        runs = []

        def fake_run(pine, bars, timeframe, inputs, cancel, root, label, slot, sessions=None, **kwargs):
            runs.append((timeframe, root, slot, sessions, label, pine))
            return dict(measured)

        def judge(row, **kwargs):
            # The stored row carries its id; the newest-year row is the engine's result with the row's settings.
            return dict(filed or {}) if row.get("id") else dict(misses)

        with mock.patch("futuresfund.backtrader_engine.run_script", side_effect=fake_run), \
             mock.patch("futuresfund.objective.acceptance_misses", side_effect=judge) as judged, \
             mock.patch.object(lw, "library_rows", return_value=[dict(ROW)] if rows is None else rows):
            counts = lw.remeasure_all(board=board)
        return counts, runs, judged

    def test_a_row_under_the_bar_is_stored_and_re_opened(self):
        measured = {"net_profit": -800.0, "max_drawdown": 3000.0, "trades": 150, "win_rate": 38.0, "profit_ratio": 0.9,
                    "profit_factor": 0.8, "tested_from": "2025-12-18 18:00", "tested_through": "2026-12-18 16:00"}
        counts, runs, judged = self._remeasure(measured, {"profit": -800.0, "win_rate": 38.0})
        # The exact script, on engine slot 3, on the year (sessions None).
        self.assertEqual([run[:5] for run in runs], [("5m", "NQ", 3, None, "Year now EMA Cross")])
        self.assertEqual(runs[0][5], PINE)
        # The newest year is judged with the row's own settings, instrument, contract and chart; then the stored row
        # is judged as filed, to tell a row that fell from one filed under an older bar.
        year = judged.call_args_list[0].args[0]
        self.assertEqual((year["instrument"], year["contract"], year["timeframe"]), ("NQ", "NQ1!", "5m"))
        self.assertEqual(year["params"], ROW["params"])
        self.assertEqual(year["net_profit"], -800.0)
        self.assertEqual(judged.call_args_list[1].args[0]["id"], ROW["id"])
        self.assertEqual(len(judged.call_args_list), 2)
        self.assertEqual((counts["rows"], counts["measured"], counts["under_bar"], counts["fell"]), (1, 1, 1, 1))
        stored = json.loads((self.notes / "library_year_now.json").read_text(encoding="utf-8"))
        entry = stored[KEY]
        self.assertEqual((entry["passed"], sorted(entry["misses"]), entry["trades"], entry["win_rate"], entry["net_profit"]),
                         (False, ["profit", "win_rate"], 150, 38.0, -800.0))
        self.assertEqual(set(entry), {"checked_at", "trades", "win_rate", "net_profit", "max_drawdown", "profit_ratio",
                                      "profit_factor", "tested_from", "tested_through", "passed", "misses"})
        self.assertEqual(lw.year_results()[KEY]["max_drawdown"], 3000.0)
        # The page gets it beside the recent check.
        row = library._with_recent(dict(ROW), {})
        self.assertEqual(row["year_now"]["passed"], False)
        self.assertNotIn("recent", row)
        # The re-opened copy: exact script in the learning folder, a note naming the old row, first in the queue.
        self.assertEqual(len(counts["reopened"]), 1)
        name = counts["reopened"][0]
        self.assertEqual(name, "reopened_EMA_Cross_abc123456789.txt")
        self.assertEqual((self.learning / name).read_text(encoding="utf-8"), PINE)
        note = json.loads((self.notes / "reopened" / "reopened_EMA_Cross_abc123456789.json").read_text(encoding="utf-8"))
        self.assertEqual((note["reopened_from"], note["contract"], note["timeframe"], note["year_now"]["win_rate"]), (ROW["id"], "NQ1!", "5m", 38.0))
        self.assertEqual(json.loads((self.notes / "queue_first.json").read_text(encoding="utf-8")), [name])
        self.assertEqual(lw.reopened_from(name), ROW["id"])
        self.assertEqual(lw.reopened_from("ema_cross.pine"), "")
        self.assertEqual(learn._queue_first(), [name])
        # Not queued twice while the copy waits, and the queue keeps its other names.
        self.assertTrue(lw.already_queued(ROW))
        self.assertIsNone(lw.reopen(ROW))
        counts, runs, _ = self._remeasure(measured, {"profit": -800.0})
        self.assertEqual((len(runs), counts["under_bar"], counts["fell"], counts["reopened"]), (1, 1, 1, []))
        self.assertEqual(lw.progress()["under_bar"], 1)

    def test_a_row_that_passes_on_the_newest_year_is_stored_and_left_alone(self):
        measured = {"net_profit": 9000.0, "max_drawdown": 1500.0, "trades": 170, "win_rate": 47.0, "profit_ratio": 2.1, "profit_factor": 1.5}
        counts, _runs, _ = self._remeasure(measured, {})
        self.assertEqual((counts["under_bar"], counts["reopened"]), (0, []))
        entry = lw.year_results()[KEY]
        self.assertEqual((entry["passed"], entry["misses"], entry["profit_ratio"]), (True, {}, 2.1))
        self.assertEqual(list(self.learning.iterdir()), [])
        self.assertFalse((self.notes / "queue_first.json").exists())
        shown = lw.progress()
        self.assertEqual((shown["running"], shown["done"], shown["total"]), (False, 1, 1))

    def test_a_run_that_did_not_finish_leaves_no_result(self):
        counts, _runs, _ = self._remeasure({"error": "boom"}, {})
        self.assertEqual((counts["measured"], counts["under_bar"]), (0, 0))
        self.assertEqual(lw.year_results(), {})
        # Rows on a chart research does not fold, or on an unknown contract, are skipped before the engine.
        self.assertIsNone(lw.measure_row({**ROW, "timeframe": "4h"}, []))
        self.assertIsNone(lw.measure_row({**ROW, "contract": "XX1!"}, []))
        self.assertEqual(lw.root_of("NG1!"), "NG")
        self.assertEqual(lw.root_of("GC1!"), "GC")
        self.assertIsNone(lw.root_of("XX1!"))

    def test_every_chart_research_folds_gets_a_year_now_entry(self):
        from futuresfund import research_bars

        self.assertEqual(lw.CHARTS, set(research_bars._WIDTH))
        measured = {"net_profit": 9000.0, "max_drawdown": 1500.0, "trades": 170, "win_rate": 47.0, "profit_ratio": 2.1}
        for timeframe in ("1m", "3m", "30m"):
            counts, runs, _ = self._remeasure(measured, {}, rows=[{**ROW, "timeframe": timeframe}])
            self.assertEqual(([run[0] for run in runs], counts["measured"]), ([timeframe], 1), timeframe)
            self.assertIn(KEY, lw.year_results())

    def test_the_newest_year_is_judged_with_the_rows_settings(self):
        """The judgement unpatched, on the desk's own profile: the bracket and the second window's stop come from params."""
        from tests import PRODUCTION_DEFAULTS

        measured = {"net_profit": 9000.0, "max_drawdown": 1500.0, "trades": 170, "win_rate": 47.0, "profit_ratio": 2.1,
                    "profit_factor": 1.5, "stop_dollars": 500.0}
        with mock.patch("futuresfund.backtrader_engine.run_script", return_value=dict(measured)), \
             mock.patch("futuresfund.book.strategy_acceptance", return_value=dict(PRODUCTION_DEFAULTS)):
            plain = lw.measure_row({**ROW, "params": {"length": 20}}, [{"t": 1}])
            narrow = lw.measure_row({**ROW, "params": {"stop_dollars": 500, "tp_dollars": 750}}, [{"t": 1}])
            wide = lw.measure_row({**ROW, "params": {"stop_dollars": 500, "w2_stop_dollars": 1500, "target_mult": 2.0}}, [{"t": 1}])
        self.assertEqual((plain["passed"], plain["misses"]), (True, {}))
        self.assertEqual((narrow["passed"], narrow["misses"]), (False, {"bracket": 1.5}))
        self.assertEqual((wide["passed"], wide["misses"]), (False, {"stop_cap": 1500.0}))

    def test_a_run_that_stored_nothing_still_counts_as_the_weeks_attempt(self):
        board = mock.Mock()
        saturday = datetime(2026, 12, 19, 18, 30, tzinfo=NY)
        with mock.patch.object(lw, "_now", return_value="2026-12-19 18:05"):
            # An empty library: no row ran, nothing is posted, and the attempt is on record.
            counts, runs, _ = self._remeasure({}, {}, rows=[], board=board)
            self.assertEqual((counts["rows"], counts["measured"], runs), (0, 0, []))
            self.assertEqual(lw.year_results(), {})
            run = lw.last_run()
            self.assertEqual((run["started_at"], run["finished_at"], run["rows"], run["measured"], run["reopened"]),
                             ("2026-12-19 18:05", "2026-12-19 18:05", 0, 0, []))
            self.assertEqual(lw.newest_check(), "2026-12-19 18:05")
            self.assertTrue(lw.due(saturday, ""))
            self.assertFalse(lw.due(saturday, lw.newest_check()), "the attempt counts: the loop does not start it again")
            self.assertFalse(lw.due(datetime(2026, 12, 20, 9, 0, tzinfo=NY), lw.newest_check(), catch_up=True))
            board.post.assert_not_called()
            # Every row's run failed (the engine down): the same.
            counts, runs, _ = self._remeasure({"error": "boom"}, {}, board=board)
            self.assertEqual((counts["measured"], len(runs)), (0, 1))
            self.assertEqual(lw.year_results(), {})
            self.assertFalse(lw.due(saturday, lw.newest_check()))
            board.post.assert_not_called()
            # A run that measured a row posts once, and the stamp carries its counts.
            measured = {"net_profit": 9000.0, "max_drawdown": 1500.0, "trades": 170, "win_rate": 47.0, "profit_ratio": 2.1}
            self._remeasure(measured, {}, board=board)
        self.assertEqual(board.post.call_count, 1)
        self.assertIn("1 of 1 rows ran", board.post.call_args.args[1])
        self.assertEqual((lw.last_run()["measured"], lw.last_run()["under_bar"], lw.last_run()["fell"]), (1, 0, 0))
        self.assertEqual(set(lw.year_results()), {KEY})

    def test_a_parked_copy_is_not_re_opened_again(self):
        under = {"net_profit": -800.0, "max_drawdown": 3000.0, "trades": 150, "win_rate": 38.0, "profit_ratio": 0.9}
        counts, _runs, _ = self._remeasure(under, {"win_rate": 38.0})
        name = counts["reopened"][0]
        # The chart engines could not run the copy and parked it in another folder; the queue moved on.
        parked = Path(self.tmp.name) / "cannotRunStrategies"
        parked.mkdir()
        (self.learning / name).rename(parked / name)
        (self.notes / "queue_first.json").unlink()
        self.assertEqual(list(self.learning.iterdir()), [])
        self.assertTrue(lw.already_queued(ROW), "the note is the record")
        counts, _runs, _ = self._remeasure(under, {"win_rate": 38.0})
        self.assertEqual((counts["under_bar"], counts["fell"], counts["reopened"]), (1, 1, []))
        self.assertEqual(list(self.learning.iterdir()), [])
        self.assertFalse((self.notes / "queue_first.json").exists())
        # The note stands for a copy that was made: when the copy fails, the note goes and next week tries again.
        lw.reopened_note_path(name).unlink()
        self.assertFalse(lw.already_queued(ROW))
        with mock.patch.object(learn, "LEARNING", self.notes / "library_year_now.json" / "learning"), \
             mock.patch.object(lw.traceback, "print_exc"):
            counts, _runs, _ = self._remeasure(under, {"win_rate": 38.0})
        self.assertEqual(counts["reopened"], [])
        self.assertIn(ROW["id"], lw.progress()["error"])
        self.assertFalse(lw.reopened_note_path(name).exists())
        self.assertFalse(lw.already_queued(ROW))

    def test_only_a_row_that_fell_is_re_opened_the_oldest_first_and_at_most_the_cap(self):
        from futuresfund import instrument_round as ir

        under = {"net_profit": 2000.0, "max_drawdown": 2500.0, "trades": 120, "win_rate": 39.0, "profit_ratio": 1.2}
        # Filed under an older bar: the stored row misses today's bar too. Marked under the bar, not re-opened.
        counts, _runs, judged = self._remeasure(under, {"win_rate": 39.0}, filed={"bracket": 1.5})
        self.assertEqual((counts["under_bar"], counts["fell"], counts["reopened"]), (1, 0, []))
        self.assertIs(lw.year_results()[KEY]["passed"], False)
        self.assertEqual(list(self.learning.iterdir()), [])
        self.assertEqual(judged.call_args_list[-1].args[0]["id"], ROW["id"], "the stored row is judged as filed")
        # Seven rows that fell (passed when filed, under the bar now): the five filed first are re-opened, in that
        # order; every one of the seven is stored under the bar and counted on the Instruments table.
        filed_at = ["2026-12-01", "2026-10-05", "2026-11-20", "2026-09-01", "2026-12-10", "2026-08-15", "2026-11-01"]
        rows = [{**ROW, "id": f"ema_cross-{index:012d}", "script": f"EMA Cross {index}", "title": f"EMA Cross {index}",
                 "added_at": f"{when} 10:00"} for index, when in enumerate(filed_at)]
        (self.notes / "untested_library.json").write_text(
            json.dumps({"full_dataset": False, "window": "one year", "rows": rows}), encoding="utf-8")
        self.assertEqual(lw.REOPEN_WEEKLY_CAP, 5)
        counts, runs, _ = self._remeasure(under, {"win_rate": 39.0}, rows=rows)
        self.assertEqual((len(runs), counts["under_bar"], counts["fell"]), (7, 7, 7))
        self.assertEqual(counts["reopened"], [lw.reopen_name(rows[index]) for index in (5, 3, 1, 6, 2)])
        self.assertEqual(sorted(path.name for path in self.learning.iterdir()), sorted(counts["reopened"]))
        self.assertEqual(json.loads((self.notes / "queue_first.json").read_text(encoding="utf-8")), list(reversed(counts["reopened"])))
        stored = lw.year_results()
        self.assertEqual([stored[f"{row['id']}|NQ1!"]["passed"] for row in rows], [False] * 7)
        ir._PASSING.update({"at": 0.0, "found": {}})
        self.addCleanup(lambda: ir._PASSING.update({"at": 0.0, "found": {}}))
        with mock.patch("futuresfund.learn.research_instruments", lambda: ["NQ"]):
            table = {row["root"]: row for row in ir.status()}
        self.assertEqual(table["NQ"]["under_bar_now"], 7)
        # Next week the two that waited are re-opened; the five already have their notes.
        counts, _runs, _ = self._remeasure(under, {"win_rate": 39.0}, rows=rows)
        self.assertEqual(counts["reopened"], [lw.reopen_name(rows[index]) for index in (0, 4)])

    def test_a_row_from_the_natural_gas_engine_is_labelled_and_measured(self):
        # The contracts of the chart folders back in the round (roster.ENGINE_ROOTS, 2026-12-18) are labelled like the rest.
        self.assertEqual(library.contract_of("Gas Open", "gas_open.pine", "NG1!"), ("NG1!", "Natural gas"))
        self.assertEqual(library.contract_of("Natural gas open drive", ""), ("NG1!", "Natural gas"))
        self.assertEqual(library.contract_of("Cattle fade", "le_fade.pine", "LE1!"), ("LE1!", "Live cattle"))
        self.assertEqual(library.contract_of("Live cattle fade", ""), ("LE1!", "Live cattle"))
        self.assertEqual(library.contract_of("Cattle open", ""), ("LE1!", "Live cattle"))
        self.assertEqual(library.contract_of("Feeder cattle trend", ""), ("GF1!", "Feeder cattle"))
        self.assertEqual(library.contract_of("Feeder breakout", "", "GF1!"), ("GF1!", "Feeder cattle"))
        self.assertEqual([library._RESEARCH_ROOT[name] for name in ("NG1!", "LE1!", "GF1!")], ["NG", "LE", "GF"])
        # The weekly run measures a row filed from the NG engine on the NG chart.
        gas = {**ROW, "id": "gas_open-aaaaaaaaaaaa", "contract": "NG1!", "contract_label": "Natural gas", "script": "Gas Open", "title": "Gas Open"}
        measured = {"net_profit": 9000.0, "max_drawdown": 1500.0, "trades": 170, "win_rate": 47.0, "profit_ratio": 2.1}
        counts, runs, _ = self._remeasure(measured, {}, rows=[gas])
        self.assertEqual(([run[:3] for run in runs], counts["measured"]), ([("5m", "NG", 3)], 1))
        self.assertIn("gas_open-aaaaaaaaaaaa|NG1!", lw.year_results())
        # The daily recent check measures it too, and a contract the library's own table does not name falls back to
        # the desk's roots (contracts.root_of) instead of being skipped for good.
        found = {"NG1!": {"strategies": [], "untested": [gas]},
                 "MGC1!": {"strategies": [{**ROW, "id": "mgc-bbbbbbbbbbbb", "contract": "MGC1!"}], "untested": []}}
        roots = []

        def fake_run(pine, bars, timeframe, inputs, cancel, root, label, slot, sessions=None, **kwargs):
            roots.append(root)
            return {"net_profit": 400.0, "max_drawdown": 50.0, "trades": 3, "win_rate": 33.3}

        with mock.patch.object(library, "_shelves", return_value=[{"contract": "NG1!"}, {"contract": "MGC1!"}]), \
             mock.patch.object(library, "search_library", side_effect=lambda contract, query="": found[contract]), \
             mock.patch("futuresfund.backtrader_engine.run_script", side_effect=fake_run):
            counts = library.recheck_recent()
        self.assertEqual(sorted(set(roots)), ["MGC", "NG"])
        self.assertEqual(counts["Holding up"], 2)
        recent = library.recent_results()
        self.assertEqual(recent["gas_open-aaaaaaaaaaaa|NG1!"]["verdict"], "Holding up")
        self.assertEqual(recent["mgc-bbbbbbbbbbbb|MGC1!"]["verdict"], "Holding up")

    def test_the_re_searched_row_is_filed_beside_the_old_one(self):
        (self.notes / "untested_library.json").write_text(
            json.dumps({"full_dataset": False, "window": "one year", "rows": [dict(ROW)]}), encoding="utf-8")
        bookmod.save_strategy_acceptance({"min_profit": 3000, "profit_factor": 1.1, "win_rate": 40, "min_trades": 100, "max_fall": 10000, "risk_cap": 1000})
        name = lw.reopen_name(ROW)
        note = lw.reopened_note_path(name)
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(json.dumps({"reopened_from": ROW["id"]}), encoding="utf-8")
        # The chart engines' search of the copy filed a passing run: same strategy name, contract and chart as the old row.
        entry = {**ROW, "id": "reopened_ema_cross_abc123456789-ffffffffffff", "file": name, "title": "EMA Cross length 30",
                 "params": {"length": 30}, "net_profit": 9000.0, "max_drawdown": 2000.0, "trades": 160, "win_rate": 52.0}
        entry.pop("kind")
        entry.pop("added_at")
        with mock.patch.object(library, "library_ready", lambda row: True), \
             mock.patch("futuresfund.strategy.pine_text", return_value=PINE):
            self.assertTrue(library.record_untested(entry))
            stored = library._load_untested()
            self.assertEqual(sorted(row["id"] for row in stored), sorted([ROW["id"], entry["id"]]))
            new = next(row for row in stored if row["id"] == entry["id"])
            old = next(row for row in stored if row["id"] == ROW["id"])
            self.assertEqual(new["reopened_from"], ROW["id"])
            self.assertNotIn("reopened_from", old)
            self.assertNotEqual(library._shelf_key(new), library._shelf_key(old))
            self.assertEqual(library._shelf_key(new)[:3], library._shelf_key(old)[:3])
            # Both stay through the page's merge, and the old row is not archived.
            self.assertEqual(sorted(row["id"] for row in library._untested_rows()), sorted([ROW["id"], entry["id"]]))
            self.assertEqual(library.deleted_rows(), [])
            # The copy now counts as queued, so the weekly run does not re-open the old row again.
            self.assertTrue(lw.already_queued(ROW))
            # A plain better run of the same name still takes the old row's place, as before.
            better = {**ROW, "id": "ema_cross-bbbbbbbbbbbb", "params": {"length": 25}, "net_profit": 20000.0, "trades": 190}
            better.pop("kind")
            better.pop("added_at")
            self.assertTrue(library.record_untested(better))
            self.assertEqual(sorted(row["id"] for row in library._load_untested()), sorted([better["id"], entry["id"]]))

    def test_the_email_names_both_rows_in_one_message(self):
        from futuresfund import notifications as nt

        sent = []
        with mock.patch("futuresfund.mailer.report_recipients", return_value=["owner@example.com"]), \
             mock.patch("futuresfund.mailer.send_to", side_effect=lambda to, body, subject: sent.append((list(to), subject, body)) or {"sent": True}), \
             mock.patch.object(lw, "year_results", return_value={KEY: {"checked_at": "2026-12-19 18:30", "win_rate": 38.0, "trades": 150,
                                                                       "net_profit": -800.0, "passed": False, "misses": {"profit": -800.0, "win_rate": 38.0}}}):
            nt._CACHE.clear()
            old = {**ROW, "_list": "Not tested on the full dataset"}
            self.assertEqual(nt.check_library([old]), [])     # the first check only remembers what is there
            new = {**ROW, "id": "reopened_ema_cross_abc123456789-ffffffffffff", "reopened_from": ROW["id"], "net_profit": 9000.0,
                   "max_drawdown": 2000.0, "trades": 160, "win_rate": 52.0, "_list": "Not tested on the full dataset"}
            self.assertEqual([row["id"] for row in nt.check_library([old, new])], [new["id"]])
            self.assertEqual(len(sent), 1)
            to, subject, body = sent[0]
            self.assertEqual(subject, "Re-searched: EMA Cross")
            self.assertIn("re-searched: old values under the bar", body)
            self.assertIn(ROW["id"], body)
            self.assertIn(new["id"], body)
            self.assertIn("38.0% won, 150 trades", body)
            self.assertIn("misses profit, win_rate", body)
            self.assertIn("160 trades, 52.0% won", body)
            self.assertNotIn("Added to the strategy library", body)
            # A plain new row and a re-searched one share one message with both parts.
            plain = {**ROW, "id": "other-111111111111", "script": "Other", "title": "Other", "_list": "Strategy library"}
            self.assertEqual(len(nt.check_library([old, new, plain, {**new, "id": "reopened_ema_cross_abc123456789-eeeeeeeeeeee"}])), 2)
            _to, subject, body = sent[1]
            self.assertEqual(subject, "2 new strategies in the strategy library")
            self.assertIn("Added to the strategy library:", body)
            self.assertIn("Re-searched: old values under the bar, new values filed:", body)

    def test_the_week_is_due_on_saturday_evening_once_and_made_up_after_a_long_gap(self):
        saturday = datetime(2026, 12, 19, 18, 5, tzinfo=NY)
        self.assertEqual(saturday.weekday(), lw.REMEASURE_WEEKDAY)
        self.assertTrue(lw.due(saturday, ""))
        self.assertTrue(lw.due(saturday, "2026-12-12 18:40"))
        self.assertFalse(lw.due(saturday, "2026-12-19 18:30"), "a result with today's date means the week's run is done")
        self.assertFalse(lw.due(datetime(2026, 12, 19, 17, 59, tzinfo=NY), ""), "the daily recent check runs first")
        sunday = datetime(2026, 12, 20, 18, 5, tzinfo=NY)
        self.assertFalse(lw.due(sunday, "2026-12-12 18:40"))
        self.assertTrue(lw.due(sunday, "2026-12-10 18:40", catch_up=True), "a run missed for over a week is made up at start")
        self.assertTrue(lw.due(sunday, "", catch_up=True))
        self.assertFalse(lw.due(sunday, "2026-12-19 18:40", catch_up=True))

    def test_the_routes(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        app = FastAPI()
        app.include_router(lw.router)
        client = TestClient(app)
        shown = client.get("/api/library/year-now").json()
        self.assertEqual((shown["running"], shown["results"], shown["last_run"]), (False, {}, {}))
        ran = []
        with mock.patch.object(lw, "_run", side_effect=lambda board=None: ran.append(board) or {}):
            self.assertTrue(client.post("/api/library/remeasure").json()["started"])
            for _ in range(100):
                if ran:
                    break
                time.sleep(0.02)
        self.assertEqual(ran, [None])
        with lw._RUN:
            answer = client.post("/api/library/remeasure").json()
        self.assertFalse(answer["started"])
        self.assertIn("already running", answer["detail"])


if __name__ == "__main__":
    unittest.main()

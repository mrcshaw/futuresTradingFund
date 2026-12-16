"""The library on micros (owner, 2026-11-12): one row per name, contract and chart, the higher profit / drawdown wins,
a row filed in full-size dollars is shown re-priced and left alone on disk, and a script that is handed out says
where to run it and what to trade.

The notes folder, the proving folder and the book are the test's own, so nothing here reads the owner's.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import account_mix, consistency_track, library, micro_account, proving
from futuresfund import book as bookmod

SCRIPT = '//@version=6\nstrategy("Held", overlay=true)\nlength = input.int(10, "Length")\npv = input.float(50, "Point Value ($)")\n'
LIMITS = {"risk_cap": 500.0, "max_fall": 1000.0, "max_micros": 10, "micro_commission": 1.0}
WEEKS = [f"2026-{month:02d}-{day:02d}" for month in range(1, 7) for day in (5, 12, 19, 26)] + ["2026-07-06", "2026-07-13"]


def micro(run_id: str, profit: float, drawdown: float, **extra) -> dict:
    """A year on the ES 5m chart counted on one MES: a $1,000 stop is $102 at risk on one micro."""
    row = {
        "id": run_id, "title": "Held", "script": "Held", "file": "held.pine", "contract": "ES1!", "contract_label": "ES", "timeframe": "5m",
        "net_profit": profit, "max_drawdown": drawdown, "trades": 120, "win_rate": 45.0, "profit_factor": 1.5, "days": 260,
        "stop_dollars": 1000.0, "params": {"length": 14, "stop_dollars": 1000.0},
        "signals_on": "ES", "trades_on": "MES", "unit_contracts": 1, "unit_risk": 102.0, "micro_commission": 1.0,
        "full_size": {"net_profit": profit * 10 + 1080.0, "max_drawdown": drawdown * 10},
    }
    row.update(extra)
    return row


def legacy(run_id: str, profit: float, drawdown: float, trades: int, contract: str = "ES1!", timeframe: str = "15m", **params) -> dict:
    """A row as it was filed before the change: one full-size contract's dollars, no word on a micro."""
    return {
        "id": run_id, "title": "Held", "script": "Held", "file": "held.pine", "contract": contract, "contract_label": contract[:2], "timeframe": timeframe,
        "net_profit": profit, "max_drawdown": drawdown, "trades": trades, "win_rate": 50.0, "profit_factor": 1.8, "days": 260,
        "stop_dollars": 700.0, "params": {"length": 14, "stop_dollars": 700, **params},
        "kind": "Not tested on the full dataset", "full_dataset": False, "window": "one year",
    }


class MicroLibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        home = Path(self.tmp.name)
        self.saved_cache = dict(library._CACHE)
        library._CACHE.clear()
        library._CACHE.update({"stamp": None, "rows": [], "index_mtime": None, "index_path": None})
        self.patches = [
            mock.patch.object(library, "_NOTES", home / "notes"),
            mock.patch("futuresfund.learn.NOTES", home / "notes"),
            mock.patch.object(bookmod, "BOOK_PATH", home / "book.json"),
            mock.patch("futuresfund.strategy.pine_text", return_value=SCRIPT),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        library._CACHE.clear()
        library._CACHE.update(self.saved_cache)
        self.tmp.cleanup()

    # ---- the slot and the order ----

    def test_one_slot_per_name_contract_and_chart(self):
        self.assertTrue(library.record_untested(micro("es-5m", 1200.0, 300.0)))
        self.assertTrue(library.record_untested(micro("es-15m", 1200.0, 300.0, timeframe="15m")))
        self.assertTrue(library.record_untested(micro("gc-5m", 1200.0, 300.0, contract="GC1!", signals_on="GC", trades_on="MGC")))
        # The same name with another stop and another count of contracts is the same slot: one row stays.
        bigger = micro("es-5m-two", 1300.0, 400.0, unit_contracts=2, unit_risk=204.0, params={"length": 14, "stop_dollars": 1000.0, "trade_contracts": 2})
        self.assertFalse(library.record_untested(bigger))
        self.assertEqual(sorted(row["id"] for row in library._load_untested()), ["es-15m", "es-5m", "gc-5m"])

    def test_a_better_run_takes_the_place_of_the_one_filed(self):
        # 1,200 / 300 is a ratio of 4: three MES make $3,600 inside the $1,000 drawdown.
        self.assertTrue(library.record_untested(micro("first", 1200.0, 300.0)))
        # More profit on one micro at a ratio of 3.2 is not better: it is not added.
        self.assertFalse(library.record_untested(micro("richer", 1600.0, 500.0)))
        self.assertEqual([row["id"] for row in library._load_untested()], ["first"])
        # Less profit on one micro at a ratio near 4.9 is better: it takes the first row's place, and the first
        # row goes to the deleted archive (owner, 2026-12-15: one version of a strategy, the best).
        self.assertTrue(library.record_untested(micro("steadier", 1000.0, 200.0)))
        self.assertEqual([row["id"] for row in library._load_untested()], ["steadier"])
        self.assertEqual([item["row"]["id"] for item in library.deleted_rows()], ["first"])

    def test_a_passing_row_beats_a_failing_one_whatever_the_ratio(self):
        # One micro of the second run already falls $1,200: it fails the drawdown, though its ratio is higher.
        passing, failing = micro("passing", 1200.0, 300.0), micro("failing", 6000.0, 1200.0)
        self.assertEqual([row["id"] for row in library._pick_best([failing, passing])], ["passing"])
        self.assertEqual([row["id"] for row in library._pick_best([passing, failing])], ["passing"])

    def test_the_list_is_ordered_by_ratio_highest_first(self):
        rows = [
            micro("low", 1600.0, 500.0, timeframe="15m"),
            micro("high", 1000.0, 200.0),
            micro("middle", 1200.0, 300.0, contract="GC1!", signals_on="GC", trades_on="MGC"),
        ]
        self.assertEqual([row["id"] for row in library.waiting_rows(rows)], ["high", "middle", "low"])

    def test_a_refiled_row_with_another_ratio_is_noticed(self):
        stored = library._stamp_untested(micro("same", 1200.0, 300.0, ratio=4.0))
        self.assertEqual(library._untested_token(stored), library._untested_token(dict(stored)))
        self.assertNotEqual(library._untested_token(stored), library._untested_token({**stored, "ratio": 3.5}))
        self.assertNotEqual(library._untested_token(stored), library._untested_token({**stored, "max_drawdown": 350.0}))
        # The stamp keeps the micro keys as they were filed.
        for key in ("signals_on", "trades_on", "unit_contracts", "unit_risk", "micro_commission", "full_size", "ratio"):
            self.assertEqual(stored[key], micro("same", 1200.0, 300.0, ratio=4.0)[key])

    def test_the_tag_and_the_shelves_follow_the_new_studies(self):
        self.assertEqual(library.OBJECTIVE_TAG, "micro-ratio")
        library._write_untested([library._stamp_untested(legacy("old-mnq", 8930.0, 2780.0, 221, contract="MNQ1!"))])
        shelves = library._shelves()
        # ES, gold, Nasdaq and the Dow come first; a contract a row is already filed on keeps its shelf.
        self.assertEqual([item["contract"] for item in shelves], ["ES1!", "GC1!", "NQ1!", "YM1!", "MNQ1!"])
        self.assertEqual(shelves[-1]["untested"], 1)

    # ---- rows filed before the change ----

    def test_a_full_size_row_is_shown_repriced_with_its_size_and_stays_as_filed_on_disk(self):
        filed = legacy("old-es", 36092.5, 3417.0, 70)
        library._write_untested([filed])
        [shown] = library.search_library("all")["untested"]
        # One MES: a tenth of the move, the script's $5.50 a side taken out and $1.00 a side charged.
        self.assertTrue(shown["repriced"])
        self.assertEqual((shown["signals_on"], shown["trades_on"]), ("ES", "MES"))
        self.assertEqual((shown["net_profit"], shown["max_drawdown"]), (3546.25, 341.7))
        # Two MES fit the $1,000 drawdown; the $700 stop is $72 a micro.
        self.assertEqual((shown["size"], shown["micros"], shown["risk"]), ("2 MES", 2, 144.0))
        self.assertEqual(shown["sized"], {"net_profit": 7092.5, "max_drawdown": 683.4})
        self.assertEqual(shown["full_size"], {"net_profit": 36092.5, "max_drawdown": 3417.0})
        self.assertEqual(shown["months"], micro_account.months_to_pass(shown, 260, LIMITS))
        self.assertEqual(shown["fails"], "")
        # The file still holds the row in the dollars it was filed in, with nothing re-priced.
        [stored] = library._load_untested()
        self.assertEqual((stored["net_profit"], stored["max_drawdown"], stored["trades"]), (36092.5, 3417.0, 70))
        for key in ("repriced", "trades_on", "signals_on", "sized", "micros", "risk", "ratio", "full_size", "size", "months", "fails"):
            self.assertNotIn(key, stored)
        # A second read changes nothing either.
        before = library._untested_path().read_text(encoding="utf-8")
        library.search_library("all")
        self.assertEqual(library._untested_path().read_text(encoding="utf-8"), before)

    def test_a_full_size_row_that_cannot_fit_the_drawdown_says_what_it_fails(self):
        # One MES of this row already falls more than $1,000.
        library._write_untested([legacy("deep", 53895.0, 16000.0, 200)])
        [shown] = library.search_library("all")["untested"]
        self.assertEqual(shown["size"], "1 MES")
        self.assertNotEqual(shown["fails"], "")

    def test_two_old_versions_of_one_name_keep_the_better(self):
        # Filed under two risk bands before the change: five contracts and one contract of the same name on NQ 15m.
        five = legacy("five", 140950.0, 34525.0, 365, contract="NQ1!", trade_contracts=5)
        one = legacy("one", 31609.0, 4942.5, 151, contract="NQ1!", trade_contracts=1)
        library._write_untested([five, one])
        shown = library.search_library("all")["untested"]
        # Five MNQ fall more than $1,000, so that version fails today's drawdown box; the one that passes is kept
        # and the other goes to the deleted archive (owner, 2026-12-15).
        self.assertEqual([(row["id"], row["size"]) for row in shown], [("one", "2 MNQ")])
        self.assertEqual([row["id"] for row in library._load_untested()], ["one"])
        self.assertEqual([item["row"]["id"] for item in library.deleted_rows()], ["five"])

    # ---- rows filed after the change ----

    def test_a_micro_row_passes_through(self):
        row = micro("new", 1200.0, 300.0, weekly={"weeks": 26, "weeks_up": 26, "weeks_down": 0, "down_share": 0.0, "by_week": {week: 40.0 for week in WEEKS}})
        self.assertTrue(library.record_untested(row))
        [stored] = library._load_untested()
        for key in ("signals_on", "trades_on", "unit_contracts", "unit_risk", "micro_commission", "full_size", "weekly"):
            self.assertEqual(stored[key], row[key])
        [shown] = library.search_library("ES1!")["untested"]
        self.assertNotIn("repriced", shown)
        # The row's own dollars stay for one micro; the account's are beside them with the size.
        self.assertEqual((shown["net_profit"], shown["max_drawdown"]), (1200.0, 300.0))
        self.assertEqual((shown["size"], shown["micros"], shown["risk"], shown["ratio"]), ("3 MES", 3, 306.0, 4.0))
        self.assertEqual(shown["sized"], {"net_profit": 3600.0, "max_drawdown": 900.0})
        self.assertEqual(shown["months"], 5.0)
        self.assertEqual(shown["contract"], "ES1!")
        self.assertEqual(shown["fails"], "")

    def test_a_row_on_its_own_contract_keeps_its_own_dollars(self):
        shown = library.shown_row(legacy("mnq", 8930.0, 2780.0, 221, contract="MNQ1!"), LIMITS)
        self.assertNotIn("repriced", shown)
        self.assertEqual((shown["net_profit"], shown["size"]), (8930.0, ""))
        self.assertEqual(shown["sized"], {"net_profit": 8930.0, "max_drawdown": 2780.0})

    def test_a_recovered_entry_carries_the_micro_keys(self):
        notes = library._NOTES
        notes.mkdir(parents=True, exist_ok=True)
        trial = {**micro("x", 1200.0, 300.0), "engine": "pinets", "runner": "pinets", "instrument": "ES", "micros": 3, "risk": 306.0,
                 "sized": {"net_profit": 3600.0, "max_drawdown": 900.0}, "ratio": 4.0, "weekly": {"weeks": 30, "down_share": 20.0}}
        entry = library._passed_entry({"title": "Held", "file": "held.pine"}, notes / "held.json", trial)
        self.assertIsNotNone(entry)
        for key in micro_account.ROW_KEYS:
            self.assertEqual(entry[key], trial[key])
        self.assertEqual(entry["weekly"], {"weeks": 30, "down_share": 20.0})

    # ---- the script that is handed out ----

    def assert_header_then_script(self, pine: str) -> list[str]:
        """Every line above the version line is a comment, and the script follows unchanged from its version line."""
        lines = pine.splitlines()
        start = next(index for index, line in enumerate(lines) if line.startswith("//@version"))
        self.assertGreater(start, 0)
        for line in lines[:start]:
            self.assertTrue(line.startswith("// "), line)
        self.assertEqual(lines[start], "//@version=5")
        self.assertTrue(lines[start + 1].startswith("strategy("))
        return lines[:start]

    def test_the_library_script_is_the_script_with_its_values_and_no_notes(self):
        library._write_untested([library._stamp_untested(micro("new", 1200.0, 300.0))])
        opened = library.library_script("new", "ES1!")
        # The script is handed out as written with its values set: no notes on top (owner, 2026-11-12). A version 6
        # script is handed out as version 5 (owner, 2026-12-14: "for the scripts that have version=6 replace with version=5").
        self.assertTrue(opened["pine"].startswith("//@version=5"))
        self.assertNotIn("Run this script on", opened["pine"])
        # The script itself is the one for the ES chart: the row's inputs, ES's point value, no change of size.
        self.assertIn('input.int(14, "Length")', opened["pine"])
        self.assertIn("input.float(50,", opened["pine"])
        body = opened["pine"].split("//@version=5\n", 1)[1]
        self.assertEqual(body.count("\n"), SCRIPT.count("\n") - 1)

    def test_an_old_row_says_it_was_repriced_and_a_micro_chart_row_names_its_own_contract(self):
        old = "\n".join(library.run_notes(legacy("old-es", 36092.5, 3417.0, 70), "ES", "", LIMITS).splitlines())
        self.assertIn("Run this script on the ES 15m chart", old)
        self.assertIn("Place the orders on 2 MES", old)
        self.assertIn("$3,417 drawdown", old)
        self.assertIn("filed in full-size dollars", old)
        own = library.run_notes(legacy("mnq", 8930.0, 2780.0, 221, contract="MNQ1!"), "MNQ", "", LIMITS)
        self.assertIn("Run this script on the MNQ 15m chart and place the orders on MNQ", own)
        self.assertNotIn("micros", own)
        # A row with no result is handed out as it is.
        self.assertEqual(library.run_notes({"id": "added", "contract": "ES1!", "kind": "Added", "net_profit": None}, "ES"), "")
        self.assertEqual(library.run_notes(None, "ES"), "")

    def test_a_saved_pass_keeps_its_size_and_its_script_has_no_notes(self):
        row = micro("pass", 120.0, 60.0, micros=4, risk=408.0, sized={"net_profit": 480.0, "max_drawdown": 240.0}, ratio=0.588)
        proving.mark("held.pine", "ES", "5m", 7, "passed", row, SCRIPT)
        [kept] = proving.rows()
        passed = kept["passed"]["7"]
        for key in micro_account.ROW_KEYS:
            self.assertEqual(passed[key], row[key])
        self.assertEqual(passed["net_profit"], 120.0)
        script = proving.passed_script(kept["id"], 7)
        self.assertTrue(script["pine"].startswith("//@version=5"))
        self.assertNotIn("Place the orders on", script["pine"])
        self.assertIn('input.int(14, "Length")', script["pine"])

    # ---- the ledger and the mix ----

    def test_a_ledger_line_carries_the_size_and_the_ratio(self):
        line = consistency_track.entry(micro("x", 1200.0, 300.0), file="held.pine", root="ES", timeframe="5m", stage_days=None, passed=True, limits=LIMITS)
        self.assertEqual((line["trades_on"], line["micros"], line["risk"], line["ratio"]), ("MES", 3, 306.0, 4.0))
        self.assertEqual(line["sized"], {"net_profit": 3600.0, "max_drawdown": 900.0})
        self.assertEqual(line["band"], consistency_track.MICRO_BAND)
        self.assertEqual((line["net_profit"], line["stop"], line["unit_risk"]), (1200.0, 1000.0, 102.0))
        self.assertEqual(line["misses"], {})
        # A run on its own contract keeps its stop band.
        own = consistency_track.entry({"params": {"stop_dollars": 250}, "net_profit": 500.0, "max_drawdown": 200.0, "trades": 9},
                                      file="m.pine", root="MNQ", timeframe="5m", stage_days=7, passed=False, limits=LIMITS)
        self.assertEqual((own["band"], own["risk"], own["micros"], own["trades_on"]), ("under $500", 250.0, None, None))

    def test_the_mix_counts_a_strategy_at_its_solved_size(self):
        weeks = {week: 40.0 for week in WEEKS}
        filed = micro("new", 1200.0, 300.0, weekly={"weeks": len(WEEKS), "by_week": weeks})
        # Three MES: every one-micro week counts three times.
        self.assertEqual(set(account_mix.weeks_of(filed, {}, LIMITS).values()), {120.0})
        # Weeks kept in full-size dollars for an ES row are not read; weeks kept on the micro are.
        bare = micro("bare", 1200.0, 300.0)
        key = account_mix.row_key(bare)
        self.assertEqual(account_mix.weeks_of(bare, {key: {"by_week": {week: 400.0 for week in WEEKS}}}, LIMITS), {})
        kept = account_mix.weeks_of(bare, {key: {"trades_on": "MES", "by_week": weeks}}, LIMITS)
        self.assertEqual((len(kept), set(kept.values())), (len(WEEKS), {120.0}))
        # A row on its own contract reads its kept weeks as they are.
        own = legacy("mnq", 8930.0, 2780.0, 221, contract="MNQ1!")
        self.assertEqual(set(account_mix.weeks_of(own, {account_mix.row_key(own): {"by_week": weeks}}, LIMITS).values()), {40.0})
        member = account_mix._member(filed)
        self.assertEqual((member["size"], member["net_profit"], member["trades_on"]), ("3 MES", 3600.0, "MES"))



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

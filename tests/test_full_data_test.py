"""The owner's full-data test (spec section 3): a Not tested row run, with its filed values, on the three quarantined periods.

The notes folder is the test's own, the engine is a fake that records what it was given, and the pass is a fake that
reads the profit sign, so nothing here touches the owner's library or runs PineTS.
"""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import full_data_test, library, research_bars
# The real pass, taken before the fixture below stands a fake in its place.
from futuresfund.objective import acceptance_misses as real_acceptance_misses

NY = ZoneInfo("America/New_York")
NEWEST = int(datetime(2026, 12, 17, 17, 0, tzinfo=NY).timestamp())
DAY = 86400
ROW_ID = "one-5m-0123456789ab"


def series(days: int = 1200, step: int = 6 * 3600) -> list[dict]:
    """A synthetic chart ending at NEWEST, one bar every six hours, long enough to hold all three periods."""
    first = NEWEST - days * DAY
    return [{"t": t, "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5, "v": 9.0, "source": "databento"} for t in range(first, NEWEST + 1, step)]


def row(run_id: str = ROW_ID, timeframe: str = "5m", **extra) -> dict:
    base = {
        "id": run_id, "title": "One", "script": "One", "file": "one.pine", "contract": "NQ1!", "contract_label": "Nasdaq",
        "timeframe": timeframe, "net_profit": 5000.0, "max_drawdown": 1200.0, "trades": 200, "win_rate": 50.0,
        "profit_factor": 1.6, "profit_ratio": 2.1, "days": 260, "params": {"length": 14},
        "kind": "Not tested on the full dataset", "full_dataset": False, "window": "one year", "primary": True,
        "added_at": "2026-12-01 10:00", "tested_from": "2025-12-17 18:00", "tested_through": "2026-12-17 17:00",
    }
    base.update(extra)
    return base


class FakeEngine:
    """Stands in for backtrader_engine.run_script: records each call and loses on the periods it is told to."""

    # The shape the engine measures from the trade list (spec 1.3), carried by every result here.
    SHAPE = {"windows": [[570, 1020], [1080, 2010]], "declared": False, "max_per_day": 1, "max_per_window": 1,
             "retries_after_win": 0, "outside_window": 0, "days": 120}

    def __init__(self, losing=()):
        self.calls = []
        self.losing = tuple(losing)

    def __call__(self, pine, bars, timeframe, inputs, cancel, root, label, slot, full=False, sessions=None):
        self.calls.append({"pine": pine, "first": bars[0]["t"], "last": bars[-1]["t"], "count": len(bars), "timeframe": timeframe,
                           "inputs": inputs, "root": root, "label": label, "slot": slot, "full": full, "sessions": sessions})
        loses = any(name in label for name in self.losing)
        # The labels a full=True run carries: they must never land on a row.
        return {"net_profit": -250.0 if loses else 900.0, "max_drawdown": 300.0, "trades": 180, "win_rate": 48.5,
                "profit_ratio": 2.2, "days": 259, "full_dataset": True, "window": "five years", "stop_dollars": None,
                "shape": dict(self.SHAPE), "holes": 0, "instrument": root, "timeframe": timeframe,
                "tested_from": "2000-01-01 00:00", "tested_through": "2000-12-31 00:00"}


def fake_misses(measured, **kwargs):
    profit = measured.get("net_profit")
    return {} if profit is not None and profit > 0 else {"profit": profit}


class FullDataTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved_cache = dict(library._CACHE)
        library._CACHE.clear()
        library._CACHE.update({"stamp": None, "rows": [], "index_mtime": None, "index_path": None})
        self.engine = FakeEngine()
        self.bars = series()
        self.patches = [
            mock.patch.object(library, "_NOTES", Path(self.tmp.name) / "notes"),
            mock.patch.object(library, "_has_script", lambda row: True),
            mock.patch.object(library, "library_ready", lambda row: True),
            mock.patch.object(library, "_limits", lambda: {}),
            mock.patch.object(library, "library_script", lambda strategy_id, contract=None: {"id": strategy_id, "title": "One", "pine": "strategy('One')"}),
            mock.patch("futuresfund.research_bars.full_series", side_effect=lambda root, timeframe, **kwargs: list(self.bars)),
            mock.patch("futuresfund.research_bars.research_series", side_effect=AssertionError("the full-data test must read full_series")),
            mock.patch("futuresfund.backtrader_engine.run_script", side_effect=lambda *args, **kwargs: self.engine(*args, **kwargs)),
            mock.patch("futuresfund.objective.acceptance_misses", side_effect=fake_misses),
        ]
        for patch in self.patches:
            patch.start()
        library._write_untested([row(), row("two-2m-0123456789ab", timeframe="2m"), dict(row("mine-0123456789ab"), kind="Added")])

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        library._CACHE.clear()
        library._CACHE.update(self.saved_cache)
        self.tmp.cleanup()

    def _untested(self, run_id):
        return next((item for item in library._load_untested() if item.get("id") == run_id), None)

    def test_each_period_runs_cold_on_its_own_slice_with_the_filed_script(self):
        state = full_data_test.run([ROW_ID])
        self.assertEqual(len(self.engine.calls), 3)
        periods = research_bars.full_periods("NQ", "5m", rows=self.bars)
        self.assertEqual([name for name, _, _ in periods], ["the year before", "two years before", "the older years"])
        for name, start, end in periods:
            call = next(item for item in self.engine.calls if name in item["label"])
            inside = [bar["t"] for bar in self.bars if start <= bar["t"] < end]
            self.assertEqual(call["first"], inside[0], name)      # cold from the period's first bar
            self.assertEqual(call["last"], inside[-1], name)
            self.assertEqual(call["count"], len(inside), name)
            self.assertTrue(call["full"], name)                    # the whole slice, no research window and no warm-up
            self.assertIsNone(call["sessions"], name)
            self.assertIsNone(call["inputs"], name)                # the values are already in the handed-out script
            self.assertEqual(call["pine"], "strategy('One')")
            self.assertEqual((call["root"], call["timeframe"], call["slot"]), ("NQ", "5m", full_data_test.SLOT))
        # The oldest period starts at the first bar on disk and the newest ends at the quarantine cut.
        self.assertEqual(periods[2][1], self.bars[0]["t"])
        self.assertEqual(periods[0][2], NEWEST - research_bars.RESEARCH_DAYS * DAY)
        self.assertEqual(state["done"], 1)
        self.assertEqual(state["results"][0]["verdict"], "Passed")

    def test_a_row_that_passes_every_period_moves_to_the_shelf_with_the_year_as_its_headline(self):
        state = full_data_test.run([ROW_ID])
        self.assertTrue(state["results"][0]["filed"])
        self.assertIsNone(self._untested(ROW_ID))
        shelf = library._load_index_rows()
        self.assertEqual([item["id"] for item in shelf], [ROW_ID])
        moved = shelf[0]
        self.assertIs(moved["full_dataset"], True)
        self.assertEqual(moved["window"], "full dataset")
        self.assertEqual(moved["net_profit"], 5000.0)              # the filing year stays the headline
        self.assertEqual(moved["trades"], 200)
        self.assertEqual(sorted(moved["periods"]), ["the older years", "the year before", "two years before"])
        for item in moved["periods"].values():
            self.assertTrue(item["passed"])
            self.assertEqual(item["misses"], {})
            self.assertEqual((item["win_rate"], item["net_profit"], item["trades"], item["profit_ratio"]), (48.5, 900.0, 180, 2.2))
            self.assertRegex(item["from"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        self.assertTrue(moved.get("full_tested_at"))
        self.assertNotIn("five years", json.dumps(shelf))          # the engine's labels never land on a row
        self.assertFalse(library.measured_on_one_year(moved))
        # The page's merge does not bring the moved row back to the Not tested list.
        self.assertNotIn(ROW_ID, [item["id"] for item in library._untested_rows()])

    def test_a_row_failing_a_period_stays_on_the_list_with_its_periods(self):
        self.engine = FakeEngine(losing=("two years before",))
        state = full_data_test.run([ROW_ID])
        result = state["results"][0]
        self.assertEqual(result["verdict"], "Failed two years before")
        self.assertFalse(result["filed"])
        self.assertIn("stays on the Not tested list", result["reason"])
        kept = self._untested(ROW_ID)
        self.assertIsNotNone(kept)
        self.assertIs(kept["full_dataset"], False)
        self.assertEqual(kept["window"], "one year")
        self.assertEqual(kept["net_profit"], 5000.0)
        self.assertFalse(kept["periods"]["two years before"]["passed"])
        self.assertEqual(kept["periods"]["two years before"]["misses"], {"profit": -250.0})
        self.assertTrue(kept["periods"]["the year before"]["passed"])
        self.assertTrue(kept["periods"]["the older years"]["passed"])
        self.assertEqual(library._load_index_rows(), [])
        self.assertNotIn("five years", json.dumps(library._load_untested()))

    def test_a_period_without_bars_cannot_pass(self):
        self.bars = series(days=400)                               # the chart holds only the research year and part of the year before
        state = full_data_test.run([ROW_ID])
        self.assertEqual(len(self.engine.calls), 1)
        periods = state["results"][0]["periods"]
        self.assertTrue(periods["the year before"]["passed"])
        for name in ("two years before", "the older years"):
            self.assertFalse(periods[name]["passed"], name)
            self.assertEqual(periods[name]["bars"], 0, name)
            self.assertEqual(periods[name]["note"], "No bars in this period.")
        self.assertEqual(state["results"][0]["verdict"], "Failed two years before, the older years")
        self.assertIsNotNone(self._untested(ROW_ID))

    def test_each_period_is_judged_with_the_rows_own_settings(self):
        # The engine's row carries no params, so judged bare the bracket rule passes by omission. A filed row whose
        # script pairs a $1,000 stop with a $1,500 target (a 1.5 bracket, filed before the rule) fails it in every
        # period, as the library would refuse it on the year; the engine's own figures stay as measured.
        library._write_untested([row(params={"stop_dollars": 1000, "tp_dollars": 1500})])
        with mock.patch("futuresfund.objective.acceptance_misses", side_effect=real_acceptance_misses), \
             mock.patch.object(library, "_limits", lambda: {"use_bracket": True, "bracket": 2.0, "risk_cap": 1000.0}):
            state = full_data_test.run([ROW_ID])
        result = state["results"][0]
        self.assertEqual(result["verdict"], "Failed the year before, two years before, the older years")
        self.assertFalse(result["filed"])
        for item in result["periods"].values():
            self.assertFalse(item["passed"])
            self.assertEqual(item["misses"], {"bracket": 1.5})
            self.assertEqual((item["net_profit"], item["trades"]), (900.0, 180))
        self.assertIsNotNone(self._untested(ROW_ID))
        self.assertEqual(library._load_index_rows(), [])

    def test_a_period_keeps_the_shape_and_the_holes_the_engine_measured(self):
        state = full_data_test.run([ROW_ID])
        for item in state["results"][0]["periods"].values():
            self.assertEqual(item["shape"], FakeEngine.SHAPE)
            self.assertEqual(item["holes"], 0)
        moved = library._load_index_rows()[0]
        self.assertEqual(moved["periods"]["the year before"]["shape"], FakeEngine.SHAPE)
        self.assertEqual(moved["periods"]["the year before"]["holes"], 0)

    def test_an_unreadable_list_is_reported_instead_of_running_nothing(self):
        with mock.patch.object(library, "_load_untested", return_value=None):
            state = full_data_test.run([ROW_ID])
        self.assertEqual((state["total"], state["done"], state["results"]), (0, 0, []))
        self.assertIn("could not be read", state["error"])
        self.assertFalse(state["running"])
        self.assertEqual(self.engine.calls, [])
        self.assertIn("could not be read", full_data_test.status()["error"])

    def test_a_row_that_cannot_be_opened_is_its_own_result_and_the_next_row_still_runs(self):
        library._write_untested([row("bad-5m-0123456789ab", title="Bad"), row()])

        def script(strategy_id, contract=None):
            if strategy_id.startswith("bad"):
                raise TypeError("'NoneType' object is not iterable")
            return {"id": strategy_id, "title": "One", "pine": "strategy('One')"}

        with mock.patch.object(library, "library_script", script):
            state = full_data_test.run(None)
        self.assertEqual([(item["id"], item["verdict"]) for item in state["results"]],
                         [("bad-5m-0123456789ab", "Not run"), (ROW_ID, "Passed")])
        self.assertIn("NoneType", state["results"][0]["reason"])
        self.assertFalse(state["results"][0]["filed"])
        self.assertIsNone(state["error"])
        self.assertEqual((state["total"], state["done"]), (2, 2))
        self.assertEqual(len(self.engine.calls), 3)

    def test_two_minute_rows_and_hand_added_rows_are_not_run(self):
        state = full_data_test.run(None)
        by_id = {item["id"]: item for item in state["results"]}
        self.assertEqual(sorted(by_id), [ROW_ID, "two-2m-0123456789ab"])
        self.assertEqual(by_id["two-2m-0123456789ab"]["verdict"], "Skipped")
        self.assertIn("2-minute", by_id["two-2m-0123456789ab"]["reason"])
        self.assertEqual(len(self.engine.calls), 3)                # the 5-minute row alone
        self.assertEqual(state["total"], 2)
        self.assertEqual(state["done"], 2)

    def test_progress_is_kept_in_the_notes_and_an_unknown_id_is_reported(self):
        state = full_data_test.run(["nobody-0123456789ab"])
        self.assertEqual(state["results"], [{"id": "nobody-0123456789ab", "verdict": "Not run", "filed": False, "periods": None,
                                             "reason": "The row is not on the Not tested list."}])
        stored = json.loads(full_data_test.path().read_text(encoding="utf-8"))
        self.assertEqual(stored["total"], 0)
        self.assertTrue(stored["finished_at"])
        shown = full_data_test.status()
        self.assertFalse(shown["running"])
        self.assertEqual(shown["results"][0]["verdict"], "Not run")

    def test_one_run_at_a_time(self):
        self.assertTrue(full_data_test._RUN.acquire(blocking=False))
        try:
            self.assertEqual(full_data_test.run([ROW_ID])["started"], False)
            self.assertEqual(full_data_test.start([ROW_ID])["started"], False)
            self.assertTrue(full_data_test.status()["running"])
        finally:
            full_data_test._RUN.release()
        self.assertEqual(self.engine.calls, [])


class ShelfSurvivalTests(unittest.TestCase):
    """A row the full-data test moved to the shelf is never dropped by the engine-change recheck (library.recheck_library,
    run at boot when the engine stamp changes): its only copy is on the shelf, so dropping it would delete it, against
    rule 0 (nothing is deleted)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved_cache = dict(library._CACHE)
        library._CACHE.clear()
        library._CACHE.update({"stamp": None, "rows": [], "index_mtime": None, "index_path": None})
        self.notes = mock.patch.object(library, "_NOTES", Path(self.tmp.name) / "notes")
        self.notes.start()

    def tearDown(self):
        self.notes.stop()
        library._CACHE.clear()
        library._CACHE.update(self.saved_cache)
        self.tmp.cleanup()

    def test_recheck_library_keeps_a_full_data_row_whose_year_now_falls_under_the_bar(self):
        periods = {"the year before": {"passed": True, "misses": {}}}
        full = dict(row(), full_dataset=True, window="full dataset", kind="Most profitable", periods=periods,
                    full_tested_at="2026-12-18 09:00")
        yearly = row("year-5m-0123456789ab", title="Two", script="Two", file="two.pine", net_profit=4000.0, kind="Most profitable")
        runs = []

        def losing_year(pine, bars, timeframe, inputs, cancel, root, label, slot, **kwargs):
            runs.append(label)
            return {"net_profit": -500.0, "max_drawdown": 900.0, "trades": 120, "win_rate": 30.0, "profit_factor": 0.8,
                    "profit_ratio": 1.1, "days": 259, "tested_from": "2025-12-17 18:00"}

        with mock.patch.object(library, "library_ready", lambda item: float(item.get("net_profit") or 0) > 0), \
             mock.patch("futuresfund.strategy.pine_text", lambda name: "strategy('x')"), \
             mock.patch("futuresfund.research_bars.research_series", return_value=[{"t": 1}]), \
             mock.patch("futuresfund.learn._with_contract_point", lambda params, root: dict(params)), \
             mock.patch("futuresfund.backtrader_engine.run_script", side_effect=losing_year):
            library._write_index([full, yearly], engine="pinets-0")
            result = library.recheck_library()
            kept = library._load_index_rows()
        self.assertEqual([item["id"] for item in kept], [ROW_ID])
        self.assertIs(kept[0]["full_dataset"], True)
        self.assertEqual(kept[0]["net_profit"], 5000.0)
        self.assertEqual(kept[0]["periods"], periods)
        self.assertEqual(result["dropped"], 1)                     # the one-year row that lost leaves the shelf as before
        self.assertEqual(runs, ["Two"])                            # the full-data row is left as the full-data test filed it


class RouteTests(unittest.TestCase):
    def test_the_routes_start_a_run_and_report_its_progress(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        app = FastAPI()
        app.include_router(full_data_test.router)
        client = TestClient(app)
        with mock.patch.object(full_data_test, "start", return_value={"started": True, "ids": 2}) as start, \
             mock.patch.object(full_data_test, "status", return_value={"running": True, "done": 1, "total": 2, "results": []}):
            posted = client.post("/api/library/full-test", json={"ids": ["a", "b"]})
            self.assertEqual(posted.status_code, 200)
            self.assertEqual(posted.json(), {"started": True, "ids": 2})
            start.assert_called_once_with(["a", "b"])
            shown = client.get("/api/library/full-test")
            self.assertEqual(shown.status_code, 200)
            self.assertEqual(shown.json()["done"], 1)
            # No body means every row on the Not tested list.
            client.post("/api/library/full-test")
            self.assertEqual(start.call_args_list[-1].args, (None,))


if __name__ == "__main__":
    unittest.main()

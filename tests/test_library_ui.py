"""The library page of the one-shot 2-to-1 desk (owner, 2026-12-18): the routes server.py adds and wires, the acceptance
form's new boxes, the new columns and tables, the owner's sort rule, and the two Research workflow Design knobs."""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

STATIC = Path(__file__).resolve().parents[1] / "futuresfund" / "static"


def _function(source, name):
    start = source.index(f"function {name}(")
    # An async function keeps its keyword, so the extracted text awaits as the page does.
    if source[max(start - 6, 0):start] == "async ":
        start -= 6
    end = source.index("\n}\n", start) + 3
    return source[start:end]


def _consts(source, *names):
    """The one-line const declarations the extracted functions read."""
    return "".join(re.search(rf"^const {name} = .*$", source, re.MULTILINE).group(0) + "\n" for name in names)


def _node(script):
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if done.returncode != 0:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


# A Not tested row as /api/library sends it after the change: the shape, the holes, the weekly year_now and one period.
ROW = {
    "id": "a", "title": "Two windows", "contract": "NQ1!", "contract_label": "Nasdaq", "timeframe": "5m",
    "net_profit": 4200.0, "max_drawdown": 900.0, "trades": 160, "win_rate": 46.0, "profit_factor": 1.4, "fails": "",
    "shape": {"windows": [[570, 630], [1080, 1440]], "declared": True, "max_per_day": 3, "max_per_window": 2,
              "retries_after_win": 0, "outside_window": 0, "days": 240},
    "holes": 0,
    "year_now": {"checked_at": "2026-12-19 09:00", "trades": 150, "win_rate": 44.5, "net_profit": 3100.0,
                 "max_drawdown": 800.0, "profit_ratio": 1.8, "passed": True, "misses": {}},
    "periods": {"the year before": {"from": "2024-12-18", "to": "2025-12-18", "trades": 140, "win_rate": 41.0,
                                    "net_profit": -300.0, "max_drawdown": 1200.0, "profit_ratio": 1.5, "passed": False,
                                    "misses": {"win_rate": 41.0}}},
    "added_at": "2026-12-18 10:00",
}


class ServerRouteTests(unittest.TestCase):
    """The routes with FastAPI's TestClient, the backends patched."""

    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient

        from futuresfund import server

        cls.server = server
        cls.client = TestClient(server.app)

    def test_the_volume_clock_route_returns_the_table(self):
        from futuresfund import volume_clock

        rows = [{"root": "NQ", "busiest_hour": "09:30-10:30", "busiest_hour_share": 14.2, "evening_share": 9.0, "day_share": 61.0, "sessions": 250}]
        with mock.patch.object(volume_clock, "table", return_value=rows):
            found = self.client.get("/api/volume-clock")
        self.assertEqual(found.status_code, 200, found.text)
        self.assertEqual(found.json(), rows)

    def test_the_volume_clock_refresh_runs_once_at_a_time(self):
        from futuresfund import volume_clock

        started = []
        with mock.patch.object(volume_clock, "refresh_all", side_effect=lambda: started.append(1) or {"NQ": {}}), \
                mock.patch.object(self.server.board, "post") as post:
            first = self.client.post("/api/volume-clock/refresh")
            self.assertEqual(first.status_code, 200, first.text)
            self.assertTrue(first.json()["started"])
            for _ in range(200):
                if started and not self.server._CLOCK_RUN.locked():
                    break
                import time

                time.sleep(0.01)
        self.assertEqual(started, [1])
        self.assertIn("measured for 1 instruments", post.call_args[0][1])
        with self.server._CLOCK_RUN:
            refused = self.client.post("/api/volume-clock/refresh").json()
        self.assertFalse(refused["started"])
        self.assertIn("already", refused["detail"])

    def test_two_refresh_clicks_in_the_same_instant_start_one_measurement(self):
        # The thread never runs, as when both clicks arrive before the first measurement has started: the handler
        # itself holds the lock, so the second click is refused, and the thread's work releases it when it is done.
        import time

        from futuresfund import volume_clock

        made = []

        class IdleThread:
            def __init__(self, *args, target=None, **kwargs):
                self.target = target
                made.append(self)

            def start(self):
                pass

        for _ in range(300):   # an earlier test's measurement may still hold the lock
            if not self.server._CLOCK_RUN.locked():
                break
            time.sleep(0.01)
        try:
            with mock.patch.object(self.server.threading, "Thread", IdleThread):
                first = self.server.volume_clock_refresh()
                second = self.server.volume_clock_refresh()
            self.assertEqual((first["started"], second["started"]), (True, False))
            self.assertIn("already", second["detail"])
            self.assertEqual(len(made), 1)
            self.assertTrue(self.server._CLOCK_RUN.locked())
            with mock.patch.object(volume_clock, "refresh_all", side_effect=RuntimeError("no bars")), \
                    mock.patch.object(self.server.board, "post") as post:
                made[0].target()
            self.assertFalse(self.server._CLOCK_RUN.locked())
            self.assertIn("could not be measured: no bars", post.call_args[0][1])
        finally:
            if self.server._CLOCK_RUN.locked():
                self.server._CLOCK_RUN.release()

    def test_a_save_that_leaves_use_win_rate_out_keeps_the_saved_value(self):
        import inspect

        from futuresfund import book

        # One declaration, Optional like the other flags: a client that leaves the box out does not send False.
        self.assertEqual(inspect.getsource(self.server.StrategyAcceptance).count("use_win_rate:"), 1)
        self.assertIsNone(self.server.StrategyAcceptance.model_fields["use_win_rate"].default)
        with mock.patch.object(book, "save_strategy_acceptance", side_effect=lambda sent: dict(sent)) as save:
            found = self.client.post("/api/strategy-acceptance", json={"min_profit": 3000, "profit_factor": 1.1, "min_trades": 150})
        self.assertEqual(found.status_code, 200, found.text)
        self.assertNotIn("use_win_rate", save.call_args[0][0])
        with mock.patch.object(book, "save_strategy_acceptance", side_effect=lambda sent: dict(sent)) as save:
            self.client.post("/api/strategy-acceptance", json={"min_profit": 3000, "profit_factor": 1.1, "min_trades": 150, "use_win_rate": False})
        self.assertIs(save.call_args[0][0]["use_win_rate"], False)

    def test_the_optional_routers_are_included_and_a_missing_module_posts_one_board_line(self):
        from fastapi import APIRouter, FastAPI

        router = APIRouter()

        @router.get("/api/test-only-route")
        def _view():
            return {"ok": True}

        fake = type("Module", (), {"router": router})()
        bare = type("Module", (), {})()
        posted = []
        with mock.patch.object(self.server, "app", FastAPI()) as app, \
                mock.patch.object(self.server.board, "post", side_effect=lambda *args, **kwargs: posted.append(args[1])), \
                mock.patch("futuresfund.server.importlib.import_module", side_effect=lambda name: {
                    "futuresfund.with_router": fake, "futuresfund.no_router": bare}.get(name) or (_ for _ in ()).throw(ModuleNotFoundError(name))):
            included = self.server._include_optional_routers(("with_router", "no_router", "missing_module"))
            from fastapi.testclient import TestClient

            answered = TestClient(app).get("/api/test-only-route")
            # The routes are added flat, so a check that reads the paths off app.routes (several tests do) sees them.
            paths = {route.path for route in app.routes}
        self.assertEqual(included, ["with_router"])
        self.assertEqual((answered.status_code, answered.json()), (200, {"ok": True}))
        self.assertIn("/api/test-only-route", paths)
        self.assertEqual(len(posted), 1)
        self.assertIn("missing_module routes are not available", posted[0])
        self.assertIn("ModuleNotFoundError", posted[0])

    def test_the_desk_includes_the_three_backend_routers(self):
        # The modules exist on this branch, so their fixed paths answer, and GET /api/library/{strategy_id} does not
        # swallow them (the routers are included before that route).
        self.assertEqual(self.server.OPTIONAL_ROUTERS, ("full_data_test", "instrument_round", "library_week"))
        for path in ("/api/library/full-test", "/api/library/year-now", "/api/instruments"):
            with self.subTest(path=path):
                found = self.client.get(path)
                self.assertEqual(found.status_code, 200, found.text)
                self.assertNotIn("not in the library", found.text)

    def test_the_acceptance_route_passes_the_new_boxes_to_the_book(self):
        from futuresfund import book

        body = {"min_profit": 3000, "profit_factor": 1.1, "min_trades": 150, "win_rate": 43, "use_win_rate": True,
                "bracket": 2.5, "use_bracket": True, "stop_cap": 800, "use_stop_cap": True, "realised": 1.7, "use_realised": False, "use_shape": True}
        with mock.patch.object(book, "save_strategy_acceptance", side_effect=lambda sent: dict(sent)) as save:
            found = self.client.post("/api/strategy-acceptance", json=body)
        self.assertEqual(found.status_code, 200, found.text)
        sent = save.call_args[0][0]
        for name, value in (("bracket", 2.5), ("use_bracket", True), ("stop_cap", 800.0), ("use_stop_cap", True), ("realised", 1.7), ("use_realised", False), ("use_shape", True)):
            self.assertEqual(sent[name], value, name)
        # A box left out is not sent, so the saved value stays.
        with mock.patch.object(book, "save_strategy_acceptance", side_effect=lambda sent: dict(sent)) as save:
            self.client.post("/api/strategy-acceptance", json={"min_profit": 3000, "profit_factor": 1.1, "min_trades": 150})
        for name in ("bracket", "use_bracket", "stop_cap", "use_stop_cap", "realised", "use_realised", "use_shape"):
            self.assertNotIn(name, save.call_args[0][0])

    def test_the_startup_supervises_the_volume_clock_and_the_weekly_remeasure(self):
        import inspect

        source = inspect.getsource(self.server._startup)
        for call in ("yahoo_bars.supervise(board)", "volume_clock.supervise(board)", "library_week.supervise(board)"):
            self.assertIn(call, source)
        self.assertIn("The volume clock could not start", source)
        self.assertIn("The weekly library re-measure could not start", source)


class KnobTests(unittest.TestCase):
    def test_the_two_knobs_are_registered_with_their_ranges_and_mirrored_on_the_page(self):
        from futuresfund import workflow_design as wd

        knobs = {knob["key"]: knob for knob in wd.KNOBS}
        days = knobs["research_days"]
        self.assertEqual((days["label"], days["node"], days["type"], days["min"], days["max"], days["module"], days["attr"]),
                         ("Days of bars research may see", "bars", "int", 90, 365, "futuresfund.research_bars", "RESEARCH_DAYS"))
        cap = knobs["stop_cap"]
        self.assertEqual((cap["label"], cap["type"], cap["min"], cap["max"], cap["module"], cap["attr"]),
                         ("The stop cap, $", "int", 100, 1000, "futuresfund.risk_style", "STOP_CAP"))
        self.assertIn("year", cap["nodes"])
        flow = (STATIC / "workflow.js").read_text(encoding="utf-8")
        self.assertRegex(flow, r'\["research_days", "Days of bars research may see", "bars", "int", 90, 365, 1, "days", 365,')
        self.assertRegex(flow, r'\["stop_cap", "The stop cap, \$", "copy,year", "int", 100, 1000, 10, "dollars", 1000,')

    def test_the_knob_rows_carry_both_knobs(self):
        from futuresfund import workflow_design as wd

        rows = {row["key"]: row for row in wd.knob_rows({})}
        self.assertEqual(rows["research_days"]["default"], 365)
        self.assertFalse(rows["research_days"]["changed"])
        # The owner's $1,000 cap exactly (risk_style.STOP_CAP), and nothing has changed it.
        self.assertEqual(rows["stop_cap"]["default"], 1000)
        self.assertFalse(rows["stop_cap"]["changed"])

    def test_every_new_miss_key_has_words_on_the_change_table(self):
        flow = (STATIC / "workflow.js").read_text(encoding="utf-8")
        block = flow[flow.index("const MISS_TEXT = {"):]
        block = block[:block.index("};")]
        labels = dict(re.findall(r'^\s+(\w+): "([^"]+)",$', block, re.MULTILINE))
        for key in ("bracket", "stop_cap", "realised", "windows", "per_window", "per_day", "retry", "holes"):
            self.assertIn(key, labels)


class PageTextTests(unittest.TestCase):
    def setUp(self):
        self.html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.app = (STATIC / "app.js").read_text(encoding="utf-8")
        self.css = (STATIC / "styles.css").read_text(encoding="utf-8")

    def test_the_form_has_the_new_boxes_named_as_the_book_keys_with_the_new_defaults(self):
        form = self.html[self.html.index('id="acceptance-rules"'):self.html.index('id="acceptance-stages"')]
        for name in ("bracket", "use_bracket", "stop_cap", "use_stop_cap", "realised", "use_realised", "use_shape"):
            self.assertIn(f'name="{name}"', form)
        self.assertIn('name="win_rate" type="number" min="0" max="100" step="any" value="43"', form)
        self.assertIn('name="min_trades" type="number" min="1" step="1" value="150"', form)
        self.assertIn('<input name="use_profit" type="checkbox" />', form)
        self.assertIn('<input name="use_factor" type="checkbox" />', form)
        self.assertIn('<input name="bracket" type="number" min="1" max="10" step="any" value="2"', form)
        self.assertIn('value="1000"', form[form.index('name="stop_cap"'):])
        self.assertIn('value="1.7"', form[form.index('name="realised"'):])
        for name in ACCEPTANCE_NAMES(self.app):
            self.assertIn(f'name="{name}"', form, name)

    def test_the_tables_have_the_new_columns_the_button_and_the_two_new_tables(self):
        for table, extra in (("library-table", ()), ("untested-table", ("period_year_before", "period_two_years_before", "period_older_years"))):
            head = self.html[self.html.index(f'<table id="{table}">'):]
            head = head[:head.index("</thead>")]
            keys = re.findall(r'<th data-sort="(\w+)"', head)
            for key in ("win_rate", "trades", "shape", "windows", "year_now", "added_at", *extra):
                self.assertIn(key, keys, (table, key))
            # Time last: the Added heading is the last sortable column.
            self.assertEqual(keys[-1], "added_at", table)
        self.assertIn('id="untested-full-test"', self.html)
        self.assertIn('id="untested-full-status"', self.html)
        self.assertIn("Test on the full data set", self.html)
        for table in ("volume-clock-table", "instruments-table"):
            self.assertIn(f'<table id="{table}">', self.html)
            self.assertIn(f"#{table} th.sorted", self.css)
        self.assertIn('id="volume-clock-refresh"', self.html)
        self.assertIn("#library-table th.sorted", self.css)
        self.assertIn("#untested-table th.sorted", self.css)
        self.assertIn("styles.css?v=102", self.html)
        self.assertIn("app.js?v=229", self.html)
        self.assertIn("workflow.js?v=20", self.html)

    def test_the_page_fetches_the_new_routes_and_marks_the_sorted_heading(self):
        for text in ('fetchRows("/api/volume-clock")', 'fetchRows("/api/instruments")', 'fetchRows("/api/library/full-test")',
                     'fetch("/api/library/full-test", {', 'fetch("/api/volume-clock/refresh", { method: "POST" })',
                     'markSorted("#library-table", state.librarySort)', 'markSorted("#untested-table", state.untestedSort)',
                     'markSorted("#volume-clock-table", volumeClockState.sort)', 'markSorted("#instruments-table", instrumentsState.sort)',
                     "function renderVolumeClock()", "function renderInstruments()", "function renderFullTestStatus()"):
            self.assertIn(text, self.app, text)
        # The acceptance sentence and the pace table name the new rules.
        for text in ('"Bracket"', '"Stop cap"', '"Realised ratio"', '"Shape"', "its target is at least", "no stop is above", "keeps the shape"):
            self.assertIn(text, self.app, text)


def ACCEPTANCE_NAMES(app):
    numbers = re.findall(r'"(\w+)"', re.search(r"const ACCEPTANCE_NUMBERS = (.+);", app).group(1))
    boxes = re.findall(r'"(\w+)"', re.search(r"const ACCEPTANCE_BOXES = (.+);", app).group(1))
    return numbers + boxes


@unittest.skipUnless(shutil.which("node"), "the page text runs in Node")
class RowTests(unittest.TestCase):
    def setUp(self):
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        names = ("money", "atSize", "fullSize", "tradeAverages", "libraryExpectancy", "libraryRisk", "libraryExpectancyR", "rMultiple", "escapeHtml",
                 "librarySortValue", "sortLibraryRows", "libraryRowTip", "recentCell", "libraryRow", "untestedRow", "libraryCells", "libraryTextKey",
                 "compareLibraryValues", "shapeCaps", "periodNames", "minutesAsClock", "windowsText", "shapeVerdict", "shapeCell", "yearNowCell",
                 "periodCell", "fullTestStatusText", "instrumentRow", "volumeClockRow", "clockShare", "wholeDollars",
                 "sideTableRows", "sideTableNote", "fullTestSelection", "fullTestSkippedText", "visibleUntestedIds")
        self.code = _consts(app, "FULL_TEST_CHARTS") + "".join(_function(app, name) for name in names)

    def _run(self, tail):
        return _node(self.code + tail)

    def test_the_shape_column_says_passes_or_the_first_rule_missed(self):
        rows = [
            ROW,
            {**ROW, "id": "b", "shape": {**ROW["shape"], "windows": [[1, 2], [3, 4], [5, 6]]}},
            {**ROW, "id": "c", "shape": {**ROW["shape"], "outside_window": 2}},
            {**ROW, "id": "d", "shape": {**ROW["shape"], "max_per_window": 4}},
            {**ROW, "id": "e", "shape": {**ROW["shape"], "max_per_day": 5}},
            {**ROW, "id": "f", "shape": {**ROW["shape"], "retries_after_win": 1}},
            {**ROW, "id": "g", "holes": 2},
            {**ROW, "id": "h", "shape": None},
        ]
        shown = self._run(f"console.log(JSON.stringify({json.dumps(rows)}.map((row) => [shapeVerdict(row), shapeCell(row)])));\n")
        self.assertEqual([item[0] for item in shown], [
            {"passes": True, "words": "Passes"},
            {"passes": False, "words": "3 windows, at most 2"},
            {"passes": False, "words": "2 entries outside the windows"},
            {"passes": False, "words": "4 entries in one window, at most 3"},
            {"passes": False, "words": "5 entries in one day, at most 4"},
            {"passes": False, "words": "1 repeat of a trade that won"},
            {"passes": False, "words": "2 day sessions missing inside the window"},
            {"passes": None, "words": "not measured"},
        ])
        self.assertIn('<span class="recent-good">Passes</span>', shown[0][1])
        self.assertIn('<span class="recent-bad">1 repeat of a trade that won</span>', shown[5][1])
        # A row filed before the shape was measured shows a blank cell, like every other column it has no figure for.
        self.assertEqual(shown[7][1], "")

    def test_an_entry_outside_undeclared_windows_is_not_a_miss(self):
        # objective.acceptance_misses counts outside entries only when the windows came from the inputs: a script
        # without window inputs gets the day's two halves, and a fill in the maintenance hour is not a miss.
        halves = {**ROW["shape"], "windows": [[570, 1020], [1080, 2010]], "declared": False, "outside_window": 1}
        rows = [{**ROW, "shape": halves}, {**ROW, "shape": {**halves, "declared": True}}]
        shown = self._run(f"console.log(JSON.stringify({json.dumps(rows)}.map((row) => [shapeVerdict(row), librarySortValue(row, 'shape')])));\n")
        self.assertEqual(shown, [[{"passes": True, "words": "Passes"}, 1], [{"passes": False, "words": "1 entry outside the windows"}, 0]])

    def test_a_missing_route_and_a_failing_route_read_differently(self):
        script = (
            "const answers = { '/missing': { ok: false, status: 404 }, '/failing': { ok: false, status: 500 }, "
            "'/rows': { ok: true, status: 200, json: async () => [{root: 'NQ'}] }, '/wrapped': { ok: true, status: 200, json: async () => ({rows: [{root: 'GC'}]}) } };\n"
            "globalThis.fetch = async (url) => { if (url === '/down') throw new Error('refused'); return answers[url]; };\n"
            "(async () => {\n"
            "  const got = {}; for (const url of Object.keys(answers).concat(['/down'])) got[url] = await fetchRows(url);\n"
            "  const notes = Object.fromEntries(Object.entries(got).map(([url, answer]) => [url, sideTableNote(sideTableRows(answer, ['rows']), 'The volume clock')]));\n"
            "  console.log(JSON.stringify({ got, notes, rows: sideTableRows(got['/wrapped'], ['rows']), "
            "status: [fullTestStatusText(got['/missing']), fullTestStatusText(got['/failing'])] }));\n"
            "})();\n"
        )
        shown = _node(_function((STATIC / "app.js").read_text(encoding="utf-8"), "fetchRows") + self.code + script)
        self.assertEqual(shown["got"]["/missing"], {"missing": True})
        self.assertEqual(shown["got"]["/failing"], {"failed": "HTTP 500"})
        self.assertEqual(shown["got"]["/down"], {"failed": "the desk did not answer"})
        self.assertEqual(shown["got"]["/rows"], [{"root": "NQ"}])
        self.assertEqual(shown["notes"]["/missing"], "The volume clock is not on this desk yet; restart the desk after the update.")
        self.assertEqual(shown["notes"]["/failing"], "The volume clock could not be read: HTTP 500; see the Systems Administrator board.")
        self.assertEqual(shown["notes"]["/down"], "The volume clock could not be read: the desk did not answer; see the Systems Administrator board.")
        self.assertEqual((shown["notes"]["/rows"], shown["notes"]["/wrapped"]), ("", ""))
        self.assertEqual(shown["rows"], [{"root": "GC"}])
        self.assertEqual(shown["status"], ["The full-data test is not on this desk yet.",
                                           "The full-data test status could not be read: HTTP 500; see the Systems Administrator board."])

    def test_the_button_sends_only_rows_the_full_data_test_can_run(self):
        rows = [{"id": "a", "timeframe": "5m"}, {"id": "b", "kind": "Added", "timeframe": "5m"}, {"id": "c", "timeframe": "2m"},
                {"id": "d", "timeframe": "15m"}, {"id": "e", "timeframe": "1h"}, {"id": "f"}]
        shown_rows = json.dumps([{"dataset": {"library": row["id"]}} for row in rows])
        script = (
            f"const state = {{ untestedRows: {json.dumps(rows)} }};\n"
            f"const document = {{ querySelectorAll: () => {shown_rows} }};\n"
            "const chosen = visibleUntestedIds();\n"
            "console.log(JSON.stringify([chosen, fullTestSkippedText(chosen), fullTestSkippedText(fullTestSelection([{id: 'a', timeframe: '5m'}])), "
            "fullTestSkippedText(fullTestSelection([{id: 'b', kind: 'Added'}]))]));\n"
        )
        shown = self._run(script)
        self.assertEqual(shown[0], {"ids": ["a", "d", "e"], "added": 1, "charts": 2, "chartNames": ["2m", "blank"]})
        self.assertEqual(shown[1], "1 hand-added row and 2 rows on a 2m or blank chart are left out: the test runs 5m, 15m and 1h rows with filed values.")
        self.assertEqual(shown[2], "")
        self.assertEqual(shown[3], "1 hand-added row is left out: the test runs 5m, 15m and 1h rows with filed values.")
        # The click handler posts chosen.ids, keeps the note beside the status line and re-reads the side routes at once.
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        handler = app[app.index('document.querySelector("#untested-full-test")?.addEventListener'):]
        handler = handler[:handler.index("\n});\n")]
        for text in ("const chosen = visibleUntestedIds();", "const ids = chosen.ids;", "fullTestSkippedNote = fullTestSkippedText(chosen);",
                     "body: JSON.stringify({ ids })", "ensureLibrary(true);"):
            self.assertIn(text, handler, text)
        self.assertIn("${fullTestSkippedNote ? ` ${fullTestSkippedNote}` : \"\"}", _function(app, "renderFullTestStatus"))

    def test_the_windows_read_as_new_york_clock_ranges_and_wrap_midnight(self):
        rows = [ROW, {**ROW, "shape": {"windows": [[570, 1020], [1080, 2010]], "declared": False}}, {"id": "x"}]
        shown = self._run(f"console.log(JSON.stringify({json.dumps(rows)}.map(windowsText)));\n")
        self.assertEqual(shown, ["09:30-10:30, 18:00-00:00", "09:30-17:00, 18:00-09:30", ""])
        self.assertIn("windows not declared: the day&#39;s two halves", self._run(f"console.log(JSON.stringify([shapeCell({json.dumps(rows[1])})]));\n")[0])

    def test_the_year_now_and_period_cells_show_win_rate_and_net_and_tolerate_missing_data(self):
        shown = self._run(f"const row = {json.dumps(ROW)}; console.log(JSON.stringify([yearNowCell(row), periodCell(row, 'the year before'), periodCell(row, 'the older years'), untestedRow(row), libraryRow(row)]));\n")
        self.assertIn('<span class="recent-good">Meets the boxes</span><small>44.5% · $3,100.00 · 150 trades</small><small>Checked 2026-12-19 09:00</small>', shown[0])
        self.assertIn('<span class="recent-bad">41% · -$300.00</span><small>140 trades · misses</small><small>2024-12-18 to 2025-12-18</small>', shown[1])
        self.assertEqual(shown[2], "")
        self.assertEqual(shown[3].count("<td"), shown[4].count("<td") + 3)
        under = self._run(f"console.log(JSON.stringify([yearNowCell({json.dumps({**ROW, 'year_now': {**ROW['year_now'], 'passed': False, 'misses': {'win_rate': 39.0, 'per_day': 4}}})})]));\n")[0]
        self.assertIn('<span class="recent-bad">Under the bar</span>', under)
        self.assertIn("misses win rate, per day", under)
        for html in self._run(f"console.log(JSON.stringify({json.dumps([{'id': 'bare', 'title': 'Bare', 'contract': 'ES1!'}, {**ROW, 'year_now': {}, 'periods': {'the year before': {}}}])}.map(untestedRow)));\n"):
            for broken in ("undefined", "NaN", "null", "[object"):
                self.assertNotIn(broken, html)

    def test_the_default_order_is_win_rate_then_trades_then_time(self):
        rows = [
            {"id": "old", "title": "A", "win_rate": 50.0, "trades": 100, "added_at": "2026-12-01"},
            {"id": "new", "title": "B", "win_rate": 50.0, "trades": 100, "added_at": "2026-12-15"},
            {"id": "more", "title": "C", "win_rate": 50.0, "trades": 140, "added_at": "2026-11-01"},
            {"id": "best", "title": "D", "win_rate": 61.0, "trades": 20, "added_at": "2026-10-01"},
            {"id": "none", "title": "E", "trades": 500, "added_at": "2026-12-16"},
        ]
        script = (
            f"const rows = {json.dumps(rows)};\n"
            "const order = (sort) => { sortLibraryRows(rows, sort); return rows.map((row) => row.id); };\n"
            "console.log(JSON.stringify({win: order({key: 'win_rate', dir: 'desc'}), trades: order({key: 'trades', dir: 'desc'}), "
            "title: order({key: 'title', dir: 'asc'}), text: [libraryTextKey('windows'), libraryTextKey('shape'), libraryTextKey('title')]}));\n"
        )
        shown = self._run(script)
        # Equal win rates: more trades first, then the newer row; a row without a win rate is last.
        self.assertEqual(shown["win"], ["best", "more", "new", "old", "none"])
        self.assertEqual(shown["trades"], ["none", "more", "new", "old", "best"])
        self.assertEqual(shown["title"], ["old", "new", "more", "best", "none"])
        self.assertEqual(shown["text"], [True, False, True])

    def test_the_new_sort_keys_read_the_shape_the_windows_the_year_now_and_the_periods(self):
        shown = self._run(f"const row = {json.dumps(ROW)}; console.log(JSON.stringify(['shape', 'windows', 'year_now', 'period_year_before', 'period_older_years'].map((key) => librarySortValue(row, key))));\n")
        self.assertEqual(shown, [1, "09:30-10:30, 18:00-00:00", 44.5, 41.0, None])

    def test_the_full_test_status_line_reads_the_desks_shape(self):
        states = [
            None,
            {"running": False, "started_at": None, "finished_at": None, "total": 0, "done": 0, "current": None, "results": [], "error": None},
            {"running": True, "started_at": "2026-12-18 11:00", "finished_at": None, "total": 12, "done": 3, "current": "Two windows NQ 5m", "results": [], "error": None},
            {"running": False, "started_at": "2026-12-18 11:00", "finished_at": "2026-12-18 13:00", "total": 3, "done": 3, "current": None,
             "results": [{"id": "a", "verdict": "Passed"}, {"id": "b", "verdict": "Failed the year before"}, {"id": "c", "verdict": "Skipped"}], "error": None},
            {"running": False, "started_at": "2026-12-18 11:00", "finished_at": "2026-12-18 11:01", "total": 1, "done": 0, "results": [], "error": "no bars"},
        ]
        shown = self._run(f"console.log(JSON.stringify({json.dumps(states)}.map(fullTestStatusText)));\n")
        self.assertEqual(shown[0], "The full-data test is not on this desk yet.")
        self.assertEqual(shown[1], "The full-data test has not been run yet.")
        self.assertEqual(shown[2], "Testing on the full data set: 3 of 12 rows done. Now: Two windows NQ 5m.")
        self.assertEqual(shown[3], "Last full-data test finished 2026-12-18 13:00 on 3 rows. 1 passed every period and moved to the library, 1 failed a period, 1 skipped or not run.")
        self.assertIn("Error: no bars", shown[4])

    def test_the_instrument_and_clock_rows_leave_no_broken_cell(self):
        instrument = {"root": "GC", "has_passing": False, "rows": 2, "best_id": "gc-1", "best_title": "Gold open", "best_contract": "GC1!", "best_timeframe": "5m",
                      "best_win_rate": 48.0, "best_trades": 90, "best_passes": False, "last_remeasured": "2026-12-13 09:00", "under_bar_now": 1,
                      "last_touched": "2026-12-10 08:00", "last_by": "creation", "waiting_days": 8.2, "in_round": True, "next": 1}
        clock = {"root": "GC", "busiest_hour": "09:30-10:30", "busiest_hour_share": 14.2, "second_hour": "10:30-11:30", "second_hour_share": 9.1,
                 "third_hour": "", "third_hour_share": None, "busiest_half_hour": "09:30-10:00", "busiest_half_hour_share": 8.0,
                 "evening_share": 7.5, "day_share": 60.0, "sessions": 250, "measured_at": 1766066400, "error": None}
        shown = self._run(f"console.log(JSON.stringify([instrumentRow({json.dumps(instrument)}), instrumentRow({{root: 'PL'}}), volumeClockRow({json.dumps(clock)}), volumeClockRow({{root: 'PL'}})]));\n")
        for html in shown:
            for broken in ("undefined", "NaN", "null", "[object"):
                self.assertNotIn(broken, html)
        self.assertIn('data-library="gc-1" data-contract="GC1!"', shown[0])
        self.assertIn("1 under the bar", shown[0])
        self.assertIn("does not pass the boxes", shown[0])
        self.assertIn("next #1 in the round", shown[0])
        self.assertIn("8.2 days", shown[0])
        self.assertIn('<span class="recent-warn">None yet</span>', shown[1])
        self.assertIn("09:30-10:30<small>14.2% of the day</small>", shown[2])
        self.assertIn("<td>7.5%</td>", shown[2])


@unittest.skipUnless(shutil.which("node"), "the page text runs in Node")
class SideTableCadenceTests(unittest.TestCase):
    """ensureLibrary reads the side routes on their own cadence and paints the library table before they answer."""

    def setUp(self):
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        self.code = _consts(app, "SIDE_TABLES_EVERY", "FULL_TEST_RUNNING_EVERY", "sideTablesAsked") + "".join(
            _function(app, name) for name in ("fetchRows", "sideTableRows", "sideTableNote", "sideTablesDue", "ensureLibrary"))

    def test_the_side_routes_are_read_on_opening_then_once_a_minute_and_the_test_every_five_seconds_while_it_runs(self):
        self.assertEqual(SIDE_TABLE_PINS, {"SIDE_TABLES_EVERY": "60000", "FULL_TEST_RUNNING_EVERY": "5000"} | {
            name: re.search(rf"^const {name} = (\d+);$", self.code, re.MULTILINE).group(1) for name in ("SIDE_TABLES_EVERY", "FULL_TEST_RUNNING_EVERY")})
        script = self.code + r"""
const document = { querySelector: () => null, querySelectorAll: () => [] };
const state = { libraryRows: [], untestedRows: [], libraryContracts: [], volumeClock: [], instruments: [], fullTest: null };
const order = [];
function renderLibrary() { order.push("library"); }
function renderFullTestStatus() {}
function renderVolumeClock() {}
function renderInstruments() {}
let calls = {};
let clock = 1000000;
let slow = false;
let fullTestAnswer = { running: false, results: [] };
Date.now = () => clock;
globalThis.fetch = async (url) => {
  const path = url.split("?")[0];
  calls[path] = (calls[path] || 0) + 1;
  if (path === "/api/volume-clock" && slow) {
    await new Promise((resolve) => setTimeout(resolve, 20));
    order.push("clock");
  }
  const body = path === "/api/library" ? { strategies: [], untested: [], contracts: [] } : path === "/api/library/full-test" ? fullTestAnswer : [{ root: "NQ" }];
  return { ok: true, status: 200, json: async () => body };
};
(async () => {
  // The library tab open for two minutes: 100 polls of 1.2 seconds with no run in progress.
  for (let i = 0; i < 100; i += 1) { clock = 1000000 + i * 1200; await ensureLibrary(); }
  const idle = calls;
  const idleState = { clock: state.volumeClock, instruments: state.instruments, fullTest: state.fullTest };
  // Back later with a run in progress: the status every five seconds, the two tables still once a minute.
  calls = {};
  fullTestAnswer = { running: true, total: 3, done: 1, results: [] };
  for (let i = 0; i < 100; i += 1) { clock = 2000000 + i * 1200; await ensureLibrary(); }
  const running = calls;
  // The button asks for everything at once, and the library table paints before a slow side route answers.
  calls = {};
  order.length = 0;
  slow = true;
  await ensureLibrary(true);
  console.log(JSON.stringify({ idle, idleState, running, forced: calls, order }));
})();
"""
        shown = _node(script)
        self.assertEqual(shown["idle"], {"/api/library": 100, "/api/volume-clock": 2, "/api/instruments": 2, "/api/library/full-test": 2})
        self.assertEqual(shown["idleState"], {"clock": [{"root": "NQ"}], "instruments": [{"root": "NQ"}], "fullTest": {"running": False, "results": []}})
        self.assertEqual(shown["running"], {"/api/library": 100, "/api/volume-clock": 2, "/api/instruments": 2, "/api/library/full-test": 20})
        self.assertEqual(shown["forced"], {"/api/library": 1, "/api/volume-clock": 1, "/api/instruments": 1, "/api/library/full-test": 1})
        self.assertEqual(shown["order"], ["library", "clock"])


# The page's cadence, in milliseconds: the side tables once a minute, the running test every five seconds.
SIDE_TABLE_PINS = {"SIDE_TABLES_EVERY": "60000", "FULL_TEST_RUNNING_EVERY": "5000"}


if __name__ == "__main__":
    unittest.main()

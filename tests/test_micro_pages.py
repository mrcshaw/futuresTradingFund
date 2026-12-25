"""The pages say what to trade: the signal chart, the micros, and the dollars at that size (owner, 2026-11-12)."""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from futuresfund import objective

STATIC = Path(__file__).resolve().parents[1] / "futuresfund" / "static"

# A result counted on a micro, as library._with_verdict sends it: one-micro dollars, and "sized" at 3 MES.
MICRO = {
    "id": "a", "title": "Breakout", "contract": "ES1!", "contract_label": "ES", "timeframe": "5m", "kind": "Not tested on the full dataset",
    "net_profit": 1200.0, "max_drawdown": 300.0, "trades": 80, "win_rate": 55.0, "profit_factor": 1.6, "sharpe": 1.2,
    "signals_on": "ES", "trades_on": "MES", "micros": 3, "risk": 456.0, "ratio": 4.0, "months": 5.0, "size": "3 MES",
    "sized": {"net_profit": 3600.0, "max_drawdown": 900.0}, "full_size": {"net_profit": 12880.0, "max_drawdown": 3000.0},
    "fails": "", "added_at": "2026-11-12",
}
# The same row from a desk that has not restarted: the keys of before the change only.
OLD = {
    "id": "b", "title": "Old row", "contract": "NQ1!", "contract_label": "Nasdaq", "timeframe": "15m",
    "net_profit": 9000.0, "max_drawdown": 4000.0, "trades": 120, "win_rate": 48.0, "fails": "drawdown",
}
# A row on its own contract: its dollars are its own, and nothing is solved for it.
OWN = {
    "id": "c", "title": "Crude", "contract": "CL1!", "contract_label": "CL", "timeframe": "5m", "kind": "Not tested on the full dataset",
    "net_profit": 2500.0, "max_drawdown": 800.0, "trades": 60, "risk": 400.0, "ratio": 3.125, "fails": "",
}
# A hand-added script has no numbers at all.
ADDED = {"id": "d", "title": "Mine", "contract": "ES1!", "contract_label": "ES", "kind": "Added"}
REPRICED = {**MICRO, "id": "e", "title": "Filed before", "repriced": True, "ratio": None, "months": None}


def _function(source, name):
    start = source.index(f"function {name}(")
    end = source.index("\n}\n", start) + 3
    return source[start:end]


def _node(script):
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if done.returncode != 0:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


@unittest.skipUnless(shutil.which("node"), "the page text runs in Node")
class LibraryTableTests(unittest.TestCase):
    def setUp(self):
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        names = ("money", "atSize", "fullSize", "tradeAverages", "libraryExpectancy", "libraryRisk", "libraryExpectancyR", "rMultiple", "escapeHtml", "librarySortValue", "sortLibraryRows", "libraryRowTip", "recentCell", "libraryRow",
                 "wholeDollars", "provingAttempts", "provingCell",
                 # The one-shot 2-to-1 columns (owner, 2026-12-18): the shape, the windows, the year now and the full-data periods.
                 "untestedRow", "libraryCells", "libraryTextKey", "compareLibraryValues", "shapeCaps", "periodNames", "minutesAsClock",
                 "windowsText", "shapeVerdict", "shapeCell", "yearNowCell", "periodCell")
        self.code = "".join(_function(app, name) for name in names)

    def _rows(self, rows):
        return _node(self.code + f"console.log(JSON.stringify({json.dumps(rows)}.map(libraryRow)));\n")

    def test_a_row_on_a_micro_shows_the_full_size_backtest_and_no_micro_columns(self):
        # The owner converts a strategy to the micro himself (2026-11-12): the table has no micro columns.
        html = self._rows([MICRO])[0]
        self.assertNotIn("3 MES<small>", html)
        self.assertNotIn("$456.00", html)
        self.assertNotIn(">$3,600.00</td>", html)
        self.assertNotIn(">$900.00</td>", html)
        self.assertNotIn(">$1,200.00</td>", html)
        # Net profit and max drawdown are the backtest as filed on the ES chart, what TradingView shows,
        # then total trades, percent profitable, profit factor, the average win and loss, the expectancy ($12,880 over 80 trades), the biggest
        # win and loss, and the months to pass.
        self.assertIn(">$12,880.00</td>\n    <td title=", html)
        self.assertIn(">$3,000.00</td>\n    <td>80</td>\n    <td>55%</td>\n    <td>1.6</td>\n    <td>$780.61</td>\n    <td>-$596.30</td>\n    <td>$161.00</td>\n    <td title=\"No dollar stop is recorded\"></td>\n    <td></td>\n    <td></td>\n    <td>5</td>", html)
        biggest = self._rows([{**MICRO, "biggest_winner": 4100.0, "biggest_loser": -1250.5}])[0]
        self.assertIn("<td>1.6</td>\n    <td>$780.61</td>\n    <td>-$596.30</td>\n    <td>$161.00</td>\n    <td title=\"No dollar stop is recorded\"></td>\n    <td>$4,100.00</td>\n    <td>-$1,250.50</td>\n    <td>5</td>", biggest)
        # The hover gives the one-micro run and what the TradingView tester shows on the ES chart.
        self.assertIn("One MES: $1,200.00 profit, $300.00 drawdown.", html)
        self.assertIn("on the ES chart at one contract shows $12,880.00 profit and $3,000.00 drawdown.", html)

    def test_a_row_on_its_own_contract_shows_its_own_dollars(self):
        html = self._rows([OWN])[0]
        self.assertNotIn("<small>", html)
        self.assertIn(">$2,500.00</td>", html)
        self.assertIn(">$800.00</td>", html)
        self.assertNotIn("signals on", html)

    def test_a_repriced_row_says_so_in_plain_words(self):
        html = self._rows([REPRICED])[0]
        self.assertIn("Re-priced from the full-size result", html)
        self.assertNotIn("Re-priced", self._rows([MICRO])[0])

    def test_an_old_row_or_an_old_desk_leaves_no_broken_cell(self):
        for html in self._rows([OLD, ADDED, REPRICED, {"id": "f", "title": "Bare", "contract": "ES1!"}]):
            for broken in ("undefined", "NaN", "null", "[object"):
                self.assertNotIn(broken, html)
        old = self._rows([OLD])[0]
        self.assertIn("Fails: drawdown", old)
        self.assertIn(">$9,000.00</td>", old)

    def test_each_row_shows_its_expectancy_and_sorts_by_it(self):
        # Owner, 2026-11-16: expectancy is the net profit shown over the trades, after costs.
        own = self._rows([OWN])[0]
        self.assertIn(">$41.67</td>", own)  # $2,500 over 60 trades
        bare = self._rows([{"id": "f", "title": "Bare", "contract": "ES1!"}])[0]
        self.assertNotIn("$0.00", bare)
        script = self.code + (
            f"const rows = {json.dumps([dict(OWN), {**OWN, 'id': 'z', 'net_profit': 9000.0, 'trades': 30}])};"
            "sortLibraryRows(rows, {key: 'expectancy', dir: 'desc'}); console.log(JSON.stringify(rows.map((row) => row.id)));"
        )
        self.assertEqual(_node(script), ["z", "c"])

    def test_each_row_shows_its_average_win_and_loss(self):
        # Owner, 2026-12-09: the average win, the average loss, and the expectancy from them. 100 trades at 40% won,
        # $600 average win and $300 average loss: $6,000 net, a profit ratio of 2, a profit factor of 1.333.
        row = {**OWN, "net_profit": 6000.0, "trades": 100, "win_rate": 40, "profit_ratio": 2, "profit_factor": 1.333}
        shown = self._rows([row])[0]
        self.assertIn(">$600.00</td>", shown)
        self.assertIn(">-$300.00</td>", shown)
        self.assertIn(">$60.00</td>", shown)          # 0.4 x $600 - 0.6 x $300
        no_ratio = self._rows([{**row, "profit_ratio": None, "profit_factor": 1.3333333}])[0]
        self.assertIn(">$600.00</td>", no_ratio)       # worked out from the profit factor instead
        script = self.code + (
            f"const rows = {json.dumps([row, {**row, 'id': 'z', 'profit_ratio': 4}])};"
            "sortLibraryRows(rows, {key: 'average_win', dir: 'desc'}); console.log(JSON.stringify(rows.map((r) => r.id)));"
        )
        self.assertEqual(_node(script), ["c", "z"])   # a ratio of 4 at the same net is a $240 average win

    def test_each_row_shows_its_expectancy_in_r(self):
        # 1R is the dollar stop times the contracts each entry trades: $2,500 over 60 trades is $41.67, over $100 is 0.42R.
        row = self._rows([{**OWN, "params": {"stop_dollars": 50, "trade_contracts": 2}}])[0]
        self.assertIn('1R is $100.00: the stop times the contracts">0.42R</td>', row)
        script = self.code + (
            f"const rows = {json.dumps([{**OWN, 'params': {'stop_dollars': 500}}, {**OWN, 'id': 'z', 'params': {'stop_dollars': 50}}, {**OWN, 'id': 'n'}])};"
            "sortLibraryRows(rows, {key: 'expectancy_r', dir: 'desc'}); console.log(JSON.stringify(rows.map((row) => row.id)));"
        )
        self.assertEqual(_node(script), ["z", "c", "n"])

    def test_both_tables_have_one_header_cell_for_each_cell_of_a_row(self):
        page = (STATIC / "index.html").read_text(encoding="utf-8")
        # The Not tested table adds the three periods of the full-data test (owner, 2026-12-18), so its rows are untestedRow.
        cells = {"library-table": self._rows([MICRO])[0].count("<td"),
                 "untested-table": _node(self.code + f"console.log(JSON.stringify({json.dumps([MICRO])}.map(untestedRow)));\n")[0].count("<td")}
        self.assertEqual(cells["untested-table"], cells["library-table"] + 3)
        for table in ("library-table", "untested-table"):
            head = page[page.index(f'<table id="{table}">'):]
            head = head[:head.index("</thead>")]
            self.assertEqual(len(re.findall(r"<th[ >]", head)), cells[table], table)

    def test_the_lists_are_ordered_by_profit_over_drawdown_and_a_row_without_one_goes_last(self):
        rows = [dict(OLD), dict(MICRO), dict(OWN), dict(ADDED), {**MICRO, "id": "g", "ratio": -2.0}]
        script = self.code + (
            f"const rows = {json.dumps(rows)};\n"
            "const order = (sort) => { sortLibraryRows(rows, sort); return rows.map((row) => row.id); };\n"
            "console.log(JSON.stringify({down: order({key: 'ratio', dir: 'desc'}), up: order({key: 'ratio', dir: 'asc'}), "
            "profit: order({key: 'sized_profit', dir: 'desc'}), size: order({key: 'size', dir: 'desc'}), name: order({key: 'title', dir: 'asc'})}));\n"
        )
        shown = _node(script)
        self.assertEqual(shown["down"][:3], ["a", "c", "g"])
        self.assertEqual(set(shown["down"][3:]), {"b", "d"})
        # A row with no ratio is last whichever way the column is sorted: it never reads as the best or the worst.
        self.assertEqual(shown["up"][:3], ["g", "c", "a"])
        self.assertEqual(set(shown["up"][3:]), {"b", "d"})
        # Profit sorts by the dollars shown: $9,000 on its own contract, $3,600 at 3 MES, $2,500.
        self.assertEqual(shown["profit"][0], "b")
        self.assertEqual(shown["profit"][-1], "d")
        self.assertEqual(set(shown["size"][:2]), {"a", "g"})
        # A text column still sorts by its words: "Crude", "Mine", "Old row" after the two named "Breakout".
        self.assertEqual(shown["name"][2:], ["c", "d", "b"])
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        # The owner's table rule (2026-12-18): both lists open on the win rate, highest first.
        self.assertIn('librarySort: { key: "win_rate", dir: "desc" }', app)
        self.assertIn('untestedSort: { key: "win_rate", dir: "desc" }', app)

    def test_a_passed_stage_names_its_size_and_shows_dollars_at_that_size(self):
        passed = {"net_profit": 100.0, "max_drawdown": 40.0, "trades": 12, "trades_on": "MES", "micros": 3, "ratio": 2.5,
                  "sized": {"net_profit": 300.0, "max_drawdown": 120.0}}
        rows = [
            {"id": "p", "passed": {"7": passed}},
            {"id": "q", "passed": {"7": {"net_profit": 400.0, "max_drawdown": 90.0, "trades": 5}}},
            {"id": "r", "passed": {"7": {"trades_on": "MNQ", "net_profit": 50.0, "max_drawdown": 20.0, "trades": 3}}},
            {"id": "s", "passed": {"7": {}}},
        ]
        cells = _node(self.code + f"console.log(JSON.stringify({json.dumps(rows)}.map((row) => provingCell(row, 7))));\n")
        self.assertIn(">$300</button>", cells[0])
        self.assertIn("3 MES · 12 trades · drawdown $120 at that size · profit / drawdown 2.5", cells[0])
        # A pass on its own contract shows its own dollars and no size.
        self.assertIn(">$400</button>", cells[1])
        self.assertIn("<small>5 trades · drawdown $90</small>", cells[1])
        # A micro pass with no solved size is labelled as one micro.
        self.assertIn(">$50</button>", cells[2])
        self.assertIn("1 MNQ · 3 trades · drawdown $20 at that size", cells[2])
        for cell in cells:
            for broken in ("undefined", "NaN", "null"):
                self.assertNotIn(broken, cell)


@unittest.skipUnless(shutil.which("node"), "the page text runs in Node")
class AcceptanceFormTests(unittest.TestCase):
    def setUp(self):
        self.app = (STATIC / "app.js").read_text(encoding="utf-8")

    def test_the_save_sends_the_seven_numbers_and_the_four_boxes(self):
        # The win rate is back on the form (owner, 2026-11-13).
        # The bracket, the stop cap, the realised ratio and the shape box joined on 2026-12-18 (the one-shot 2-to-1 rules).
        self.assertIn('const ACCEPTANCE_NUMBERS = ["min_profit", "profit_factor", "win_rate", "min_trades", "risk_cap", "max_fall", "drawdown_times", "micro_commission", "max_micros", "bracket", "stop_cap", "realised", "active_days", "older_up"];', self.app)
        self.assertIn('const ACCEPTANCE_BOXES = ["use_drawdown", "use_trades", "use_profit", "use_factor", "use_win_rate", "use_bracket", "use_stop_cap", "use_realised", "use_shape", "use_active_days", "use_older"];', self.app)
        page = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('<input name="win_rate" type="number"', page)
        self.assertIn('<input name="use_win_rate" type="checkbox"', page)
        submit = self.app[self.app.index('acceptanceForm.addEventListener("submit"'):]
        submit = submit[:submit.index("\n});\n")]
        self.assertIn("const body = {};", submit)
        for gone in ("goal", "drawdown_pct"):
            self.assertNotIn(gone, submit)
        # Every name the page sends is one the book saves.
        from futuresfund import book

        for name in re.findall(r'"(\w+)"', re.search(r"const ACCEPTANCE_NUMBERS = (.+);", self.app).group(1)):
            self.assertIn(name, book.ACCEPTANCE_DEFAULTS)
        for name in re.findall(r'"(\w+)"', re.search(r"const ACCEPTANCE_BOXES = (.+);", self.app).group(1)):
            self.assertIn(name, book.ACCEPTANCE_DEFAULTS)

    def _table(self, payload, boxes, editing=False):
        """Runs renderAcceptancePace on a stand-in form and page. Returns the table body and the two helper lines."""
        names = ("money", "escapeHtml", "wholeDollars", "oneDecimal", "acceptanceBars", "renderAcceptancePace")
        code = "const ACCEPTANCE_STAGE_DAYS = [7, 30, 90, 180, 365];\n" + "".join(_function(self.app, name) for name in names)
        form = {name: ({"checked": value} if isinstance(value, bool) else {"value": str(value)}) for name, value in boxes.items()}
        form["dataset"] = {"editing": "1"} if editing else {}
        script = code + (
            f"const state = {{book: {json.dumps(payload)}}};\n"
            "let html = '';\n"
            "const line = () => ({textContent: '', classList: {toggle() {}}});\n"
            "const lines = {min_profit: line(), min_trades: line()};\n"
            "const body = {get innerHTML() { return html; }, set innerHTML(value) { html = value; }};\n"
            "const document = {querySelector: (pick) => (pick === '#acceptance-stages tbody' ? body : null)};\n"
            f"const form = {json.dumps(form)};\n"
            "form.querySelector = (pick) => lines[pick.match(/data-pace=\"(\\w+)\"/)[1]];\n"
            "renderAcceptancePace(form);\n"
            "console.log(JSON.stringify({html, profit: lines.min_profit.textContent, trades: lines.min_trades.textContent}));\n"
        )
        return _node(script)

    BOXES = {"min_profit": 3000, "profit_factor": 1.1, "min_trades": 50, "risk_cap": 500, "max_fall": 1000, "micro_commission": 1,
             "max_micros": 10, "use_profit": True, "use_factor": True, "use_trades": True, "use_drawdown": True}

    def test_the_table_states_the_rules_from_what_the_desk_sends(self):
        from futuresfund import book

        limits = {**book.ACCEPTANCE_DEFAULTS, **self.BOXES}
        shown = self._table(book.acceptance_view({"strategy_acceptance": limits}), self.BOXES)
        self.assertEqual(shown["profit"], "$3,000 a year is $250 a month at the solved size · 7-day test $58 · 30-day $242 · 90-day $738 · 180-day $1,500")
        self.assertEqual(shown["trades"], "50 a year is about 1 a week · 7-day test 1 · 30-day 5 · 90-day 13 · 180-day 25")
        html = shown["html"]
        self.assertIn("<td>above $58</td><td>above $242</td><td>above $738</td><td>above $1,500</td><td>above $3,000</td>", html)
        self.assertIn("At most $500 at the solved size, on every test", html)
        self.assertIn("At most $1,000 at the solved size, on every test", html)
        self.assertIn("<td>not checked</td><td>not checked</td><td>not checked</td><td>at most 45% of the weeks</td>", html)
        self.assertIn("never more than 10. Each micro pays $1.00 a side.", html)
        self.assertIn("A profit / drawdown of 18 or more on the year", html)
        self.assertIn("<th scope=\"row\">Win rate</th>", html)  # the win-rate row is back (owner, 2026-11-13)
        self.assertNotIn("Most trades", html)

    def test_the_aim_follows_the_drawdown_being_typed(self):
        from futuresfund import book

        view = book.acceptance_view({"strategy_acceptance": {**book.ACCEPTANCE_DEFAULTS, **self.BOXES}})
        typed = self._table(view, {**self.BOXES, "max_fall": 2000, "min_profit": 6000, "use_drawdown": False}, editing=True)
        # $18,000 a year from each script is 9 times a $2,000 drawdown.
        self.assertIn("A profit / drawdown of 9 or more on the year", typed["html"])
        self.assertIn("<td>above $115</td>", typed["html"])
        self.assertIn("Box off: no drawdown limit.", typed["html"])
        self.assertIn("$6,000 a year is $500 a month", typed["profit"])

    def test_a_desk_that_sends_no_rules_still_gets_a_table(self):
        for payload in ({}, {"acceptance_rules": {}, "acceptance_stages": []}, {"acceptance_stages": [{"days": 7}]}):
            shown = self._table(payload, self.BOXES)
            for text in (shown["html"], shown["profit"], shown["trades"]):
                for broken in ("undefined", "NaN", "null"):
                    self.assertNotIn(broken, text)
            self.assertIn("<td>above $58</td>", shown["html"])
            # The weekly rule and the aim are the desk's numbers: with none sent, the page states neither.
            self.assertNotIn("Losing weeks", shown["html"])
            self.assertNotIn("One-month aim", shown["html"])

    def test_a_desk_that_ignores_a_field_leaves_the_box_and_says_so(self):
        consts = "".join(re.search(rf"^const {name} = .+;$", self.app, re.MULTILINE).group(0) + "\n" for name in ("ACCEPTANCE_NUMBERS", "ACCEPTANCE_BOXES"))
        code = consts + "".join(_function(self.app, name) for name in ("money", "wholeDollars", "acceptanceStamp", "fillAcceptance", "acceptanceSaved"))
        new = {"min_profit": 3000, "profit_factor": 1.1, "min_trades": 50, "risk_cap": 500, "max_fall": 1000, "micro_commission": 1, "max_micros": 10,
               "use_drawdown": True, "use_trades": True, "use_profit": True, "use_factor": True}
        old = {"min_profit": 6000, "profit_factor": 1.2, "min_trades": 60, "win_rate": 40, "goal": "min_trades",
               "use_drawdown": True, "use_trades": True, "use_profit": False, "use_factor": False}
        script = code + (
            "const form = {risk_cap: {value: '450'}, max_fall: {value: '900'}, micro_commission: {value: '1'}, max_micros: {value: '10'}, "
            "min_profit: {value: ''}, profit_factor: {value: ''}, min_trades: {value: ''}, "
            "use_drawdown: {checked: false}, use_trades: {checked: false}, use_profit: {checked: true}, use_factor: {checked: true}};\n"
            f"fillAcceptance(form, {json.dumps(old)});\n"
            f"console.log(JSON.stringify({{form, old: acceptanceSaved({json.dumps(old)}), fresh: acceptanceSaved({json.dumps(new)})}}));\n"
        )
        shown = _node(script)
        # The boxes the old desk did not answer keep what was typed; the ones it answered are filled.
        self.assertEqual(shown["form"]["risk_cap"]["value"], "450")
        self.assertEqual(shown["form"]["max_fall"]["value"], "900")
        self.assertEqual(shown["form"]["min_profit"]["value"], 6000)
        self.assertFalse(shown["form"]["use_profit"]["checked"])
        self.assertTrue(shown["form"]["use_drawdown"]["checked"])
        for text in (shown["old"], shown["fresh"]):
            for broken in ("undefined", "NaN", "null"):
                self.assertNotIn(broken, text)
        self.assertIn("does not keep the risk, drawdown, commission and micro boxes yet", shown["old"])
        self.assertIn("it makes more than $3,000 a year ($250 a month)", shown["fresh"])
        self.assertIn("it risks no more than $500 on one trade", shown["fresh"])
        self.assertIn("its drawdown stays inside $1,000", shown["fresh"])
        self.assertIn("at most 10 micros at $1.00 a side", shown["fresh"])
        self.assertNotIn("does not keep", shown["fresh"])


class WorkflowTextTests(unittest.TestCase):
    def test_every_miss_key_has_plain_words_on_the_change_table(self):
        flow = (STATIC / "workflow.js").read_text(encoding="utf-8")
        block = flow[flow.index("const MISS_TEXT = {"):]
        block = block[:block.index("};")]
        labels = dict(re.findall(r'^\s+(\w+): "([^"]+)",$', block, re.MULTILINE))
        # Old keys keep a label (a row judged before the change can still carry them), marked as old rules.
        self.assertEqual(set(objective.MISS_NAMES) - set(labels), set())
        self.assertEqual(labels["win_rate"], "Win rate")
        for key in ("pace", "under_drawdown", "growth", "best_weeks", "worst_week"):
            self.assertIn("(old rule)", labels[key], key)
        self.assertEqual(labels["trade_loss"], "Risk on one trade")
        self.assertEqual(labels["drawdown"], "Drawdown at its size")
        self.assertNotIn("$750", block)

    def test_the_mission_bar_states_the_new_rules(self):
        flow = (STATIC / "workflow.js").read_text(encoding="utf-8")
        hud = flow[flow.index("function renderHud()"):flow.index("function updateLive()")]
        for text in ("Risk ${money(risk)} a trade at most", "Drawdown ${money(fall)} at most", "Steers by profit / drawdown", "Losing weeks"):
            self.assertIn(text, hud)
        self.assertIn("Win rate", hud)  # the win-rate box is back on the mission bar (owner, 2026-11-13)
        for gone in ("pro rule", "$750", "600 a year", "goalName"):
            self.assertNotIn(gone, hud)
        self.assertNotIn("function goalName", flow)

    def test_the_catalog_says_the_micro_workflow(self):
        catalog = json.loads((STATIC / "workflow_catalog.json").read_text(encoding="utf-8"))
        nodes = {node["id"]: node for node in catalog["nodes"]}
        self.assertIn("orders on the micro", catalog["goal"]["title"])
        self.assertIn("at the result's solved size", nodes["goal"]["summary"])
        self.assertIn("ordered by profit / drawdown", nodes["filing"]["summary"])
        self.assertIn("what the TradingView Strategy Tester shows for it on that chart at one contract", nodes["filing"]["detail"])
        self.assertIn("ordered by profit / drawdown", nodes["shelf"]["summary"])
        self.assertIn("the signal chart, the micros", nodes["finished"]["detail"])
        text = json.dumps(catalog)
        for gone in ("$750", "win rate first", "MNQ 2m", "7 instruments x 3 charts", "pro account rule", "goal box"):
            self.assertNotIn(gone, text)
        # Engine 22 is the M2K 1-hour chart since 2026-11-15, and no other engine 22 is named.
        self.assertEqual(sorted(set(re.findall(r"E22 [A-Z0-9]+ [0-9a-z]+", text))), ["E22 M2K 1h"])
        # 600 trades a year is no acceptance rule. It still starts the trade cut on a stage (objective.over_trade_cap).
        self.assertNotIn("600", json.dumps([catalog["goal"], nodes["goal"]]))
        self.assertIn("a stage a pace over 600 a year", nodes["tradecut"]["summary"])
        # A chart developer with no chart is on no step.
        for node in catalog["nodes"]:
            self.assertFalse([name for name in node["agents"] if name.startswith("2min ")], node["id"])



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

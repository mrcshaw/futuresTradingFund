"""The traders execute active strategies on the live candles, on paper. test_account_trader covers the owner's account."""

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

import futuresfund.book as book_module
import futuresfund.live_trading as live
from futuresfund.backtrader_engine import Bar
from futuresfund.pine_runtime import run_pine_live

ET = ZoneInfo("America/New_York")
START = int(datetime(2026, 9, 29, 10, 0, tzinfo=ET).timestamp())

UP_BAR = '''//@version=5
strategy("Up Bar", overlay=true, process_orders_on_close=true, slippage=1, commission_type=strategy.commission.cash_per_contract, commission_value=5.5)
// Its own exit, $100 and $200 on ES (2 and 4 points), in the form research keeps as written.
pv = input.float(50, "Point Value ($)")
stop_dollars = input.int(100, "Stop ($)")
tp_dollars = input.int(200, "Take Profit ($)")
long_sl = close - stop_dollars / pv
long_tp = close + tp_dollars / pv
if close > open and strategy.position_size == 0
    strategy.entry("Long", strategy.long)
    strategy.exit("Exit", "Long", stop=long_sl, limit=long_tp)
'''

FLIP = '''//@version=5
strategy("Flip", overlay=true, process_orders_on_close=true, slippage=1, commission_type=strategy.commission.cash_per_contract, commission_value=5.5)
if bar_index == 10
    strategy.entry("Long", strategy.long)
if bar_index == 12
    strategy.entry("Short", strategy.short)
'''

NEXT_OPEN = '''//@version=5
strategy("Next Open", overlay=true, slippage=1, commission_type=strategy.commission.cash_per_contract, commission_value=5.5)
if bar_index == 12
    strategy.entry("Long", strategy.long)
    strategy.exit("Exit", "Long", loss=8, profit=16)
'''


def bars(count=13, last_up=True, width=300):
    rows = []
    for i in range(count):
        o, c = 100.0, 100.0
        if last_up and i == count - 1:
            c = 101.0
        rows.append(Bar(START + i * width, o, max(o, c) + 0.25, min(o, c) - 0.25, c, 100.0))
    return rows


def slot(started=None, **extra):
    row = {"id": "card-1", "title": "Up Bar", "root": "ES", "contract": "ES1!", "timeframe": "5m", "started_epoch": started or START, "handled": []}
    row.update(extra)
    return row


class Board:
    def __init__(self):
        self.posts = []

    def post(self, author, text, kind="report", channel=None):
        self.posts.append((author, text))

    def log(self, author, text):
        pass

    def set_task(self, agent, text, working=False):
        pass


class DecideTests(unittest.TestCase):
    def test_a_new_entry_at_the_bar_close_is_taken_at_tradingviews_fill(self):
        series = bars()
        state = run_pine_live(UP_BAR, series, root="ES", timeframe="5m")
        actions = live.decide(slot(), None, state, series, [], 300)
        self.assertEqual([action["do"] for action in actions], ["enter"])
        enter = actions[0]
        self.assertEqual(enter["price"], 101.25)
        self.assertEqual(enter["time"], series[-1].epoch + 300)
        self.assertEqual((enter["stop"], enter["limit"]), (99.0, 105.0))
        self.assertEqual(enter["fee"], 5.5)

    def test_a_position_the_script_is_still_in_is_taken_at_the_incoming_price(self):
        series = bars()
        state = run_pine_live(UP_BAR, series, root="ES", timeframe="5m")
        actions = live.decide(slot(started=series[-1].epoch + 301), None, state, series, [], 300)
        self.assertEqual([action["do"] for action in actions], ["enter"])
        self.assertEqual(actions[0]["price"], series[-1].c + state["slip"])
        self.assertEqual(actions[0]["time"], series[-1].epoch + 300)

    def test_a_trade_left_open_at_the_halt_is_closed(self):
        late = int(datetime(2026, 10, 7, 17, 30, tzinfo=ET).timestamp())
        series = [Bar(late - 300, 100.0, 100.25, 99.75, 100.0, 10)]
        held = {
            "contracts": -1,
            "average_price": 100.0,
            "entry_ms": 15_30,
            "stop": None,
            "take_profit": None,
            "halt_exempt_until": late + 1800,
        }
        state = {
            "trades": [],
            "open": {"entry_ms": 15_30, "size": -1, "entry_signal": "Short"},
            "pending": {},
            "on_close": True,
            "slip": 0.25,
            "broker": None,
        }
        minutes = [(late - 60, 100.0, 100.25, 99.75, 100.0)]
        closed = live.decide(slot(), held, state, series, minutes, 300)
        self.assertEqual(closed[0]["do"], "exit")
        self.assertEqual(closed[0]["signal"], "Halt")

    def test_a_trade_still_open_after_the_reopen_is_closed(self):
        opened = int(datetime(2026, 10, 7, 10, 0, tzinfo=ET).timestamp())
        late = int(datetime(2026, 10, 7, 18, 5, tzinfo=ET).timestamp())
        series = [Bar(late - 300, 100.0, 100.25, 99.75, 100.0, 10)]
        held = {"contracts": -1, "average_price": 100.0, "entry_ms": opened * 1000, "stop": None, "take_profit": None}
        state = {
            "trades": [],
            "open": {"entry_ms": opened * 1000, "size": -1, "entry_signal": "Short"},
            "pending": {},
            "on_close": True,
            "slip": 0.25,
            "broker": None,
        }
        minutes = [(late - 60, 100.0, 100.25, 99.75, 100.0)]
        closed = live.decide(slot(), held, state, series, minutes, 300)
        self.assertEqual(closed[0]["do"], "exit")
        self.assertEqual(closed[0]["signal"], "Halt")

    def test_the_stop_is_reached_inside_the_next_bar(self):
        series = bars()
        state = run_pine_live(UP_BAR, series, root="ES", timeframe="5m")
        end = series[-1].epoch + 300
        held = {"contracts": 1, "average_price": 101.25, "entry_ms": series[-1].epoch * 1000, "stop": 99.0, "take_profit": 105.0}
        quiet = [(end, 101.0, 101.5, 100.5, 101.0)]
        self.assertEqual(live.decide(slot(), held, state, series, quiet, 300), [])
        falling = quiet + [(end + 60, 100.5, 100.75, 98.5, 99.0)]
        actions = live.decide(slot(), held, state, series, falling, 300)
        self.assertEqual([action["do"] for action in actions], ["exit"])
        self.assertEqual(actions[0]["price"], 98.75)
        self.assertEqual(actions[0]["time"], end + 60)

    def test_a_reversal_the_script_is_still_in_is_taken(self):
        series = bars(last_up=False)
        state = run_pine_live(FLIP, series, root="ES", timeframe="5m")
        held = {"contracts": 1, "average_price": 100.25, "entry_ms": series[10].epoch * 1000}
        actions = live.decide(slot(), held, state, series, [], 300)
        self.assertEqual([action["do"] for action in actions], ["exit", "enter"])
        self.assertEqual(actions[0]["price"], 99.75)
        self.assertEqual(actions[1]["entry_ms"], series[12].epoch * 1000)
        self.assertEqual(actions[1]["side"], -1)

    def test_a_next_open_entry_fills_at_the_first_minute_of_the_next_bar(self):
        series = bars(last_up=False)
        state = run_pine_live(NEXT_OPEN, series, root="ES", timeframe="5m")
        end = series[-1].epoch + 300
        self.assertEqual(live.decide(slot(), None, state, series, [], 300), [])
        actions = live.decide(slot(), None, state, series, [(end, 100.5, 100.75, 100.25, 100.5)], 300)
        self.assertEqual([action["do"] for action in actions], ["enter"])
        self.assertEqual(actions[0]["price"], 100.75)
        self.assertEqual(actions[0]["entry_ms"], end * 1000)
        self.assertEqual((actions[0]["stop"], actions[0]["limit"]), (98.75, 104.75))

    def test_no_risk_is_held_into_the_halt(self):
        late = int(datetime(2026, 9, 29, 16, 44, tzinfo=ET).timestamp())
        self.assertTrue(live.halt_window(late + 60))
        self.assertFalse(live.halt_window(late))
        self.assertFalse(live.halt_window(int(datetime(2026, 9, 29, 18, 0, tzinfo=ET).timestamp())))
        self.assertTrue(live.halt_window(int(datetime(2026, 10, 3, 12, 0, tzinfo=ET).timestamp())))

    def test_the_live_contract_is_the_front_month(self):
        self.assertEqual(live.front_month("ES", date(2026, 10, 3)), "ES 12-26")
        self.assertEqual(live.front_month("ES", date(2026, 12, 9)), "ES 12-26")
        self.assertEqual(live.front_month("NQ", date(2026, 12, 11)), "NQ 03-27")
        self.assertEqual(live.front_month("QO", date(2026, 10, 3)), "")


# These three declare no costs, so the stop arithmetic below is exact. A script that declares none pays
# the desk's standard costs (test_a_script_without_costs_pays_the_desk_costs_live).
# Research keeps this exit as written: its stop is a price the script works out from stop_dollars.
OWN_STOP = '''//@version=5
strategy("Own Stop", overlay=true, process_orders_on_close=true, commission_value=0, slippage=0)
stop_dollars = input.float(250, "Stop $")
long_sl = close - stop_dollars / syminfo.pointvalue
if bar_index == 1
    strategy.entry("Long", strategy.long)
    strategy.exit("Exit", "Long", stop=long_sl)
'''

# Research writes the desk's risk block over this exit, with the block's $250 stop.
LOSS_TICKS = '''//@version=5
strategy("Loss Ticks", overlay=true, process_orders_on_close=true, commission_value=0, slippage=0)
stop_dollars = input.float(400, "Stop $")
if bar_index == 1
    strategy.entry("Long", strategy.long)
strategy.exit("Exit", "Long", loss=stop_dollars / syminfo.pointvalue / syminfo.mintick)
'''

NO_STOP = '''//@version=5
strategy("No Stop", overlay=true, process_orders_on_close=true, commission_value=0, slippage=0)
if bar_index == 1
    strategy.entry("Long", strategy.long)
'''


class ScriptRiskTests(unittest.TestCase):
    """A live run is the copy of the script research proved, with the desk's $700 stop always under it."""

    def setUp(self):
        live._runs.clear()
        live._copies.clear()
        self.addCleanup(live._runs.clear)
        self.addCleanup(live._copies.clear)

    def _run(self, source, low=60.0):
        # ES: entry at 100 on bar 1, then a bar that falls 40 points ($2,000) and closes near its low.
        rows = [
            {"t": START, "o": 100.0, "h": 100.25, "l": 99.75, "c": 100.0, "v": 10},
            {"t": START + 300, "o": 100.0, "h": 100.25, "l": 99.75, "c": 100.0, "v": 10},
            {"t": START + 600, "o": 100.0, "h": 100.25, "l": low, "c": low + 1, "v": 10},
        ]
        with mock.patch.object(live, "_execution_series", return_value=rows):
            return live.script_run(source, "ES", "5m", START)["state"]

    def _research_loss(self, source):
        from futuresfund.backtrader_engine import script_as_run
        from futuresfund.pine_runtime import run_pine

        rows = [
            Bar(START, 100.0, 100.25, 99.75, 100.0, 10),
            Bar(START + 300, 100.0, 100.25, 99.75, 100.0, 10),
            Bar(START + 600, 100.0, 100.25, 60.0, 61.0, 10),
        ]
        trades = run_pine(script_as_run(source, None, "ES"), rows, None, root="ES", timeframe="5m")
        self.assertEqual(len(trades), 1)
        return -trades[0]["pnl"]

    def _loss(self, state):
        self.assertEqual(len(state["trades"]), 1)
        return -state["trades"][0]["pnl"]

    def test_the_trader_runs_the_copy_research_runs(self):
        from futuresfund.backtrader_engine import script_as_run

        self.assertEqual(live.live_script(OWN_STOP, "ES"), script_as_run(OWN_STOP, None, "ES"))
        self.assertEqual(live.live_script(OWN_STOP, "NQ"), script_as_run(OWN_STOP, None, "NQ"))

    def test_a_script_with_its_own_stop_loses_its_own_amount_live(self):
        state = self._run(OWN_STOP)
        self.assertAlmostEqual(self._loss(state), 250.0)
        self.assertEqual(state["cap"], 700.0)

    def test_a_script_without_costs_pays_the_desk_costs_live(self):
        # ES: $5.50 a side twice, and a $12.50 tick on the entry and on the stop.
        source = OWN_STOP.replace(", commission_value=0, slippage=0", "")
        self.assertIn("commission_value=5.50, slippage=1", live.live_script(source, "ES"))
        self.assertAlmostEqual(self._loss(self._run(source)), 250.0 + 2 * 5.5 + 2 * 12.5)

    def test_a_declared_stop_past_the_cap_is_held_at_700_live(self):
        for value in ("1500", "736"):
            with self.subTest(stop=value):
                source = OWN_STOP.replace("input.float(250,", f"input.float({value},")
                # The run copy holds a dollar stop's maxval at the $1,000 cap and lowers a default above it with it
                # (strategy.fit_stop_maxval, owner 2026-12-18); the trader runs that same copy, held at $700 live.
                declared = "1000" if float(value) > 1000 else value
                self.assertIn(f"input.float({declared},", live.live_script(source, "ES"))
                state = self._run(source)
                # Research loses its own stop, rounded out to the tick; live is held at the cap.
                self.assertAlmostEqual(self._loss(state), min(self._research_loss(source), 700.0))
                self.assertEqual(state["cap"], 700.0)

    def test_a_script_whose_exit_research_rewrites_trades_researchs_stop_live(self):
        self.assertIn("stop_dollars      = input.int(250,", live.live_script(LOSS_TICKS, "ES"))
        self.assertAlmostEqual(self._loss(self._run(LOSS_TICKS)), 250.0)

    def test_a_declared_stop_the_script_never_uses_still_stops_the_trade(self):
        unused = NO_STOP.replace("if bar_index == 1", 'stop_dollars = input.float(250, "Stop $")\nif bar_index == 1')
        for source in (unused, unused.replace("input.float(250,", "input.float(0,"), NO_STOP):
            with self.subTest(source=source.splitlines()[2]):
                state = self._run(source)
                self.assertAlmostEqual(self._loss(state), 700.0)
                self.assertEqual(state["cap"], 700.0)
                self.assertIsNone(state["open"])

    def test_the_live_loss_is_the_research_loss_and_never_past_700(self):
        from futuresfund.backtrader_engine import script_as_run as research_copy
        from futuresfund.pine_runtime import run_pine
        from futuresfund.risk_style import live_copy

        def script_as_run(*args, **kwargs):
            # The traders run the copy built with the live values (risk_style.live_copy), not research's.
            with live_copy():
                return research_copy(*args, **kwargs)

        rows = [
            Bar(START, 100.0, 100.25, 99.75, 100.0, 10),
            Bar(START + 300, 100.0, 100.25, 99.75, 100.0, 10),
            Bar(START + 600, 100.0, 100.25, 60.0, 61.0, 10),
        ]
        for source in (OWN_STOP, LOSS_TICKS):
            with self.subTest(source=source.splitlines()[1]):
                research = run_pine(script_as_run(source, None, "ES"), rows, None, root="ES", timeframe="5m")
                self.assertAlmostEqual(self._loss(self._run(source)), -research[0]["pnl"])
        # Research's copy of a script with no exit closes it only at the bar close: -$1,950 on this bar.
        # Live is never worse than research and never past the desk's $700 stop.
        research = run_pine(script_as_run(NO_STOP, None, "ES"), rows, None, root="ES", timeframe="5m")
        self.assertGreater(-research[0]["pnl"], 700.0)
        self.assertAlmostEqual(self._loss(self._run(NO_STOP)), 700.0)


    def test_the_cap_leaves_the_scripts_exit_alone_when_it_is_not_reached(self):
        # A break-even stop placed at a bar's close is not tested against that same bar.
        source = '''//@version=5
strategy("Break Even", overlay=true, process_orders_on_close=true)
stop_dollars = input.float(250, "Stop $")
long_sl = close - stop_dollars / syminfo.pointvalue
if bar_index == 1
    strategy.entry("Long", strategy.long)
    strategy.exit("Exit", "Long", stop=long_sl)
if strategy.position_size > 0 and close > strategy.position_avg_price + 2
    strategy.exit("Exit", "Long", stop=strategy.position_avg_price)
'''
        rows = [
            Bar(START, 100.0, 100.25, 99.75, 100.0, 10),
            Bar(START + 300, 100.0, 100.25, 99.75, 100.0, 10),
            Bar(START + 600, 100.0, 103.25, 99.5, 103.0, 10),
            Bar(START + 900, 103.0, 103.25, 98.0, 99.0, 10),
        ]
        from futuresfund.backtrader_engine import script_as_run
        from futuresfund.pine_runtime import run_pine

        copy = script_as_run(source, None, "ES")
        research = run_pine(copy, rows, None, root="ES", timeframe="5m")
        capped = run_pine_live(copy, rows, None, root="ES", timeframe="5m", loss_cap=700.0)
        self.assertEqual(
            [(t["exit_time"], t["exit_price"], t["pnl"]) for t in capped["trades"]],
            [(t["exit_time"], t["exit_price"], t["pnl"]) for t in research],
        )

    def test_a_stopped_trade_with_costs_stays_inside_the_single_trade_limit(self):
        from futuresfund.objective import account_trade_loss_cap

        costly = NO_STOP.replace(
            "commission_value=0, slippage=0)",
            "slippage=1, commission_type=strategy.commission.cash_per_contract, commission_value=5.5)",
        )
        rows = [
            {"t": START, "o": 100.0, "h": 100.25, "l": 99.75, "c": 100.0, "v": 10},
            {"t": START + 300, "o": 100.0, "h": 100.25, "l": 99.75, "c": 100.0, "v": 10},
        ]
        with mock.patch.object(live, "_execution_series", return_value=rows):
            state = live._priced(live.script_run(costly, "ES", "5m", START)["state"])
        bars = [Bar(r["t"], r["o"], r["h"], r["l"], r["c"], r["v"]) for r in rows]
        opened = state["open"]
        self.assertIsNotNone(opened)
        entry = float(opened["entry_price"])
        held = {"contracts": 1, "entry_ms": opened["entry_ms"], "average_price": entry, "stop": None, "take_profit": None}
        # The next minute falls 20 points ($1,000) and closes near its low.
        minutes = [(START + 600, 100.0, 100.25, 80.0, 80.5)]
        slot = {"started_epoch": START - 600, "handled": [], "root": "ES"}
        actions = live.decide(slot, held, state, bars, minutes, 300)
        exits = [a for a in actions if a["do"] == "exit"]
        self.assertEqual(len(exits), 1)
        loss = (entry - exits[0]["price"]) * 50 + float(opened["entry_fee"]) + exits[0]["fee"]
        self.assertLessEqual(loss, account_trade_loss_cap())
        self.assertGreater(loss, 700.0)


    def test_an_open_halfway_between_high_and_low_goes_to_the_low_first(self):
        from futuresfund.tv_broker import bar_path

        tied = Bar(START, 7429.25, 7439.75, 7418.75, 7430.0, 10)
        self.assertEqual(bar_path(tied), [7429.25, 7418.75, 7439.75, 7430.0])
        nearer_high = Bar(START, 7429.25, 7430.0, 7418.75, 7430.0, 10)
        self.assertEqual(bar_path(nearer_high)[1], 7430.0)


class DeskTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.patches = [
            mock.patch.object(book_module, "BOOK_PATH", Path(self.folder.name) / "book.json"),
            mock.patch.object(live, "_queue", lambda board, slot_id: None),
            mock.patch("futuresfund.crosstrade._post", side_effect=AssertionError("no order may reach CrossTrade in a test")),
        ]
        for patch in self.patches:
            patch.start()
        self.board = Board()
        book = book_module.load()
        book["active_strategies"] = [
            {"id": "card-1", "account": "paper", "instrument": "ES1!", "timeframe": "5m", "order_instrument": "", "title": "Up Bar", "text": UP_BAR, "locked": False},
            {"id": "card-2", "account": "paper", "instrument": "NQ1!", "timeframe": "2m", "order_instrument": "", "title": "Flip", "text": FLIP, "locked": False},
            {"id": "card-3", "account": "paper", "instrument": "ES1!", "timeframe": "15m", "order_instrument": "", "title": "Next Open", "text": NEXT_OPEN, "locked": False},
        ]
        book_module.save(book)

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.folder.cleanup()

    def enter(self, slot_id="card-1", price=101.25):
        live._apply(self.board, slot_id, {
            "do": "enter", "entry_ms": START * 1000, "side": 1, "qty": 1, "price": price, "live_price": price,
            "time": START + 300, "signal": "Long", "fee": 5.5, "stop": 99.0, "limit": 105.0,
        })

    def test_the_floor_trader_takes_the_first_and_the_quantitative_trader_the_second(self):
        first = live.start(self.board, "card-1")
        second = live.start(self.board, "card-2")
        self.assertEqual((first["trader"], second["trader"]), ("Floor Trader", "Quantitative Trader"))
        with self.assertRaisesRegex(ValueError, "Two strategies are executing"):
            live.start(self.board, "card-3")
        cards = {row["id"]: row for row in book_module.load()["active_strategies"]}
        self.assertTrue(cards["card-1"]["locked"])
        self.assertEqual(cards["card-1"]["order_instrument"], live.front_month("ES"))
        with self.assertRaisesRegex(ValueError, "Stop the strategy"):
            book_module.save_active_strategies([row for row in cards.values() if row["id"] != "card-1"])
        live.stop(self.board, "card-1")
        third = live.start(self.board, "card-3")
        self.assertEqual(third["trader"], "Floor Trader")

    def test_a_paper_trade_is_booked_marked_by_ingestion_and_closed(self):
        live.start(self.board, "card-1")
        self.enter()
        book = book_module.load()
        position = book["positions"]["paper|ES1!|card-1"]
        self.assertEqual((position["contracts"], position["average_price"], position["mode"], position["trader"]), (1, 101.25, "paper", "Floor Trader"))
        self.assertEqual(book["orders"][-1]["rating"], "Floor Trader entry")
        book_module.mark_paper(book_module.load(), {"instrument": "ES1!", "price": 103.0})
        view = live.executing_view()
        self.assertEqual(view[0]["position"]["last"], 103.0)
        self.assertEqual(view[0]["position"]["pnl"], 87.5)
        accounts = {row["account"]: row for row in book_module.display_accounts(book_module.load())}
        self.assertEqual(accounts["paper"]["active_pnl"], 87.5)
        live._apply(self.board, "card-1", {"do": "exit", "price": 105.0, "live_price": 105.0, "time": START + 900, "signal": "Exit", "fee": 5.5, "reason": "Target."})
        book = book_module.load()
        self.assertNotIn("paper|ES1!|card-1", book["positions"])
        self.assertEqual(book["trades"][-1]["pnl"], 176.5)
        self.assertEqual(book["account_books"]["paper"]["realized"], 176.5)
        row = live.executing_view(book)[0]
        self.assertEqual((row["trades"], row["wins"], row["realized"]), (1, 1, 176.5))

    def test_an_exit_that_two_threads_ask_for_is_booked_once(self):
        """Turning the account on closes the paper trade while the trader's own thread may be booking the script's exit."""
        live.start(self.board, "card-1")
        self.enter()
        load, twice = live.load, []
        def meanwhile():
            if not twice:
                twice.append(True)
                live._exit(self.board, "card-1", {"price": 104.0, "time": START + 900, "signal": "Target"})
            return load()
        with mock.patch.object(live, "load", meanwhile):
            live._exit(self.board, "card-1", {"price": 101.0, "time": START + 900, "signal": "Stopped"})
        book = book_module.load()
        self.assertEqual(([trade["exit_signal"] for trade in book["trades"]], book["positions"]), (["Target"], {}))
        self.assertEqual(live._slot(book, "card-1")["trades"], 1)

    def test_a_strategy_the_owner_has_just_turned_on_is_not_stopped(self):
        from futuresfund import account_trader

        live.start(self.board, "card-1")
        def turned_on(*_args):
            book = book_module.load()
            book["account_trader"] = {"strategy_id": "card-1", "on": True, "account": "DEMO00-1234"}
            book_module.save(book)
        with mock.patch.object(live, "close_paper", turned_on), self.assertRaisesRegex(ValueError, "Turn that off first"):
            live.stop(self.board, "card-1")
        self.assertTrue(account_trader.is_on(book_module.load(), "card-1"))
        self.assertIsNotNone(live._slot(book_module.load(), "card-1"))

    def test_the_chat_stops_a_strategy_and_says_so(self):
        from futuresfund import desk_chat

        live.start(self.board, "card-1")
        said = desk_chat._execute_card(self.board, "stop executing up bar", start=False)
        self.assertIn("stopped executing Up Bar. 0 closed trades", said)
        self.assertIsNone(live._slot(book_module.load(), "card-1"))

    def test_ingestion_marks_a_contract_by_its_root(self):
        live.start(self.board, "card-2")
        live._apply(self.board, "card-2", {
            "do": "enter", "entry_ms": START * 1000, "side": -1, "qty": 1, "price": 31000.0, "live_price": 31000.0,
            "time": START, "signal": "Short", "fee": 5.5,
        })
        book_module.mark_paper(book_module.load(), {"instrument": "NQ!", "price": 30990.0})
        self.assertEqual(live.executing_view()[0]["position"]["pnl"], 200.0)

    def test_stop_closes_the_open_paper_trade(self):
        live.start(self.board, "card-1")
        self.enter()
        live.stop(self.board, "card-1")
        book = book_module.load()
        self.assertEqual(book["positions"], {})
        self.assertEqual(book["trades"][-1]["exit"], 101.0)
        self.assertEqual(live.executing_view(book), [])
        self.assertFalse(book["active_strategies"][0]["locked"])

    def test_no_order_can_leave_the_live_trader(self):
        """The traders book on paper. The way to CrossTrade is gone from this module (owner, 2026-12-24)."""
        source = Path(live.__file__).read_text(encoding="utf-8")
        for word in ("futuresfund.crosstrade", "trade_manager", "_send_entry", "requests", "urlopen"):
            self.assertNotIn(word, source)
        live.start(self.board, "card-1")
        book = book_module.load()
        book["trading_mode"] = "live"   # what an older desk may have left in the book
        book_module.save(book)
        self.enter()
        position = book_module.load()["positions"]["paper|ES1!|card-1"]
        self.assertEqual((position["mode"], position["account"], position["order_instrument"]), ("paper", "paper", ""))

    def test_closed_live_bars_after_the_download_are_added_and_the_open_bar_is_not(self):
        historical = [{"t": 1000, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 1, "source": "databento"}]
        minutes = {1200 + i * 60: (100.0, 101.0, 99.0, 101.0, 1) for i in range(5)}
        minutes[1500] = (101.0, 102.0, 100.0, 102.0, 1)
        with mock.patch("futuresfund.research_bars.full_series", return_value=historical), \
             mock.patch("futuresfund.research_bars._live", return_value=minutes):
            series = live._execution_series("ES", "5m")
        self.assertEqual([row["t"] for row in series], [1000, 1200])
        self.assertEqual(series[-1]["source"], "live")
        self.assertEqual(series[-1]["c"], 101.0)
        # The bar carries its own minutes, so the engine fills it in the order they traded.
        self.assertEqual([minute[0] for minute in series[-1]["inner"]], [1200 + i * 60 for i in range(5)])
        self.assertNotIn("inner", series[0])

    def test_the_trader_enters_and_exits_from_the_script_without_an_order_alert(self):
        live.start(self.board, "card-1")
        book = book_module.load()
        slot = book["executing"][0]
        slot["started_epoch"] = START
        slot["since"] = START
        book_module.save(book)
        end = START + 300
        series = [
            {"t": START, "o": 100.0, "h": 100.25, "l": 99.75, "c": 100.0, "v": 10},
            {"t": end, "o": 100.0, "h": 101.25, "l": 99.75, "c": 101.0, "v": 10},
        ]
        with mock.patch.object(live, "_execution_series", return_value=series), \
             mock.patch.object(live, "_minutes", return_value=[]):
            actions = live.evaluate(self.board, "card-1")
        self.assertEqual([action["do"] for action in actions], ["enter"])
        self.assertEqual((actions[0]["stop"], actions[0]["limit"]), (99.0, 105.0))
        position = book_module.load()["positions"]["paper|ES1!|card-1"]
        self.assertEqual((position["stop"], position["take_profit"], position["mode"]), (99.0, 105.0, "paper"))
        falling = [(end + 360, 100.5, 100.75, 98.5, 99.0)]
        with mock.patch.object(live, "_execution_series", return_value=series), \
             mock.patch.object(live, "_minutes", return_value=falling):
            actions = live.evaluate(self.board, "card-1")
        self.assertEqual(actions[0]["do"], "exit")
        self.assertIn("stop", actions[0]["reason"])
        self.assertEqual(actions[0]["price"], 98.75)
        self.assertEqual(book_module.load()["positions"], {})

    def test_both_traders_keep_the_script_open_a_paper_trade_and_the_display_tracks_the_close(self):
        """The pasted QO script stays on the active list, and each trader's paper round trip shows on the page."""
        title = "POC Momentum Breakout v1 QO 5min chart"
        cards = [
            {"id": "poc-floor", "account": "paper", "instrument": "QO1!", "timeframe": "5m", "order_instrument": "", "title": title, "text": POC_MOMENTUM, "locked": False},
            {"id": "poc-quant", "account": "paper", "instrument": "QO1!", "timeframe": "5m", "order_instrument": "", "title": title, "text": POC_MOMENTUM, "locked": False},
        ]
        book_module.save_active_strategies(cards)
        blank = book_module.save_active_strategies([{**row, "text": "", "title": "Strategy"} for row in cards])
        self.assertEqual([row["text"] for row in blank], [POC_MOMENTUM, POC_MOMENTUM])
        self.assertEqual([row["title"] for row in blank], [title, title])
        added = book_module.save_active_strategies([
            {"id": "new-blank", "account": "paper", "instrument": "ES1!", "timeframe": "5m", "order_instrument": "", "title": "Strategy", "text": "", "locked": False},
        ])
        self.assertEqual({row["id"] for row in added}, {"poc-floor", "poc-quant", "new-blank"})
        book_module.save_active_strategies([row for row in added if row["id"] != "new-blank"])

        view = book_module.snapshot()
        shown = {row["id"]: row for row in view["active_strategies"]}
        self.assertEqual(shown["poc-floor"]["text"], POC_MOMENTUM)
        self.assertEqual(shown["poc-quant"]["instrument"], "QO1!")
        self.assertIn(title, shown["poc-quant"]["text"])

        first = live.start(self.board, "poc-floor")
        second = live.start(self.board, "poc-quant")
        self.assertEqual((first["trader"], second["trader"]), ("Floor Trader", "Quantitative Trader"))
        still = {row["id"]: row["text"] for row in book_module.load()["active_strategies"]}
        self.assertEqual(still, {"poc-floor": POC_MOMENTUM, "poc-quant": POC_MOMENTUM})

        opened, closed = momentum_bars()
        # The trader runs research's copy of the script with the desk stop under it.
        engine = run_pine_live(
            live.live_script(POC_MOMENTUM, "QO"),
            [Bar(row["t"], row["o"], row["h"], row["l"], row["c"], row["v"]) for row in closed],
            root="QO",
            timeframe="5m",
            loss_cap=live._loss_cap(),
        )
        trade = engine["trades"][-1]
        self.assertEqual(trade["entry_signal"], "Long")
        self.assertIsNone(engine["open"])
        point = 50
        pnl = round((float(trade["exit_price"]) - float(trade["entry_price"])) * int(trade["size"]) * point, 2)
        self.assertGreater(pnl, 0)

        book = book_module.load()
        for slot in book["executing"]:
            slot["started_epoch"] = opened[0]["t"]
            slot["since"] = opened[0]["t"]
        book_module.save(book)
        for card_id in ("poc-floor", "poc-quant"):
            with mock.patch.object(live, "_execution_series", return_value=opened), \
                 mock.patch.object(live, "_minutes", return_value=[]):
                actions = live.evaluate(self.board, card_id)
            self.assertEqual([action["do"] for action in actions], ["enter"])

        marked = float(trade["entry_price"]) + 2
        book_module.mark_paper(book_module.load(), {"instrument": "QO1!", "price": marked})
        view = book_module.snapshot()
        self.assertEqual(len(view["positions"]), 2)
        self.assertEqual({row["trader"] for row in view["positions"]}, {"Floor Trader", "Quantitative Trader"})
        self.assertTrue(all(row["strategy"] == title and row["instrument"] == "QO1!" and row["contracts"] == 1 for row in view["positions"]))
        open_pnl = round((marked - float(trade["entry_price"])) * point, 2)
        self.assertTrue(all(row["pnl"] == open_pnl for row in view["positions"]))
        paper = next(row for row in view["accounts"] if row["account"] == "paper")
        self.assertEqual(paper["active_pnl"], round(open_pnl * 2, 2))
        self.assertEqual(paper["pnl"], paper["active_pnl"])
        running = {row["trader"]: row for row in view["executing"]}
        for name in ("Floor Trader", "Quantitative Trader"):
            slot = running[name]
            self.assertEqual(slot["title"], title)
            self.assertEqual(slot["contract"], "QO1!")
            self.assertEqual((slot["trades"], slot["wins"], slot["realized"]), (0, 0, 0))
            self.assertEqual(slot["position"]["side"], "long")
            self.assertEqual(slot["position"]["qty"], 1)
            self.assertEqual(slot["position"]["last"], marked)
            self.assertEqual(slot["position"]["pnl"], open_pnl)
            self.assertEqual(slot["position"]["mode"], "paper")
        self.assertEqual(view["trades"], [])

        for card_id in ("poc-floor", "poc-quant"):
            with mock.patch.object(live, "_execution_series", return_value=closed), \
                 mock.patch.object(live, "_minutes", return_value=[]):
                actions = live.evaluate(self.board, card_id)
            self.assertEqual(actions[0]["do"], "exit")
            self.assertEqual(actions[0]["price"], float(trade["exit_price"]))

        view = book_module.snapshot()
        self.assertEqual(view["positions"], [])
        self.assertEqual({row["id"]: row["text"] for row in view["active_strategies"]}, {"poc-floor": POC_MOMENTUM, "poc-quant": POC_MOMENTUM})
        running = {row["trader"]: row for row in view["executing"]}
        net = round(pnl - 2 * 5.5 * int(trade["size"]), 2)
        for name in ("Floor Trader", "Quantitative Trader"):
            slot = running[name]
            self.assertIsNone(slot["position"])
            # The script declares no costs, so the book is charged the desk's $5.50 a side.
            self.assertEqual((slot["trades"], slot["wins"], slot["realized"]), (1, 1, net))
        paper = next(row for row in view["accounts"] if row["account"] == "paper")
        self.assertEqual(paper["active_pnl"], 0)
        self.assertEqual(paper["realized"], round(net * 2, 2))
        self.assertEqual(paper["pnl"], round(net * 2, 2))
        self.assertEqual(len(view["trades"]), 2)
        self.assertEqual({row["trader"] for row in view["trades"]}, {"Floor Trader", "Quantitative Trader"})
        for row in view["trades"]:
            self.assertEqual(row["strategy"], title)
            self.assertEqual(row["account"], "paper")
            self.assertEqual(row["instrument"], "QO1!")
            self.assertEqual(row["side"], "long")
            self.assertEqual(row["qty"], 1)
            self.assertEqual(row["entry"], float(trade["entry_price"]))
            self.assertEqual(row["exit"], float(trade["exit_price"]))
            self.assertEqual(row["pnl"], net)


def momentum_bars():
    """A cash-session path where the pasted script is long, then flat on the next bar."""
    start = int(datetime(2026, 10, 6, 10, 0, tzinfo=ET).timestamp())
    closes = [100 - i * 0.4 for i in range(26)]
    closes.append(70)
    closes.extend(82 + i for i in range(8))
    closes.extend(90 + i * 3 for i in range(4))
    # Each bar moves the exit, so the last bar reaches the take profit set on the bar before. The trader
    # runs research's copy, where the ATR exit is the $500 target: 10 points above the close before it.
    closes.append(110)
    rows = []
    prev = closes[0]
    for i, close in enumerate(closes):
        low = 70 if i == 26 else min(prev, close) - 0.2
        rows.append({
            "t": start + i * 300,
            "o": prev,
            "h": max(prev, close) + 0.2,
            "l": low,
            "c": close,
            "v": 100,
        })
        prev = close
    return rows[:39], rows[:40]


POC_MOMENTUM = r'''//@version=5
// Built from: EMA SMA Pivot Filter (atr_len 16 to 14), rsi_3system_v2 (cooldown_bars 376), indicators: ta.ema, ta.rsi, ta.atr, ta.pivothigh, ta.pivotlow, ta.crossover, ta.crossunder.
strategy("POC Momentum Breakout v1 QO 5min chart", overlay=true, default_qty_type=strategy.fixed, default_qty_value=1, initial_capital=50000, process_orders_on_close=true)

// Inputs
lookback = input.int(60, "Profile Lookback", minval=30, maxval=100)
atr_len = input.int(14, "ATR Length", minval=5, maxval=50)
rsi_len = input.int(14, "RSI Length", minval=5, maxval=50)
stop_mult = input.float(3.09, "Stop Multiplier", minval=0.5, maxval=5.0)
tp_mult = input.float(2.4413, "TP Multiplier", minval=0.5, maxval=5.0)
cooldown_bars = input.int(3, "Cooldown Bars", minval=1, maxval=20)

// Indicators
atr_val = ta.atr(atr_len)
rsi_val = ta.rsi(close, rsi_len)
ema_fast = ta.ema(close, 9)
ema_slow = ta.ema(close, 21)

// Pivot Structure
left = 5
right = 5
p_high = ta.pivothigh(high, left, right)
p_low = ta.pivotlow(low, left, right)

// Trend Filter: Higher Lows / Lower Highs structure
var float last_pivot_low = na
var float last_pivot_high = na
var int last_pivot_type = 0 // 1=low, -1=high

if not na(p_low)
    last_pivot_low := p_low
    last_pivot_type := 1
if not na(p_high)
    last_pivot_high := p_high
    last_pivot_type := -1

// Momentum Confirmation
momentum_up = ta.crossover(ema_fast, ema_slow)
momentum_dn = ta.crossunder(ema_fast, ema_slow)

// RSI Filter
rsi_oversold = rsi_val < 30
rsi_overbought = rsi_val > 70

// Entry Conditions
long_cond = momentum_up and (last_pivot_type == 1 or na) and not rsi_overbought
short_cond = momentum_dn and (last_pivot_type == -1 or na) and not rsi_oversold

// Cooldown Logic
var int last_entry_bar = -cooldown_bars

// Futures week: 18:00 New York until 16:45 the next day.
// No new trade from 16:45 to 18:00, or from Friday 16:45 until Sunday 18:00.
inSession = not na(time(timeframe.period, "1800-1645:12345", "America/New_York"))

if not inSession
    strategy.close_all(comment="Session")

// Execution
if long_cond and bar_index >= cooldown_bars and last_entry_bar <= bar_index - cooldown_bars and inSession
    strategy.entry("Long", strategy.long)
    last_entry_bar := bar_index

if short_cond and bar_index >= cooldown_bars and last_entry_bar <= bar_index - cooldown_bars and inSession
    strategy.entry("Short", strategy.short)
    last_entry_bar := bar_index

// Exits
stop_dist = atr_val * stop_mult
tp_dist = atr_val * tp_mult

strategy.exit("Exit Long", "Long", stop=close - stop_dist, limit=close + tp_dist)
strategy.exit("Exit Short", "Short", stop=close + stop_dist, limit=close - tp_dist)
'''


class NinjaFeedTests(unittest.TestCase):
    def test_crosstrade_bars_become_epoch_seconds(self):
        from futuresfund.ninjatrader import bars_from

        rows = bars_from({"bars": [{
            "time": "2026-03-18T20:00:00.0000000Z",
            "epoch": 1773864000000,
            "open": 6731.75,
            "high": 6732.0,
            "low": 6731.5,
            "close": 6731.75,
            "volume": 1,
        }]})
        self.assertEqual(rows, [{"t": 1773864000, "o": 6731.75, "h": 6732.0, "l": 6731.5, "c": 6731.75, "v": 1.0}])

    def test_the_quantitative_trader_reads_desk_minutes_after_the_download(self):
        downloaded = [{"t": START, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 1, "source": "databento"}]
        minutes = {START + 60: (2.0, 3.0, 1.5, 2.5, 10.0)}
        with mock.patch.object(live, "_downloaded", return_value=(downloaded, START)), \
                mock.patch.object(live, "_ninja_minutes", side_effect=AssertionError("NinjaTrader")), \
                mock.patch("futuresfund.research_bars._live", return_value=minutes):
            series = live._execution_series("ES", "1m", START, feed=live.FEED_TV, instrument="ES 12-26")
        self.assertEqual([row["t"] for row in series], [START, START + 60])
        self.assertEqual(series[-1]["source"], "live")
        self.assertEqual(series[-1]["c"], 2.5)

    def test_the_floor_trader_does_not_read_ninjatrader(self):
        with mock.patch.object(live, "_downloaded", return_value=([], 0)), \
                mock.patch.object(live, "_ninja_minutes", side_effect=AssertionError("the floor trader stays on TradingView")), \
                mock.patch("futuresfund.research_bars._live", return_value={}):
            self.assertEqual(live._execution_series("ES", "1m", 0), [])

    def test_a_matching_trade_and_a_different_trade_are_named(self):
        chart = {"title": "Up Bar", "contract": "ES1!", "timeframe": "5m", "tick": 0.25}
        floor = {"contracts": 1, "average_price": 100.0, "entry_time": "2026-10-08 10:15"}
        same = {"contracts": 1, "average_price": 100.25, "entry_time": "2026-10-08 10:15"}
        other = {"contracts": -1, "average_price": 100.0, "entry_time": "2026-10-08 10:15"}
        self.assertIn("agree", live.comparison_text(floor, same, watching=True, **chart))
        self.assertIn("differ", live.comparison_text(floor, other, watching=True, **chart))
        self.assertIn("both flat", live.comparison_text(None, None, watching=True, **chart))
        self.assertIn("no TradingView trade", live.comparison_text(None, None, watching=False, **chart))


class NinjaDeskTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.patches = [
            mock.patch.object(book_module, "BOOK_PATH", Path(self.folder.name) / "book.json"),
            mock.patch.object(live, "_queue", lambda board, slot_id: None),
            mock.patch("futuresfund.crosstrade._post", side_effect=AssertionError("no order may reach CrossTrade in a test")),
        ]
        for patch in self.patches:
            patch.start()
        self.board = Board()
        book = book_module.load()
        book["active_strategies"] = [
            {"id": "card-1", "account": "paper", "instrument": "ES1!", "timeframe": "5m", "order_instrument": "ES 12-26", "title": "Up Bar", "text": UP_BAR, "locked": False},
            {"id": "card-2", "account": "paper", "instrument": "ES1!", "timeframe": "5m", "order_instrument": "ES 12-26", "title": "Up Bar", "text": UP_BAR, "locked": False},
        ]
        book_module.save(book)

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.folder.cleanup()

    def test_both_traders_book_the_desk_chart_on_paper(self):
        floor = live.start(self.board, "card-1")
        quant = live.start(self.board, "card-2")
        self.assertEqual((floor["trader"], quant["trader"]), ("Floor Trader", "Quantitative Trader"))
        self.assertEqual((floor["feed"], quant["feed"]), (live.FEED_TV, live.FEED_TV))
        self.assertIn("desk chart", self.board.posts[1][1])
        self.assertNotIn("NinjaTrader", self.board.posts[1][1])
        live._apply(self.board, "card-1", {
            "do": "enter", "entry_ms": START * 1000, "side": 1, "qty": 1, "price": 101.0, "live_price": 101.0,
            "time": START + 300, "signal": "Long", "fee": 5.5,
        })
        with mock.patch("futuresfund.ninjatrader.recent_minutes", side_effect=AssertionError("NinjaTrader")):
            live._apply(self.board, "card-2", {
                "do": "enter", "entry_ms": START * 1000, "side": 1, "qty": 1, "price": 101.25, "live_price": 101.5,
                "time": START + 300, "signal": "Long", "fee": 5.5, "stop": 99.0, "limit": 105.0,
            })
        position = book_module.load()["positions"]["paper|ES1!|card-2"]
        self.assertEqual((position["mode"], position["trader"], position["average_price"]), ("paper", "Quantitative Trader", 101.25))


RESTING = '''//@version=5
strategy("Resting", overlay=true, process_orders_on_close=true, slippage=1, commission_type=strategy.commission.cash_per_contract, commission_value=5.5)
if strategy.position_size == 0
    strategy.entry("PL", strategy.long, stop=high + 10, comment="Pull long")
    strategy.exit("XPL", "PL", stop=high + 4, limit=close + 20, comment_loss="Stop", comment_profit="Target")
'''

# One buy limit two points under the close, with its exit measured from the fill: 8 ticks of loss, 40 of profit.
PULLBACK = '''//@version=5
strategy("Pullback", overlay=true, process_orders_on_close=true, slippage=0, commission_type=strategy.commission.cash_per_contract, commission_value=0)
if bar_index == 12
    strategy.entry("Open", strategy.long, limit=close - 2, comment="Open long")
    strategy.exit("XO", "Open", loss=8, profit=40)
if bar_index == 14
    strategy.cancel("Open")
'''


class WaitingEntryTests(unittest.TestCase):
    """A stop or limit entry is taken on paper in the minute its price trades, at the price the engine fills it.

    Until 2026-12-24 the trader skipped every script that rested an order, on paper too, so a strategy like
    NQV5 (32 of 53 trades wait for a price) never traded here.
    """

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        live._runs.clear()
        self.patches = [
            mock.patch.object(book_module, "BOOK_PATH", Path(self.folder.name) / "book.json"),
            mock.patch.object(live, "_queue", lambda board, slot_id: None),
            mock.patch("futuresfund.crosstrade._post", side_effect=AssertionError("no order may reach CrossTrade in a test")),
            # These scripts test the fills, so they run as written, without the desk's risk block over their exits.
            mock.patch.object(live, "live_script", lambda source, root: source),
        ]
        for patch in self.patches:
            patch.start()
        self.board = Board()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.folder.cleanup()
        live._runs.clear()

    def desk(self, text, title):
        book = book_module.load()
        book["active_strategies"] = [
            {"id": "card-1", "account": "paper", "instrument": "ES1!", "timeframe": "5m", "order_instrument": "", "title": title, "text": text, "locked": False},
        ]
        book_module.save(book)
        live.start(self.board, "card-1")
        book = book_module.load()
        book["executing"][0].update({"started_epoch": START, "since": START})
        book_module.save(book)

    def check(self, minutes, count=13):
        """One check of the trader with this many finished five-minute bars and these minutes after them."""
        series = [{"t": bar.epoch, "o": bar.o, "h": bar.h, "l": bar.l, "c": bar.c, "v": bar.v} for bar in bars(count, last_up=False)]
        return self.check_on(series, minutes)

    def check_on(self, series, minutes):
        with mock.patch.object(live, "_execution_series", return_value=series), \
             mock.patch.object(live, "_minutes", return_value=list(minutes)):
            return live.evaluate(self.board, "card-1")

    def position(self):
        return book_module.load()["positions"].get("paper|ES1!|card-1")

    def test_a_stop_entry_is_taken_in_the_minute_its_price_trades(self):
        self.desk(RESTING, "Resting")
        end = START + 13 * 300
        quiet = (end, 100.0, 100.5, 99.75, 100.25)
        self.assertEqual(self.check([quiet]), [])
        self.assertIsNone(self.position())
        self.assertEqual(live._slot(book_module.load(), "card-1")["waiting"], "Waiting to buy at 110.25.")
        # The high is 100.25, so the buy stop waits at 110.25 and fills a tick above it.
        rising = (end + 60, 105.0, 111.0, 104.5, 110.75)
        actions = self.check([quiet, rising])
        self.assertEqual([action["do"] for action in actions], ["enter"])
        position = self.position()
        self.assertEqual((position["contracts"], position["average_price"], position["entry_signal"]), (1, 110.5, "Pull long"))
        self.assertEqual((position["stop"], position["take_profit"]), (104.25, 120.0))
        self.assertEqual(position["entry_time"], live._clock(end + 60))
        # The same minutes again book nothing more.
        self.assertEqual(self.check([quiet, rising]), [])

    def test_the_trade_the_engine_lists_when_the_bar_closes_is_the_one_taken_inside_it(self):
        self.desk(RESTING, "Resting")
        end = START + 13 * 300
        inside = [(end, 100.0, 100.5, 99.75, 100.25), (end + 60, 105.0, 111.0, 104.5, 110.75), (end + 120, 110.75, 112.0, 110.0, 111.5),
                  (end + 180, 111.5, 112.5, 111.0, 112.0), (end + 240, 112.0, 113.0, 111.5, 112.5)]
        self.check(inside[:2])
        mark = self.position()["entry_ms"]
        self.assertEqual(mark, end * 1000 + 1)
        series = [{"t": bar.epoch, "o": bar.o, "h": bar.h, "l": bar.l, "c": bar.c, "v": bar.v} for bar in bars(13, last_up=False)]
        series.append({"t": end, "o": 100.0, "h": 113.0, "l": 99.75, "c": 112.5, "v": 5.0, "inner": inside})
        self.assertEqual(self.check_on(series, []), [])
        self.assertEqual(self.position()["entry_ms"], mark)
        # The target at 120 trades in the next bar.
        actions = self.check_on(series, [(end + 300, 113.0, 121.0, 112.5, 120.5)])
        self.assertEqual([(action["do"], action["price"], action["signal"]) for action in actions], [("exit", 120.0, "Target")])
        self.assertIsNone(self.position())
        self.assertEqual(book_module.load()["trades"][-1]["entry"], 110.5)

    def test_a_trade_opened_and_stopped_inside_one_bar_is_booked_both_ways(self):
        self.desk(PULLBACK, "Pullback")
        end = START + 13 * 300
        # The limit is at 98. The minute opens at 100 and falls to 95: the fill is 98 and the stop, 2 points under it, 96.
        falling = (end, 100.0, 100.25, 95.0, 95.5)
        actions = self.check([falling])
        self.assertEqual([action["do"] for action in actions], ["enter", "exit"])
        trade = book_module.load()["trades"][-1]
        self.assertEqual((trade["entry"], trade["exit"], trade["pnl"]), (98.0, 96.0, -100.0))
        self.assertIsNone(self.position())
        self.assertEqual(self.check([falling]), [])
        self.assertEqual(len(book_module.load()["trades"]), 1)

    def test_a_stop_the_price_passed_before_the_entry_does_not_close_the_trade(self):
        self.desk(PULLBACK, "Pullback")
        end = START + 13 * 300
        # The minute after the fill holds above the stop, and only the one after that breaks it.
        entry = (end, 100.0, 100.25, 97.75, 98.25)
        actions = self.check([entry])
        self.assertEqual([action["do"] for action in actions], ["enter"])
        self.assertEqual((self.position()["stop"], self.position()["take_profit"]), (96.0, 108.0))
        self.assertEqual(self.check([entry, (end + 60, 98.25, 98.5, 96.5, 97.0)]), [])
        actions = self.check([entry, (end + 60, 98.25, 98.5, 96.5, 97.0), (end + 120, 97.0, 97.25, 95.5, 95.75)])
        self.assertEqual([(action["do"], action["price"]) for action in actions], [("exit", 96.0)])

    def test_a_cancelled_order_is_not_taken(self):
        self.desk(PULLBACK, "Pullback")
        # Two bars later the script has cancelled the limit at 98, so a fall through it opens nothing.
        end = START + 15 * 300
        self.assertEqual(self.check([(end, 100.0, 100.25, 95.0, 95.5)], count=15), [])
        self.assertIsNone(self.position())
        self.assertEqual(live._slot(book_module.load(), "card-1")["waiting"], "")

    def test_a_trade_from_before_paper_took_over_is_left_alone(self):
        self.desk(PULLBACK, "Pullback")
        end = START + 13 * 300
        book = book_module.load()
        book["executing"][0]["fresh_from"] = end + 90
        book_module.save(book)
        entry = (end, 100.0, 100.25, 97.75, 98.25)
        self.assertEqual(self.check([entry, (end + 60, 98.25, 98.5, 97.0, 98.0)]), [])
        self.assertIsNone(self.position())


class ExitLabelTests(unittest.TestCase):
    @staticmethod
    def state(engine_open=None, exit_levels=None):
        return {
            "trades": [],
            "open": engine_open,
            "pending": {"exit": exit_levels, "queued": [], "waiting": []},
            "on_close": True,
            "slip": 0.25,
            "broker": None,
        }

    def test_the_exit_signal_is_the_stop_or_target_label_the_engine_lists(self):
        series = bars()
        end = series[-1].epoch + 300
        held = {"contracts": 1, "average_price": 101.25, "entry_ms": series[-1].epoch * 1000, "stop": 99.0, "take_profit": 105.0}
        engine_open = {"entry_ms": series[-1].epoch * 1000, "size": 1, "entry_signal": "PL", "entry_id": "PL", "entry_price": 101.25, "entry_fee": 0.0}
        labels = {"stop": 99.0, "limit": 105.0, "label": "XPL", "label_loss": "Stop", "label_profit": "Target"}
        rising = [(end, 101.0, 105.5, 100.75, 105.0)]
        actions = live.decide(slot(), held, self.state(engine_open, labels), series, rising, 300)
        self.assertEqual((actions[0]["do"], actions[0]["price"], actions[0]["signal"]), ("exit", 105.0, "Target"))
        falling = [(end, 101.0, 101.5, 98.5, 99.0)]
        actions = live.decide(slot(), held, self.state(engine_open, labels), series, falling, 300)
        self.assertEqual((actions[0]["price"], actions[0]["signal"]), (98.75, "Stop"))
        # An exit that names no side keeps its own label.
        plain = {"stop": 99.0, "limit": 105.0, "label": "XPL"}
        actions = live.decide(slot(), held, self.state(engine_open, plain), series, falling, 300)
        self.assertEqual(actions[0]["signal"], "XPL")


if __name__ == "__main__":
    unittest.main()

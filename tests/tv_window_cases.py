"""desktop/tv_window.py against a page that behaves like TradingView's order ticket, in a real Chrome window.

tests/test_tv_window.py runs this file on a Windows desktop of its own, so nothing appears on the owner's screen and no
window of the owner's can be found from here. The page's contract is TEST1!, which no real chart has.
"""

import ctypes
import json
import queue
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import psutil
from comtypes import COMError

from desktop.trader import PAPER, Result
from desktop.tv_account import Position
from desktop.tv_window import DELAYED, LATE_BROKER, MAY_BE_OLD, TradingView
from desktop.uia import AppWindow, Control, Unconfirmed, WindowError, windows

CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
PAGE = Path(__file__).with_name("tradingview_standin.html")
ACCOUNT = "DEMO0000000001"


class Page:
    """The page in Chrome, and a way to run JavaScript in it."""

    def __init__(self):
        self.asked: queue.Queue = queue.Queue()
        self.done: queue.Queue = queue.Queue()
        page = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self, body: bytes, kind: str) -> None:
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path != "/next":
                    self.answer(PAGE.read_bytes(), "text/html; charset=utf-8")
                    return
                try:
                    ask = page.asked.get(timeout=20)
                except queue.Empty:
                    ask = {}
                try:
                    self.answer(json.dumps(ask).encode(), "application/json")
                except ConnectionError:   # it never got there
                    page.asked.put(ask)

            def do_POST(self):
                page.done.put(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.answer(b"{}", "application/json")

            def log_message(self, *_words):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.chrome = subprocess.Popen([
            str(CHROME), f"--app=http://127.0.0.1:{self.server.server_address[1]}/", f"--user-data-dir={self.folder.name}", "--no-first-run",
            "--no-default-browser-check", "--disable-sync", "--window-size=700,900", "--disable-extensions",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.count = 0

    def run(self, code: str, wait: bool = True):
        self.count += 1
        self.asked.put({"id": self.count, "code": code})
        if not wait:
            return None
        while True:
            answer = self.done.get(timeout=20)
            if answer["id"] == self.count:
                if isinstance(answer["result"], dict) and "failed" in answer["result"]:
                    raise AssertionError(answer["result"]["failed"])
                return answer["result"]

    def stop(self):
        mine = psutil.Process(self.chrome.pid)
        for process in [*mine.children(recursive=True), mine]:
            try:
                process.kill()
            except psutil.NoSuchProcess:
                pass
        self.chrome.wait(5)
        self.server.shutdown()
        self.folder.cleanup()


class Case(unittest.TestCase):
    broker, account = "Tradovate", ACCOUNT

    @classmethod
    def setUpClass(cls):
        cls.page = Page()
        cls.addClassCleanup(cls.page.stop)
        cls.page.run(f"reset({{broker: '{cls.broker}', account: '{cls.account}'}})")
        cls.view = TradingView(program="chrome.exe")
        cls.view.follow("TEST1!", cls.account)
        # Chrome builds what Windows reads only after the first look.
        end = time.time() + 15
        while time.time() < end and any(not row["ok"] for row in cls.view.checks()):
            time.sleep(0.1)

    def setUp(self):
        self.set("{}")
        self.view.follow("TEST1!", self.account)
        self.view.on = False
        self.view._last._agreed.extend([True] * 6)   # the broker's own prices have been compared with the title
        self.wait(lambda: self.view.price() == 20000.25)

    def set(self, changes: str) -> None:
        """Start the page anew, with these changes."""
        self.page.run(f"reset({{broker: '{self.broker}', account: '{self.account}', ...{changes}}})")

    def seen(self) -> dict:
        return self.page.run("seen()")

    def enter(self, side, qty, stop, limit, still=lambda _price: "") -> Result:
        return self.view.enter(side, qty, stop, limit, still)

    def held(self) -> int | None:
        """The position the program reads off the page, or None when it says why it cannot."""
        try:
            return self.view.holding().qty
        except WindowError:
            return None

    def failing(self) -> dict:
        return {row["key"]: row["text"] for row in self.view.checks() if not row["ok"]}

    def told(self, key: str, words: str) -> None:
        """The owner is told so within two looks. The first can still show the page as it was."""
        said = [self.failing().get(key, ""), self.failing().get(key, "")]
        self.assertTrue(any(words in text for text in said), said)

    def wait(self, test, seconds=3.0):
        end = time.time() + seconds
        while time.time() < end:
            if test():
                return
            time.sleep(0.02)
        self.fail(f"not in {seconds} s: {self.seen()}")


class TicketTests(Case):
    def test_an_order_carries_its_stop_and_its_target(self):
        self.assertEqual(self.failing(), {})
        self.assertEqual(self.view.price(), 20000.25)
        self.assertEqual(self.enter(1, 2, 19970.25, 20090.0), ("pressed", ""))
        self.wait(lambda: self.seen()["orders"])
        self.assertEqual(self.seen()["orders"], [{"side": "buy", "qty": 2, "type": "Market", "stop": 19970.25, "limit": 20090}])
        self.assertEqual(self.seen()["strays"], [])

    def test_a_short_without_a_target(self):
        self.assertEqual(self.enter(-1, 1, 20030.0, None).kind, "pressed")
        self.wait(lambda: self.seen()["orders"])
        self.assertEqual(self.seen()["orders"], [{"side": "sell", "qty": 1, "type": "Market", "stop": 20030, "limit": None}])

    def test_the_next_order_sets_everything_again(self):
        """After an order the ticket rests and both exits are off. The program must never send from there."""
        self.enter(1, 1, 19970.0, 20090.0)
        self.wait(lambda: self.seen()["position"] == 1)
        self.page.run("quote(19970, 19970.25); quote(20000, 20000.25)")   # its stop ends it
        self.assertEqual(self.enter(-1, 3, 20040.0, 19900.5).kind, "pressed")
        self.wait(lambda: len(self.seen()["orders"]) == 2)
        self.assertEqual(self.seen()["orders"][1], {"side": "sell", "qty": 3, "type": "Market", "stop": 20040, "limit": 19900.5})

    def test_nothing_is_added_to_a_position(self):
        self.set("{model: {position: 1}}")
        self.wait(lambda: self.held() == 1)
        result = self.enter(1, 1, 19970.0, 20090.0)
        self.assertEqual((result.kind, "+1 TEST on the account already" in result.why, self.seen()["orders"]), ("failed", True, []))

    def test_what_the_account_holds_is_looked_up_when_another_tab_shows(self):
        """Not known is not flat."""
        for state in ("{model: {position: 1, tab: 'orders'}}", "{model: {position: 1}, loading: 700}"):
            with self.subTest(state=state):
                self.set(state)
                result = self.enter(1, 1, 19970.0, 20090.0)
                self.assertEqual((result.kind, "+1 TEST on the account already" in result.why, self.seen()["orders"]), ("failed", True, []), result)
        self.set("{model: {tab: 'orders'}}")
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0), ("pressed", ""))

    def test_the_price_just_before_the_press_decides(self):
        """Setting the ticket takes seconds, and the market goes on."""
        asked = []
        self.page.run("setTimeout(() => quote(20009.75, 20010), 0)")
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0, lambda price: asked.append(price) or "It ran away."), ("passed", "It ran away."))
        self.assertEqual((asked, self.seen()["orders"]), ([20010.0], []))

    def test_a_ticket_set_ahead_needs_only_the_press(self):
        self.assertTrue(self.view.prepare(1, 2, 19970.0, 20090.0))
        self.assertEqual({key: self.seen()[key] for key in ("side", "qty", "tp", "sl", "orders")}, {"side": "buy", "qty": "2", "tp": 20090, "sl": 19970, "orders": []})
        self.page.run("quote(20008.5, 20008.75)")
        self.wait(lambda: self.view.price() == 20008.75)
        with patch.object(AppWindow, "put") as typed, patch.object(AppWindow, "act", autospec=True, side_effect=AppWindow.act) as pressed:
            self.assertEqual(self.enter(1, 2, 19970.0, 20090.0), ("pressed", ""))
        self.assertEqual(([call.args[1].name for call in pressed.call_args_list], typed.call_count), (["Buy 2 TESTH7 MARKET"], 0))
        self.wait(lambda: self.seen()["orders"])
        self.assertEqual(self.seen()["orders"][0]["stop"], 19970)

    def test_a_stop_the_market_has_not_reached_yet_can_be_set_ahead(self):
        """A buy stop at 20,030 with its stop at 20,010: too high for the market now, right once the price is there."""
        self.assertTrue(self.view.prepare(1, 1, 20010.0, 20090.0))
        refused = self.enter(1, 1, 20010.0, 20090.0)
        self.assertEqual(refused.kind, "failed")
        self.assertIn("Stop loss order must be below entry price.", refused.why)
        self.page.run("quote(20030, 20030.25)")
        self.wait(lambda: self.view.price() == 20030.25)
        self.assertEqual(self.enter(1, 1, 20010.0, 20090.0).kind, "pressed")
        self.wait(lambda: self.seen()["orders"])
        self.assertEqual(self.seen()["orders"], [{"side": "buy", "qty": 1, "type": "Market", "stop": 20010, "limit": 20090}])

    def test_turning_the_ticket_around_does_not_leave_moved_prices(self):
        self.view.prepare(1, 1, 19970.0, 20090.0)
        self.assertTrue(self.view.prepare(-1, 1, 20040.0, 19900.0))
        self.assertEqual({key: self.seen()[key] for key in ("side", "tp", "sl")}, {"side": "sell", "tp": 19900, "sl": 20040})


class SendTests(Case):
    def test_a_ticket_left_in_another_state_is_set_right(self):
        for state in ("model.type = 'Limit'", "model.expanded = false", "model.qty = '7'", "model.status = 'wait'", "model.sl.on = model.tp.on = true"):
            with self.subTest(state=state):
                self.set("{}")
                self.page.run(f"{state}; draw()")
                self.assertEqual(self.enter(-1, 1, 20030.0, None).kind, "pressed")
                self.wait(lambda: self.seen()["orders"])
                self.assertEqual(self.seen()["orders"], [{"side": "sell", "qty": 1, "type": "Market", "stop": 20030, "limit": None}])

    def test_an_order_tradingview_shows_once_more_is_confirmed(self):
        self.set("{preview: true}")
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0).kind, "pressed")
        self.wait(lambda: self.seen()["orders"])
        self.assertEqual(len(self.seen()["orders"]), 1)

    def test_a_slow_answer_is_not_pressed_twice(self):
        self.set("{delay: 3500}")
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0).kind, "pressed")
        self.wait(lambda: self.seen()["orders"], 5)
        self.assertEqual(len(self.seen()["orders"]), 1)

    def test_a_refused_order_is_left_alone(self):
        """The ticket rests afterwards as after an order that was taken. The list of orders has the reason."""
        self.set("{refuse: 'Not enough funds.'}")
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0), ("unsure", "TradingView did not say that it took the order. Order rejected: Not enough funds."))
        self.assertEqual((self.seen()["orders"], self.seen()["status"]), ([], "wait"))
        self.view.on = True
        self.assertEqual([(order.status, order.side, order.kind, order.reason) for order in self.view.orders()], [("rejected", 1, "Market", "Not enough funds.")])

    def test_a_notice_from_before_the_press_is_not_given_as_the_reason(self):
        self.set("{refuse: 'Off trading session.', model: {notice: 'Not enough funds.'}}")
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0).why, "TradingView did not say that it took the order. Order rejected: Off trading session.")
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0).why, "TradingView did not say that it took the order.")

    def test_only_a_press_on_the_last_button_can_have_been_an_order(self):
        with patch.object(AppWindow, "act", side_effect=Unconfirmed("Pressing Sell ended with error 1.")):
            self.assertEqual(self.enter(-1, 1, 20030.0, None), ("failed", "Pressing Sell ended with error 1."))
            self.assertTrue(self.seen()["orders"] == [] and self.seen()["side"] == "buy")
        self.wait(lambda: self.view.prepare(-1, 1, 20030.0, None))   # two seconds later it is tried again
        with patch.object(AppWindow, "act", side_effect=Unconfirmed("Pressing Sell 1 TEST MARKET ended with error 1.")):
            self.assertEqual(self.enter(-1, 1, 20030.0, None).kind, "unsure")

    def test_a_brokers_own_late_prices_are_said_and_block_nothing(self):
        self.set("{delayed: true}")
        self.told("ticket", LATE_BROKER)
        self.assertEqual([row["blocks"] for row in self.view.checks() if not row["ok"]], [False])
        self.assertTrue(self.view.prepare(1, 1, 19970.0, 20090.0))
        self.page.run("options.chart = 20000.5; draw()")   # the title goes on, so its price is right
        self.wait(lambda: self.view.price() == 20000.5)
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0), ("pressed", ""))
        # The chart is at 20,000 and the ticket still at 19,900: TradingView takes the right stop for a wrong one.
        self.set("{delayed: true, chart: 20000.25, model: {bid: 19900, ask: 19900.25}}")
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0), ("failed", f"Its button is switched off. Stop loss order must be below entry price. {LATE_BROKER}"))

    def test_nothing_is_sent_while_the_contract_changes(self):
        """The chart can show the next contract already, and the order still goes to the old one."""
        self.set("{informer: 'We are in the process of switching the contract. For this reason, the next contract may be displayed on the continuous chart, but TESTH2027 will be used for order placement.'}")
        self.told("ticket", "changing to the next contract")
        self.assertEqual((self.enter(1, 1, 19970.0, 20090.0).kind, self.seen()["orders"]), ("failed", []))

    def test_a_page_that_hangs_gets_no_press(self):
        self.assertTrue(self.view.prepare(1, 1, 19970.0, 20090.0))
        self.page.run("busy(2500)", wait=False)
        time.sleep(0.2)
        result = self.enter(1, 1, 19970.0, 20090.0)
        self.assertEqual(result, ("failed", "TradingView is open but does not answer."))
        self.page.done.get(timeout=5)
        time.sleep(0.5)
        self.assertEqual(self.seen()["orders"], [])

    def test_looking_only_changes_nothing(self):
        before = self.seen()
        watcher = TradingView(presses=False, program="chrome.exe")
        watcher.follow("TEST1!", ACCOUNT)
        self.assertFalse(watcher.prepare(-1, 5, 20030.0, None))
        self.assertEqual((watcher.enter(-1, 5, 20030.0, None, str).kind, watcher.close(1, 1).kind), ("refused", "failed"))
        self.assertIn("watch", {row["key"] for row in watcher.checks() if not row["ok"]})
        self.assertEqual(self.seen(), before)


class RefusalTests(Case):
    def test_what_is_wrong_is_said_and_nothing_is_sent(self):
        cases = {
            "{exits: false}": ("ticket", "no Exits for a market order"),
            "{unit: 'ticks'}": ("ticket", "click “Stop loss ticks” and choose Price"),
            "{quantity: '% balance'}": ("ticket", "click “% balance” above the quantity and choose Units"),
            "{contest: true}": ("account", "an account of a competition"),
            "{account: 'DEMO0000000002'}": ("account", "TradingView is on the account DEMO0000000002. Choose DEMO0000000001"),
            "{signed_in: false}": ("account", "TradingView is not connected to a broker."),
            "{broker: 'Paper Trading'}": ("account", "TradingView is on its Paper Trading account. Sign in to DEMO0000000001 there"),
        }
        for state, (key, words) in cases.items():
            with self.subTest(state=state):
                self.set(state)
                self.told(key, words)

    def test_a_ticket_that_cannot_be_set_sends_nothing(self):
        for state, words in {
            "{exits: false}": "no Exits", "{unit: 'ticks'}": "choose Price", "{code: 'NQH7'}": "not Buy 1 TEST MARKET", "{quantity: 'USD'}": "choose Units",
            "{contest: true}": "competition", "{exit_levels: true}": "has exit levels",
            "{account: 'DEMO0000000002'}": "is on the account DEMO0000000002", "{broker: 'Paper Trading'}": "is on its Paper Trading account", "{signed_in: false}": "not connected",
            "{connected: false}": "not connected",
        }.items():
            with self.subTest(state=state):
                self.set(state)
                result = self.enter(1, 1, 19970.0, 20090.0)
                self.assertEqual((result.kind, self.seen()["orders"]), ("failed", []))
                self.assertIn(words, result.why)

    def test_a_ticket_that_cannot_be_set_is_told_after_three_tries_and_no_longer_than_it_is_true(self):
        self.view.on = True
        self.set("{code: 'NQH7'}")
        for failures in range(1, 4):
            self.assertEqual("ticket" in self.failing(), False)
            self.wait(lambda: not self.view.prepare(1, 1, 19970.0, 20090.0) and self.view._misses == failures, 4)
        self.assertRegex(self.failing()["ticket"], "could not be set.*not Buy 1 TEST MARKET")
        self.page.run("options.code = 'TESTH7'; draw()")
        self.wait(lambda: not self.failing(), 4)
        self.assertTrue(self.view.prepare(1, 1, 19970.0, 20090.0))

    def test_another_chart_in_front_gives_no_price_and_no_press(self):
        self.page.run("document.title = 'GC1! ▲ 3,669.9 +1.42% / STAND-IN'")
        self.wait(lambda: self.view.price() is None)
        self.assertIn("Show the TEST1! chart", self.failing()["window"])
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0).kind, "failed")


class PriceTests(Case):
    """TradingView can leave the price standing still in the window's title while the chart goes on."""

    def setUp(self):
        short = patch("desktop.tv_window.STANDS", 0.3)
        short.start()
        self.addCleanup(short.stop)
        super().setUp()

    def stays(self, price: float, seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            self.assertEqual(self.view.price(), price)
            time.sleep(0.02)

    def test_a_brokers_own_prices_count_after_they_have_agreed_with_a_moving_title(self):
        self.set("{chart: 20000.25}")
        self.view.follow("TEST1!", self.account)
        self.stays(20000.25, 0.7)
        self.page.run("quote(20019.75, 20020.25)")
        self.stays(20000.25, 1.5)
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0), ("passed", MAY_BE_OLD))
        for step in range(8):
            self.page.run(f"options.chart = {20001 + step}; quote({20000.75 + step}, {20001 + step})")
            self.wait(lambda step=step: self.view.price() == 20001 + step)
            time.sleep(0.35)
        self.stays(20008, 0.7)
        self.page.run("quote(20019.75, 20020.25)")
        self.wait(lambda: self.view.price() == 20019.75)
        self.page.run("document.title = 'GC1! ▲ 3,669.9 +1.42% / STAND-IN'")   # a look at another tab, and back
        self.wait(lambda: self.view.price() is None)
        self.page.run("draw()")
        self.wait(lambda: self.view.price() is not None)
        self.stays(20019.75, 0.7)
        self.moves_again()

    def moves_again(self) -> None:
        """The title that stood goes on, close to the buttons."""
        for chart in (20018.75, 20019, 20019.25):
            self.assertNotEqual(self.view.price(), chart)
            self.page.run(f"options.chart = {chart}; draw()", wait=False)
            self.wait(lambda chart=chart: self.view.price() and self.view._last._title == chart)
        self.assertEqual(self.view.price(), 20019.25)

    def test_the_agreement_ends_when_the_broker_is_away(self):
        for state in ("signed_in: false", "broker: 'Paper Trading'"):
            with self.subTest(state=state):
                self.view.follow("TEST1!", self.account)
                self.view._last._agreed.extend([True] * 6)
                self.set("{chart: 20000.25}")
                self.view.checks()
                self.assertTrue(self.view._last.buttons_count)
                self.set(f"{{chart: 20000.25, {state}}}")
                self.wait(lambda: self.view.checks() and not self.view._last.buttons_count)

    def test_two_charts_in_the_window_are_told(self):
        self.set("{chart: 20000.25}")
        self.assertNotIn("buttons", [row["key"] for row in self.view.checks()])
        self.page.run("second = document.getElementById('chart-buttons').cloneNode(true); second.innerHTML = second.innerHTML.replaceAll('price-1', 'price-7').replaceAll('price-3', 'price-9'); document.body.append(second)")
        self.addCleanup(self.page.run, "second.remove()")
        self.view.follow("TEST1!", self.account)
        self.wait(lambda: any("more than one chart" in row["text"] and not row["blocks"] for row in self.view.checks()))
        self.stays(20000.25, 0.7)

    def test_new_buttons_are_found_when_the_page_draws_them_anew(self):
        self.view._last.same = True
        self.set("{chart: 20000.25}")
        self.wait(lambda: self.view.price() == 20000.25 and self.view._last._first)
        self.page.run("quote(20019.75, 20020.25)")
        self.wait(lambda: self.view.price() == 20019.75)
        self.page.run("document.getElementById('chart-buttons').innerHTML = document.getElementById('chart-buttons').innerHTML; quote(20029.75, 20030)")
        self.wait(lambda: self.view.price() == 20029.75)

    def test_what_is_wrong_with_the_buttons_leaves_the_title_as_it_is(self):
        for state, words in {"buttons: false": "are not showing", "delayed: true": "own prices late"}.items():
            with self.subTest(state=state):
                self.view.follow("TEST1!", self.account)
                self.view._last.same = True
                self.set(f"{{chart: 20000.25, {state}, model: {{bid: 19900, ask: 19900.25}}}}")
                self.wait(lambda: any(words in row["text"] and not row["blocks"] for row in self.view.checks()))
                self.wait(lambda: self.view.price() == 20000.25)
                self.stays(20000.25, 0.7)
                self.page.run("quote(19890, 19890.25)")
                self.stays(20000.25, 1.5)
                self.assertEqual(self.enter(1, 1, 19870.0, 20090.0), ("passed", MAY_BE_OLD))
                self.page.run("options.chart = 20000.5; draw()")
                self.wait(lambda: self.view.price() == 20000.5)
                self.assertEqual(self.enter(1, 1, 19870.0, 20090.0).kind, "pressed")


class PanelTests(Case):
    """The owner has closed a panel, or another one covers it."""

    def test_the_ticket_is_opened_once_the_switch_is_on(self):
        for state in ("{open: false}", "{page: 'DOM'}", "{open: false, page: 'DOM'}"):
            with self.subTest(state=state):
                self.view.on = False
                self.set(state)
                self.wait(lambda: "The program opens it once this is on" in " ".join(row["text"] for row in self.view.checks()))
                self.assertEqual(self.failing(), {})   # it does not keep the switch from being turned on
                self.assertEqual(self.page.run("[options.open, options.page]"), [not state.startswith("{open"), "DOM" if "DOM" in state else "Order"])
                self.view.on = True
                self.assertEqual({row["text"] for row in self.view.checks() if row["key"] == "ticket"}, {"The order ticket is open and can be set."})
                self.assertEqual(self.enter(1, 1, 19970.0, 20090.0).kind, "pressed")
                self.wait(lambda: self.seen()["orders"])
                self.assertEqual((len(self.seen()["orders"]), self.seen()["strays"]), (1, []))

    def test_the_account_panel_is_brought_back(self):
        self.set("{below: 'report', model: {position: 1}}")
        self.wait(lambda: "The Tradovate panel at the bottom of the chart is not showing. The program opens" in " ".join(row["text"] for row in self.view.checks()))
        self.assertIsNone(self.held())
        self.view.on = True
        self.assertEqual(self.failing(), {})
        self.assertEqual(self.held(), 1)
        self.assertEqual(self.view.seen, {"broker": "Tradovate", "name": ACCOUNT, "position": 1})

    def test_a_close_opens_it_even_when_the_switch_is_off(self):
        self.set("{below: 'report', model: {position: 1}}")
        self.assertEqual(self.view.close(1, 1).kind, "pressed")
        self.wait(lambda: self.seen()["position"] == 0)

    def test_an_order_opens_what_it_needs(self):
        self.set("{below: 'report', open: false}")
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0).kind, "pressed")
        self.wait(lambda: self.seen()["orders"])

    def test_a_list_of_brokers_is_not_an_account(self):
        """Without a broker the first button there reads Paper Trading."""
        self.set("{signed_in: false}")
        self.view.follow("TEST1!", PAPER)
        self.told("account", "TradingView is not connected to a broker.")
        self.assertIsNone(self.view.seen)


class ListTests(Case):
    """What became of an order is read from the lists of the account panel. A broker's finished orders stay under Orders."""

    BOOK = [("Market", 1, "filled", 20000.25, None), ("Stop", -1, "working", None, 19970.0), ("Limit", -1, "working", None, None)]

    def rows(self):
        return [(order.kind, order.side, order.status, order.price, order.stop) for order in self.view.orders()]

    def test_a_trade_from_its_entry_to_its_stop(self):
        self.view.on = True
        self.assertEqual((self.view.holding(), self.view.orders()), (Position(), []))
        self.assertEqual(self.enter(1, 2, 19970.0, 20090.0), ("pressed", ""))
        self.wait(self.held)
        held = self.view.holding()
        self.assertEqual((held.qty, held.price, held.stop, bool(held.close)), (2, 20000.25, 19970.0, True))
        self.assertEqual(self.rows(), self.BOOK)
        self.assertEqual({order.qty for order in self.view.orders()}, {2})
        self.page.run("quote(19969.5, 19969.75)")
        self.wait(lambda: self.held() == 0)
        self.assertEqual(self.rows(), [self.BOOK[0], ("Stop", -1, "filled", 19969.5, 19970.0), ("Limit", -1, "cancelled", None, None)])
        self.assertEqual((self.held(), self.seen()["strays"]), (0, []))   # the positions show again, and nothing else was pressed

    def test_a_table_out_of_view_is_not_an_account_without_a_position(self):
        """TradingView stops drawing a table that the owner has dragged out of view, and leaves there what it said last."""
        self.set("{height: 60}")
        self.wait(lambda: not self.failing())
        self.assertIsNone(self.view.seen["position"])
        with self.assertRaisesRegex(WindowError, "Drag its upper edge higher"):
            self.view.holding()
        self.page.run("model.position = 1; draw()")
        with self.assertRaisesRegex(WindowError, "Drag its upper edge higher"):
            self.view.holding()
        self.page.run("options.height = 300; draw()")
        self.wait(lambda: self.held() == 1)

    def test_the_lines_of_the_last_visit_are_not_taken_for_the_newest(self):
        """A page that has much to do shows a list as it was when its tab was last chosen, for a moment."""
        self.set("{lag: 150, model: {position: 1}}")
        self.view.on = True
        self.assertEqual(self.rows(), self.BOOK)
        self.page.run("quote(19969.5, 19969.75)")
        self.wait(lambda: self.held() == 0)
        self.assertEqual([row[2] for row in self.rows()], ["filled", "filled", "cancelled"])

    def test_a_table_that_takes_a_moment_is_waited_for(self):
        self.set("{loading: 400, model: {position: 1}}")
        self.view.on = True
        self.assertEqual(self.rows(), self.BOOK)
        self.wait(lambda: self.held() == 1)

    def test_one_level_and_a_column_that_is_off_hide_the_stop_and_the_list_has_it(self):
        for state in ("{one_level: true, model: {position: 1}}", "{hidden: ['stopLoss'], model: {position: 1}}"):
            with self.subTest(state=state):
                self.set(state)
                self.view.on = True
                self.wait(lambda: self.held() == 1)
                self.assertIsNone(self.view.holding().stop)
                self.assertEqual(self.rows(), self.BOOK)

    def test_a_list_that_leaves_something_out_is_said(self):
        for state, words in {"{filter: 'Working', model: {position: 1}}": "Click that tab, choose All", "{hidden: ['id'], model: {position: 1}}": "leaves something out", "{tabs: 1, model: {position: 1}}": "Make the TradingView window wider"}.items():
            with self.subTest(state=state):
                self.set(state)
                self.view.on = True
                with self.assertRaisesRegex(WindowError, words):
                    self.view.orders()
                self.wait(lambda: self.held() == 1)   # the positions show again

    def test_a_part_that_is_replaced_in_the_middle_of_a_look_is_no_error_of_the_program(self):
        """TradingView builds its panel anew when its connection to the broker changes."""
        self.wait(lambda: self.held() == 0)
        with patch.object(Control, "read", side_effect=COMError(-2147220991, "gone", None)):
            self.assertRegex(self.failing()["account"], "its window is gone")
            with self.assertRaises(WindowError):
                self.view.holding()
        self.assertEqual(self.held(), 0)

    def test_nothing_is_pressed_while_it_is_off(self):
        self.set("{model: {position: 1}}")
        self.assertEqual(self.held(), 1)
        with self.assertRaisesRegex(WindowError, "is not showing"):
            self.view.orders()
        self.assertEqual(self.held(), 1)


class PaperTests(Case):
    """TradingView's own paper account."""

    broker = account = PAPER

    def test_the_first_trade_of_a_new_account(self):
        self.set("{fresh: true}")
        self.assertEqual(self.failing(), {})
        self.view.on = True
        self.assertEqual((self.view.holding(), self.view.orders(), self.view.close(1, 1)), (Position(), [], ("flat", "")))
        self.assertEqual(self.enter(-1, 1, 20030.0, 19910.0), ("pressed", ""))
        self.wait(lambda: self.held() == -1)
        self.assertEqual((self.view.holding().stop, self.seen()["strays"]), (20030.0, []))

    def test_a_trade_and_what_its_lists_say(self):
        """The order history has the same orders once more."""
        self.set("{loading: 200}")
        self.view.on = True
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0), ("pressed", ""))
        self.wait(lambda: self.held() == 1)
        self.assertEqual(self.view.close(1, 1), ("pressed", ""))
        self.wait(lambda: self.held() == 0)
        self.assertEqual([(order.kind, order.side, order.status, order.filled) for order in self.view.orders()], [("Market", 1, "filled", 1), ("Stop", -1, "cancelled", 0), ("Limit", -1, "cancelled", 0), ("Market", -1, "filled", 1)])
        self.assertEqual((self.held(), self.seen()["strays"], self.view.seen["position"]), (0, [], 0))

    def test_the_charts_own_buttons_say_the_price_while_the_title_stands_still(self):
        self.set("{chart: 20000.25}")
        self.view.follow("TEST1!", self.account)
        asked = []
        with patch("desktop.tv_window.STANDS", 0.3):
            self.wait(lambda: self.view.price() == 20000.25 and self.view._last._first)
            self.page.run("quote(20019.75, 20020.25)")
            self.wait(lambda: self.view.price() == 20019.75)
            self.page.run("quote(19990, 19990.25)")
            self.wait(lambda: self.view.price() == 19990.25)
            self.assertEqual(self.enter(1, 1, 19970.0, 20090.0, still=lambda price: asked.append(price) or "").kind, "pressed")
            self.assertEqual(asked, [19990.25])

    def test_a_title_that_has_just_stopped_lets_no_trade_through(self):
        self.set("{chart: 20000.25, model: {bid: 20030, ask: 20030.25}}")
        self.wait(lambda: self.view.price() == 20000.25)
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0, still=lambda price: "Too far." if price < 20010 else ""), ("passed", "Too far."))
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0), ("passed", MAY_BE_OLD))
        self.assertEqual(self.seen()["orders"], [])
        self.page.run("options.chart = 20000.5; draw()")   # it moves, so it is the buttons that are old
        self.wait(lambda: self.view.price() == 20000.5)
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0), ("pressed", ""))

    def test_a_price_from_before_the_window_hung_is_not_used(self):
        self.assertTrue(self.view.prepare(1, 1, 19970.0, 20090.0))
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0, still=lambda price: time.sleep(0.4) or ""), ("failed", "The window did not answer in time."))
        self.assertEqual(self.seen()["orders"], [])

    def test_nothing_is_sent_on_delayed_prices(self):
        """The sign above the ticket keeps an order away. Should it be missing, TradingView still asks, and the answer is
        Cancel."""
        self.set("{delayed: true}")
        self.assertEqual((self.failing(), self.enter(1, 1, 19970.0, 20090.0)), ({"ticket": DELAYED}, ("failed", DELAYED)))
        self.page.run("options.hide_sign = true; draw()")
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0), ("refused", DELAYED))
        self.wait(lambda: not self.seen()["question"])
        self.assertEqual((self.seen()["orders"], self.seen()["book"], self.seen()["position"]), ([], [], 0))

    def test_a_question_that_comes_late_is_answered_at_the_next_look_at_the_ticket(self):
        """Its Send would let the old order go, with the old stop."""
        self.set("{delayed: true, hide_sign: true, question_after: 3300}")
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0).kind, "pressed")
        self.wait(lambda: self.seen()["question"])
        self.assertFalse(self.view.prepare(1, 1, 19980.0, 20090.0))
        self.wait(lambda: not self.seen()["question"])
        self.assertEqual((self.seen()["orders"], self.seen()["position"]), ([], 0))

    def test_while_tradingview_works_on_the_account_it_says_so(self):
        self.set("{maintenance: true}")
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0), ("unsure", "TradingView did not say that it took the order. TradingView says: Paper Trading maintenance."))
        self.set("{maintenance: true, model: {position: 1}}")
        self.wait(lambda: self.held() == 1)
        self.assertEqual(self.view.close(1, 1), ("refused", "TradingView says: Paper Trading maintenance."))


class CloseTests(Case):
    def test_a_position_is_read_and_closed(self):
        for state, held in {"{model: {position: 2}}": 2, "{model: {position: -3}}": -3, "{model: {position: -3}, netted: true}": -3, "{model: {position: 1}, asks: false}": 1}.items():
            with self.subTest(state=state):
                self.set(state)
                self.wait(lambda: self.held() == held)
                self.assertEqual(self.view.close(1 if held > 0 else -1, abs(held)), ("pressed", ""))
                self.wait(lambda: self.seen()["position"] == 0)
                self.assertEqual((self.seen()["question"], self.seen()["orders"], self.seen()["strays"]), (False, [], []))

    def test_a_question_that_comes_late_is_answered_at_the_next_try(self):
        self.set("{model: {position: 1}, ask_after: 3400}")
        self.wait(lambda: self.held() == 1)
        self.assertEqual(self.view.close(1, 1), ("unsure", "Close was pressed and TradingView still shows the position."))
        self.wait(lambda: self.seen()["question"])
        self.assertEqual(self.view.close(1, 1), ("pressed", ""))
        self.wait(lambda: self.seen()["position"] == 0)

    def test_a_question_about_this_position_is_answered_whoever_asked(self):
        """The owner did, or this program before it was started again. The trade has to go either way."""
        self.set("{model: {position: 1}}")
        self.wait(lambda: self.held() == 1)
        self.page.run("close_position()")
        self.assertEqual(self.view.close(1, 1), ("pressed", ""))
        self.wait(lambda: self.seen()["position"] == 0)

    def test_a_question_about_another_position_is_left_to_the_owner(self):
        for asked in (False, True):   # whether this program's own last question is still open, as far as it knows
            with self.subTest(asked=asked):
                self.set("{model: {position: 1}, asks_about: 'ESH2027'}")
                self.wait(lambda: self.held() == 1)
                self.view._asked = asked
                self.page.run("close_position()")
                self.assertEqual(self.view.close(1, 1), ("failed", "TradingView is already asking about closing another position."))
                self.assertEqual((self.seen()["position"], self.seen()["question"]), (1, True))

    def test_the_question_is_answered_again_when_its_button_was_just_redrawn(self):
        self.set("{model: {position: 1}}")
        self.wait(lambda: self.held() == 1)
        act, missed = AppWindow.act, []

        def redrawn(window, control, *how):
            if control.name == "Confirm" and not missed:
                missed.append(control)
                raise WindowError("Confirm was replaced before it could be pressed.")
            act(window, control, *how)

        with patch.object(AppWindow, "act", redrawn):
            self.assertEqual(self.view.close(1, 1), ("pressed", ""))
        self.assertEqual(len(missed), 1)
        self.wait(lambda: self.seen()["position"] == 0)

    def test_a_trade_is_closed_in_a_panel_that_was_dragged_low(self):
        """Its table is out of view and old by then. The number behind the tab goes on counting, so it tells whether the
        position is still there."""
        self.set("{model: {position: 1}}")
        self.wait(lambda: self.held() == 1)
        self.page.run("options.height = 60; draw()")
        self.wait(lambda: self.held() is None)
        self.assertEqual(self.view.close(1, 1).kind, "pressed")
        self.wait(lambda: self.seen()["position"] == 0)
        self.wait(lambda: self.view.close(1, 1).kind == "flat")
        self.assertIsNone(self.held())   # the program goes on saying that it cannot see the table

    def test_a_stop_that_fills_during_a_close_is_no_failed_close(self):
        for after in range(0, 420, 35):
            with self.subTest(after=after):
                self.set("{model: {position: 1}}")
                self.wait(lambda: self.held() == 1)
                self.page.run(f"later({after}, () => quote(19969, 19969.25)); 1")
                self.assertIn(self.view.close(1, 1).kind, ("pressed", "flat"))
                self.wait(lambda: self.seen()["position"] == 0)
                self.assertFalse(self.seen()["question"])

    def test_a_close_that_fills_after_the_stop_is_seen_at_once(self):
        """The broker had it already. Now the account holds the other side, and nothing protects it."""
        self.set("{model: {position: 1}, opposite: true, delay: 900}")
        self.wait(lambda: self.held() == 1)
        self.page.run("later(700, () => quote(19969, 19969.25)); 1")
        self.assertEqual(self.view.close(1, 1), ("pressed", ""))
        self.assertEqual(self.held(), -1)

    def test_a_close_waits_for_a_table_that_loads_slowly(self):
        self.set("{model: {position: 1, tab: 'orders'}, loading: 2800}")
        self.assertEqual(self.view.close(1, 1), ("pressed", ""))
        self.assertEqual(self.seen()["position"], 0)

    def test_flat_is_flat(self):
        self.wait(lambda: self.held() == 0)
        self.assertEqual(self.view.close(1, 1), ("flat", ""))

    def test_a_close_that_is_refused_says_why_at_once(self):
        self.set("{model: {position: 1}, refuse_close: 'Off trading session.', delay: 300}")
        self.wait(lambda: self.held() == 1)
        self.assertEqual(self.view.close(1, 1), ("refused", "Failed to close position: Off trading session."))
        self.assertEqual(self.view.close(1, 1), ("pressed", ""))   # the same notice still stands there, and says nothing new

    def test_what_the_window_showed_is_written_down(self):
        self.set("{model: {position: 1}}")
        self.wait(lambda: self.held() == 1)
        with tempfile.TemporaryDirectory() as folder:
            self.view.home = Path(folder)
            self.view.keep("Closed by hand")
            written = (Path(folder) / "account_trader_screens.txt").read_text(encoding="utf-8")
        for words in ("Closed by hand", "TEST1! ", "--- positions", "Protect Position", "--- panel", "Buy 1 TESTH7 MARKET"):
            self.assertIn(words, written)

    def test_only_what_the_program_holds_is_closed(self):
        for held, side, qty in ((2, -1, 2), (3, 1, 2)):
            with self.subTest(held=held, side=side):
                self.set(f"{{model: {{position: {held}}}}}")
                self.wait(lambda: self.held() == held)
                self.assertEqual(self.view.close(side, qty).kind, "failed")
                time.sleep(0.2)
                self.assertEqual((self.seen()["position"], self.seen()["question"]), (held, False))

    def test_an_empty_table_without_a_connection_is_not_flat(self):
        self.set("{connected: false}")
        self.wait(lambda: self.held() is None)
        self.assertIn("not connected", self.view.close(1, 1).why)

    def test_another_account_is_neither_flat_nor_touched(self):
        self.set("{account: 'DEMO0000000002'}")
        self.wait(lambda: self.held() is None)
        self.set("{account: 'DEMO0000000002', model: {position: 1}}")
        self.wait(lambda: "is on the account DEMO0000000002" in self.failing().get("account", ""))
        self.assertIsNone(self.held())
        self.assertIn("is on the account DEMO0000000002", self.view.close(1, 1).why)
        self.assertEqual((self.seen()["position"], self.seen()["question"]), (1, False))

    def test_another_tab_and_a_minimised_window_do_not_stop_a_close(self):
        self.set("{model: {position: 1, tab: 'orders'}}")
        self.wait(lambda: self.held() is None)
        window = windows("chrome.exe", lambda title: title.startswith("TEST1! "))[0]
        ctypes.windll.user32.ShowWindow(window.handle, 6)
        time.sleep(0.5)
        self.assertIn("minimised", self.failing()["window"])
        self.assertEqual(self.enter(1, 1, 19970.0, 20090.0).kind, "failed")
        self.assertEqual(self.view.close(1, 1).kind, "pressed")
        self.wait(lambda: self.seen()["position"] == 0)


class PaperSafetyTests(Case):
    broker = account = PAPER

    def test_the_name_of_another_account_can_be_taken_over(self):
        """The desk's page offers it when the owner goes from the paper account to one of a broker."""
        self.set("{broker: 'Tradovate', account: 'DEMO0000000002'}")
        self.told("account", "TradingView is on Tradovate. Sign in to Paper Trading there")
        self.assertEqual(self.view.seen, {"broker": "Tradovate", "name": "DEMO0000000002", "position": None})

    def test_its_name_below_the_chart_is_not_enough(self):
        """A trade meant for the paper account must never reach a real one."""
        self.set("{broker: 'Tradovate', bar: 'Paper Trading'}")
        self.wait(lambda: "the panel there is not the one of its paper account" in self.failing().get("account", ""))
        result = self.enter(1, 1, 19970.0, 20090.0)
        self.assertEqual((result.kind, self.seen()["orders"]), ("failed", []))
        self.assertIn("not the one of its paper account", result.why)

    def test_a_history_that_shows_one_kind_only_is_not_taken_for_empty(self):
        """It says that there is nothing to show, although the order that ended the trade is there."""
        self.set("{model: {position: 1}, past: 'Rejected'}")
        self.view.on = True
        with self.assertRaisesRegex(WindowError, "Order history Rejected at the bottom of TradingView leaves something out"):
            self.view.orders()

    def test_how_a_trade_ended_is_read_while_the_owner_only_watches(self):
        """The owner has the window in front. Three seconds without a key or the mouse are enough to look at another tab."""
        self.view.on = True
        self.enter(1, 1, 19970.0, 20090.0)
        self.wait(self.held)
        app, there = type(self.view.app), type(self.view.app).in_front
        self.addCleanup(setattr, app, "in_front", there)
        app.in_front = property(lambda _app: True)
        with patch("desktop.tv_window._idle_seconds", return_value=1.0), self.assertRaisesRegex(WindowError, "is not showing"):
            self.view.orders()
        with patch("desktop.tv_window._idle_seconds", return_value=5.0):
            self.assertEqual(len(self.view.orders()), 3)

    def test_a_close_that_takes_long_is_not_taken_for_another_position(self):
        self.set("{model: {position: 1}, asks: false, delay: 4500}")
        self.wait(lambda: self.held() == 1)
        self.assertEqual(self.view.close(1, 1), ("unsure", "Close was pressed and TradingView still shows the position."))
        self.assertEqual(self.view.close(1, 1), ("unsure", "TradingView is still busy with closing the position."))
        self.wait(lambda: self.seen()["position"] == 0)


if __name__ == "__main__":
    unittest.main()

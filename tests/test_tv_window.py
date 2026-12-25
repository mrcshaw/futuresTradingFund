"""The part of the Windows program that reads and presses TradingView: what it makes of a screen, and one run against a
page that behaves like TradingView's order ticket (tests/tv_window_cases.py)."""

import ctypes
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from pathlib import Path

if sys.platform != "win32":
    raise unittest.SkipTest("the Windows program runs on Windows only")

from desktop import tv_account, tv_window
from desktop.tv_account import Position
from desktop.uia import Control

ROOT = Path(__file__).resolve().parents[1]


def control(role, name="", depth=1, **more):
    return Control(role=role, name=name, depth=depth, **more)


def table(columns, *lines, tab="positions"):
    """The account panel as Windows shows it, with the ids of the columns and the texts of the lines below them."""
    rows = [control("group", "Account manager", 0), control("tab", f"{tab.capitalize()} {len(lines) or ''}".strip(), 2, id=tab, selected=True), control("grid", depth=1), control("cell", depth=2)]
    rows += [control("cell", id=column, depth=3) for column in columns]
    for line in lines:
        rows.append(control("cell", depth=2))
        for text in line:
            rows += [control("cell", depth=3), control("button" if text == "Close" else "text", text, 4)]
    return rows


class WordsTests(unittest.TestCase):
    def test_the_price_in_the_title(self):
        self.assertEqual(tv_window.title_price("NQ1! ▲ 28,184.00 +0.15% / QO!"), 28184.0)
        self.assertEqual(tv_window.title_price("EGG ▼ 12.84 \u22120.08% / QO!"), 12.84)
        self.assertEqual(tv_window.title_price("GC1! 3,669.9 0% / QO!"), 3669.9)
        self.assertIsNone(tv_window.title_price("NQ1! chart"))

    def test_the_contract_of_a_symbol(self):
        for symbol, root in {"NQH7": "NQ", "MNQH2027": "MNQ", "CME_MINI:NQH2027": "NQ", "M2KH7": "M2K", "MGCG7": "MGC", "GCG2027": "GC", "6EH7": "6E", "ESH2027": "ES", "NQ1!": "NQ", "CME_MINI:MNQ1!": "MNQ", "Apple Inc": None, "": None}.items():
            self.assertEqual(tv_account.root_of(symbol), root, symbol)

    def test_the_account_must_be_the_same_one(self):
        self.assertTrue(tv_account.same_account("demo-1", "DEMO-1"))
        self.assertFalse(tv_account.same_account("DEMO-10", "DEMO-1"))
        self.assertFalse(tv_account.same_account("DEMO-1", "DEMO-10"))
        self.assertTrue(tv_account.same_account("AN-ACCOUNT-WITH-A-VERY-LO…", "AN-ACCOUNT-WITH-A-VERY-LONG-NAME"))
        self.assertFalse(tv_account.same_account("AN-…", "AN-ACCOUNT-WITH-A-VERY-LONG-NAME"))


class LastPriceTests(unittest.TestCase):
    """The price in the title, and the bid and the ask on the chart's own buttons while the title stands still."""

    def setUp(self):
        self.now, self.title, self.offer, self.looks = 1000.0, 20000.0, (19999.75, 20000.0), 0

    def look(self) -> tuple | None:
        self.looks += 1
        return self.offer

    def run_for(self, last: tv_window.LastPrice, seconds: float) -> float | None:
        for _ in range(round(seconds / 0.05)):
            self.now += 0.05
            price = last.see(self.title, self.now, self.look)
        return price

    def old_title(self, same: bool = True) -> tv_window.LastPrice:
        """It stands at 20,000 while the buttons say 20,030."""
        last = tv_window.LastPrice(same)
        self.run_for(last, 8)
        self.offer = (20030.0, 20030.25)
        self.assertEqual(self.run_for(last, 1.1), 20030.0)
        return last

    def test_the_title_is_the_price_while_it_moves(self):
        last = tv_window.LastPrice(same=True)
        self.offer = (19900.0, 19900.25)
        for self.title in (20000.0, 20000.25, 20001.0, 19990.5):
            self.assertEqual(self.run_for(last, 4), self.title)
        self.assertEqual(self.looks, 0)

    def test_a_title_that_stands_still_while_the_buttons_move(self):
        last = self.old_title()
        for self.offer, price in {(20027.5, 20035.0): 20030.0, (20010.0, 20010.25): 20010.25, (19999.75, 20000.0): 20000.0, (19990.0, 19990.25): 19990.25}.items():
            self.assertEqual(self.run_for(last, 1.1), price)
        self.offer = None  # they cannot be read for a moment, and then for longer
        self.assertEqual(self.run_for(last, 4), 19990.25)
        self.assertIsNone(self.run_for(last, 2))
        self.offer = (19980.0, 19980.25)
        self.assertEqual(self.run_for(last, 1.1), 19980.25)

    def test_an_old_title_is_still_old_after_a_look_at_another_tab(self):
        last, old = self.old_title(), self.title
        for self.title in (None, old, None, 20050.0, old, 19950.0):   # another contract, and other tabs of this one that stand too
            for _ in range(40):
                self.assertIn(self.run_for(last, 0.05), (None,) if self.title is None else (20030.0,))

    def test_an_old_title_counts_again_once_it_moves_and_agrees_with_the_buttons(self):
        last = self.old_title()
        for self.title, price in ((20020.0, 20030.0), (20020.25, 20030.0), (20020.5, 20030.0), (20028.75, 20028.75), (20060.0, 20060.0)):
            self.assertEqual(self.run_for(last, 0.3), price)

    def test_an_old_title_that_moves_counts_when_the_buttons_cannot_be_read(self):
        last, self.offer = self.old_title(), None
        for self.title, price in ((20040.0, 20030.0), (20040.25, 20030.0), (20040.5, 20040.5)):
            self.assertEqual(self.run_for(last, 0.3), price)

    def test_a_title_that_jumped_is_not_alive_before_it_moves_on(self):
        last = tv_window.LastPrice(same=True)
        for self.title, alive in ((20000.0, False), (20000.25, True), (20030.0, False), (20030.5, True)):
            self.run_for(last, 0.3)
            self.assertEqual(last.alive(self.now), alive)
        self.run_for(last, 1)
        self.assertFalse(last.alive(self.now))

    def test_a_market_without_a_trade_keeps_its_last_price(self):
        last = tv_window.LastPrice(same=True)
        for bid in (19999.75, 20001.0, 20001.75, 19998.0, 20000.0):
            self.offer = (bid, bid + 0.25)
            self.assertEqual(self.run_for(last, 8), 20000.0)
        self.offer = (20002.25, 20002.5)  # further away than a last price can be
        self.assertEqual(self.run_for(last, 1), 20002.25)
        self.offer = (20000.75, 20001.0)
        self.assertEqual(self.run_for(last, 1), 20001.0)

    def test_buttons_that_stand_still_too_say_nothing(self):
        last = tv_window.LastPrice(same=True)
        self.offer = (19990.0, 19990.25)
        self.assertEqual(self.run_for(last, 600), 20000.0)

    def test_the_buttons_are_looked_at_as_often_as_it_helps(self):
        near, away = (19999.75, 20000.0), (19990.0, 19990.25)
        for offers, least, most in (((near,), 30, 42), ((near, away), 65, 105), ((None,), 8, 11)):
            with self.subTest(offers=offers):
                last, self.looks = tv_window.LastPrice(same=True), 0
                self.run_for(last, 5)
                for turn in range(200):
                    self.offer = offers[turn // 5 % len(offers)]
                    self.run_for(last, 0.05)
                self.assertTrue(least <= self.looks <= most, self.looks)

    def agree(self, last: tv_window.LastPrice, wrong: int, right: int) -> None:
        for turn in range(wrong + right):
            self.title = 20000.0 + turn % 2
            self.offer = (self.title - 0.25, self.title) if turn >= wrong else (19900.0, 19900.25)
            self.assertEqual(self.run_for(last, 5.2), self.title)

    def test_a_brokers_prices_have_to_agree_with_the_moving_title_first(self):
        for wrong, right, count in ((0, 3, False), (0, 4, True), (7, 8, False), (7, 17, True), (40, 28, True)):
            with self.subTest(wrong=wrong, right=right):
                last = tv_window.LastPrice(same=False)
                self.agree(last, wrong, right)
                self.assertEqual(last.buttons_count, count)
                self.run_for(last, 2)
                self.offer = (20030.0, 20030.25)
                self.assertEqual(self.run_for(last, 5), 20030.0 if count else self.title)

    def test_a_broker_that_was_away_proves_its_prices_again(self):
        last = tv_window.LastPrice(same=False)
        self.agree(last, 0, 6)
        last.broker_away()
        self.offer = (20030.0, 20030.25)
        self.assertEqual(self.run_for(last, 20), self.title)
        self.agree(last, 0, 6)
        self.run_for(last, 2)
        self.offer = (20030.0, 20030.25)
        self.assertEqual(self.run_for(last, 5), 20030.0)
        last.broker_away()   # while the title is old there is no other price
        self.assertIsNone(self.run_for(last, 0.05))
        for self.title in (20040.0, 20040.25):
            self.assertIsNone(self.run_for(last, 0.3))
        self.title = 20040.5
        self.assertEqual(self.run_for(last, 0.05), 20040.5)


class PositionTests(unittest.TestCase):
    COLUMNS = ("symbol", "side", "qty", "settings")

    def test_the_position_in_this_contract(self):
        rows = table(self.COLUMNS, ("ESH7", "Long", "4", "Close"), ("CME_MINI:NQH2027", "Short", "2", "Close"))
        held = tv_account.read_positions(rows, "NQ")
        self.assertEqual((held.qty, held.close.name), (-2, "Close"))
        self.assertEqual(tv_account.read_positions(rows, "MNQ"), Position())

    def test_what_was_paid_and_its_stop_wherever_the_columns_stand(self):
        rows = table(("qty", "stopLoss", "symbol", "avgPrice", "side"), ("1", "28,150.75", "NQH2027", "28,184.25", "Long"), ("2", "", "ESH2027", "7,456.50", "Sell"), ("1", "1 level", "YMH7", "51,000", "Buy"))
        self.assertEqual(tv_account.read_positions(rows, "NQ"), Position(1, 28184.25, 28150.75))
        self.assertEqual(tv_account.read_positions(rows, "ES"), Position(-2, 7456.5, None))
        self.assertEqual(tv_account.read_positions(rows, "YM"), Position(1, 51000.0, None))

    def test_a_logo_that_is_not_loaded_puts_a_letter_before_the_symbol(self):
        rows = table(self.COLUMNS, ("NQH7", "Long", "1", "Close"))
        place = next(place for place, row in enumerate(rows) if row.name == "NQH7")
        self.assertEqual(tv_account.read_positions([*rows[:place], control("text", "N", 4), *rows[place:]], "NQ").qty, 1)

    def test_two_lines_of_one_contract_have_no_single_close_button(self):
        held = tv_account.read_positions(table(self.COLUMNS, ("NQH7", "Long", "1", "Close"), ("NQM7", "Long", "1", "Close")), "NQ")
        self.assertEqual((held.qty, held.close), (2, None))

    def test_what_cannot_be_read_is_never_taken_for_flat(self):
        tab, line = control("tab", "Positions 1", 2, id="positions", selected=True), ("NQH7", "Long", "1", "Close")
        for rows, words in (
            (table(self.COLUMNS, ("Nasdaq 100", "Long", "1", "Close")), "does not know"),
            (table(("symbol", "side"), ("NQH7", "Long")), "size of the NQ position"),
            ([tab], "still loading"),
            (table(self.COLUMNS), "still loading"),
            ([tab, control("grid", depth=1), control("cell", depth=2), control("cell", depth=3), control("progressbar", depth=4)], "still loading"),
            (table(("symbol", "side", "type", "qty"), line), "still loading"),   # the orders, just before the page changes
            (table(self.COLUMNS, line[:3]), "wider"),
            ([control("tab", "Positions", 2, id="positions", selected=False)], "not showing"),
            ([], "not showing"),
        ):
            with self.subTest(words=words), self.assertRaisesRegex(tv_account.Trouble, words):
                tv_account.read_positions(rows, "NQ")

    def test_an_account_that_says_it_has_nothing_is_flat(self):
        tab = control("tab", "Positions", 2, id="positions", selected=True)
        empty = [tab, control("grid", depth=1), control("cell", depth=2), control("cell", depth=3), control("text", "Nothing to show yet", 4)]
        new = [control("group", "Account manager", 0), control("text", tv_account.NEW_ACCOUNT, 1), control("button", "Sell", 1)]
        for rows in (empty, new):
            self.assertEqual(tv_account.read_positions(rows, "NQ"), Position())


class OrderTests(unittest.TestCase):
    COLUMNS = ("symbol", "side", "type", "qty", "stopPrice", "avgPrice", "status", "id")

    def test_the_words_of_every_broker(self):
        rows = table(
            self.COLUMNS, ("NQH7", "Buy", "Market", "2", "", "28,184.25", "Filled", "11"), ("NQH7", "Sell", "Stop Loss", "2", "28,150.75", "", "Working", "12"),
            ("NQH7", "Sell", "Stop", "2", "28,150.75", "", "Canceled", "13"), ("NQH7", "Sell", "Take Profit", "2", "", "28,240", "Inactive", "14"), ("ESH7", "Sell", "Limit", "2", "", "", "Working", "15"), tab="orders",
        )
        found = tv_account.read_orders(rows, "orders", "NQ")
        self.assertEqual([(order.id, order.kind, order.side, order.status, order.filled, order.finished) for order in found], [
            ("11", "Market", 1, "filled", 2, True), ("12", "Stop", -1, "working", 0, False), ("13", "Stop", -1, "cancelled", 0, True), ("14", "Limit", -1, "inactive", 0, False),
        ])
        self.assertEqual((found[0].price, found[1].stop), (28184.25, 28150.75))

    def test_an_order_cancelled_after_part_of_it_was_filled(self):
        rows = table((*self.COLUMNS, "filledQty"), ("NQH7", "Sell", "Limit", "2", "", "28,240", "Cancelled", "11", "1"), tab="orders")
        self.assertEqual(tv_account.read_orders(rows, "orders", "NQ")[0].filled, 1)

    def test_a_list_without_the_columns_it_needs(self):
        with self.assertRaisesRegex(tv_account.Trouble, "leaves something out"):
            tv_account.read_orders(table(self.COLUMNS[:-2], ("NQH7", "Buy", "Market", "2", "", "28,184.25"), tab="orders"), "orders", "NQ")


# ---------------------------------------------------------------- a real window, out of sight


class _Startup(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR), ("title", wintypes.LPWSTR), ("x", wintypes.DWORD), ("y", wintypes.DWORD),
        ("width", wintypes.DWORD), ("height", wintypes.DWORD), ("columns", wintypes.DWORD), ("lines", wintypes.DWORD), ("fill", wintypes.DWORD), ("flags", wintypes.DWORD),
        ("show", wintypes.WORD), ("more", wintypes.WORD), ("other", ctypes.c_void_p), ("input", wintypes.HANDLE), ("output", wintypes.HANDLE), ("error", wintypes.HANDLE),
    ]


class _Process(ctypes.Structure):
    _fields_ = [("process", wintypes.HANDLE), ("thread", wintypes.HANDLE), ("number", wintypes.DWORD), ("thread_number", wintypes.DWORD)]


def run_out_of_sight(arguments: list[str], seconds: int) -> tuple[int, str]:
    """Run Python on a new Windows desktop, which nobody sees. Returns its exit code and what it printed."""
    user, kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    user.CreateDesktopW.restype = wintypes.HANDLE
    user.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    user.CloseDesktop.argtypes = kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    name = f"tests-{os.getpid()}-{threading.get_ident()}"
    desktop = user.CreateDesktopW(name, None, None, 0, 0x10000000, None)
    if not desktop:
        raise ctypes.WinError(ctypes.get_last_error())
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        printed = Path(folder) / "printed.txt"
        command = f'cmd.exe /d /c "{subprocess.list2cmdline([sys.executable, "-X", "utf8", *arguments])} > "{printed}" 2>&1"'
        start, made = _Startup(cb=ctypes.sizeof(_Startup), desktop=name), _Process()
        try:
            if not kernel.CreateProcessW(None, ctypes.create_unicode_buffer(command), None, None, False, 0x08000000, None, str(ROOT), ctypes.byref(start), ctypes.byref(made)):
                raise ctypes.WinError(ctypes.get_last_error())
            if kernel.WaitForSingleObject(made.process, seconds * 1000):
                subprocess.run(["taskkill", "/PID", str(made.number), "/T", "/F"], capture_output=True)
            code = wintypes.DWORD()
            kernel.GetExitCodeProcess(made.process, ctypes.byref(code))
            kernel.CloseHandle(made.process)
            kernel.CloseHandle(made.thread)
            return code.value, printed.read_text(encoding="utf-8", errors="replace")
        finally:
            user.CloseDesktop(desktop)


class WindowTests(unittest.TestCase):
    @unittest.skipUnless(Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe").exists(), "needs Chrome")
    def test_against_a_page_that_behaves_like_tradingview(self):
        with ThreadPoolExecutor(4) as pool:  # more at once make the pages too slow for what is timed
            parts = {name: pool.submit(run_out_of_sight, ["-m", "unittest", f"tests.tv_window_cases.{name}"], 150) for name in ("TicketTests", "SendTests", "RefusalTests", "PriceTests", "PanelTests", "ListTests", "PaperTests", "PaperSafetyTests", "CloseTests")}
        for name, part in parts.items():
            with self.subTest(name=name):
                code, printed = part.result()
                self.assertEqual(code, 0, printed)


if __name__ == "__main__":
    unittest.main()

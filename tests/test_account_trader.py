"""One account, one On/Off switch: the settings, the switch, the plan, and what the Windows program reports.

Nothing here presses a button or sends an order. The program's side is tested in test_desktop_trader.
"""

import json
import tempfile
import threading
import time
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import account_trader as trader
from futuresfund import book as book_module
from futuresfund import live_trading as live
from futuresfund.backtrader_engine import Bar
from futuresfund.pine_runtime import run_pine_live

ET = ZoneInfo("America/New_York")
START = 1_790_000_100 - 1_790_000_100 % 300
SCRIPT = '''//@version=5
strategy("Two Exits", overlay=true, process_orders_on_close=true, slippage=0, commission_value=0)
stop_dollars = input.int(1000, "Stop ($)")
if bar_index == 1
    strategy.entry("Again", strategy.long, comment="Again long")
strategy.exit("XA", "Again", stop=close - 5, limit=close + 10, comment_loss="Stop", comment_profit="Target")
if bar_index == 4
    strategy.close("Again", comment="Wrong at once")
if bar_index == 6
    strategy.entry("Open", strategy.short, limit=close + 3, comment="Open short")
    strategy.exit("XO", "Open", loss=20, profit=40)
if bar_index == 6
    strategy.entry("PL", strategy.long, stop=high + 4, comment="Pull long")
    strategy.exit("XPL", "PL", stop=close - 6)
'''


class Board:
    def __init__(self):
        self.posts = []

    def post(self, author, text, kind="report", channel=None):
        self.posts.append((kind, text))

    def log(self, author, text):
        pass

    def set_task(self, agent, text, working=False):
        pass


def bars(count):
    return [Bar(START + i * 300, 100.0, 100.5, 99.5, 100.0, 10) for i in range(count)]


GOOD = [
    {"key": "window", "ok": True, "blocks": True, "text": "TradingView is open."},
    {"key": "account", "ok": True, "blocks": True, "text": "The account on screen is the one you typed."},
]


class Desk(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.board = Board()
        self.mail = []
        self.patches = [
            mock.patch.object(book_module, "BOOK_PATH", Path(self.folder.name) / "book.json"),
            mock.patch.object(live, "_queue", lambda board, slot_id: None),
            mock.patch.object(trader, "_mail", lambda board, subject, body: self.mail.append((subject, body))),
            mock.patch.object(trader, "known_accounts", lambda: ["DEMO00-1234"]),
            mock.patch("futuresfund.crosstrade._post", side_effect=AssertionError("no order may reach CrossTrade in a test")),
            # The market is open, whatever the day and the hour.
            mock.patch.object(trader, "candle_due", lambda epoch, root=None: True),
            mock.patch("futuresfund.research_bars.candle_due", lambda epoch, root=None: True),
        ]
        for patch in self.patches:
            patch.start()
        trader._program.update({"id": "", "seen": 0.0, "body": {}})
        trader._plans.clear()
        trader._reasons.clear()
        trader._quiet.update({"since": 0.0, "mailed": False})
        book = book_module.load()
        book["active_strategies"] = [
            {"id": "nq", "account": "paper", "instrument": "NQ1!", "timeframe": "5m", "order_instrument": "", "title": "NQV5", "text": SCRIPT, "locked": False},
            {"id": "ym", "account": "paper", "instrument": "YM1!", "timeframe": "5m", "order_instrument": "", "title": "YM", "text": SCRIPT, "locked": False},
        ]
        book_module.save(book)

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.folder.cleanup()

    def saved(self):
        return trader.row_of(book_module.load())

    def settings(self, **changed):
        return trader.save_settings({"source": "desk", "account": "DEMO00-1234", "strategy_id": "nq", "contract": "MNQ1!", "qty": 2, "daily_loss": 500, **changed})

    def round(self, name="one", events=(), **body):
        return trader.exchange(self.board, {"program": {"id": name}, "checks": GOOD, "price": 20000.0, "turn": self.saved()["turn"], "events": list(events), **body})

    def ready(self):
        self.settings()
        self.round()
        trader.turn_on(self.board)

    def has_plan(self, **changed):
        """The desk has run the strategy on the newest candle."""
        trader._plans["nq"] = {"strategy_id": "nq", "started": live._slot(book_module.load(), "nq")["started_epoch"], "hole": None, "seen_to": int(time.time()), **changed}

    def light(self):
        shown = trader.view()["status"]
        return shown["level"], shown["title"]


class SettingsTests(Desk):
    def test_the_owner_types_any_account(self):
        row = self.settings(account="  My  Own-Account 12 ")
        self.assertEqual((row["account"], row["contract"], row["qty"], row["daily_loss"]), ("My Own-Account 12", "MNQ1!", 2, 500.0))
        self.assertFalse(row["on"])
        self.assertEqual(self.saved()["account"], "My Own-Account 12")

    def test_tradingviews_paper_account_needs_no_name(self):
        self.settings()
        row = self.settings(paper=True, account="")
        self.assertEqual((row["paper"], row["account"]), (True, "Paper Trading"))
        shown = trader.view()
        self.assertEqual((shown["paper"], shown["account"], shown["named"]), (True, "Paper Trading", "DEMO00-1234"))   # the name is kept for later
        self.assertEqual(self.round()["settings"]["account"], "Paper Trading")
        # Typed out, it is the same account. And without the choice, a name is needed.
        self.assertTrue(self.settings(account="paper trading")["paper"])
        self.assertEqual((self.settings()["paper"], self.saved()["account"]), (False, "DEMO00-1234"))
        with self.assertRaises(ValueError):
            self.settings(account="")

    def test_a_name_is_taken_as_tradingview_writes_it(self):
        for name in ("Demo (Eval) 50K/1", "L\u00facido 7", "[A] 12"):
            self.assertEqual(self.settings(account=name)["account"], name)
        for cut in ("DEMO0\u2026234", 'a"b', "a\\b"):
            with self.subTest(cut=cut), self.assertRaises(ValueError):
                self.settings(account=cut)

    def test_a_script_changed_after_it_was_saved_is_not_traded(self):
        """Someone else may have put another one on the card."""
        self.settings()
        self.round()
        book_module.save_active_strategy({**book_module.load()["active_strategies"][0], "text": SCRIPT.replace("close - 5", "close - 50")})
        with self.assertRaisesRegex(ValueError, "has changed since you saved this"):
            trader.turn_on(self.board)
        self.assertIn("press Save here again", trader.view()["missing"])
        self.assertIsNone(live._slot(book_module.load(), "nq"))
        self.settings()
        trader.turn_on(self.board)
        self.assertTrue(self.saved()["on"])

    def test_a_setting_that_cannot_be_traded_is_refused(self):
        for changed, words in (
            ({"account": ""}, "account"),
            ({"account": "<script>"}, "account"),
            ({"strategy_id": "gone"}, "strategy"),
            ({"contract": "ES1!"}, "MNQ1! or NQ1!"),
            ({"contract": ""}, "MNQ1! or NQ1!"),
            ({"qty": 0}, "contracts"),
            ({"qty": 99}, "contracts"),
            ({"qty": "two"}, "contracts"),
            ({"daily_loss": -5}, "dollars"),
            ({"daily_loss": "lots"}, "dollars"),
            ({"strategy_id": "ym", "contract": "YM1!"}, "cannot trade yet"),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, words):
                self.settings(**changed)
        self.assertEqual(self.saved()["account"], "")

    def test_no_daily_limit_is_a_choice(self):
        self.assertIsNone(self.settings(daily_loss="")["daily_loss"])
        self.assertIsNone(trader.loss_left(self.saved()))

    def test_nothing_changes_while_it_is_on(self):
        self.ready()
        with self.assertRaisesRegex(ValueError, "Turn it off"):
            self.settings(qty=1)
        self.assertEqual(self.saved()["qty"], 2)


class SwitchTests(Desk):
    def test_it_turns_on_only_when_everything_is_ready(self):
        with self.assertRaisesRegex(ValueError, "Choose the account"):
            trader.turn_on(self.board)
        self.settings()
        with self.assertRaisesRegex(ValueError, "Windows program is not running"):
            trader.turn_on(self.board)
        self.round(checks=[*GOOD, {"key": "ticket", "ok": False, "blocks": True, "text": "Open the order ticket in TradingView."}])
        with self.assertRaisesRegex(ValueError, "Open the order ticket"):
            trader.turn_on(self.board)
        self.assertFalse(self.saved()["on"])
        self.round()
        trader.turn_on(self.board)
        self.assertTrue(self.saved()["on"])
        self.assertEqual(self.saved()["turn"], 1)
        # The strategy was not running, so turning the account on starts it.
        self.assertIsNotNone(live._slot(book_module.load(), "nq"))

    def test_a_closed_ninjatrader_holds_nothing_up(self):
        self.settings()
        said = {"checks": [*GOOD, {"key": "ninjatrader", "ok": False, "blocks": False, "text": "NinjaTrader is not running."}], "say": "Waiting for the script's next entry."}
        self.round(**said)
        trader.turn_on(self.board)
        self.round(**said)
        self.has_plan()
        status = trader.view()["status"]
        self.assertEqual((status["level"], status["title"], status["detail"]), ("ok", "On, watching the price", "Waiting for the script's next entry."))

    def test_a_program_that_went_silent_is_not_running(self):
        self.settings()
        self.round()
        trader._program["seen"] -= trader.ALIVE_SECONDS + 1
        with self.assertRaisesRegex(ValueError, "not running"):
            trader.turn_on(self.board)

    def test_turning_on_closes_the_paper_trade_and_off_gives_paper_the_next_entry(self):
        self.settings()
        self.round()
        live.start(self.board, "nq")
        live._enter(self.board, "nq", {"side": 1, "qty": 1, "price": 100.0, "time": START, "entry_ms": START * 1000, "stop": 95.0, "limit": 110.0})
        self.assertTrue(live._held(book_module.load(), "nq")[1])
        before = int(time.time())
        trader.turn_on(self.board)
        book = book_module.load()
        self.assertIsNone(live._held(book, "nq")[1])
        self.assertEqual(book["trades"][-1]["mode"], "paper")
        # While it is on, a paper entry decided a moment before the switch is not booked.
        live._enter(self.board, "nq", {"side": 1, "qty": 1, "price": 100.0, "time": START, "entry_ms": START * 1000 + 300_000, "stop": 95.0, "limit": 110.0})
        self.assertIsNone(live._held(book_module.load(), "nq")[1])
        trader.turn_off(self.board)
        book = book_module.load()
        self.assertFalse(trader.row_of(book)["on"])
        self.assertGreaterEqual(live._slot(book, "nq")["fresh_from"], before)
        # Paper keeps running: turning the account off does not stop the strategy.
        self.assertIsNotNone(live._slot(book, "nq"))

    def test_the_strategy_cannot_be_stopped_underneath_the_account(self):
        self.ready()
        with self.assertRaisesRegex(ValueError, "Turn that off first"):
            live.stop(self.board, "nq")
        trader.turn_off(self.board)
        live.stop(self.board, "nq")
        self.assertIsNone(live._slot(book_module.load(), "nq"))

    def test_an_alert_adds_no_order_to_the_account_the_strategy_trades(self):
        from futuresfund import trade_manager

        signal = {"account": "demo00-1234", "instrument": "MNQ1!", "qty": 1}
        buy, close = {"action": "open", "side": "BUY"}, {"action": "close", "side": ""}
        with mock.patch.object(trade_manager, "send", return_value={"sent": True}) as send, \
                mock.patch.object(trade_manager, "send_flatten", return_value={"sent": True}) as flatten:
            self.settings()
            self.assertTrue(trade_manager.deliver(signal, buy, 50_000)["sent"])   # off: alerts work as before
            send.reset_mock()
            self.round()
            trader.turn_on(self.board)
            for plan in (buy, close):
                answer = trade_manager.deliver(signal, plan, 50_000)
                self.assertFalse(answer["sent"])
                self.assertIn("TradingView window", answer["reason"])
                # An alert can write the same account another way, so while this is on the desk sends none at all.
                self.assertFalse(trade_manager.deliver({**signal, "account": "DEMO00 1234"}, plan, 50_000)["sent"])
            send.assert_not_called()
            flatten.assert_not_called()
            trader.turn_off(self.board)
            self.assertTrue(trade_manager.deliver({**signal, "account": "OTHER"}, buy, 50_000)["sent"])

    def test_missing_candles_are_the_headline(self):
        self.ready()
        self.has_plan(hole=[1, 2])
        self.round(say="No candles from Wed 09:30 to Wed 15:05.")
        self.assertEqual(self.light(), ("wait", "On, waiting for missing candles"))
        self.assertIn("09:30", trader.view()["status"]["detail"])

    def test_candles_that_stopped_are_the_headline(self):
        """The program answers and every check is green, but nothing would ever be traded."""
        self.ready()
        self.has_plan(seen_to=int(time.time()) - 1200)
        self.assertEqual(self.light(), ("bad", "On, but no candles are coming in"))
        self.assertIn("one-minute alert", trader.view()["status"]["detail"])
        its = {"stop": 19950.0, "limit": 20100.0, "stop_working": True}
        self.round(events=[entered()], trade=its, lost="The desk has had no candle since 09:31:00. So nobody sees when the script closes this trade.")
        self.assertEqual(self.light(), ("bad", "On, but the open trade cannot be followed"))
        self.assertTrue(trader.view()["status"]["detail"].endswith("So nobody sees when the script closes this trade. Its stop is at the broker."))
        self.has_plan()
        self.round(trade=its)
        self.assertEqual(self.light(), ("ok", "On, in a trade"))

    def test_a_closed_market_is_the_headline(self):
        self.ready()
        self.has_plan(seen_to=int(time.time()) - 90_000)
        opens = int(datetime(2026, 12, 27, 18, 0, tzinfo=ET).timestamp())
        due = lambda epoch, root=None: epoch >= opens
        with mock.patch.object(trader, "candle_due", due), mock.patch("futuresfund.research_bars.candle_due", due):
            for now in ("2026-12-24 13:20", "2026-12-26 11:00"):
                moment = datetime.strptime(now, "%Y-%m-%d %H:%M").replace(tzinfo=ET).timestamp()
                with mock.patch.object(trader.time, "time", return_value=moment):
                    trader._program["seen"] = moment
                    self.assertEqual(trader.view()["status"], {"level": "wait", "title": "On, the market is closed", "detail": "It opens Sunday at 18:00 New York time, and the strategy goes on then."})

    def test_a_daily_limit_that_keeps_trades_away_is_the_headline(self):
        self.settings(contract="NQ1!", qty=1, daily_loss=500)   # a trade can lose $1,000
        self.round()
        trader.turn_on(self.board)
        self.has_plan()
        self.assertEqual(self.light(), ("wait", "On, but today's limit is smaller than a trade's widest stop"))
        self.assertIn("$500 is left to lose today, and a trade may risk up to $1,000", trader.view()["status"]["detail"])
        self.round(events=[entered(contract="NQ1!", qty=1), exited(price=19975.25, why="Stop")])
        self.assertEqual(self.light(), ("wait", "On, but today's limit is reached"))
        trader.turn_off(self.board)
        self.settings(contract="NQ1!", qty=1, daily_loss=1500)
        trader.turn_on(self.board)
        self.has_plan()
        self.assertEqual(self.light(), ("ok", "On, watching the price"))   # $1,000 is left, as much as one stop

    def test_a_reason_the_program_has_for_waiting_is_the_headline(self):
        self.ready()
        self.has_plan()
        self.round(stopped=True, say="Too close to the end of the session for a new trade.")
        self.assertEqual(trader.view()["status"], {"level": "wait", "title": "On, but nothing can be traded now", "detail": "Too close to the end of the session for a new trade."})

    def test_a_trade_that_could_not_be_closed_is_not_called_closing(self):
        self.ready()
        self.round(events=[entered(), {"id": "p0", "kind": "problem", "time": time.time(), "text": "The stop is somewhere else."}])
        trader.turn_off(self.board, close=True)
        self.assertEqual((self.saved()["problem"], self.light()), ("", ("wait", "Closing the trade")))   # what was wrong before does not hide what comes
        self.round(events=[{"id": "p1", "kind": "problem", "time": time.time(), "text": "The trade could not be closed. Close it yourself now."}])
        self.assertEqual(trader.view()["status"], {"level": "bad", "title": "The trade is not closed", "detail": "The trade could not be closed. Close it yourself now."})

    def test_a_close_without_the_program_says_how_to_start_it(self):
        self.ready()
        self.round(events=[entered()])
        trader.turn_off(self.board, close=True)
        trader._program["seen"] -= trader.ALIVE_SECONDS + 1
        shown = trader.view()["status"]
        self.assertEqual((shown["level"], shown["title"]), ("bad", "Closing, but the Windows program is not running"))
        for words in ("double-click Start account trader", "Or close the trade in TradingView or NinjaTrader yourself"):
            self.assertIn(words, shown["detail"])

    def test_only_what_was_seen_of_a_stop_is_said(self):
        """The page said "Its stop and target are at the broker" of a trade without one."""
        unknown = "It cannot be seen now whether its stop is at the broker"
        for on in (True, False):
            for working, now, later in (
                (True, "Its stop is at the broker.", "Its stop was at the broker when the Windows program last looked."),
                (False, "TradingView shows no stop for it.", "TradingView showed no stop for it when the Windows program last looked."),
                (None, unknown, unknown),
            ):
                with self.subTest(on=on, working=working):
                    self.tearDown()
                    self.setUp()
                    self.ready()
                    self.has_plan()
                    self.round(events=[entered()], trade={"stop": 19950.0, "limit": None, "stop_working": working})
                    if not on:
                        self.assertIn(now, trader.turn_off(self.board)["note"])
                        self.assertIn(now, trader.view()["status"]["detail"])
                    trader._program["seen"] -= trader.ALIVE_SECONDS + 1
                    shown = trader.view()["status"]
                    self.assertEqual((shown["level"], shown["title"]), ("bad", "On, but the Windows program is not running" if on else "Off, and a trade may still be open"))
                    self.assertIn(later, shown["detail"])

    def test_a_problem_stays_on_the_page_when_the_program_is_gone(self):
        self.ready()
        self.round(events=[entered(), {"id": "p1", "kind": "problem", "time": time.time(), "text": "The trade could not be closed. Close it yourself now."}])
        trader._program["seen"] -= trader.ALIVE_SECONDS + 1
        self.assertTrue(trader.view()["status"]["detail"].startswith("The trade could not be closed. Close it yourself now. Nothing new is traded until it runs. Nobody watches the open trade."))

    def test_words_from_before_a_press_are_left_out(self):
        """For two seconds after On the page said "Off, nothing is pressed" under "On, watching the price"."""
        self.settings()
        self.round(say="Off, nothing is pressed. Waiting to buy at 25,400.00.")
        trader.turn_on(self.board)
        self.has_plan()
        self.assertEqual(trader.view()["status"], {"level": "ok", "title": "On, watching the price", "detail": "Waiting for the next entry."})
        self.round(say="Waiting to buy at 25,400.00.")
        self.assertEqual(trader.view()["status"]["detail"], "Waiting to buy at 25,400.00.")

    def test_an_open_trade_is_left_or_closed_as_the_owner_chose(self):
        self.ready()
        self.round(events=[entered()])
        trader.turn_off(self.board)
        self.assertFalse(self.saved()["closing"])
        self.assertIsNotNone(self.saved()["trade"])
        with self.assertRaisesRegex(ValueError, "still open"):
            trader.turn_on(self.board)
        with self.assertRaisesRegex(ValueError, "still open"):
            self.settings(account="Another-1")
        trader.turn_off(self.board, close=True)
        settings = self.round()["settings"]
        self.assertTrue(settings["closing"])
        self.assertFalse(settings["on"])
        self.round(events=[exited()])
        row = self.saved()
        self.assertEqual((row["closing"], row["trade"], len(row["trades"])), (False, None, 1))

    def test_a_trial_is_made_only_while_it_is_on_and_flat(self):
        self.settings(paper=True)
        self.round()
        with self.assertRaisesRegex(ValueError, "Turn it on first"):
            trader.ask_trial(self.board)
        trader.turn_on(self.board)
        self.assertIn("TradingView's paper account", self.board.posts[-1][1])
        self.assertIsNone(self.round()["settings"]["trial"])
        asked = trader.ask_trial(self.board)["trial"]
        self.assertEqual(self.round()["settings"]["trial"], {"at": asked, "qty": 1, "ticks": 40})
        with mock.patch.object(trader.time, "time", return_value=time.time() + 61):
            self.assertIsNone(self.round()["settings"]["trial"], "an old press must not buy later")
        with self.assertRaisesRegex(ValueError, "less than a minute ago"):
            trader.ask_trial(self.board)   # a second press buys nothing more
        self.round(events=[entered(account="Paper Trading")])
        self.assertEqual(self.mail[-1][0], "Bought 2 MNQ1! at 20,000.25 (paper account)")
        with self.assertRaisesRegex(ValueError, "A trade is open"):
            trader.ask_trial(self.board)
        self.round(events=[exited(), {"id": "p1", "kind": "problem", "time": time.time(), "text": "It broke."}])
        with self.assertRaisesRegex(ValueError, "It broke."):
            trader.ask_trial(self.board)

    def test_a_trial_is_no_way_past_the_days_limit(self):
        self.settings(contract="NQ1!", qty=1, daily_loss=1100)
        self.round()
        trader.turn_on(self.board)
        self.round(events=[entered(contract="NQ1!", qty=1), exited(price=19950.25, why="Stop")])
        with self.assertRaisesRegex(ValueError, r"The trial's stop can lose \$200, and today's limit leaves \$100\."):
            trader.ask_trial(self.board)

    def test_off_takes_a_trial_back(self):
        self.ready()
        trader.ask_trial(self.board)
        trader.turn_off(self.board)
        trader.turn_on(self.board)
        self.assertIsNone(self.round()["settings"]["trial"])
        trader.ask_trial(self.board)

    def test_a_trial_risks_the_same_few_dollars_in_every_market(self):
        for contract in (name for names in trader.CONTRACTS.values() for name in names):
            shown = trader._trial_size({"contract": contract})
            self.assertEqual(shown["dollars"], 20.0 if contract.startswith("M") else 200.0, contract)
        self.assertEqual(trader._trial_size({"contract": "NQ1!"})["points"], 10.0)
        self.assertIsNone(trader._trial_size({"contract": ""}))

    def test_try_again_clears_a_problem_and_counts_as_a_new_press(self):
        self.ready()
        self.round(events=[{"id": "p1", "kind": "problem", "time": time.time(), "text": "NinjaTrader reported a rejection."}])
        self.assertIn("rejection", self.saved()["problem"])
        self.assertTrue(self.saved()["on"])
        turn = self.saved()["turn"]
        trader.turn_on(self.board)
        self.assertEqual((self.saved()["problem"], self.saved()["turn"]), ("", turn + 1))

    def test_an_on_for_other_settings_than_the_page_showed_is_refused(self):
        self.settings()
        self.round()
        shown = {key: trader.view()[key] for key in ("turn", "account", "strategy_id", "contract", "qty")}
        self.settings(qty=3)
        with self.assertRaisesRegex(ValueError, "Something changed since this page last looked"):
            trader.turn_on(self.board, shown)
        self.assertFalse(self.saved()["on"])
        trader.turn_on(self.board, {**shown, "qty": 3})
        self.assertTrue(self.saved()["on"])

    def test_an_on_from_before_an_off_is_refused(self):
        self.ready()
        turn = trader.view()["turn"]
        trader.turn_off(self.board)
        with self.assertRaisesRegex(ValueError, "Something changed"):
            trader.turn_on(self.board, {"turn": turn})

    def test_a_close_reaches_a_trade_the_desk_has_not_heard_of(self):
        self.ready()
        trader.turn_off(self.board, close=True)
        self.assertTrue(self.round()["settings"]["closing"])
        with self.assertRaisesRegex(ValueError, "still being closed"):
            trader.turn_on(self.board)
        self.round(events=[{"id": "c1", "kind": "closed_out", "time": time.time()}])
        self.assertFalse(self.saved()["closing"])

    def test_the_switch_survives_a_restart_but_the_program_must_be_heard_again(self):
        self.ready()
        trader._program.update({"id": "", "seen": 0.0, "body": {}})   # what a restart leaves
        self.assertTrue(self.saved()["on"])
        self.assertEqual(trader.view()["status"]["level"], "bad")
        self.round()
        self.assertNotEqual(trader.view()["status"]["title"], "On, but the Windows program is not running")


def entered(**changed):
    return {
        "id": "e1", "kind": "entered", "time": time.time(), "order": "o1", "account": "DEMO00-1234", "contract": "MNQ1!",
        "side": 1, "qty": 2, "price": 20000.25, "stop": 19950.0, "limit": 20100.0, "signal": "Open long", "asked": 20000.0, **changed,
    }


def exited(**changed):
    return {"id": "x1", "kind": "exited", "time": time.time(), "order": "o1", "price": 20100.25, "why": "Target", **changed}


class EventTests(Desk):
    def test_a_trade_is_booked_from_the_accounts_own_fills_with_its_fee(self):
        self.ready()
        accounts = {"accounts": {"demo00-1234": {"fee": 5.74, "fee_micro": 1.5}}}
        with mock.patch("futuresfund.script_trades._load", return_value=accounts):
            got = self.round(events=[entered()])["got"]
            self.assertEqual(got, ["e1"])
            self.assertEqual(self.saved()["trade"]["price"], 20000.25)
            view = trader.view()
            self.assertEqual((view["trade"]["side"], view["trade"]["qty"], view["trade"]["pnl"]), ("long", 2, -1.0))
            self.round(events=[exited()])
        row = self.saved()
        self.assertIsNone(row["trade"])
        # 100 points on two micros at $2 a point is $400, less $1.50 a contract for the round trip.
        self.assertEqual((row["trades"][-1]["pnl"], row["trades"][-1]["fees"], row["trades"][-1]["why"]), (397.0, 3.0, "Target"))
        self.assertEqual([subject for subject, _body in self.mail], ["Bought 2 MNQ1! at 20,000.25", "Closed 2 MNQ1!: +$397.00"])
        self.assertTrue(all("1234" in body and "DEMO00" not in body for _subject, body in self.mail))

    def test_the_page_shows_the_trades_of_the_chosen_account(self):
        self.ready()
        self.round(events=[entered(), exited()])
        trader.turn_off(self.board)
        self.assertEqual((len(trader.view()["trades"]), trader.view()["today"]["trades"]), (1, 1))
        self.settings(paper=True)
        self.assertEqual((trader.view()["trades"], trader.view()["today"]["trades"]), ([], 0))
        self.assertEqual(len(self.saved()["trades"]), 1)

    def test_the_same_event_sent_twice_is_booked_once(self):
        self.ready()
        self.round(events=[entered()])
        again = self.round(events=[entered(), exited()])
        self.assertEqual(again["got"], ["e1", "x1"])
        self.round(events=[entered(), exited()])
        self.assertEqual((self.saved()["trade"], len(self.saved()["trades"])), (None, 1))

    def test_a_loss_counts_against_the_day(self):
        self.ready()
        self.round(events=[entered(), exited(price=19950.25, why="Stop")])
        self.assertEqual(self.saved()["trades"][-1]["pnl"], -200.0)
        self.assertEqual(self.round()["settings"]["loss_left"], 300.0)
        self.assertEqual(trader.view()["today"]["pnl"], -200.0)

    def test_the_same_problem_is_mailed_once_until_the_owner_tries_again(self):
        def problem(name):
            self.round(events=[{"id": name, "kind": "problem", "time": time.time(), "text": "NinjaTrader shows no fill."}])

        self.ready()
        for name in ("p1", "p2", "p3"):
            problem(name)
        self.assertEqual([subject for subject, _body in self.mail], ["The account trader needs you"])
        trader.turn_on(self.board)
        problem("p4")
        self.assertEqual(len(self.mail), 2)

    def test_a_problem_while_off_is_shown_until_the_account_is_flat(self):
        self.ready()
        self.round(events=[entered()])
        trader.turn_off(self.board, close=True)
        self.round(events=[{"id": "p1", "kind": "problem", "time": time.time(), "text": "The trade could not be closed."}])
        self.round(events=[{"id": "c1", "kind": "closed_out", "time": time.time()}])
        self.assertEqual(trader.view()["status"]["level"], "bad")
        self.round(events=[exited()])
        self.assertEqual((trader.view()["status"]["title"], self.saved()["problem"]), ("Off", ""))

    def test_an_exit_the_desk_never_saw_the_entry_of_is_still_booked(self):
        self.ready()
        self.round(events=[exited(entry=20000.0, side=-1, qty=2, account="DEMO00-1234", contract="MNQ1!", signal="Night short", entry_time=time.time() - 60, price=19990.0)])
        trade = self.saved()["trades"][-1]
        self.assertEqual((trade["side"], trade["entry"], trade["pnl"]), ("short", 20000.0, 40.0))

    def test_a_warning_is_mailed_and_stops_nothing(self):
        self.ready()
        self.round(events=[
            {"id": "w1", "kind": "warning", "time": time.time(), "text": "NinjaTrader shows none on DEMO00-1234."},
            {"id": "w2", "kind": "warning", "time": time.time(), "text": "Not taken: Open long at 20,000.00.", "subject": "A trade was missed"},
        ])
        self.assertEqual(self.mail, [("Look at your account", "NinjaTrader shows none on account ending 1234."), ("A trade was missed", "Not taken: Open long at 20,000.00.")])
        self.assertEqual((self.saved()["problem"], self.saved()["on"]), ("", True))

    def test_a_trade_only_the_desk_still_knows_of_can_be_cleared(self):
        """The program's own file was lost. The owner presses Close, and it answers that the account is flat."""
        self.ready()
        self.round(events=[entered()])
        trader.turn_off(self.board, close=True)
        self.round(events=[{"id": "c0", "kind": "closed_out", "time": time.time(), "flat": False}])
        self.assertIsNotNone(self.saved()["trade"])
        trader.turn_off(self.board, close=True)
        self.round(events=[{"id": "c1", "kind": "closed_out", "time": time.time(), "flat": True}])
        self.assertEqual((self.saved()["trade"], self.saved()["closing"]), (None, False))
        self.assertIn("no longer knows the trade", self.mail[-1][1])
        trader.turn_on(self.board)

    def test_a_second_copy_of_the_program_is_told_to_wait(self):
        self.ready()
        answer = self.round(name="two")
        self.assertFalse(answer["ok"])
        self.assertNotIn("plan", answer)
        trader._program["seen"] -= trader.ALIVE_SECONDS + 1
        self.assertTrue(self.round(name="two")["ok"])

    def test_paper_and_the_account_never_share_a_position(self):
        self.ready()
        self.round(events=[entered()])
        book = book_module.load()
        self.assertEqual(book["positions"], {})
        row = live.executing_view(book)[0]
        self.assertEqual([row["position"][key] for key in ("mode", "account", "contract", "qty")], ["live", "the account ending 1234", "MNQ1!", 2])
        self.assertIn("long 2 MNQ1! from 20000.25 on the account ending 1234", " ".join(live.record_lines(book)))
        book_module.reset_paper()
        self.assertIsNotNone(self.saved()["trade"])

    def test_a_price_from_before_the_program_went_silent_is_not_shown(self):
        self.ready()
        self.round(events=[entered()])
        self.assertEqual(live.executing_view(book_module.load())[0]["position"]["last"], 20000.0)
        trader._program["seen"] -= trader.ALIVE_SECONDS + 1
        position = live.executing_view(book_module.load())[0]["position"]
        self.assertEqual((position["last"], position["pnl"], position["stop"]), (None, None, 19950.0))

    def test_every_desk_knows_of_the_accounts_open_trade(self):
        """They all said "No trade is open" while the account held one."""
        from futuresfund import discuss, session

        self.ready()
        self.round(events=[entered()])
        line = "Open trade: long 2 MNQ1! from 20,000.25 on the account ending 1234. Stop 19,950.00. Target 20,100.00."
        book = book_module.load()
        self.assertEqual(trader.open_line(book), line)
        view = book_module.snapshot()
        said = [book_module.live_mark_note(book, {"instrument": "MNQ1!", "price": 20000.0}, {}), book_module.firm_record(view), book_module.open_trade_brief(view), discuss._book_facts()]
        session._report_trade(self.board, {}, {"instrument": "MNQ1!"}, {"c": 20000.0})
        said.append(self.board.posts[-1][1])
        for words in said:
            self.assertIn(line, words)
            self.assertNotIn("No trade is open", words)
            self.assertNotIn("No position is open", words)
        self.round(events=[exited()])
        self.assertEqual(trader.report_lines(book_module.load())[1:], ["No trade is open on the account ending 1234.", "Trades closed there today: 1, of which 1 won. Together +$400.00."])

    def test_the_stop_the_script_declares_is_the_most_a_trade_may_risk(self):
        self.ready()
        settings = self.round()["settings"]
        # $1,000 on the script's NQ chart is 50 points, whichever contract the account trades.
        self.assertEqual((settings["points"], settings["point"], settings["root"], settings["tick"]), (50.0, 2.0, "MNQ", 0.25))


class PlanTests(Desk):
    def plan(self, count, minutes=()):
        series = bars(count)
        state = run_pine_live(SCRIPT, series, root="NQ", timeframe="5m", loss_cap=1000.0, inner={})
        broker = state["broker"]
        state["forming"] = live._forming(broker, list(minutes), 300)
        return trader.build_plan(state, series[-1].epoch, 300, list(minutes))

    def test_a_trade_at_the_bar_close_carries_its_stop_and_target(self):
        plan = self.plan(2)
        self.assertEqual(plan["trade"], {
            "key": f"{START + 300}/Again/close", "id": "Again", "signal": "Again long", "side": 1, "price": 100.0,
            "filled": START + 600, "inside": False, "stop": 95.0, "limit": 110.0,
        })
        self.assertEqual((plan["bar_end"], plan["seen_to"], plan["waiting"]), (START + 600, START + 600, []))

    def test_a_trade_the_script_closed_is_named_with_its_reason(self):
        plan = self.plan(5)
        self.assertIsNone(plan["trade"])
        done = plan["closed"][-1]
        self.assertEqual((done["key"], done["exit_signal"], done["exit_price"]), (f"{START + 300}/Again/close", "Wrong at once", 100.0))

    def test_waiting_orders_carry_the_side_the_price_and_the_exit(self):
        plan = self.plan(7)
        orders = {row["id"]: row for row in plan["waiting"]}
        self.assertEqual({(row["id"], row["side"], row["kind"], row["price"]) for row in plan["waiting"]}, {("Open", -1, "limit", 103.0), ("PL", 1, "stop", 104.5)})
        # 20 ticks of a quarter point is 5 points over the sell price, and 40 ticks is 10 under it.
        self.assertEqual((orders["Open"]["stop"], orders["Open"]["limit"]), (108.0, 93.0))
        self.assertEqual((orders["PL"]["stop"], orders["PL"]["limit"]), (94.0, None))
        self.assertEqual((orders["Open"]["key"], orders["Open"]["signal"]), (f"{START + 7 * 300}/Open/in", "Open short"))

    def test_an_order_filled_inside_the_forming_bar_becomes_the_trade(self):
        end = START + 7 * 300
        plan = self.plan(7, [(end, 100.0, 103.5, 100.0, 102.0)])
        # The key it had while it waited is the key of the trade.
        self.assertEqual((plan["trade"]["key"], plan["trade"]["side"], plan["trade"]["price"]), (f"{end}/Open/in", -1, 103.0))
        self.assertEqual((plan["trade"]["inside"], plan["trade"]["filled"], plan["seen_to"]), (True, end, end + 60))
        self.assertEqual((plan["trade"]["stop"], plan["trade"]["limit"]), (108.0, 93.0))

    def test_a_trade_opened_and_stopped_in_the_same_bar_is_listed_as_closed(self):
        end = START + 7 * 300
        plan = self.plan(7, [(end, 100.0, 109.0, 100.0, 108.5)])
        done = [row for row in plan["closed"] if row["key"] == f"{end}/Open/in"]
        self.assertEqual([(row["side"], row["price"], row["exit_price"], row["at"]) for row in done], [(-1, 103.0, 108.0, end)])

    def test_the_program_gets_the_plan_whether_it_is_on_or_off(self):
        self.settings()
        live.start(self.board, "nq")
        series = [{"t": bar.epoch, "o": bar.o, "h": bar.h, "l": bar.l, "c": bar.c, "v": bar.v} for bar in bars(7)]
        book = book_module.load()
        book["executing"][0].update({"started_epoch": START, "since": START})
        book_module.save(book)
        with mock.patch.object(live, "_execution_series", return_value=series), mock.patch.object(live, "_minutes", return_value=[]):
            live.evaluate(self.board, "nq")
        answer = self.round()
        self.assertFalse(answer["settings"]["on"])
        self.assertEqual(answer["plan"]["strategy"], "Two Exits")
        self.assertTrue(answer["plan"]["waiting"])
        json.dumps(answer)


    def test_a_plan_from_before_a_new_start_is_not_handed_out(self):
        """The card can hold another script by then."""
        self.ready()
        self.has_plan(waiting=[])
        self.assertIsNotNone(self.round()["plan"])
        trader.turn_off(self.board)
        live.stop(self.board, "nq")
        self.assertIsNone(self.round()["plan"])
        with mock.patch.object(live.time, "time", return_value=time.time() + 5):
            live.start(self.board, "nq")
        self.assertIsNone(self.round()["plan"])
        self.has_plan(waiting=[])
        self.assertIsNotNone(self.round()["plan"])


class WatchTests(Desk):
    """The Windows program tells the desk about its own problems. Nothing but this says that it is gone."""

    def look(self, *seconds, shut=False, running=False):
        with mock.patch.object(live, "halt_window", lambda now: shut), mock.patch.object(trader, "running", lambda now=None: True) if running else mock.patch.object(trader, "QUIET_SECONDS", 120.0):
            for after in seconds:
                trader.watch(self.board, time.time() + after)

    def test_the_owner_hears_once_that_nothing_can_be_traded(self):
        """The program runs and answers, so its silence is not what is wrong."""
        lost = [*GOOD, {"key": "position", "ok": False, "blocks": True, "text": "TradingView is not connected to a broker."}]
        now = int(time.time())
        for name, breaks, words in (
            ("check", lambda: self.round(checks=lost), "TradingView is not connected to a broker."),
            ("price", lambda: self.round(blind="There is no price in the TradingView window."), "There is no price in the TradingView window."),
            ("hole", lambda: self.has_plan(hole=[now - 9000, now - 3000]), "missing candles"),
            ("candles", lambda: self.has_plan(seen_to=now - 1200), "The desk has had no candle since"),
            ("script", lambda: trader.no_plan("nq", "The script stopped: line 12."), "The script stopped: line 12."),
        ):
            with self.subTest(name=name):
                self.tearDown()
                self.setUp()
                self.ready()
                self.has_plan()
                self.look(1, 200, 400, running=True)
                self.assertEqual(self.mail, [])
                breaks()
                self.look(0, 60, 119, running=True)
                self.assertEqual(self.mail, [])
                self.look(121, 500, 5000, running=True)
                self.assertEqual([subject for subject, _body in self.mail], ["The account trader cannot trade"])
                self.assertIn(f"The switch is on for the account ending 1234, but nothing new is traded.", self.mail[0][1])
                self.assertIn(words, self.mail[0][1])
                self.round()
                self.has_plan()
                self.look(0, 1, running=True)
                self.assertEqual([subject for subject, _body in self.mail], ["The account trader cannot trade", "The account trader is back"])

    def test_the_owner_hears_once_that_an_open_trade_cannot_be_followed(self):
        lost = {"lost": "TradingView cannot be read. DEMO00-1234 is gone.", "trade": {"stop": 19950.0, "limit": 20100.0, "stop_working": None}}
        gone = [{"key": "position", "ok": False, "blocks": True, "text": "TradingView is not connected to a broker."}]
        self.ready()
        self.has_plan()
        self.round(events=[entered()])
        self.look(0, 300, running=True)
        self.mail.clear()
        self.round(checks=gone, **lost)
        self.assertEqual(self.light(), ("bad", "On, but the open trade cannot be followed"))
        self.look(1, 100, running=True)
        self.assertEqual(self.mail, [])
        self.look(122, 200, 9000, running=True)
        self.assertEqual(self.mail, [("The open trade cannot be followed", (
            "A trade is open on the account ending 1234 and cannot be followed. TradingView cannot be read. account ending 1234 is gone. "
            "It cannot be seen now whether its stop is at the broker, or whether it is still open. Look at it now."
        ))])
        self.round(trade={"stop": 19950.0, "limit": 20100.0, "stop_working": True})
        self.look(0, 1, running=True)
        self.assertEqual((self.mail[1:], self.light()), ([("The account trader is back", "The account trader works again on the account ending 1234.")], ("ok", "On, in a trade")))

    def test_a_position_of_somebody_elses_is_mailed_also_after_another_trouble(self):
        """An order that a closed trade left behind keeps new trades away, and one day it opens a trade without a stop."""
        self.ready()
        self.has_plan()
        for text, position, mails in (("An order to sell 2 MNQ is still working on the account.", 0, 1), ("The account already holds 2 MNQ short that this program did not open.", -2, 2)):
            self.round(checks=[{"key": "position", "ok": False, "blocks": True, "text": text}], account={"broker": "Tradovate", "name": "DEMO00-1234", "position": position})
            self.look(0, 125, 300, 9000, running=True)
            self.assertEqual(len(self.mail), mails)
            self.assertIn(text, self.mail[-1][1])
        self.assertTrue(self.mail[-1][1].endswith("Look whether it has a stop."))

    def test_a_holiday_is_no_standstill(self):
        self.ready()
        with mock.patch.object(trader, "candle_due", lambda epoch, root=None: False):
            self.look(10, 300, 3600)
        self.assertEqual(self.mail, [])

    def test_a_problem_that_was_mailed_is_not_mailed_again_as_a_standstill(self):
        self.ready()
        self.has_plan()
        self.round(events=[{"id": "p1", "kind": "problem", "time": time.time(), "text": "It broke."}], checks=[{"key": "x", "ok": False, "blocks": True, "text": "It broke."}])
        self.look(0, 200, 900, running=True)
        self.assertEqual([subject for subject, _body in self.mail], ["The account trader needs you"])

    def test_a_silent_program_is_mailed_once_and_once_when_it_is_back(self):
        self.ready()
        self.has_plan()
        self.look(10, 60, 129)
        self.assertEqual(self.mail, [])
        self.look(140, 600, 3600)
        self.round()
        self.look(0, 1)
        self.assertEqual([subject for subject, _body in self.mail], ["The account trader is not running", "The account trader is back"])
        self.assertNotIn("DEMO00", str(self.mail))

    def test_nothing_is_mailed_while_it_is_off_or_the_market_is_shut(self):
        self.ready()
        self.look(10, 300, 900, shut=True)
        trader.turn_off(self.board)
        self.look(10, 300, 900)
        self.assertEqual(self.mail, [])


class HoursTests(unittest.TestCase):
    def test_short_days_are_the_exchange_calendar(self):
        """The same days NQV5 lists for 2026 and 2027, less Good Friday, when it does not trade at all."""
        listed = {
            2026: ["2026-01-19", "2026-02-16", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-11-27", "2026-12-24"],
            2027: ["2027-01-18", "2027-02-15", "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-11-26"],
        }
        from datetime import timedelta

        for year, days in listed.items():
            found = [day.isoformat() for day in (date(year, 1, 1) + timedelta(days=i) for i in range(365)) if trader.short_day(day) and day.weekday() < 5]
            self.assertEqual(found, days)

    def test_the_latest_moment_a_trade_may_be_held(self):
        def at(text):
            return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=ET).timestamp()

        for now, latest in (
            ("2026-12-22 10:00", "2026-12-22 16:45"),
            ("2026-12-22 19:00", "2026-12-23 16:45"),
            ("2026-12-24 04:00", "2026-12-24 12:56"),
            ("2026-12-23 20:00", "2026-12-24 12:56"),
        ):
            self.assertEqual(trader.flat_by(at(now)), int(at(latest)), now)


ALERT = """key=-;
command=place;
account= DEMO00-1234;
instrument=MNQH2027;
action={action};
qty=1;
order_type=market;
tif=day;
sync_strategy=true;
market_position={now};
prev_market_position={before};
out_of_sync=flatten;
price={price}
{told}"""


def alert(now="long", before="flat", price=20000.25, told="", action="buy"):
    return ALERT.format(now=now, before=before, price=price, told=told, action=action)


class AlertTests(Desk):
    def setUp(self):
        super().setUp()
        trader._alerts.clear()
        self.addCleanup(trader._alerts.clear)

    def test_the_owners_message_is_understood(self):
        self.assertTrue(trader.take_alert(alert(told="signal=Open long;\ndesk_stop=19950.25;\ndesk_target=20100.5")))
        said = trader.alerts_after(0)[0]
        self.assertEqual(
            (said["root"], said["accounts"], said["side"], said["prev"], said["qty"], said["price"], said["stop"], said["limit"], said["signal"]),
            ("MNQ", ["DEMO00-1234"], 1, 0, 1, 20000.25, 19950.25, 20100.5, "Open long"),
        )

    def test_a_message_whose_last_line_is_empty_has_no_stop(self):
        self.assertTrue(trader.take_alert(alert("flat", "short")))
        said = trader.alerts_after(0)[0]
        self.assertEqual((said["side"], said["prev"], said["stop"], said["limit"], said["signal"]), (0, -1, None, None, ""))

    def test_a_distance_is_not_taken_for_a_price(self):
        trader.take_alert(alert(told="stop_loss=50"))
        self.assertIsNone(trader.alerts_after(0)[0]["stop"])

    def test_the_same_message_again_counts_once_and_each_has_its_number(self):
        now = time.time()
        self.assertTrue(trader.take_alert(alert(), now))
        self.assertFalse(trader.take_alert(alert(), now + 3))
        self.assertTrue(trader.take_alert(alert("flat", "long"), now))
        self.assertTrue(trader.take_alert(alert(), now + 30))
        numbers = [said["n"] for said in trader.alerts_after(0)]
        self.assertEqual(numbers, sorted(set(numbers)))
        self.assertEqual(len(trader.alerts_after(numbers[0])), 2)

    def test_what_cannot_be_read_is_left_alone(self):
        for raw in ("", "hello", "account=x; instrument=MNQ1!; market_position=sideways", "{"):
            self.assertFalse(trader.take_alert(raw))
        self.assertEqual(trader.alerts_after(0), [])

    def test_the_choice_is_kept_and_told_to_the_program(self):
        self.assertEqual(self.settings(source="alerts")["source"], "alerts")
        told = self.round()["settings"]
        self.assertEqual((told["source"], told["alert_account"]), ("alerts", "DEMO00-1234"))
        self.settings(source="alerts", paper=True)
        told = self.round()["settings"]
        self.assertEqual((told["account"], told["alert_account"]), ("Paper Trading", "DEMO00-1234"))
        with self.assertRaises(ValueError):
            self.settings(source="guess")

    def test_on_waits_for_alerts_without_a_candle(self):
        self.settings(source="alerts")
        self.round()
        trader.turn_on(self.board)
        self.round(say="Waiting for TradingView's next alert.")
        with mock.patch.object(trader, "candle_due", return_value=True):
            self.assertEqual(self.light(), ("ok", "On, waiting for alerts"))


class ServerTests(Desk):
    def test_an_order_alert_reaches_the_waiting_program_at_once(self):
        trader._alerts.clear()
        self.addCleanup(trader._alerts.clear)
        word, answers = trader.program_key(), []

        def wait():
            body = {"after": 0}
            answers.append((self.client.post("/api/account-trader/alerts", json=body, headers={"X-Trader-Key": word}).json(), time.time()))

        self.assertEqual(self.client.post("/api/account-trader/alerts", json={"after": 0}).status_code, 403)
        self.assertEqual(self.client.post("/api/account-trader/alerts", json={"after": 0}, headers={"X-Trader-Key": word, "cf-ray": "1"}).status_code, 403)
        waiting = threading.Thread(target=wait)
        with mock.patch.object(self.server, "webhook_token", return_value="tok"), mock.patch.object(self.server, "_track_script_trade", return_value={}):
            waiting.start()
            time.sleep(0.3)
            self.assertEqual(answers, [])
            sent = time.time()
            self.assertEqual(self.client.post("/hooks/trades/wrong", content=alert()).status_code, 404)
            self.assertEqual(self.client.post("/hooks/trades/tok", content=alert()).status_code, 200)
            waiting.join(5)
        said, came = answers[0]
        self.assertEqual([row["side"] for row in said["alerts"]], [1])
        self.assertLess(came - sent, 1.0)

    def setUp(self):
        super().setUp()
        from fastapi.testclient import TestClient

        from futuresfund import server

        self.server = server
        self.client = TestClient(server.app, base_url="http://127.0.0.1:8788")

    def post(self, path, body, **headers):
        return self.client.post(path, json=body, headers={"X-Desk-Page": "1", **headers})

    def test_only_this_desks_page_on_this_computer_may_change_the_account(self):
        body = {"paper": False, "account": "DEMO00-1234", "strategy_id": "nq", "contract": "MNQ1!", "qty": 1}
        for headers in (
            {"cf-ray": "1"}, {"cf-connecting-ip": "1.2.3.4"}, {"Origin": "https://evil.example"}, {"Host": "evil.example"}, {"X-Desk-Page": ""},
        ):
            with self.subTest(headers=headers):
                for path, sent in (("/api/account-trader", body), ("/api/account-trader/switch", {"on": True}), ("/api/account-trader/switch", {"on": False}), ("/api/account-trader/trial", {})):
                    self.assertEqual(self.post(path, sent, **headers).status_code, 403)
        self.assertEqual(self.saved()["account"], "")
        answer = self.post("/api/account-trader", body, Origin="http://127.0.0.1:8788", Host="127.0.0.1:8788")
        self.assertEqual((answer.status_code, answer.json()["account"]), (200, "DEMO00-1234"))

    def test_only_this_desks_page_may_change_the_accounts_strategy(self):
        """Whoever changes its script decides what is bought."""
        self.settings()
        card = {"id": "nq", "instrument": "NQ1!", "timeframe": "5m", "title": "Mine", "text": SCRIPT.replace("close - 5", "close - 500")}
        asks = [("/api/active-strategies/nq", card), ("/api/active-strategies/nq/remove", None), ("/api/execution/nq/start", None), ("/api/execution/nq/stop", None), ("/api/active-strategies", {"strategies": [card]})]
        for headers in ({"cf-ray": "1"}, {"Host": "evil.example"}, {"Origin": "https://evil.example"}, {"X-Desk-Page": ""}):
            for path, body in asks:
                with self.subTest(path=path, headers=headers):
                    self.assertEqual(self.post(path, body, **headers).status_code, 403)
        self.assertEqual(book_module.load()["active_strategies"][0]["text"], SCRIPT)
        # The other cards are open to the phone as before, and this page may change them all.
        self.assertEqual(self.post("/api/active-strategies/ym", {**card, "id": "ym", "instrument": "YM1!"}, **{"cf-ray": "1", "X-Desk-Page": ""}).status_code, 200)
        self.assertEqual(self.post("/api/active-strategies/nq", card).status_code, 200)
        self.assertIn("close - 500", book_module.load()["active_strategies"][0]["text"])

    def test_the_public_address_cannot_choose_what_an_order_alert_trades(self):
        form = {"contract": "NQ1!", "account": "x", "account_size": "50000", "profit_target": "3000"}
        with mock.patch.object(self.server, "store_strategy") as store:
            answer = self.client.post("/api/research", data=form, files={"file": ("bars.csv", b"time,open")}, headers={"cf-ray": "1"})
            self.assertEqual(answer.status_code, 403)
            store.assert_not_called()

    def test_the_public_address_cannot_change_the_accounts_fees(self):
        """They count against the most it may lose in a day."""
        self.settings()
        with mock.patch("futuresfund.script_trades.add_account", return_value={}) as add, mock.patch("futuresfund.script_trades.view", return_value={}):
            body = {"account": "demo00-1234", "fee": 100}
            self.assertEqual(self.client.post("/api/script-trades/accounts", json=body, headers={"cf-ray": "1"}).status_code, 403)
            self.assertEqual(self.client.post("/api/script-trades/accounts/DEMO00-1234/remove", headers={"cf-ray": "1"}).status_code, 403)
            add.assert_not_called()
            self.assertEqual(self.client.post("/api/script-trades/accounts", json=body).status_code, 200)
            self.assertEqual(self.client.post("/api/script-trades/accounts", json={**body, "account": "Another"}, headers={"cf-ray": "1"}).status_code, 200)

    def test_the_board_never_shows_the_secret_of_the_alert_address(self):
        """Whoever has it can send the desk a false candle, and the board is on the public address."""
        from futuresfund import board as board_module

        with mock.patch.object(board_module, "webhook_token", return_value="tok-SECRET-123"):
            shown = board_module.Board()
            for write in (lambda: shown.post("Floor Trader", "https://a.example/hooks/tradingview/tok-SECRET-123", channel="Floor Trader"), lambda: shown.log("Floor Trader", "tok-SECRET-123")):
                write()
            self.assertNotIn("SECRET", json.dumps(shown.snapshot(), default=str))
            self.assertIn("(shown on the desk's own computer)", json.dumps(shown.snapshot(), default=str))

    def test_the_public_address_cannot_change_the_candles(self):
        with mock.patch("futuresfund.tv_bars.import_bars", return_value={"bars": 1}) as load:
            body = {"root": "NQ", "text": "time,open"}
            self.assertEqual(self.client.post("/api/bars/import", json=body, headers={"cf-ray": "1"}).status_code, 403)
            self.assertEqual(self.client.post("/api/bars/import", json=body, headers={"Host": "evil.example"}).status_code, 403)
            load.assert_not_called()
            self.assertEqual(self.client.post("/api/bars/import", json=body).status_code, 200)

    def test_a_refusal_says_why(self):
        answer = self.post("/api/account-trader/switch", {"on": True})
        self.assertEqual((answer.status_code, answer.json()["detail"]), (400, "Choose the account and save it first."))

    def test_the_first_question_ever_writes_the_word_the_program_looks_for(self):
        """Without the file the program sends nothing, and it can only learn the word from the file."""
        body, path = {"program": {"id": "one"}, "checks": GOOD}, Path(self.folder.name) / "account_trader.key"
        self.assertFalse(path.exists())
        self.assertEqual(self.client.post("/api/account-trader/exchange", json=body, headers={"cf-ray": "1"}).status_code, 403)
        self.assertFalse(path.exists())
        self.assertEqual(self.client.post("/api/account-trader/exchange", json=body, headers={"X-Trader-Key": ""}).status_code, 403)
        word = path.read_text(encoding="utf-8")
        self.assertEqual(self.client.post("/api/account-trader/exchange", json=body, headers={"X-Trader-Key": word}).status_code, 200)

    def test_the_program_needs_the_word_in_the_file(self):
        body = {"program": {"id": "one"}, "checks": GOOD}
        self.assertEqual(self.client.post("/api/account-trader/exchange", json=body).status_code, 403)
        self.assertEqual(self.client.post("/api/account-trader/exchange", json=body, headers={"X-Trader-Key": "guess"}).status_code, 403)
        word = trader.program_key()
        self.assertEqual(self.client.post("/api/account-trader/exchange", json=body, headers={"X-Trader-Key": word, "cf-ray": "1"}).status_code, 403)
        answer = self.client.post("/api/account-trader/exchange", json=body, headers={"X-Trader-Key": word})
        self.assertTrue(answer.json()["ok"])

    def test_the_public_page_shows_no_account_name(self):
        self.ready()
        self.round(events=[entered(), exited()])
        self.round(events=[entered(id="e2", order="o2")])
        here = self.client.get("/api/account-trader")
        self.assertEqual((here.json()["account"], here.json()["here"], here.json()["accounts"]), ("DEMO00-1234", True, ["DEMO00-1234"]))
        self.round(account={"broker": "Tradovate", "name": "DEMO00-1234"})
        self.assertEqual(self.client.get("/api/account-trader").json()["on_screen"]["name"], "DEMO00-1234")
        for headers in ({"cf-ray": "1"}, {"Host": "evil.example"}):
            outside = self.client.get("/api/account-trader", headers=headers)
            self.assertNotIn("DEMO00", outside.text)
            self.assertEqual((outside.json()["here"], outside.json()["account"]), (False, "account ending 1234"))
        for path in ("/api/book", "/api/state"):
            self.assertNotIn("DEMO00", self.client.get(path, headers={"cf-ray": "1"}).text, path)

    def test_no_message_that_leaves_the_page_has_an_account_name_in_it(self):
        """TradingView can be on an account the owner never typed here."""
        self.ready()
        words = "TradingView is on the account OTHER-77. Choose DEMO00-1234 in the list at the bottom of TradingView."
        self.round(account={"broker": "Tradovate", "name": "OTHER-77"}, checks=[{"key": "account", "ok": False, "blocks": True, "text": words}], events=[{"id": "p", "kind": "problem", "time": time.time(), "text": words}])
        told = "TradingView is on the account ending R-77. Choose account ending 1234 in the list at the bottom of TradingView."
        self.assertEqual([text for text in (self.mail[-1][1], self.board.posts[-1][1]) if told not in text], [])
        self.assertIn(words, trader.view()["problem"])
        outside = self.client.get("/api/account-trader", headers={"cf-ray": "1"}).text
        self.assertEqual([name for name in ("OTHER-77", "DEMO00") if name in outside], [])

    def test_an_old_page_with_the_paper_or_live_switch_is_told_to_reload(self):
        answer = self.client.post("/api/trading-mode", json={"mode": "live"})
        self.assertEqual((answer.status_code, answer.json()["detail"]), (404, "This page is out of date. Reload it."))

    def test_off_does_not_wait_behind_another_request(self):
        self.ready()
        busy = threading.Event()
        held = threading.Thread(target=lambda: self.server._execution("busy", lambda: busy.wait(10)), daemon=True)
        held.start()
        began = time.perf_counter()
        self.assertEqual(self.post("/api/account-trader/switch", {"on": False, "close": True}).status_code, 200)
        took = time.perf_counter() - began
        busy.set()
        held.join()
        self.assertLess(took, 5.0)
        self.assertFalse(self.saved()["on"])

    def test_the_page_learns_what_a_contract_can_lose(self):
        self.settings()
        self.assertEqual(self.client.get("/api/account-trader").json()["strategies"][0]["stop_dollars"], {"MNQ1!": 100.0, "NQ1!": 1000.0})

    def test_the_programs_rounds_stay_out_of_the_access_log(self):
        import logging

        def kept(path):
            record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', ("127.0.0.1", "POST", path, "1.1", 200), None)
            return all(each.filter(record) for each in logging.getLogger("uvicorn.access").filters)

        self.assertFalse(kept("/api/account-trader/exchange"))
        self.assertTrue(kept("/api/state"))


if __name__ == "__main__":
    unittest.main()

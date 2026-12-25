"""The Windows program that trades the owner's account: every decision, against a stand-in for the TradingView window with
the broker behind it, and one for NinjaTrader. What the window shows is followed by the real tv_account.Panel.
"""

import json
import tempfile
import unittest
import unittest.mock
from dataclasses import replace
from pathlib import Path

from desktop import trader
from desktop.trader import PAPER, Journal, Result, Trader
from desktop.tv_account import Order, Position
from desktop.uia import WindowError

BAR = 300
END = 1_798_100_400 - 1_798_100_400 % BAR   # a bar ends here
ACCOUNT = "DEMO0000000001"


class Floor:
    """Stands in for the TradingView window and the broker behind it. A market order fills at the price and the slip."""

    def __init__(self):
        self.on = False
        self.now = END + 10.0
        self.last = 20000.0
        self.held, self.paid = 0, None
        self.stop = self.limit = None
        self.listed: list[Order] = []   # the account's orders, as its lists show them
        self.number = 100
        self.presses: list = []
        self.prepared: list = []
        self.bad: list = []             # checks that fail
        self.slip = 0.25
        self.name = ACCOUNT
        self.refuse = ""                # the broker's words when it refuses
        self.silent = False             # the page still shows the account as it was
        self.blind = ""                 # why the account cannot be read
        self.no_stop = False            # the stop never works at the broker
        self.no_column = False          # the positions have no column for the stop
        self.doubts = ""                # why its price can be an old one
        self.press: Result | Exception | None = None      # what enter() answers instead of pressing
        self.busy: list[str] = []       # why the ticket cannot be set, once for each time it is tried
        self.moves: list[float] = []    # where the price goes while the ticket is being set, once for each time
        self.keeps = False              # a broker that leaves the stop and the target when a position is closed
        self.shut: Result | None = None     # what close() answers instead of closing
        self.stop_at: float | None = None   # where the broker puts the stop, when it is not where it was asked for
        self.twice = False              # the page sends the order once more
        self.late_stop: float | None = None   # the stop fills here while a close is on its way
        self.crosses: float | None = 0.0      # the close goes out all the same, so many seconds later. None: it is refused
        self.crossing: tuple | None = None
        self.kept: list[str] = []       # why the program wrote down what the window showed
        self.shown = Position(), []

    # The window.

    def follow(self, contract, account):
        self.contract = contract

    def look(self):
        if self.crossing and self.now >= self.crossing[0]:
            (_, side, qty), self.crossing = self.crossing, None
            self.fill(side, qty, "Market")
        if self.blind:
            raise WindowError(self.blind)
        if not self.silent:
            self.shown = Position(self.held, self.paid, None if self.no_column else self.stop), list(self.listed)
        return self.shown

    def holding(self):
        return self.look()[0]

    def orders(self):
        if not self.on:
            raise WindowError("The tab Orders is not showing. The program opens it once this is on.")
        return self.look()[1]

    @property
    def seen(self):
        return {"broker": "Tradovate", "name": self.name, "position": None if self.blind else self.holding().qty}

    def price(self):
        return self.last

    def doubt(self):
        return self.doubts

    def checks(self):
        return [{"key": "window", "ok": True, "blocks": True, "text": "TradingView is open."}, *self.bad]

    def prepare(self, side, qty, stop, limit):
        if not self.prepared or self.prepared[-1] != (side, qty, stop, limit):
            self.prepared.append((side, qty, stop, limit))
        return True

    def enter(self, side, qty, stop, limit, still):
        if self.busy:
            return Result("failed", self.busy.pop(0))
        if self.moves:
            self.last = self.moves.pop(0)
        if why := still(self.last) or self.doubts:
            return Result("passed", why)
        self.presses.append(("buy" if side > 0 else "sell", qty, stop, limit))
        if isinstance(self.press, Result):
            return self.press
        for _ in range(2 if self.twice else 1):
            self.trade(side, qty, stop, limit)
        if isinstance(self.press, Exception):
            raise self.press
        return Result("pressed")

    def close(self, side, qty):
        self.presses.append(("close", self.held))
        if self.shut is not None:
            return self.shut
        if not self.held:
            return Result("flat")
        assert self.held * side > 0 and abs(self.held) <= qty, "the window closes nothing else"
        if self.late_stop is not None:
            self.fill(-side, qty, "Stop", self.late_stop, self.stop_order)
            self.late_stop, self.held, self.paid = None, 0, None
            if self.crosses is not None:
                self.crossing = self.now + self.crosses, -side, qty
        else:
            self.fill(-side, abs(self.held), "Market")
        return Result("pressed")

    def keep(self, why):
        self.kept.append(why)

    # The broker.

    def trade(self, side, qty, stop, limit):
        if self.refuse:
            self.order(side, qty, "Market", "rejected", reason=self.refuse)
            return
        self.fill(side, qty, "Market")
        if not self.no_stop:
            self.stop, self.limit = stop if self.stop_at is None else self.stop_at, limit
            self.stop_order = self.order(-side, qty, "Stop", "working", stop=self.stop)
            self.limit_order = None if limit is None else self.order(-side, qty, "Limit", "working")

    def fill(self, side, qty, kind, price=None, number=None):
        price = price if price is not None else self.last + self.slip * side
        self.paid = price if not self.held else self.paid
        self.held += side * qty
        self.order(side, qty, kind, "filled", price=price, filled=qty, number=number)
        if not self.held:
            self.stop = self.limit = None
            if not self.keeps:
                self.cancel()

    def cancel(self):
        self.listed = [order if order.finished else replace(order, status="cancelled") for order in self.listed]

    def order(self, side, qty, kind, status, number=None, **more):
        if number is None:
            self.number += 1
            number = str(self.number)
        self.listed = [order for order in self.listed if order.id != number] + [Order(number, side, kind, qty, status, **more)]
        return number

    def goes(self, price):
        """The market trades at a price: the working stop and target fill as a broker fills them."""
        self.last = price
        side = 1 if self.held > 0 else -1
        if self.held and self.stop is not None and (price - self.stop) * side <= 0:
            self.fill(-side, abs(self.held), "Stop", price - self.slip * side, self.stop_order)
        elif self.held and self.limit is not None and (price - self.limit) * side >= 0:
            self.fill(-side, abs(self.held), "Limit", self.limit, self.limit_order)


class Ninja:
    """NinjaTrader on the same account: it shows what the account holds, unless a test says otherwise."""

    def __init__(self, floor):
        self.floor, self.asked, self.trouble, self.shows = floor, [], "", None

    def follow(self, account, root):
        self.asked.append((account, root))

    def poll(self):
        pass

    def problem(self):
        return self.trouble

    @property
    def position(self):
        return self.floor.held if self.shows is None else self.shows

    def stop(self, side):
        return self.floor.stop


class Case(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.floor = Floor()
        self.candle: float | None = None   # what the desk's newest minute closed at, when it is not the window's price
        self.told = []
        self.answer = {
            "settings": {
                "account": ACCOUNT.lower(), "strategy_id": "nq", "contract": "MNQ1!", "root": "MNQ", "qty": 2, "point": 2.0, "tick": 0.25, "points": 50.0,
                "loss_left": None, "on": True, "turn": 1, "turned_epoch": END - 600, "closing": False, "problem": "", "trial": None, "flat_by": END + 36000,
            },
            "plan": self.plan(),
            "why": "",
        }
        self.start()

    def tearDown(self):
        self.journal.db.close()
        self.folder.cleanup()

    def start(self):
        """The program starts, or starts again: only what is on disk is left of an earlier run."""
        self.journal = Journal(Path(self.folder.name) / "trader.sqlite")
        self.ninja = Ninja(self.floor)
        self.trader = Trader(self.floor, self.ninja, self.journal, clock=lambda: self.floor.now, tell=self.told.append)
        self.compared = False

    def restart(self):
        self.journal.db.close()
        self.start()

    def plan(self, bars=0, **changed):
        end = END + bars * BAR
        return {
            "strategy_id": "nq", "strategy": "NQV5", "bar": end - BAR, "bar_end": end, "width": BAR, "seen_to": end, "last": 20000.0, "tick": 0.25,
            "trade": None, "waiting": [], "now": [], "closed": [], **changed,
        }

    def waiting(self, side, kind, price, stop, limit, name="PL", bars=0):
        return {"key": f"{END + bars * BAR}/{name}/in", "id": name, "signal": f"{name} entry", "side": side, "kind": kind, "price": price, "stop": stop, "limit": limit}

    def taken(self, side, price, stop, limit, name="Again", bars=0, **changed):
        """A trade the script opened at the close of the plan's newest bar."""
        end = END + bars * BAR
        return {"key": f"{end - BAR}/{name}/close", "id": name, "signal": f"{name} entry", "side": side, "price": price, "filled": end, "inside": False, "stop": stop, "limit": limit, **changed}

    def desk(self, settings=None, **plan):
        """The desk's next answers."""
        if plan:
            self.answer["plan"] = {**self.answer["plan"], **plan}
        self.answer["settings"].update(settings or {})

    def run_for(self, seconds, price=None, *, silent_desk=False):
        """The market stands at a price, or moves there, while the program looks ten times a second."""
        if price is not None:
            self.floor.goes(price)
        for step in range(max(1, round(seconds * 10))):
            self.floor.now += 0.1
            if not silent_desk and step % 10 == 0:
                answer = json.loads(json.dumps(self.answer))
                if answer["plan"]:
                    answer["plan"]["last"] = self.trader.price if self.candle is None else self.candle
                self.trader.hear(answer)
                if not self.compared:   # in most tests the window's price is known to be the market's
                    self.compared = True
                    self.trader._agreed.append(True)
            if step % 40 == 20:
                self.trader.price_at = self.floor.now   # the price in the window ticks, even when it comes back to where it was
            self.trader.step()

    def events(self, kind=None):
        return [event for event in self.journal.events() if kind in (None, event["kind"])]

    def in_a_trade(self):
        """Long two from a buy stop at 20,010."""
        self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)])
        self.run_for(1, 20000.0)
        self.run_for(1, 20010.0)
        self.assertEqual(self.floor.held, 2)
        # A minute later the desk lists it too.
        key = f"{END}/PL/in"
        self.script = {"key": key, "id": "PL", "signal": "PL entry", "side": 1, "price": 20010.25, "filled": END, "inside": True, "stop": 19980.0, "limit": 20070.0}
        self.desk(waiting=[], trade=self.script, seen_to=END + 60)
        self.floor.presses.clear()


class EntryTests(Case):
    def test_a_buy_stop_is_pressed_once_when_the_price_reaches_it(self):
        self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)])
        self.run_for(5, 20009.75)
        self.assertEqual(self.floor.presses, [])
        self.assertIn("buy at 20,010.00", self.trader.say)
        self.run_for(5, 20010.0)
        self.assertEqual(self.floor.presses, [("buy", 2, 19980.0, 20070.0)])
        entered = self.events("entered")[0]
        self.assertEqual((entered["price"], entered["side"], entered["qty"], entered["stop"], entered["asked"]), (20010.25, 1, 2, 19980.0, 20010.0))
        self.assertEqual(self.trader.report()["trade"], {"stop": 19980.0, "limit": 20070.0, "stop_working": True})

    def test_a_sell_limit_is_pressed_when_the_price_rises_to_it(self):
        self.desk(waiting=[self.waiting(-1, "limit", 20020.0, 20050.0, 19960.0, "Open")])
        self.run_for(2, 20019.0)
        self.assertEqual(self.floor.presses, [])
        self.run_for(2, 20020.25)
        self.assertEqual(self.floor.presses, [("sell", 2, 20050.0, 19960.0)])

    def test_the_ticket_is_set_for_the_nearest_order_before_the_price_gets_there(self):
        self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0), self.waiting(-1, "stop", 19950.0, 19980.0, 19890.0, "PS")])
        self.run_for(1, 20005.0)
        self.run_for(1, 19960.0)
        self.assertEqual(self.floor.prepared, [(1, 2, 19980.0, 20070.0), (-1, 2, 19980.0, 19890.0)])
        self.assertEqual(self.floor.presses, [])

    def test_the_ticket_is_tried_out_once_after_the_switch_goes_on(self):
        self.run_for(5)
        self.assertEqual((self.floor.prepared, self.floor.presses), ([(1, 2, 19950.0, 20100.0)], []))
        self.floor.prepared.clear()
        self.run_for(5, 20001.0)
        self.assertEqual(self.floor.prepared, [])
        self.desk({"on": False, "turn": 2})
        self.run_for(5)
        self.assertEqual(self.floor.prepared, [])

    def test_an_entry_at_the_bar_close_is_taken_at_once_and_not_half_a_minute_later(self):
        self.desk(trade=self.taken(-1, 20000.0, 20030.0, 19940.0))
        self.run_for(1)
        self.assertEqual(self.floor.presses, [("sell", 2, 20030.0, 19940.0)])

    def test_an_entry_heard_of_too_late_is_let_go_and_said_so(self):
        self.floor.now = END + 31
        self.desk(trade=self.taken(-1, 20000.0, 20030.0, 19940.0))
        self.run_for(3)
        self.assertEqual(self.floor.presses, [])
        self.assertIn("Not taken: Again entry at 20,000.00. The desk heard of it", self.events("note")[0]["text"])
        self.assertEqual(len(self.events()), 1)

    def test_a_price_that_ran_away_is_not_chased_but_taken_when_it_comes_back(self):
        # The stop is 30 points away, so an entry may cost at most 3 points more than the script's.
        self.desk(trade=self.taken(1, 20000.0, 19970.0, 20090.0))
        self.run_for(5, 20003.25)
        self.assertEqual(self.floor.presses, [])
        self.run_for(1, 20003.0)
        self.assertEqual(self.floor.presses, [("buy", 2, 19970.0, 20090.0)])

    def test_a_price_that_never_came_back_is_let_go(self):
        self.desk(trade=self.taken(1, 20000.0, 19970.0, 20090.0))
        self.run_for(25, 20012.0)
        self.assertEqual((self.floor.presses, self.events("note")[0]["text"]), ([], "Not taken: Again entry at 20,000.00. The price was 12.00 points past 20,000.00."))

    def test_a_waiting_order_whose_trade_is_over_within_the_minute_is_let_go(self):
        """The price jumped past it, went to its target or its stop, and is back: the desk's next candle will say so."""
        for turn in (20041.0, 19974.0):
            with self.subTest(turn=turn):
                self.tearDown()
                self.setUp()
                self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19975.0, 20040.0)])
                self.run_for(1, 20000.0)
                self.run_for(1, 20020.0)
                self.run_for(1, turn)
                self.run_for(5, 20011.0)
                self.assertEqual(self.floor.presses, [])
        # At the next bar the script asks for it anew.
        self.floor.now = END + BAR + 3
        self.desk(**self.plan(1, waiting=[self.waiting(1, "stop", 20010.0, 19975.0, 20040.0, bars=1)]))
        self.run_for(1, 20011.25)
        self.assertEqual(self.floor.presses, [("buy", 2, 19975.0, 20040.0)])

    def test_the_price_is_looked_at_once_more_just_before_the_press(self):
        """Setting the ticket can take seconds. A trade may cost 3 points more than the script's when it is decided, and as
        much again by the press."""
        self.floor.moves = [20007.0]
        self.desk(trade=self.taken(1, 20000.0, 19970.0, 20090.0))
        self.run_for(5)
        self.assertEqual((self.floor.presses, self.events()), ([], []))
        self.floor.moves = [20005.0]
        self.run_for(1, 20001.0)
        self.assertEqual(self.floor.presses, [("buy", 2, 19970.0, 20090.0)])

    def test_a_stop_that_is_too_far_from_the_price_at_the_press_is_set_again(self):
        # 50 points is the most. The script's stop is 60 away, so it follows the price.
        self.floor.moves = [20004.0]
        self.desk(trade=self.taken(1, 20000.0, 19940.0, 20120.0))
        self.run_for(1)
        self.assertEqual(self.floor.presses, [("buy", 2, 19954.0, 20120.0)])

    def test_a_ticket_that_is_busy_for_a_moment_does_not_cost_the_trade(self):
        self.floor.busy = ["TradingView is open but does not answer."] * 3
        self.desk(trade=self.taken(1, 20000.0, 19970.0, 20090.0))
        self.run_for(2)
        self.assertEqual((self.floor.presses, self.trader.problem, [event["kind"] for event in self.events()]), ([("buy", 2, 19970.0, 20090.0)], "", ["entered"]))

    def test_the_reason_given_for_a_missed_entry_is_what_kept_it(self):
        """Not that the desk was late, when it was not."""
        self.floor.bad = [{"key": "ticket", "ok": False, "blocks": True, "text": "The order ticket could not be set."}]
        self.desk(trade=self.taken(1, 20000.0, 19970.0, 20090.0))
        self.run_for(28)
        self.floor.bad = []
        self.run_for(3)
        self.assertEqual((self.floor.presses, [event["text"] for event in self.events()]), ([], ["Not taken: Again entry at 20,000.00. The order ticket could not be set."]))

    def test_the_reason_is_told_when_the_price_kept_it_at_every_try(self):
        self.floor.doubts = "The price can be old."
        self.desk(trade=self.taken(1, 20000.0, 19970.0, 20090.0))
        self.run_for(31)
        self.assertEqual((self.floor.presses, [event["text"] for event in self.events()]), ([], ["Not taken: Again entry at 20,000.00. The price can be old."]))

    def test_the_owner_reads_when_nothing_can_be_traded(self):
        self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)])
        self.run_for(3, 20000.0)
        self.assertEqual([self.trader.report()[key] for key in ("stopped", "blind", "say")], [False, "", "Waiting to buy at 20,010.00."])
        self.desk({"loss_left": 100.0})
        self.run_for(1)
        self.assertEqual([self.trader.report()[key] for key in ("stopped", "blind", "say")], [
            True, "", "The script's next entry, to buy at 20,010.00, will not be taken. Its stop could lose $120 and today's limit leaves $100.",
        ])
        # Another one that fits is waited for.
        self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0), self.waiting(-1, "stop", 19950.0, 19960.0, 19890.0, "PS")])
        self.run_for(1)
        self.assertEqual([self.trader.report()[key] for key in ("stopped", "say")], [False, "Waiting to sell at 19,950.00."])
        with unittest.mock.patch.object(self.trader, "price_at", self.floor.now - 40):
            self.trader.step()
            report = self.trader.report()
        self.assertEqual((report["stopped"], report["blind"]), (True, "The price in the TradingView window has not moved for 40 seconds. If the chart there goes on, reload its tab."))

    def test_a_trade_as_good_as_stopped_or_finished_is_not_entered(self):
        for price in (19977.0, 20089.75):
            with self.subTest(price=price):
                self.desk(trade=self.taken(1, 20000.0 if price < 20000 else 20089.0, 19970.0, 20090.0))
                self.run_for(1, price)
                self.assertEqual(self.floor.presses, [])

    def test_the_stop_is_never_farther_than_the_scripts_own_dollars(self):
        # $1,000 on NQ is 50 points. The script's stop is 60 away, so it is set 50 from the price two ticks past the entry.
        self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19950.0, 20130.0)])
        self.run_for(1, 20005.0)
        self.run_for(1, 20010.0)
        self.assertEqual(self.floor.prepared, [(1, 2, 19960.5, 20130.0)])
        self.assertEqual(self.floor.presses, [("buy", 2, 19960.5, 20130.0)])

    def test_an_order_left_from_the_last_trade_holds_the_next_one_up_until_it_is_gone(self):
        self.floor.order(-1, 2, "Stop", "working", "7", stop=19950.0)
        self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)])
        self.run_for(3, 20010.0)
        self.assertEqual(self.floor.presses, [])
        self.floor.order(-1, 2, "Stop", "cancelled", "7", stop=19950.0)
        self.run_for(5)
        self.assertEqual(len(self.floor.presses), 1)

    def test_a_trade_that_could_pass_the_days_limit_is_not_taken(self):
        # 30 points on two micros is $120.
        self.desk({"loss_left": 119.0}, trade=self.taken(1, 20000.0, 19970.0, 20090.0))
        self.run_for(22)
        self.assertEqual(self.floor.presses, [])
        self.assertIn("today's limit leaves $119", self.events("note")[0]["text"])
        self.desk({"loss_left": 120.0}, trade=self.taken(1, 20000.0, 19970.0, 20090.0, "Other"))
        self.floor.now = END + 5
        self.run_for(1)
        self.assertEqual(len(self.floor.presses), 1)

    def test_a_waiting_order_ends_with_its_bar(self):
        self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)])
        self.floor.now = END + BAR + 1
        self.run_for(5, 20010.0)
        self.assertEqual(self.floor.presses, [])
        # The new bar's plan still wants it, and the price is still there.
        self.desk(**self.plan(1, waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0, bars=1)]))
        self.run_for(1)
        self.assertEqual(len(self.floor.presses), 1)

    def test_a_fill_the_window_missed_is_taken_from_the_desks_candle(self):
        row = {**self.taken(1, 20010.25, 19980.0, 20070.0, "PL"), "key": f"{END}/PL/in", "filled": END, "inside": True}
        self.floor.now = END + 64
        self.desk(trade=row, seen_to=END + 60)
        self.run_for(1, 20011.0)
        self.assertEqual(len(self.floor.presses), 1)

    def test_a_trade_that_was_over_before_it_was_heard_of_is_told(self):
        done = {**self.taken(1, 20010.25, 19980.0, 20070.0, "PL"), "exit_price": 20070.0, "exit_signal": "Target", "at": END + 60}
        self.desk({"turned_epoch": END + 1}, closed=[done])
        self.run_for(3)
        self.assertEqual(self.events(), [])   # it is from before the switch
        self.desk({"turned_epoch": END - 1})
        self.run_for(3)
        self.assertEqual((self.floor.presses, [event["text"] for event in self.events()]), ([], ["Not taken: PL entry at 20,010.25. It was over before this program heard of it."]))

    def test_a_trade_from_before_the_switch_is_never_joined(self):
        self.desk({"turned_epoch": END + 1}, trade=self.taken(1, 20000.0, 19970.0, 20090.0))
        self.run_for(3)
        self.assertEqual((self.floor.presses, self.events()), ([], []))

    def test_off_presses_nothing_and_notes_what_it_would_have_done(self):
        self.desk({"on": False}, waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)])
        self.run_for(3, 20010.5)
        self.assertEqual((self.floor.presses, self.floor.prepared), ([], []))
        self.assertEqual([(event["asked"], event["price"], event["side"]) for event in self.events()], [(20010.0, 20010.5, 1)])
        self.assertIn("Off, nothing is pressed", self.trader.say)

    def test_nothing_is_entered_blind(self):
        order = [self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)]
        cases = {
            "The ticket is closed.": lambda: self.floor.bad.append({"key": "ticket", "ok": False, "blocks": True, "text": "The ticket is closed."}),
            "looked at first": lambda: self.desk({"problem": "Something to be looked at first."}),
            "end of the session": lambda: self.desk({"flat_by": END + 40}),
            "already holds 1 MNQ long": lambda: setattr(self.floor, "held", 1),
            "An order to buy 1 MNQ is still working on the account": lambda: self.floor.order(1, 1, "Limit", "working"),
            "TradingView is on the account DEMO2": lambda: setattr(self.floor, "blind", "TradingView is on the account DEMO2."),
            "no candle since": lambda: setattr(self.floor, "now", END + 700),
            "not run the strategy": lambda: self.answer.update(plan=None),
        }
        for words, spoil in cases.items():
            with self.subTest(words=words):
                self.tearDown()
                self.setUp()
                self.desk(waiting=order)
                spoil()
                self.run_for(3, 20010.0)
                self.assertEqual(self.floor.presses, [])
                self.assertIn(words, self.trader.say)

    def test_nothing_is_entered_when_the_desk_or_the_price_stands_still(self):
        self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)])
        self.run_for(1, 20000.0)
        self.floor.goes(20010.0)
        self.floor.now += 6
        self.trader.step()
        self.assertIn("The desk has not answered", self.trader.say)
        self.trader.price_at = self.floor.now - 31
        self.trader.hear(self.answer)
        self.trader.step()
        self.assertIn("has not moved for 31 seconds", self.trader.say)
        self.assertEqual(self.floor.presses, [])


    def test_no_new_trade_on_a_chart_with_missing_candles(self):
        order = [self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)]
        self.desk(waiting=order, hole=[END - 20000, END - 3000])
        self.run_for(5, 20011.0)
        self.assertEqual(self.floor.presses, [])
        self.assertIn("no candles from", self.trader.say)
        # Filled in, the order is taken again.
        self.desk(waiting=order, hole=None)
        self.run_for(2, 20011.0)
        self.assertEqual([press[0] for press in self.floor.presses], ["buy"])


    def candles(self, *closes):
        """Minutes that end one after the other, each with the desk's candle ten seconds later."""
        for self.candle in closes:
            self.minute = getattr(self, "minute", END) + 60
            self.run_for(self.minute + 10 - self.floor.now, silent_desk=True)
            self.desk(**{"bar_end": self.minute, "seen_to": self.minute})
            self.run_for(2)

    def test_a_window_that_shows_the_market_late_gets_no_trade(self):
        self.candles(20000.75, 20012.0)
        self.assertEqual(self.trader._late, "")   # one odd candle is not enough
        self.candles(20013.0)
        row = next(row for row in self.trader.checks if row["key"] == "price")
        self.assertEqual((row["ok"], row["blocks"]), (False, True))
        self.assertIn("it stood at 20,000.00 and the desk's candle closed at 20,013.00", row["text"])
        order = {"key": f"{self.minute}/PL/in", "id": "PL", "signal": "PL entry", "side": 1, "kind": "stop", "price": 20000.0, "stop": 19970.0, "limit": 20060.0}
        self.desk(waiting=[order])
        self.run_for(3)
        self.assertEqual((self.floor.presses, self.trader.say), ([], row["text"]))
        self.candles(20000.0, 20000.0)
        self.assertEqual([press[0] for press in self.floor.presses], ["buy"])

    def test_the_first_trade_waits_until_the_price_has_been_compared(self):
        self.desk(waiting=[self.waiting(1, "stop", 20000.0, 19970.0, 20060.0)])
        self.compared, self.candle = True, 20012.0
        self.run_for(3)
        self.assertEqual((self.floor.presses, self.trader.say), ([], "The price in the window is first compared with the desk's next candle."))
        self.candle = 20000.0
        self.desk(seen_to=END + 1)
        self.run_for(1)
        self.assertEqual(len(self.floor.presses), 1)

    def test_a_title_without_a_price_is_a_failed_check(self):
        with unittest.mock.patch.object(self.floor, "price", return_value=None):
            self.run_for(3)
        row = next(row for row in self.trader.checks if row["key"] == "price")
        self.assertEqual((row["ok"], row["blocks"], row["text"]), (False, True, "There is no price in the TradingView window."))
        self.run_for(3)
        self.assertTrue(all(row["ok"] for row in self.trader.checks))

    def test_a_window_that_was_closed_is_not_compared_with_the_minutes_it_missed(self):
        self.run_for(1)
        self.floor.last, last = None, self.floor.last
        with unittest.mock.patch.object(self.floor, "goes"):
            self.run_for(100, silent_desk=True)
        self.floor.last = last
        self.candle = 20012.0
        self.desk(bar_end=END + 60, seen_to=END + 60)
        self.run_for(3)
        self.assertEqual(list(self.trader._agreed), [True])


class PressTests(Case):
    def setUp(self):
        super().setUp()
        self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)])

    def test_a_refusal_stops_new_trades_until_the_owner_tries_again(self):
        self.floor.refuse = "No maximum order quantity is currently in effect for this account"
        self.run_for(5, 20010.0)
        self.assertIn("No maximum order quantity", self.events("problem")[0]["text"])
        self.assertIsNone(self.trader.trade)
        self.desk(waiting=[self.waiting(1, "stop", 20009.0, 19980.0, 20070.0, "BL")])
        self.run_for(3)
        self.assertEqual(len(self.floor.presses), 1)
        self.floor.refuse = ""
        self.desk({"turn": 2, "turned_epoch": self.floor.now})
        self.run_for(1)
        # The refused entry stays refused. The next one is taken.
        self.assertEqual([press[0] for press in self.floor.presses], ["buy", "buy"])
        self.assertEqual(self.trader.trade.id, "BL")

    def test_a_ticket_that_cannot_be_set_is_tried_until_the_time_is_up_and_the_trade_told_as_missed(self):
        self.floor.busy = ["The ticket shows 1 contract, not 2."] * 5000
        self.desk(waiting=[], trade=self.taken(1, 20000.0, 19970.0, 20090.0))
        self.run_for(15)
        self.assertEqual((self.events(), self.trader.say), ([], "Again entry is not pressed yet. The ticket shows 1 contract, not 2."))
        self.run_for(10)
        self.assertEqual((self.floor.presses, self.trader.problem, self.trader.trade), ([], "", None))
        [missed] = self.events()
        self.assertEqual((missed["kind"], missed["subject"], missed["text"]), ("warning", "A trade was missed", "Not taken: Again entry at 20,000.00. The ticket shows 1 contract, not 2."))
        self.assertEqual(self.told.count("Again entry is not pressed yet. The ticket shows 1 contract, not 2."), 1)
        # The next one is taken as soon as it can be.
        self.floor.busy = []
        self.desk(**self.plan(1, trade=self.taken(-1, 20000.0, 20030.0, 19940.0, bars=1)))
        self.floor.now = END + BAR + 1
        self.run_for(3)
        self.assertEqual([press[0] for press in self.floor.presses], ["sell"])

    def test_an_order_tradingview_will_not_take_stops_new_trades(self):
        self.floor.press = Result("refused", "TradingView shows delayed prices for this market, so nothing is sent.")
        self.run_for(5, 20010.0)
        self.assertEqual((self.floor.held, len(self.floor.presses), self.trader.trade), (0, 1, None))
        self.assertIn("nothing was ordered. TradingView shows delayed prices", self.events("problem")[0]["text"])

    def test_a_press_that_ended_in_an_error_is_followed_and_not_repeated(self):
        self.floor.press = OSError("the window went away")
        with unittest.mock.patch("traceback.print_exc"):
            self.run_for(5, 20010.0)
        self.assertEqual((self.floor.held, len(self.floor.presses), self.trader.trade.state), (2, 1, "in"))

    def test_a_fill_that_shows_up_late_is_still_this_trade(self):
        self.run_for(1, 20000.0)
        self.floor.silent = True
        self.run_for(12, 20010.0)
        self.assertEqual((self.events(), len(self.floor.presses)), ([], 1))
        self.floor.silent = False
        self.run_for(1)
        self.assertEqual((self.trader.trade.state, self.trader.problem), ("in", ""))

    def test_no_sign_of_a_fill_stops_new_trades_and_keeps_watching(self):
        self.run_for(1, 20000.0)
        self.floor.silent = True
        self.run_for(20, 20010.0)
        self.assertIn("TradingView shows no fill", self.events("problem")[0]["text"])
        self.assertEqual(len(self.floor.presses), 1)
        self.floor.silent = False
        self.run_for(1)
        self.assertEqual((self.trader.trade.state, [event["kind"] for event in self.events()]), ("in", ["problem", "entered"]))

    def test_a_press_that_came_to_nothing_is_given_up(self):
        self.floor.press = Result("unsure", "TradingView did not say that it took the order. Order rejected: Order not confirmed.")
        self.run_for(20, 20010.0)
        self.assertIn("shows no fill. TradingView did not say that it took the order. Order rejected", self.events("problem")[0]["text"])
        self.assertEqual(self.trader.trade.state, "pressed")
        self.run_for(110)
        self.assertIsNone(self.trader.trade)

    def test_a_trade_stopped_out_before_it_was_seen_is_told_whole(self):
        self.run_for(1, 20000.0)
        self.floor.silent = True
        self.run_for(1, 20010.0)
        self.floor.goes(19980.0)
        self.floor.silent = False
        self.run_for(5)
        self.assertEqual([(event["kind"], event["price"]) for event in self.events()], [("entered", 20010.25), ("exited", 19979.75)])
        self.assertEqual((self.events("exited")[0]["why"], self.trader.trade), ("Stop", None))

    def test_an_order_that_went_out_twice_is_closed(self):
        """Both together risk twice what a trade may."""
        self.floor.twice = True
        self.run_for(2, 20010.0)
        self.assertEqual((self.floor.held, self.trader.trade.state), (4, "in"))
        self.run_for(3)
        self.assertEqual((self.floor.held, self.floor.presses[-1]), (0, ("close", 4)))
        self.assertIn("reached the broker twice", self.trader.problem)
        out = self.events("exited")[0]
        self.assertEqual((out["qty"], out["why"], out["price"]), (4, "The order went out twice", 20009.75))

    def test_a_trade_without_a_working_stop_is_closed(self):
        self.floor.no_stop = True
        self.run_for(5, 20010.0)
        self.assertEqual(self.floor.held, 2)
        self.run_for(5)
        self.assertEqual((self.floor.held, self.floor.presses[-1]), (0, ("close", 2)))
        self.assertEqual([event["kind"] for event in self.events()], ["entered", "problem", "exited"])
        self.assertEqual(self.events("exited")[0]["why"], "No stop at the broker")

    def test_a_trade_without_a_stop_that_cannot_be_closed_is_never_called_closed(self):
        self.floor.no_stop, self.floor.shut = True, Result("failed", "The position's Close button was not found.")
        self.run_for(40, 20010.0)
        self.assertEqual([event["text"] for event in self.events("problem")], [
            "The trade has no working stop at the broker, so it is being closed.",
            "The trade could not be closed (No stop at the broker). The position's Close button was not found. Close it yourself now.",
        ])
        self.assertEqual((self.floor.held, self.trader.problem, self.trader.report()["trade"]["stop_working"]), (2, self.events("problem")[1]["text"], False))


class HoldTests(Case):
    def setUp(self):
        super().setUp()
        self.in_a_trade()

    def test_the_stop_and_the_target_fill_at_the_broker(self):
        for price, why, paid in ((19980.0, "Stop", 19979.75), (20070.0, "Target", 20070.0)):
            with self.subTest(why=why):
                self.tearDown()
                self.setUp()
                self.run_for(3, price)
                out = self.events("exited")[0]
                self.assertEqual((out["why"], out["price"], out["entry"], out["qty"], out["side"]), (why, paid, 20010.25, 2, 1))
                self.assertEqual((self.floor.presses, self.trader.trade), ([], None))
                # The script may still list the trade. It is not entered again.
                self.run_for(3, 20010.0)
                self.assertEqual(self.floor.presses, [])

    def test_it_is_still_closed_on_a_chart_with_missing_candles(self):
        self.desk(trade=None, hole=[END - 20000, END - 3000], closed=[{**self.script, "exit_price": 20030.0, "exit_signal": "Under the middle", "at": END + 300}])
        self.run_for(2, 20030.0)
        self.assertEqual(self.floor.presses, [("close", 2)])

    def test_it_is_closed_when_the_script_closes_it(self):
        self.desk(trade=None, closed=[{**self.script, "exit_price": 20030.0, "exit_signal": "Under the middle", "at": END + 300}])
        self.run_for(2, 20030.0)
        self.assertEqual(self.floor.presses, [("close", 2)])
        out = self.events("exited")[0]
        self.assertEqual((out["why"], out["price"]), ("Under the middle", 20029.75))

    def test_a_stop_the_script_moved_is_kept_here(self):
        self.desk(trade={**self.script, "stop": 20005.0})
        self.run_for(3, 20005.25)
        self.assertEqual(self.floor.presses, [])
        self.run_for(1, 20005.0)
        self.assertEqual((self.floor.held, self.events("exited")[0]["why"]), (0, "Stop, where the script moved it"))

    def test_a_stop_the_broker_has_in_another_place_is_told_and_kept_here(self):
        for at, shown in ((19975.0, "19,975.00"), (19985.0, "19,985.00")):
            with self.subTest(at=at):
                Case.tearDown(self)
                Case.setUp(self)
                self.floor.stop_at = at
                self.in_a_trade()
                self.run_for(1)
                self.assertIn(f"The stop at the broker is at {shown}, not at the 19,980.00", self.events("problem")[0]["text"])
                self.assertEqual(self.floor.held, 2)
        Case.tearDown(self)
        Case.setUp(self)
        self.floor.stop_at = 19975.0
        self.in_a_trade()
        self.run_for(1, 19980.0)
        self.assertEqual((self.floor.held, self.events("exited")[0]["why"]), (0, "Stop"))

    def test_a_target_that_fills_in_parts_leaves_the_rest_with_the_program(self):
        self.floor.order(-1, 2, "Limit", "working", self.floor.limit_order, filled=1, price=20070.0)
        self.floor.held = 1
        self.run_for(6)
        self.assertEqual((self.trader.problem, self.trader.trade.state), ("", "in"))
        self.desk(trade=None, closed=[{**self.script, "exit_price": 20030.0, "exit_signal": "Out", "at": END + 300}])
        self.run_for(2, 20050.0)
        out = self.events("exited")[0]
        self.assertEqual((self.floor.presses, out["price"], out["why"]), ([("close", 1)], (20070.0 + 20049.75) / 2, "Out"))

    def test_a_close_the_script_asked_for_at_the_next_open_is_made_now(self):
        self.desk(**self.plan(1, trade=self.script, now=[{"kind": "close", "id": "PL", "signal": "Time is up"}]))
        self.run_for(1, 20020.0)
        self.assertEqual((self.floor.presses, self.events("exited")[0]["why"]), ([("close", 2)], "Time is up"))

    def test_a_target_the_script_moved_closer_is_kept_here(self):
        self.desk(trade={**self.script, "limit": 20040.0})
        self.run_for(1, 20040.0)
        self.assertEqual((self.floor.held, self.events("exited")[0]["why"]), (0, "Target"))

    def test_a_target_the_price_stays_at_without_a_fill_is_closed(self):
        self.floor.limit = 20070.25   # the broker's queue: the order at 20,070 did not fill at the touch
        self.run_for(2, 20070.0)
        self.run_for(1, 20068.0)
        # The price left it, so the wait starts anew. Its own order may be filling at this very moment.
        self.run_for(2.5, 20070.0)
        self.assertEqual(self.floor.presses, [])
        self.run_for(1)
        self.assertEqual((self.floor.presses, self.events("exited")[0]["why"]), ([("close", 2)], "Target"))

    def test_a_stop_the_price_went_through_without_a_fill_is_closed(self):
        self.floor.stop_order = None
        self.floor.goes = lambda price: setattr(self.floor, "last", price)   # the broker fills nothing
        self.run_for(2.5, 19979.0)
        self.run_for(1, 19981.0)
        self.run_for(2.5, 19979.0)
        self.assertEqual(self.floor.presses, [])
        self.run_for(1)
        self.assertEqual((self.floor.presses, self.events("exited")[0]["why"]), ([("close", 2)], "Stop passed without a fill"))

    def test_a_price_that_can_be_old_closes_nothing(self):
        """The window's title can say a price of long ago when this program starts again, or when another tab comes to the front."""
        self.floor.goes = lambda price: setattr(self.floor, "last", price)   # the broker fills nothing
        self.floor.doubts = "The price can be old."
        self.restart()
        self.desk(trade={**self.script, "stop": 20000.0})   # the script has moved it
        for price in (20080.0, 19970.0):
            self.run_for(8, price)
        self.assertEqual((self.floor.presses, self.trader.trade.state), ([], "in"))
        self.floor.doubts = ""
        self.run_for(0.5)
        self.assertEqual((self.floor.presses, self.events("exited")[0]["why"]), ([("close", 2)], "Stop, where the script moved it"))

    def test_a_trade_the_script_never_took_is_closed(self):
        self.desk(trade=None, waiting=[], seen_to=END + 60)
        self.run_for(30)
        self.assertEqual(self.floor.presses, [])   # the desk has not seen the minutes after the fill yet
        self.desk(seen_to=END + 180)
        self.run_for(1)
        self.assertEqual((self.floor.presses, self.events("exited")[0]["why"]), ([("close", 2)], "The script is not in this trade"))

    def test_a_trade_the_script_still_wants_is_held_and_matched_when_it_comes(self):
        """The window's price can touch a level a tick before the desk's candles do."""
        self.desk(**self.plan(1, seen_to=END + 360, trade=None, waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0, bars=1)]))
        self.run_for(5)
        self.assertEqual(self.floor.presses, [])
        late = {**self.script, "key": f"{END + BAR}/PL/in", "filled": END + BAR}
        self.desk(waiting=[], trade=late)
        self.run_for(5)
        self.desk(trade=None, closed=[{**late, "exit_price": 20030.0, "exit_signal": "Out", "at": END + 600}])
        self.run_for(2)
        self.assertEqual((self.floor.presses, self.events("exited")[0]["why"]), ([("close", 2)], "Out"))
        self.desk(trade=late, closed=[])
        self.run_for(2)
        self.assertEqual(len(self.floor.presses), 1)   # and it is not entered as a new trade

    def test_a_trade_the_desk_lists_a_bar_later_is_not_called_missed(self):
        """The window's price touched the order in the last second of a bar, and the trade is over when the desk lists it."""
        self.run_for(3, 19980.0)
        self.assertEqual((self.trader.trade, self.events("exited")[0]["why"]), (None, "Stop"))
        late = {**self.script, "key": f"{END + BAR}/PL/in", "filled": END + BAR, "exit_price": 19980.0, "exit_signal": "Stop", "at": END + BAR + 60}
        self.desk(**self.plan(1, closed=[late]))
        self.floor.now = self.trader.price_at = END + BAR + 65
        self.run_for(2, 19985.0)
        self.assertEqual((self.trader.say, self.events("note")), ("Waiting for the script's next entry.", []))
        self.desk(**self.plan(1, closed=[{**self.script, "exit_price": 19980.0, "exit_signal": "Stop", "at": END + 60}, {**late, "key": f"{END + BAR}/PL/2"}]))
        self.run_for(2)
        self.assertIn("It was over before this program heard of it.", self.events("note")[0]["text"])   # the script had two, and this is the other one

    def test_the_other_side_is_entered_after_the_close(self):
        self.floor.now = END + BAR + 4
        self.desk(**self.plan(1, trade=self.taken(-1, 20010.0, 20040.0, 19950.0, bars=1), closed=[{**self.script, "exit_price": 20010.0, "exit_signal": "Turned", "at": END + 600}]))
        self.run_for(4, 20010.0)
        self.assertEqual(self.floor.presses, [("close", 2), ("sell", 2, 20040.0, 19950.0)])
        self.assertEqual((self.floor.held, [event["kind"] for event in self.events()]), (-2, ["entered", "exited", "entered"]))
        self.assertEqual(self.trader.trade.price, 20009.75)

    def test_the_other_side_waits_until_the_last_trade_is_counted_against_the_days_limit(self):
        self.floor.now = END + BAR + 4
        self.desk({"loss_left": 150.0}, **self.plan(1, trade=self.taken(-1, 20010.0, 20040.0, 19950.0, bars=1), closed=[{**self.script, "exit_price": 20010.0, "exit_signal": "Turned", "at": END + 600}]))
        self.run_for(4, 20010.0)
        self.assertEqual((self.floor.presses, self.trader.say), ([("close", 2)], "Waiting for the script's next entry."))
        self.answer["got"] = [event["id"] for event in self.events()]   # the desk has booked it
        self.desk({"loss_left": 32.0})
        self.run_for(3)
        self.assertEqual(self.floor.presses, [("close", 2)])
        self.desk({"loss_left": 150.0})
        self.run_for(3)
        self.assertEqual(self.floor.presses, [("close", 2), ("sell", 2, 20040.0, 19950.0)])

    def test_the_owner_closing_it_by_hand_is_not_fought(self):
        self.run_for(2)
        self.floor.close(1, 2)
        self.floor.presses.clear()
        self.run_for(5)
        self.assertEqual((self.floor.presses, self.events("exited")[0]["why"]), ([], "Closed by hand"))

    def test_the_owner_adding_to_it_makes_it_the_owners(self):
        for wait, more, held in ((2, 1, 3), (2, 3, 5), (30, 2, 4)):   # the last is as much again, but long after the press
            with self.subTest(more=more):
                self.tearDown()
                self.setUp()
                self.run_for(wait)
                self.floor.fill(1, more, "Market")
                self.run_for(6)
                self.assertIn(f"now holds +{held} MNQ", self.events("problem")[0]["text"])
                self.desk(trade=None, closed=[{**self.script, "exit_price": 20030.0, "exit_signal": "Out", "at": END + 300}])
                self.run_for(5)
                self.assertEqual((self.floor.presses, self.floor.held), ([], held))

    def test_off_leaves_the_trade_to_the_owner(self):
        self.desk({"on": False, "turn": 2})
        self.desk(trade=None, closed=[{**self.script, "exit_price": 20030.0, "exit_signal": "Out", "at": END + 300}])
        self.run_for(5)
        self.assertEqual((self.floor.presses, self.floor.held), ([], 2))
        self.run_for(3, 19980.0)
        out = self.events("exited")[0]
        self.assertEqual((out["why"], out["price"]), ("Stop", 19979.75))
        self.run_for(1)
        self.assertFalse(self.floor.on)

    def test_a_stop_left_behind_after_off_is_told(self):
        """It would open a new trade when the market gets there, and nobody else would notice."""
        self.floor.keeps = True
        self.desk({"on": False, "closing": True, "turn": 2})
        self.run_for(3)
        self.assertEqual((self.floor.held, len(self.events("exited"))), (0, 1))
        self.desk({"closing": False})
        self.run_for(50)
        self.assertEqual((self.events("problem"), self.floor.on), ([], True))
        self.run_for(15)
        self.assertEqual([event["text"] for event in self.events("problem")], ["An order to sell 2 MNQ is still working on the account. Cancel it in TradingView."])
        self.run_for(1)
        self.assertFalse(self.floor.on)

    def test_a_stop_that_goes_a_moment_after_the_trade_is_no_news(self):
        self.floor.keeps = True
        self.desk({"on": False, "closing": True, "turn": 2})
        self.run_for(3)
        self.desk({"closing": False})
        self.run_for(10)
        self.floor.cancel()
        self.run_for(70)
        self.assertEqual((self.events("problem"), self.floor.on), ([], False))

    def test_the_owner_hears_when_it_cannot_be_seen_whether_a_stop_is_left(self):
        self.desk({"on": False, "closing": True, "turn": 2})
        self.run_for(4)
        self.assertEqual(self.floor.held, 0)
        self.tearDown()
        self.setUp()
        self.desk({"on": False, "closing": True, "turn": 2})
        while not self.events("exited"):
            self.run_for(0.1)
        self.desk({"closing": False})
        self.floor.blind = "TradingView is not connected to a broker."
        self.run_for(65)
        self.assertEqual([event["text"] for event in self.events("problem")], [
            "The trade is over, and it cannot be seen whether its stop and its target are gone. TradingView is not connected to a broker. Look at the orders in TradingView.",
        ])

    def test_a_close_asked_for_on_another_size_is_refused_aloud(self):
        self.run_for(1)
        self.floor.fill(1, 1, "Market")
        self.run_for(6)
        self.assertIn("now holds +3 MNQ", self.trader.problem)
        self.desk({"on": False, "closing": True, "turn": 2})
        self.run_for(3)
        self.assertEqual((self.floor.presses, self.floor.held), ([], 3))
        self.assertEqual(self.trader.problem, "The account holds 3 MNQ long, and this program opened 2. It closes nothing that it did not open, so close it yourself now.")

    def test_off_with_a_close_closes_it_even_after_it_was_left(self):
        for first in ({}, {"on": False, "turn": 2}):
            with self.subTest(first=first):
                self.tearDown()
                self.setUp()
                self.desk(first)
                self.run_for(2)
                self.desk({"on": False, "closing": True, "turn": 3})
                self.run_for(2)
                self.assertEqual((self.floor.held, self.events("exited")[0]["why"]), (0, "Closed from the desk's page"))

    def test_a_close_asked_for_before_the_fill_is_known_closes_it(self):
        Case.tearDown(self)
        Case.setUp(self)
        self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)])
        self.run_for(1, 20000.0)
        self.floor.silent = True
        self.run_for(1, 20010.0)
        self.desk({"on": False, "closing": True, "turn": 2})
        self.run_for(5)
        self.assertEqual((self.floor.held, self.events("closed_out")), (2, []))
        self.floor.silent = False
        self.run_for(2)
        self.assertEqual((self.floor.held, self.events("exited")[0]["why"]), (0, "Closed from the desk's page"))

    def test_a_close_with_nothing_open_is_answered_once(self):
        Case.tearDown(self)
        Case.setUp(self)
        self.desk({"on": False, "closing": True, "turn": 2})
        self.run_for(5)
        self.assertEqual((len(self.events("closed_out")), self.floor.presses, self.events("problem")), (1, [], []))
        self.assertTrue(self.events("closed_out")[0]["flat"])
        self.desk({"turn": 3})
        self.run_for(5)
        self.assertEqual(len(self.events("closed_out")), 2)

    def test_a_close_never_touches_a_position_the_program_did_not_open(self):
        Case.tearDown(self)
        Case.setUp(self)
        self.floor.fill(-1, 3, "Market")
        self.desk({"on": False, "closing": True, "turn": 2})
        self.run_for(5)
        self.assertEqual((self.floor.held, self.floor.presses, [event["flat"] for event in self.events("closed_out")]), (-3, [], [False]))
        self.assertIn("holds 3 MNQ short that this program did not open", self.events("problem")[0]["text"])

    def test_with_the_desk_gone_it_holds_the_trade_and_ends_it_before_the_close(self):
        self.answer["settings"]["flat_by"] = self.floor.now + 100
        self.run_for(1)
        self.run_for(60, silent_desk=True)
        self.assertEqual((self.floor.presses, self.floor.held), ([], 2))
        self.run_for(60, silent_desk=True)
        self.assertEqual((self.floor.presses, self.events("exited")[0]["why"]), ([("close", 2)], "Out before the end of the session"))

    def test_a_close_that_fails_is_tried_again_and_told(self):
        self.floor.shut = Result("failed", "The Positions tab is not on the screen.")
        self.desk(trade=None, closed=[{**self.script, "exit_price": 20030.0, "exit_signal": "Out", "at": END + 300}])
        self.run_for(10)
        self.assertIn("Close it yourself now", self.events("problem")[0]["text"])
        self.assertEqual((len(self.floor.presses), self.floor.held), (2, 2))
        self.run_for(50)
        self.assertEqual((len(self.floor.presses), self.floor.held), (10, 2))
        self.floor.shut = None
        self.run_for(10)
        self.assertEqual((self.floor.held, self.events("exited")[0]["why"]), (0, "Out"))
        self.assertEqual([event["kind"] for event in self.events()], ["entered", "problem", "exited", "problem"])
        self.assertEqual(self.trader.problem, "The trade could not be closed at first, and it is closed now. Look at the account in TradingView, then press Try again.")

    def test_a_close_that_tradingview_refuses_is_told_at_once_and_tried_again(self):
        self.floor.shut = Result("refused", "Failed to close position: Off trading session.")
        self.desk(trade=None, closed=[{**self.script, "exit_price": 20030.0, "exit_signal": "Out", "at": END + 300}])
        self.run_for(1)
        self.assertIn("Off trading session. Close it yourself now.", self.events("problem")[0]["text"])
        self.run_for(60)
        self.assertEqual((len(self.floor.presses), self.floor.held), (5, 2))   # and no more: the owner was told
        # A press on Close is one more reason to try.
        self.floor.shut = None
        self.desk({"on": False, "closing": True, "turn": 2})
        self.run_for(2)
        self.assertEqual((len(self.floor.presses), self.floor.held), (6, 0))
        self.assertEqual([event["kind"] for event in self.events()][-2:], ["exited", "closed_out"])

    def test_off_ends_a_close_that_does_not_succeed(self):
        """The page asks whether the trade is to stay open, and says that the desk does nothing more with it."""
        self.floor.shut = Result("refused", "Failed to close position: Off trading session.")
        self.desk(trade=None, closed=[{**self.script, "exit_price": 20030.0, "exit_signal": "Out", "at": END + 300}])
        self.run_for(3)
        self.desk({"on": False, "turn": 2})
        self.run_for(2)
        self.floor.shut = None
        self.run_for(30)
        self.assertEqual((len(self.floor.presses), self.floor.held, self.trader.trade.state), (1, 2, "left"))
        self.assertEqual(self.events("note")[-1]["text"], "The open trade is yours now. Its stop is at 19,980.00 at the broker.")
        self.desk({"closing": True, "turn": 3})
        self.run_for(2)
        self.assertEqual((self.floor.held, self.events("exited")[0]["why"]), (0, "Closed from the desk's page"))

    def test_a_close_that_crosses_the_stop_does_not_leave_a_trade_the_other_way(self):
        """A broker that closes with an order the other way does that also when the stop has just filled."""
        for later in (0.0, 0.3, 1.0, 3.0, 8.0):
            with self.subTest(later=later):
                self.tearDown()
                self.setUp()
                self.floor.late_stop, self.floor.crosses = 19979.75, later
                self.desk(trade=None, closed=[{**self.script, "exit_price": 19980.25, "exit_signal": "Out", "at": END + 300}])
                self.run_for(later + 3, 19980.25)
                self.assertEqual((self.floor.held, self.floor.presses), (0, [("close", 2), ("close", -2)]))
                self.assertIn("opened a trade the other way", self.events("problem")[0]["text"])
                self.assertEqual((len(self.events("exited")), self.trader.trade), (1, None))

    def test_a_close_that_the_stop_was_faster_than_is_waited_for_and_then_forgotten(self):
        self.floor.late_stop, self.floor.crosses = 19979.75, None
        self.desk(trade=None, closed=[{**self.script, "exit_price": 19980.25, "exit_signal": "Out", "at": END + 300}])
        self.run_for(8, 19980.25)
        self.assertEqual((self.floor.held, self.events("exited"), self.trader.say), (0, [], "The trade is over. Its close may still be on the way, so this waits a few seconds."))
        self.run_for(4)
        out = self.events("exited")
        self.assertEqual((len(out), out[0]["price"], out[0]["why"], self.trader.trade, self.trader.problem), (1, 19979.75, "Stop", None, ""))
        self.assertEqual(self.floor.presses, [("close", 2)])

    def test_an_end_that_the_list_of_orders_does_not_show(self):
        self.run_for(5)
        self.floor.goes(19980.0)
        self.floor.listed = []
        self.run_for(9)
        self.assertEqual(self.events("exited"), [])
        self.run_for(3)
        self.assertEqual((self.events("exited")[0]["why"], self.trader.trade), ("Closed, exit price not seen in TradingView", None))
        # The table may also have been empty for all that time, with the trade still there. So the owner is asked to look.
        self.assertEqual(self.trader.problem, "TradingView shows no MNQ position any more, and no order that closed it. Look whether the trade is still open.")

    def test_a_table_that_is_empty_for_a_moment_does_not_end_the_trade(self):
        self.run_for(5)
        self.floor.held, held = 0, self.floor.held
        self.run_for(2)
        self.floor.held = held
        self.run_for(5)
        self.assertEqual((self.events("exited"), self.trader.trade.state, self.trader.problem), ([], "in", ""))

    def test_the_stop_is_found_among_the_orders_when_the_positions_do_not_show_it(self):
        Case.tearDown(self)
        Case.setUp(self)
        self.floor.no_column = True
        self.in_a_trade()
        self.run_for(20)
        self.assertEqual((self.trader.report()["trade"]["stop_working"], self.floor.held, self.trader.problem), (True, 2, ""))
        Case.tearDown(self)
        Case.setUp(self)
        self.floor.no_column = self.floor.no_stop = True
        self.in_a_trade()
        self.floor.order(-1, 2, "Stop", "inactive", stop=19980.0)   # it waits for something and protects nothing
        self.run_for(20)
        self.assertEqual((self.floor.held, self.events("exited")[0]["why"]), (0, "No stop at the broker"))

    def test_a_trade_still_ends_when_the_account_cannot_be_read(self):
        """The owner has another tab of the panel open, or TradingView has lost the broker for a moment."""
        for asks, why in (
            ({"settings": {"flat_by": 0}}, "Out before the end of the session"),
            ({"settings": {"on": False, "closing": True, "turn": 2}}, "Closed from the desk's page"),
            ({"trade": None, "closed": [{"exit_signal": "Out"}]}, "Out"),
        ):
            with self.subTest(why=why):
                self.tearDown()
                self.setUp()
                self.run_for(5)
                self.floor.blind = "TradingView is not connected to a broker."
                self.run_for(10)
                self.assertEqual((self.floor.presses, self.trader.trade.state, self.trader.problem), ([], "in", ""))
                self.assertIn("TradingView cannot be read at this moment. TradingView is not connected", self.trader.say)
                if "closed" in asks:
                    asks = {**asks, "closed": [{**self.script, "exit_price": 20030.0, "at": END + 300, **asks["closed"][0]}]}
                self.desk(**asks)
                self.run_for(1)
                self.assertEqual(self.floor.presses, [("close", 2)])
                self.floor.blind = ""
                self.run_for(5)
                self.assertEqual((self.floor.presses, self.trader.trade, self.events("exited")[0]["why"]), ([("close", 2)], None, why))

    def test_the_owner_hears_of_a_trade_that_cannot_be_seen(self):
        """The desk mails what this program reports. Nothing has to be pressed when it is over."""
        self.floor.blind = "The table is still loading."
        self.run_for(9)
        self.assertEqual(self.trader.report()["lost"], "")
        self.run_for(3)
        self.assertEqual(self.trader.report()["lost"], "TradingView cannot be read. The table is still loading.")
        self.assertIsNone(self.trader.report()["trade"]["stop_working"])   # not known, which is not the same as gone
        self.run_for(150)
        self.floor.blind = ""
        self.run_for(2)
        self.assertEqual((self.trader.report()["lost"], self.trader.problem, self.floor.presses), ("", "", []))
        self.run_for(5, 19980.0)
        self.desk(trade=None, closed=[{**self.script, "exit_price": 19980.0, "exit_signal": "Stop", "at": END + 300}], waiting=[self.waiting(-1, "stop", 19970.0, 20000.0, 19910.0, "PS")])
        self.run_for(5, 19970.0)
        self.assertEqual(self.floor.presses, [("sell", 2, 20000.0, 19910.0)])   # the next trade is taken

    def test_the_owner_hears_that_candles_stopped_during_a_trade(self):
        """Without them the strategy never says when it closes the trade."""
        self.run_for(200)
        self.assertEqual(self.trader.report()["lost"], "")
        self.run_for(150)
        self.assertIn("The desk has had no candle since", self.trader.report()["lost"])
        self.assertEqual((self.floor.held, self.floor.presses, self.trader.problem), (2, [], ""))

    def test_the_owner_hears_that_the_script_stopped_during_a_trade(self):
        self.run_for(30)
        self.answer.update({"plan": None, "why": "The strategy stopped with an error: line 12"})
        self.run_for(200)
        self.assertEqual(self.trader.report()["lost"], "")   # a desk that starts again needs a moment for the first plan
        self.run_for(150)
        self.assertEqual(self.trader.report()["lost"], "The desk does not run the strategy. The strategy stopped with an error: line 12. So nobody sees when the script closes this trade.")
        self.assertEqual((self.floor.held, self.floor.presses, self.trader.problem), (2, [], ""))

    def test_the_owner_hears_of_a_stop_that_cannot_be_seen(self):
        """The positions have no column for it, and the list of orders cannot be read: nobody knows whether it is there."""
        Case.tearDown(self)
        Case.setUp(self)
        self.floor.no_column = self.floor.no_stop = True
        self.in_a_trade()
        listed = self.floor.orders
        def orders():
            raise WindowError("TradingView's list Orders leaves something out.")
        self.floor.orders = orders
        self.run_for(70)
        self.assertEqual(self.trader.report()["lost"], "TradingView does not show its stop. TradingView's list Orders leaves something out.")
        self.assertIs(self.trader.report()["trade"]["stop_working"], False)
        self.floor.orders = listed   # now it can be read, and there is none
        self.run_for(35)
        self.assertEqual((self.floor.held, self.events("exited")[0]["why"]), (0, "No stop at the broker"))

    def test_another_paper_account_on_the_screen_is_not_taken_for_a_closed_trade(self):
        self.run_for(3)
        self.floor.name, self.floor.held, held = "another one", 0, self.floor.held
        self.run_for(20)
        self.assertEqual((self.events("exited"), self.trader.trade.state), ([], "in"))
        self.assertIn("the open trade is on DEMO0000000001. Choose that one", self.trader.panel.problem)
        self.floor.name, self.floor.held = ACCOUNT, held
        self.run_for(3)
        self.assertEqual((self.trader.trade.state, self.trader.panel.problem), ("in", ""))


class NinjaTraderTests(Case):
    """NinjaTrader is a second look at the trades. It never stands between the strategy and the TradingView window."""

    def setUp(self):
        super().setUp()
        self.order = self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)

    def row(self):
        return next((row for row in self.trader.checks if row["key"] == "ninjatrader"), None)

    def test_a_trade_is_made_and_followed_without_it(self):
        self.ninja.trouble = "NinjaTrader is not running."
        self.desk(waiting=[self.order])
        self.run_for(3, 20000.0)
        self.assertEqual(self.row(), {"key": "ninjatrader", "ok": False, "blocks": False, "text": "NinjaTrader is not running. It only checks the trades, so they go on without it."})
        self.run_for(3, 20010.0)
        self.run_for(5, 19980.0)
        self.assertEqual([event["kind"] for event in self.events()], ["entered", "exited"])

    def test_it_says_what_it_shows(self):
        self.desk(waiting=[self.order])
        self.run_for(3, 20000.0)
        self.assertEqual(self.row()["text"], "NinjaTrader shows the account flat.")
        self.run_for(8, 20010.0)
        self.assertEqual(self.row(), {"key": "ninjatrader", "ok": True, "blocks": False, "text": "NinjaTrader shows 2 MNQ long on the account, its stop at 19,980.00."})

    def test_a_log_that_is_late_changes_nothing(self):
        self.ninja.shows = 0
        self.desk(waiting=[self.order])
        self.run_for(25, 20010.0)
        self.assertEqual((self.row()["ok"], self.trader.problem, self.trader.trade.state), (True, "", "in"))

    def test_the_trades_go_on_while_it_shows_something_else_and_the_owner_hears_of_it_once(self):
        self.ninja.shows = -2
        self.run_for(35)
        words = "NinjaTrader shows 2 MNQ short on the account and TradingView shows none."
        self.assertEqual(self.row(), {"key": "ninjatrader", "ok": False, "blocks": False, "text": words})
        self.assertIn(words, self.events("warning")[0]["text"])
        self.desk(waiting=[self.order])
        self.run_for(40, 20010.0)
        self.assertEqual((len(self.floor.presses), self.floor.held, self.trader.problem), (1, 2, ""))
        self.assertEqual(len(self.events("warning")), 1)
        self.desk({"flat_by": self.answer["settings"]["flat_by"] + 86400})   # the next session
        self.run_for(6)
        self.assertEqual(len(self.events("warning")), 2)

    def test_the_paper_account_is_not_in_it(self):
        self.desk({"account": PAPER}, waiting=[self.order])
        self.floor.name = "somebody"
        self.run_for(3, 20000.0)
        self.run_for(5, 20010.0)
        self.assertEqual((self.ninja.asked, self.row(), self.floor.held), ([], None, 2))


class TrialTests(Case):
    """The owner asks for one small trade, to see every step work."""

    TRIAL = {"at": 1, "qty": 1, "ticks": 40}

    def test_it_buys_one_with_its_exits_and_closes_it_again(self):
        self.run_for(1)
        self.desk({"trial": self.TRIAL})
        self.run_for(5)
        self.assertEqual((self.floor.presses, self.floor.held), ([("buy", 1, 19990.0, 20010.0)], 1))
        self.run_for(20)
        self.assertEqual((self.floor.presses[1:], self.floor.held, self.trader.problem), ([("close", 1)], 0, ""))
        self.run_for(10)
        self.assertEqual(len(self.floor.presses), 2)
        out = self.events("exited")[0]
        self.assertEqual((out["signal"], out["qty"], out["why"]), ("Trial", 1, "End of the trial"))

    def test_the_script_has_no_say_in_it(self):
        """Not even while the desk has no plan, or its chart has a hole."""
        self.answer["plan"], self.answer["why"] = None, "The desk has not run the strategy yet."
        self.desk({"trial": self.TRIAL})
        self.run_for(30)
        self.assertEqual([press[0] for press in self.floor.presses], ["buy", "close"])

    def test_its_stop_ends_it_too(self):
        self.desk({"trial": self.TRIAL})
        self.run_for(5)
        self.run_for(5, 19990.0)
        self.assertEqual((len(self.floor.presses), self.events("exited")[0]["why"]), (1, "Stop"))

    def test_it_waits_for_what_is_wrong_and_is_let_go(self):
        self.floor.bad = [{"key": "ticket", "ok": False, "blocks": True, "text": "The order ticket is closed."}]
        self.desk({"trial": self.TRIAL})
        self.run_for(5)
        self.assertEqual((self.floor.presses, self.trader.say), ([], "The trial waits. The order ticket is closed."))
        self.desk({"trial": None})
        self.run_for(5)
        self.floor.bad = []
        self.run_for(5)
        self.assertEqual((self.floor.presses, [event["text"] for event in self.events("note")]), ([], ["The trial was not made. The order ticket is closed."]))

    def test_a_ticket_that_cannot_be_set_is_tried_again_and_the_reason_told(self):
        self.floor.busy = ["The ticket shows 2 contracts, not 1."] * 20
        self.desk({"trial": self.TRIAL})
        self.run_for(5)
        self.assertEqual([press[0] for press in self.floor.presses], ["buy"])
        self.tearDown()
        self.setUp()
        self.floor.busy = ["The ticket shows 2 contracts, not 1."] * 5000
        self.desk({"trial": self.TRIAL})
        self.run_for(30)
        self.desk({"trial": None})
        self.run_for(2)
        self.assertEqual((self.floor.presses, [event["text"] for event in self.events()]), ([], ["The trial was not made. The ticket shows 2 contracts, not 1."]))

    def test_nothing_is_tried_while_the_switch_is_off(self):
        self.desk({"trial": self.TRIAL, "on": False})
        self.run_for(5)
        self.assertEqual(self.floor.presses, [])


class RestartTests(Case):
    def test_between_the_press_and_the_fill(self):
        self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)])
        self.run_for(1, 20000.0)
        self.floor.silent = True
        self.run_for(1, 20010.0)
        self.restart()
        self.floor.silent = False
        self.run_for(3)
        self.assertEqual((len(self.floor.presses), self.trader.trade.state, self.trader.trade.price), (1, "in", 20010.25))

    def test_in_a_trade(self):
        self.in_a_trade()
        self.run_for(1)
        self.restart()
        self.run_for(12)
        self.assertEqual((self.floor.presses, self.trader.trade.state, self.trader.problem), ([], "in", ""))
        self.assertTrue(self.trader.report()["trade"]["stop_working"])
        self.desk(trade=None, closed=[{**self.script, "exit_price": 20030.0, "exit_signal": "Out", "at": END + 300}])
        self.run_for(2)
        self.assertEqual(self.events("exited")[0]["why"], "Out")

    def test_in_a_trade_while_the_desk_is_away(self):
        """The PC was started again, and the desk's container is not up yet."""
        self.answer["settings"]["flat_by"] = self.floor.now + 100
        self.in_a_trade()
        self.run_for(1)
        self.restart()
        self.run_for(60, silent_desk=True)
        self.assertEqual((self.floor.presses, self.trader.trade.state, self.trader.report()["trade"]["stop_working"]), ([], "in", True))
        self.assertIn("Stop 19,980.00 is working at the broker", self.trader.say)
        self.run_for(60, silent_desk=True)
        self.assertEqual((self.floor.presses, self.events("exited")[0]["why"]), ([("close", 2)], "Out before the end of the session"))
        self.assertIn("The desk has not answered yet.", self.trader.say)

    def test_a_stop_that_filled_while_it_was_down(self):
        # An older order for the other side was there before the trade, and is not taken for its end.
        self.floor.order(-1, 2, "Stop", "filled", filled=2, price=19900.0)
        self.in_a_trade()
        self.run_for(1)
        self.floor.goes(19980.0)
        self.restart()
        self.run_for(5)
        out = self.events("exited")[0]
        self.assertEqual((out["why"], out["price"], self.trader.trade), ("Stop", 19979.75, None))

    def test_a_trade_the_owner_has_opened_since_is_not_taken_for_its_own(self):
        """Stopped out while the program was down, and the owner bought as many again: it would close that trade."""
        for price, settings in ((20060.0, {}), (20010.0, {}), (20060.0, {"on": False, "closing": True, "turn": 2}), (20060.0, {"on": False, "turn": 2})):
            with self.subTest(price=price, settings=settings):
                self.tearDown()
                self.setUp()
                self.in_a_trade()
                self.run_for(1)
                self.floor.goes(19980.0)
                self.floor.last = price
                self.floor.fill(1, 2, "Market")
                self.floor.goes(price + 5)
                self.floor.fill(-1, 2, "Market")   # one round trip, and in again
                self.floor.last = price
                self.floor.fill(1, 2, "Market")
                self.desk(trade=None, closed=[{**self.script, "exit_price": 19980.0, "exit_signal": "Stopped", "at": END + 120}])
                self.desk(settings)
                self.restart()
                self.run_for(30)
                self.assertEqual((self.floor.presses, self.floor.held, self.trader.trade), ([], 2, None))
                self.assertEqual([(event["price"], event["why"]) for event in self.events("exited")], [(19979.75, "Stop")])
                if settings.get("closing"):
                    self.assertEqual(self.trader.problem, "The account holds 2 MNQ long that this program did not open. Close it yourself.")
                elif not settings:
                    self.assertEqual(self.trader.say, "The account already holds 2 MNQ long that this program did not open.")

    def test_a_trade_that_cost_something_else_is_another_one_even_when_the_orders_cannot_be_read(self):
        self.in_a_trade()
        self.run_for(1)
        self.floor.goes(19980.0)
        self.floor.last = 20060.0
        self.floor.fill(1, 2, "Market")
        self.floor.listed = []
        self.desk(trade=None, closed=[{**self.script, "exit_price": 19980.0, "exit_signal": "Stopped", "at": END + 120}])
        self.restart()
        self.run_for(20)
        self.assertEqual((self.floor.presses, self.floor.held, self.trader.trade), ([], 2, None))
        self.assertIn("exit price not seen in TradingView", self.events("exited")[0]["why"])

    def test_part_of_the_target_filled_while_it_was_down(self):
        self.in_a_trade()
        self.run_for(1)
        self.floor.fill(-1, 1, "Limit", 20070.0, self.floor.limit_order)
        self.restart()
        self.run_for(3)
        self.assertEqual((self.trader.trade.state, self.trader.panel.position, self.trader.problem), ("in", 1, ""))
        self.desk(trade=None, closed=[{**self.script, "exit_price": 20030.0, "exit_signal": "Out", "at": END + 300}])
        self.run_for(2)
        self.assertEqual((self.floor.held, len(self.events("exited"))), (0, 1))

    def test_a_problem_and_a_used_entry_are_remembered(self):
        self.floor.refuse = "liquidation only"
        self.desk(waiting=[self.waiting(1, "stop", 20010.0, 19980.0, 20070.0)])
        self.run_for(1, 20000.0)
        self.run_for(5, 20010.0)
        self.floor.refuse = ""
        self.restart()
        self.run_for(3)
        self.assertIn("liquidation only", self.trader.say)
        self.desk({"turn": 2})
        self.run_for(3)
        self.assertEqual(len(self.floor.presses), 1)


class JournalTests(Case):
    def test_an_event_stays_until_the_desk_has_it(self):
        self.trader._event("note", text="One.")
        self.trader._event("note", text="Two.")
        first, second = self.journal.events()
        self.journal.taken([first["id"]])
        self.assertEqual([event["text"] for event in self.journal.events()], ["Two."])
        self.restart()
        self.assertEqual([event["id"] for event in self.journal.events()], [second["id"]])


class RoundingTests(unittest.TestCase):
    def test_a_rounded_stop_never_risks_more(self):
        self.assertEqual((trader._tick(19960.3, 0.25, 1), trader._tick(20039.7, 0.25, -1), trader._tick(19960.25, 0.25, 1)), (19960.5, 20039.5, 19960.25))


class AlertTests(Case):
    """TradingView's own alerts say what the script did, and the program trades on them at once."""

    def setUp(self):
        super().setUp()
        self.desk({"source": "alerts", "alert_account": ACCOUNT})
        self.number = 0

    def alert(self, side, prev=0, price=20000.0, ago=0.0, **changed):
        self.number += 1
        at = self.floor.now - ago
        self.trader.inbox.append({
            "n": int(at * 1000) + self.number, "at": at, "root": "MNQ", "accounts": [ACCOUNT], "side": side, "prev": prev, "qty": 2,
            "price": price, "stop": None, "limit": None, "signal": "", **changed,
        })

    def enter(self):
        self.run_for(1)
        self.alert(1, stop=19980.0, limit=20060.0, signal="Open long")
        self.run_for(1)
        self.assertEqual(self.floor.presses, [("buy", 2, 19980.0, 20060.0)])
        self.floor.presses.clear()

    def test_an_alert_is_pressed_at_the_next_look_with_the_scripts_stop(self):
        self.run_for(1)
        self.alert(1, stop=19980.0, limit=20060.0, signal="Open long")
        self.run_for(0.2)
        self.assertEqual(self.floor.presses, [("buy", 2, 19980.0, 20060.0)])
        self.run_for(1)
        self.assertEqual(self.events("entered")[0]["signal"], "Open long")

    def test_without_an_alert_the_desks_own_run_presses_nothing_and_the_owner_hears_of_it(self):
        self.desk(trade=self.taken(1, 20000.0, 19980.0, 20060.0), waiting=[self.waiting(1, "stop", 20000.0, 19980.0, 20060.0)])
        self.run_for(60)
        self.assertEqual(self.floor.presses, [])
        self.assertEqual([event["subject"] for event in self.events("warning")], ["TradingView sent no alert"])

    def test_the_desks_run_of_the_same_trade_adds_no_second_order(self):
        self.enter()
        self.desk(trade=self.taken(1, 20000.0, 19980.0, 20060.0))
        self.run_for(60)
        self.assertEqual((self.floor.presses, self.events("warning")), ([], []))

    def test_an_exit_alert_closes_and_a_second_one_does_nothing(self):
        self.enter()
        self.alert(0, 1)
        self.run_for(1)
        self.alert(0, 1)
        self.run_for(20)
        self.assertEqual((self.floor.presses, self.floor.held), ([("close", 2)], 0))
        self.assertEqual(len(self.events("exited")), 1)
        self.alert(1, stop=19980.0)
        self.run_for(1)
        self.assertEqual(self.floor.presses[1:], [("buy", 2, 19980.0, None)])

    def test_a_turn_closes_first_and_then_opens_the_other_side(self):
        self.enter()
        self.alert(-1, 1, stop=20020.0, limit=19940.0)
        self.run_for(15)
        self.assertEqual((self.floor.presses, self.floor.held), ([("close", 2), ("sell", 2, 20020.0, 19940.0)], -2))

    def test_the_same_position_again_is_no_new_order(self):
        self.enter()
        self.alert(1, 1)
        self.alert(1, 0)
        self.run_for(40)
        self.assertEqual((self.floor.presses, self.floor.held), ([], 2))

    def test_the_brokers_stop_fills_before_the_exit_alert(self):
        self.enter()
        self.run_for(3, 19980.0)
        self.alert(0, 1)
        self.run_for(1)
        self.alert(1, stop=19960.0, price=19980.0)
        self.run_for(2)
        self.assertEqual(self.floor.presses, [("buy", 2, 19960.0, None)])

    def test_an_exit_that_overtakes_its_entry_leaves_nothing_open(self):
        self.run_for(1)
        self.alert(0, 1)
        self.alert(1, 0, stop=19980.0)
        self.run_for(35)
        self.assertEqual(self.floor.presses, [])

    def test_an_exit_while_the_entry_waits_ends_it(self):
        self.floor.busy = ["The ticket is busy."] * 400
        self.run_for(1)
        self.alert(1, stop=19980.0)
        self.run_for(1)
        self.alert(0, 1)
        self.floor.busy = []
        self.run_for(1)
        self.assertEqual(self.floor.presses, [])

    def test_an_old_alert_is_let_go_and_said_so(self):
        self.run_for(1)
        self.alert(1, stop=19980.0, ago=31)
        self.run_for(1)
        self.assertEqual(self.floor.presses, [])
        self.assertIn("Its alert is 3", self.events("note")[0]["text"])

    def test_an_alert_from_before_the_switch_is_not_traded(self):
        self.desk({"turned_epoch": self.floor.now + 5})
        self.run_for(1)
        self.alert(1, stop=19980.0)
        self.run_for(10)
        self.assertEqual(self.floor.presses, [])

    def test_the_price_has_run_away(self):
        self.run_for(1)
        self.alert(1, price=19990.0, stop=19970.0)
        self.run_for(32)
        self.assertEqual(self.floor.presses, [])
        self.assertIn("points past", self.events("note")[0]["text"])

    def test_another_account_or_contract_is_not_traded(self):
        self.run_for(1)
        self.alert(1, stop=19980.0, accounts=["ANOTHER1"])
        self.alert(1, stop=19980.0, accounts=["ANOTHER1"])
        self.alert(1, stop=19980.0, root="ES")
        self.run_for(1)
        self.assertEqual(self.floor.presses, [])
        self.assertEqual(len(self.events("note")), 2)
        self.assertNotIn("ANOTHER1", json.dumps(self.events()))

    def test_the_smaller_of_the_two_sizes_is_traded(self):
        self.run_for(1)
        self.alert(1, stop=19980.0, qty=1)
        self.run_for(1)
        self.assertEqual(self.floor.presses, [("buy", 1, 19980.0, None)])
        self.floor.presses.clear()
        self.alert(0, 1)
        self.run_for(15)
        self.alert(-1, stop=20020.0, qty=9)
        self.run_for(1)
        self.assertEqual(self.floor.presses[1:], [("sell", 2, 20020.0, None)])

    def test_without_a_stop_the_order_the_desk_knew_gives_it(self):
        self.desk(waiting=[self.waiting(1, "stop", 20000.0, 19985.0, 20050.0)])
        self.run_for(1, 19990.0)
        self.run_for(0.1, 20000.0)
        self.alert(1)
        self.run_for(1)
        self.assertEqual(self.floor.presses, [("buy", 2, 19985.0, 20050.0)])

    def test_without_a_stop_and_without_the_desk_the_widest_one_is_set(self):
        self.desk()
        self.answer["plan"] = None
        self.run_for(1)
        self.alert(-1)
        self.run_for(1)
        self.assertEqual(self.floor.presses, [("sell", 2, 20048.0, None)])
        self.run_for(300)
        self.assertEqual(self.floor.held, -2)

    def test_the_desks_run_gives_the_tighter_stop_afterwards(self):
        self.run_for(1)
        self.alert(1)
        self.run_for(1)
        self.assertEqual(self.floor.presses, [("buy", 2, 19952.0, None)])
        self.desk(trade=self.taken(1, 20000.0, 19980.0, 20060.0))
        self.run_for(5)
        self.assertEqual(self.floor.held, 2)
        self.run_for(6, 19979.0)
        self.assertEqual(self.floor.held, 0)

    def test_a_lost_exit_alert_is_made_up_for_by_the_desks_run(self):
        self.enter()
        done = {**self.taken(1, 20000.0, 19980.0, 20060.0), "exit_signal": "Time exit"}
        self.desk(closed=[done])
        self.run_for(20)
        self.assertEqual(self.floor.held, 2)
        self.run_for(20)
        self.assertEqual(self.floor.held, 0)
        self.assertIn("no alert came", self.events("exited")[0]["why"])

    def test_the_desks_run_without_the_trade_closes_nothing(self):
        self.enter()
        self.desk(seen_to=END + 600)
        self.run_for(120)
        self.assertEqual((self.floor.presses, self.floor.held), ([], 2))

    def test_off_presses_nothing_and_notes_what_it_would_have_done(self):
        self.desk({"on": False, "turn": 2})
        self.run_for(1)
        self.alert(1, stop=19980.0, signal="Open long")
        self.run_for(35)
        self.assertEqual((self.floor.presses, len(self.events("practice")), self.events("note")), ([], 1, []))

    def test_a_restart_presses_nothing_twice_and_still_closes(self):
        self.enter()
        number = self.trader.journal.kept("alert")
        self.restart()
        self.assertEqual(self.trader.journal.kept("alert"), number)
        self.run_for(2)
        self.alert(0, 1)
        self.run_for(3)
        self.assertEqual((self.floor.presses, self.floor.held), ([("close", 2)], 0))


if __name__ == "__main__":
    unittest.main()

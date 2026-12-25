"""The candles a running strategy is read on (2026-12-24): what counts as a finished bar, what the minutes after it do to
the script's waiting orders, a hole in the chart, and which candle goes first when ten arrive at once.
"""

import asyncio
import json
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from futuresfund import account_trader, book, chart_feed, live_trading as live, research_bars, yahoo_bars
from futuresfund.backtrader_engine import Bar

ET = live.ET
WIDTH = 300
START = int(datetime(2026, 9, 29, 10, 0, tzinfo=ET).timestamp())   # a Tuesday morning
HEAD = 'overlay=true, process_orders_on_close=true, slippage=1, commission_type=strategy.commission.cash_per_contract, commission_value=5.5)\n'

# A buy stop ten points over the last bar and a sell stop ten points under it, both waiting, as NQV5 rests PL and PS.
BOTH = '//@version=5\nstrategy("Both", ' + HEAD + '''if bar_index >= 12 and strategy.position_size == 0
    strategy.entry("PL", strategy.long, stop=high + 10, comment="Pull long")
    strategy.exit("XPL", "PL", stop=high + 4, limit=high + 20, comment_loss="Stop", comment_profit="Target")
    strategy.entry("PS", strategy.short, stop=low - 10, comment="Pull short")
    strategy.exit("XPS", "PS", stop=low - 4, limit=low - 20, comment_loss="Stop", comment_profit="Target")
'''
# A buy stop at 110 on bar 12, moved to 120 on bar 13, taken back on bar 14.
MOVED = '//@version=5\nstrategy("Moved", ' + HEAD + '''if bar_index == 12
    strategy.entry("PL", strategy.long, stop=110, comment="Pull long")
if bar_index == 13
    strategy.entry("PL", strategy.long, stop=120, comment="Pull long")
if bar_index == 14
    strategy.cancel("PL")
'''
# In at the close of bar 12, out on ticks from the fill.
CLOSE_IN = '//@version=5\nstrategy("Close in", ' + HEAD + '''if bar_index == 12
    strategy.entry("Night", strategy.long, comment="Night long")
    strategy.exit("XN", "Night", loss=40, profit=80, comment_loss="Stop", comment_profit="Target")
'''


def flat(count, price=100.0):
    return [{"t": START + i * WIDTH, "o": price, "h": price + 0.25, "l": price - 0.25, "c": price, "v": 10.0, "source": "alert"} for i in range(count)]


def finished(epoch, minutes):
    """The five-minute bar those minutes make, carrying them."""
    return {"t": epoch, "o": minutes[0][1], "h": max(m[2] for m in minutes), "l": min(m[3] for m in minutes), "c": minutes[-1][4], "v": 10.0, "inner": [tuple(m[:5]) for m in minutes], "source": "alert"}


class Paper:
    """The desk's paper position, kept the way _enter and _exit keep it, driven by decide() through the engine."""

    def __init__(self, text, started=START):
        self.text, self.held, self.book = text, None, []
        self.slot = {"id": "card", "title": "t", "root": "ES", "timeframe": "5m", "started_epoch": started, "handled": []}

    def look(self, rows, minutes):
        bars = [Bar(int(r["t"]), r["o"], r["h"], r["l"], r["c"], r["v"]) for r in rows]
        with mock.patch.object(live, "live_script", lambda source, root: source):
            state, broker = live._finished_run(self.text, "ES", "5m", rows, bars, 5000.0)
        state = {**live._priced(state), "forming": live._forming(broker, minutes, WIDTH)}
        self.plan = account_trader.build_plan(state, bars[-1].epoch, WIDTH, minutes)
        actions = live.decide(self.slot, self.held, state, bars, minutes, WIDTH)
        for a in actions:
            if a["do"] == "enter":
                self.held = {"contracts": a["side"] * a["qty"], "average_price": a["price"], "entry_ms": a["entry_ms"], "filled": a["time"], "stop": a["stop"], "take_profit": a["limit"]}
                self.slot["handled"].append(a["entry_ms"])
                self.book.append(("in", a["signal"], a["price"], a["time"]))
            elif a["do"] == "exit":
                self.held = None
                self.book.append(("out", a["signal"], a["price"], a["time"]))
            elif a["do"] == "levels":
                self.held.update({"stop": a["stop"], "take_profit": a["limit"]})
        return [a["do"] for a in actions]


class WaitingOrderTests(unittest.TestCase):
    def setUp(self):
        self.end = START + 13 * WIDTH   # bars 0 to 12 are finished; this one is forming

    def minute(self, n, o, h, l, c):
        return (self.end + 60 * n, o, h, l, c)

    def test_with_a_buy_stop_and_a_sell_stop_waiting_only_the_one_reached_opens(self):
        paper = Paper(BOTH)
        rows = flat(13)
        paper.look(rows, [])
        self.assertEqual([(w["id"], w["side"], w["kind"], w["price"], w["stop"], w["limit"]) for w in paper.plan["waiting"]],
                         [("PL", 1, "stop", 110.25, 104.25, 120.25), ("PS", -1, "stop", 89.75, 95.75, 79.75)])
        falling = [self.minute(0, 100, 100, 95, 95), self.minute(1, 95, 95, 88, 89)]
        self.assertEqual(paper.look(rows, falling[:1]), [])
        self.assertEqual(paper.look(rows, falling), ["enter"])
        self.assertEqual(paper.held["contracts"], -1)
        self.assertEqual(paper.book, [("in", "Pull short", 89.5, self.end + 60)])
        self.assertEqual((paper.held["stop"], paper.held["take_profit"]), (95.75, 79.75))
        # The buy stop is not on offer any more while the short is open.
        self.assertEqual(paper.plan["trade"]["id"], "PS")

    def test_the_minute_decides_between_the_two_and_the_five_minute_bar_does_not(self):
        # Up through the buy stop first, then down through the sell stop: the four-point path of the bar goes down first.
        up_first = [self.minute(0, 100, 111, 100, 110.5), self.minute(1, 110.5, 111, 103, 104), self.minute(2, 104, 104, 88, 89), self.minute(3, 89, 90, 88.5, 89), self.minute(4, 89, 90, 88.5, 89)]
        paper = Paper(BOTH)
        rows = flat(13)
        for n in range(1, 5):
            paper.look(rows, up_first[:n])
        paper.look([*rows, finished(self.end, up_first)], [])
        self.assertEqual([(b[0], b[1], b[2], b[3]) for b in paper.book[:2]], [("in", "Pull long", 110.5, self.end), ("out", "Stop", 104.0, self.end + 60)])

    def test_an_order_the_script_moved_fills_at_its_new_price_only(self):
        paper = Paper(MOVED)
        rows = flat(14)
        after = rows[-1]["t"] + WIDTH
        self.assertEqual(paper.look(rows, [(after, 100, 115, 100, 114)]), [])          # through the old price, 110
        self.assertEqual(paper.look(rows, [(after, 100, 115, 100, 114), (after + 60, 114, 121, 114, 120.5)]), ["enter"])
        self.assertEqual(paper.book, [("in", "Pull long", 120.25, after + 60)])

    def test_an_order_the_script_took_back_is_gone(self):
        paper = Paper(MOVED)
        rows = flat(15)
        self.assertEqual(paper.look(rows, [(rows[-1]["t"] + WIDTH, 100, 130, 100, 129)]), [])
        self.assertEqual((paper.held, paper.plan["waiting"]), (None, []))

    def test_a_price_first_reached_in_a_missing_minute_fills_at_the_next_minutes_open(self):
        paper = Paper(BOTH)
        rows = flat(13)
        # The minute that went through 110.25 never came. The next one opens at 112: a stop order fills there, a tick worse.
        self.assertEqual(paper.look(rows, [self.minute(0, 100, 105, 100, 105), self.minute(2, 112, 113, 111, 112.5)]), ["enter"])
        self.assertEqual(paper.book, [("in", "Pull long", 112.25, self.end + 120)])

    def test_a_trade_in_and_out_inside_one_bar_carries_the_scripts_own_exit_name(self):
        paper = Paper(BOTH)
        rows = flat(13)
        inside = [self.minute(0, 100, 111, 100, 110.5), self.minute(1, 110.5, 110.5, 103, 103.5)]
        self.assertEqual(paper.look(rows, inside[:1]), ["enter"])
        self.assertEqual(paper.look(rows, inside), ["exit"])
        self.assertEqual([b[1:] for b in paper.book], [("Pull long", 110.5, self.end), ("Stop", 104.0, self.end + 60)])
        whole = [*inside, self.minute(2, 103.5, 104, 103, 104), self.minute(3, 104, 104, 103, 104), self.minute(4, 104, 104, 103, 104)]
        self.assertEqual([a for a in paper.look([*rows, finished(self.end, whole)], []) if a != "levels"], [])
        self.assertEqual(len(paper.book), 2)

    def test_a_fill_in_the_bars_last_minute_is_heard_with_the_finished_bar_at_its_own_minute(self):
        paper = Paper(BOTH)
        rows = flat(13)
        whole = [self.minute(n, 100, 100.25, 99.75, 100) for n in range(4)] + [self.minute(4, 100, 111, 100, 110.75)]
        self.assertEqual(paper.look(rows, whole[:4]), [])
        self.assertEqual(paper.look([*rows, finished(self.end, whole)], []), ["enter"])
        self.assertEqual(paper.book, [("in", "Pull long", 110.5, self.end + 240)])
        self.assertEqual(paper.held["entry_ms"], self.end * 1000 + 1)

    def test_the_two_time_conventions(self):
        # A market entry at the close is known by its bar's start and filled at its end; one inside a bar by 1 more, at its minute.
        paper = Paper(CLOSE_IN)
        rows = flat(13)
        self.assertEqual(paper.look(rows, []), ["enter"])
        self.assertEqual((paper.held["entry_ms"], paper.held["filled"]), (rows[-1]["t"] * 1000, rows[-1]["t"] + WIDTH))
        self.assertEqual((paper.held["stop"], paper.held["take_profit"]), (90.25, 120.25))   # 40 and 80 ticks from 100.25


class SeriesTests(unittest.TestCase):
    """What the trader takes for a finished bar. _downloaded hands over the chart as research_bars keeps it for up to 20 minutes."""

    def setUp(self):
        self.end = START + 13 * WIDTH
        self.live = {}
        for patch in (
            mock.patch.object(research_bars, "_live", lambda root: dict(self.live)),
            mock.patch.object(live, "_downloaded", lambda *a, **k: ([dict(row) for row in self.chart], int(self.chart[-1]["t"]))),
            mock.patch.object(live, "live_script", lambda source, root: source),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        live._runs.clear()
        self.addCleanup(live._runs.clear)
        live._read.clear()

    def come(self, *minutes):
        for epoch, o, h, l, c in minutes:
            self.live[epoch] = (float(o), float(h), float(l), float(c), 1.0)

    def bar(self, epoch, *rows):
        return [(epoch + 60 * n, *row) for n, row in enumerate(rows)]

    def test_a_bar_made_before_its_last_candle_came_is_made_again(self):
        five = self.bar(self.end, (100, 101, 100, 101), (101, 102, 101, 102), (102, 103, 102, 103), (103, 104, 103, 104), (104, 104, 90, 90))
        self.come(*five[:4])
        # The chart in memory was read at 10:05:03, four seconds before the last candle: by the clock its bar was over.
        self.chart = [*flat(13), {**finished(self.end, five[:4]), "source": "alert"}]
        series = live._execution_series("ES", "5m", START)
        self.assertEqual(series[-1]["t"], self.end - WIDTH, "a bar without its last candle is not finished")
        self.come(five[4])
        newest = live._execution_series("ES", "5m", START)[-1]
        self.assertEqual((newest["t"], newest["h"], newest["l"], newest["c"]), (self.end, 104.0, 90.0, 90.0))
        self.assertEqual(len(newest["inner"]), 5)

    def test_bars_whose_candles_cannot_be_read_now_stay_in_the_chart(self):
        self.chart = flat(13)
        self.assertEqual(len(live._execution_series("ES", "5m", START)), 13)
        # Only the newest bar's candles are there: the others keep the chart's copy.
        self.come(*self.bar(self.end - WIDTH, *[(100, 100.25, 99.75, 100)] * 5))
        self.assertEqual([row["t"] for row in live._execution_series("ES", "5m", START)], [row["t"] for row in self.chart])

    def test_a_yahoo_bar_of_the_bar_still_forming_is_left_out(self):
        self.come(*self.bar(self.end - WIDTH, *[(100, 100.25, 99.75, 100)] * 5), (self.end, 100, 101, 100, 101))
        self.chart = [*flat(13), {"t": self.end, "o": 100.5, "h": 100.5, "l": 100.5, "c": 100.5, "v": 0.0, "source": "yahoo"}]
        self.assertEqual(live._execution_series("ES", "5m", START)[-1]["t"], self.end - WIDTH)

    def test_a_yahoo_bar_that_fills_an_outage_stays(self):
        self.come((self.end + WIDTH, 100, 101, 100, 101))
        self.chart = [*flat(13), {"t": self.end, "o": 100.0, "h": 103.0, "l": 99.0, "c": 102.0, "v": 5.0, "source": "yahoo"}]
        self.assertEqual(live._execution_series("ES", "5m", START)[-1]["c"], 102.0)

    def test_a_candle_that_comes_late_to_an_older_bar_runs_the_script_again(self):
        old = self.bar(self.end, *[(100, 100.25, 99.75, 100)] * 5)
        new = self.bar(self.end + WIDTH, *[(100, 100.25, 99.75, 100)] * 5)
        self.come(*old[:2], *old[3:], *new)
        self.chart = flat(13)
        first = live.script_run(BOTH, "ES", "5m", START)
        self.assertIsNone(first["state"]["open"])
        self.come((self.end + 120, 100, 111, 100, 100))   # the lost minute went through the buy stop
        second = live.script_run(BOTH, "ES", "5m", START)
        self.assertTrue(second["state"]["open"] or second["state"]["trades"], "the run was kept although a bar behind the newest changed")

    def test_the_minutes_do_not_vanish_when_the_newest_file_is_caught_half_written(self):
        self.come(*self.bar(self.end - WIDTH, *[(100, 100.25, 99.75, 100)] * 5), (self.end, 100, 111, 100, 110.5))
        self.chart = flat(13)
        with mock.patch.object(chart_feed, "live_bars", lambda root: []):   # what _load gives for a file caught half written
            run = live.script_run(BOTH, "ES", "5m", START)
        self.assertEqual([row[0] for row in run["minutes"]], [self.end])
        self.assertIsNotNone(run["forming"])
        self.assertEqual(run["forming"]["open"]["entry_id"], "PL")


class MinutesTests(unittest.TestCase):
    def test_every_bar_of_the_run_carries_its_own_minutes(self):
        minutes = {START + 60 * n: (100.0, 100.0 + n % 5, 99.0, 100.0, 1.0) for n in range(10)}
        rows = [{"t": START, "o": 100.0, "h": 104.0, "l": 99.0, "c": 100.0, "v": 5.0, "source": "databento"},
                {"t": START + WIDTH, "o": 100.0, "h": 104.0, "l": 99.0, "c": 100.0, "v": 5.0, "source": "alert"},
                {"t": START + 2 * WIDTH, "o": 100.0, "h": 104.0, "l": 99.0, "c": 100.0, "v": 5.0, "source": "yahoo"}]
        with mock.patch.object(research_bars, "_historical", lambda root: minutes), mock.patch.object(research_bars, "_live", lambda root: minutes):
            found = live._with_minutes(rows, "ES", WIDTH)
        self.assertEqual([len(row.get("inner") or []) for row in found], [5, 5, 0])
        # Minutes that do not add up to the bar are not its minutes.
        rows[0]["h"] = 105.0
        with mock.patch.object(research_bars, "_historical", lambda root: minutes), mock.patch.object(research_bars, "_live", lambda root: {}):
            self.assertNotIn("inner", live._with_minutes(rows[:1], "ES", WIDTH)[0])


class StartTests(unittest.TestCase):
    def test_start_runs_the_script_from_45_days_back(self):
        class Board:
            def log(self, *a, **k): pass
            def post(self, *a, **k): pass

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(book, "BOOK_PATH", Path(folder) / "book.json"), mock.patch.object(live, "_queue", lambda *a: None):
            stored = book.load()
            stored["active_strategies"] = [{"id": "card", "account": "paper", "instrument": "ES1!", "timeframe": "5m", "order_instrument": "", "title": "t", "text": BOTH, "locked": False}]
            book.save(stored)
            slot = live.start(Board(), "card")
        days = (datetime.now(ET).date() - datetime.fromtimestamp(slot["since"], ET).date()).days
        self.assertIn(days, (45, 46))   # the first bar is at midnight UTC, the evening before in New York
        self.assertEqual(slot["since_label"], datetime.fromtimestamp(slot["since"], ET).strftime("%Y-%m-%d %H:%M"))


class HoleTests(unittest.TestCase):
    @staticmethod
    def when(day):
        """(month, day, hour, minute) of 2026, or with a year before them."""
        return datetime(*(day if len(day) == 5 else (2026, *day)), tzinfo=ET)

    @staticmethod
    def stamps(first, last):
        return list(range(int(first.timestamp()), int(last.timestamp()), WIDTH))

    def hole(self, *spans, minutes=()):
        bars = [epoch for first, last in spans for epoch in self.stamps(self.when(first), self.when(last))]
        found = live._hole("NQ", bars, list(minutes), WIDTH)
        return found and [datetime.fromtimestamp(epoch, ET).strftime("%m-%d %H:%M") for epoch in found]

    def test_a_lost_morning_is_a_hole_and_the_daily_break_is_not(self):
        self.assertIsNone(self.hole(((12, 21, 18, 0), (12, 22, 17, 0)), ((12, 22, 18, 0), (12, 23, 9, 30))))
        self.assertEqual(self.hole(((12, 22, 18, 0), (12, 23, 9, 30)), ((12, 23, 15, 5), (12, 23, 16, 0))), ["12-23 09:30", "12-23 15:05"])

    def test_candles_that_stopped_before_the_close_are_a_hole_and_an_early_close_is_not(self):
        self.assertEqual(self.hole(((12, 15, 18, 0), (12, 16, 15, 25)), ((12, 16, 18, 0), (12, 16, 20, 0))), ["12-16 15:25", "12-16 18:00"])
        # The Friday after Thanksgiving stops at 13:15, and Christmas Eve at 13:15 until Sunday evening.
        self.assertIsNone(self.hole(((11, 26, 18, 0), (11, 27, 13, 15)), ((11, 29, 18, 0), (11, 29, 20, 0))))
        self.assertIsNone(self.hole(((12, 23, 18, 0), (12, 24, 13, 15)), ((12, 27, 18, 0), (12, 27, 20, 0))))

    def test_the_hours_of_a_holiday_are_not_missing(self):
        """The first candles of a session are often lost, and a hole keeps new trades away for 36 hours of trading."""
        for shut, back in (
            ((2026, 12, 24, 13, 15), (2026, 12, 27, 18, 10)), ((2026, 12, 31, 17, 0), (2027, 1, 3, 18, 10)), ((2027, 3, 25, 17, 0), (2027, 3, 28, 18, 10)),
            ((2027, 1, 18, 13, 0), (2027, 1, 18, 18, 10)), ((2026, 11, 27, 13, 15), (2026, 11, 29, 18, 10)),
        ):
            before = (*shut[:3], 2, 0)
            self.assertIsNone(self.hole((before, shut), (back, (*back[:3], 21, 0))), shut)
        self.assertEqual(self.hole(((12, 24, 2, 0), (12, 24, 13, 15)), ((12, 27, 18, 20), (12, 27, 21, 0))), ["12-27 18:00", "12-27 18:20"])

    def test_a_whole_lost_session_is_a_hole(self):
        self.assertEqual(self.hole(((12, 14, 2, 0), (12, 14, 17, 0)), ((12, 15, 18, 0), (12, 15, 21, 0))), ["12-14 18:00", "12-15 18:00"])

    def test_one_or_two_lost_bars_are_let_go_unless_it_is_the_opening_bar(self):
        # Yahoo's fill has no midnight bar, and no 18:00 and 18:05 bar on a Sunday.
        self.assertIsNone(self.hole(((12, 21, 18, 0), (12, 22, 0, 0)), ((12, 22, 0, 5), (12, 22, 12, 0))))
        self.assertIsNone(self.hole(((12, 18, 12, 0), (12, 18, 17, 0)), ((12, 20, 18, 10), (12, 20, 23, 0))))
        self.assertEqual(self.hole(((12, 21, 18, 0), (12, 22, 0, 0)), ((12, 22, 0, 15), (12, 22, 12, 0))), ["12-22 00:00", "12-22 00:15"])
        self.assertEqual(self.hole(((12, 21, 18, 0), (12, 22, 9, 30)), ((12, 22, 9, 35), (12, 22, 12, 0))), ["12-22 09:30", "12-22 09:35"])

    def test_a_hole_on_friday_is_still_there_on_monday_morning(self):
        self.assertEqual(self.hole(((12, 17, 18, 0), (12, 18, 9, 30)), ((12, 18, 12, 0), (12, 18, 17, 0)), ((12, 20, 18, 0), (12, 21, 9, 35))), ["12-18 09:30", "12-18 12:00"])
        # And gone by Tuesday, 36 hours of trading later.
        self.assertIsNone(self.hole(((12, 17, 18, 0), (12, 18, 9, 30)), ((12, 18, 12, 0), (12, 18, 17, 0)), ((12, 20, 18, 0), (12, 21, 17, 0)), ((12, 21, 18, 0), (12, 22, 9, 35))))

    def test_the_minutes_after_the_newest_bar_close_the_question(self):
        back = int(datetime(2026, 12, 23, 15, 6, tzinfo=ET).timestamp())
        self.assertEqual(self.hole(((12, 22, 18, 0), (12, 23, 9, 30)), minutes=[back]), ["12-23 09:30", "12-23 15:05"])

    def test_the_plan_says_it(self):
        state = {"trades": [], "open": None, "pending": {"exit": None, "queued": [], "waiting": []}, "on_close": True, "slip": 0.25, "broker": None, "forming": None, "hole": [1, 2]}
        self.assertEqual(account_trader.build_plan(state, START, WIDTH, [])["hole"], [1, 2])


class LaneTests(unittest.TestCase):
    def test_the_traded_charts_candle_goes_before_the_others(self):
        from futuresfund import server

        done, gate, last = [], threading.Event(), threading.Event()
        name = "test-lane"
        self.addCleanup(server._LANES.pop, name, None)
        server._later(name, gate.wait, "hold")
        for root in ("YM", "GC", "LE"):
            server._later(name, lambda root=root: done.append(root), "candle")
        server._later(name, lambda: done.append("NQ 10:04"), "candle", first=True)
        server._later(name, lambda: done.append("NQ 10:05"), "candle", first=True)
        server._later(name, last.set, "end")
        gate.set()
        self.assertTrue(last.wait(5))
        self.assertEqual(done, ["NQ 10:04", "NQ 10:05", "YM", "GC", "LE"])

    def test_only_a_running_strategys_contract_is_first(self):
        from futuresfund import server

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(book, "BOOK_PATH", Path(folder) / "book.json"):
            self.assertFalse(server._is_traded({"instrument": "NQ1!"}))
            stored = book.load()
            stored["executing"] = [{"id": "card", "root": "NQ"}]
            book.save(stored)
            self.assertTrue(server._is_traded({"instrument": "NQ1!"}))
            self.assertFalse(server._is_traded({"instrument": "ES1!"}))
            self.assertFalse(server._is_traded({"instrument": "nonsense"}))

    def test_the_strategy_hears_of_its_candle_while_the_others_are_still_being_stored(self):
        # 2026-12-24, 08:50 to 08:53: NQ's candle was stored 16, 47, 51 and 33 seconds after its minute, behind the others.
        from futuresfund import server

        class Posted:
            async def body(self):
                return b'{"id":"desk-bar","account":"","instrument":"NQ!","timeframe":"1","time":"2026-12-22 10:04:00","open":1,"high":2,"low":0.5,"close":1.5,"volume":10}'

        gate, heard, stored = threading.Event(), threading.Event(), threading.Event()
        self.addCleanup(gate.set)
        with mock.patch.object(server, "webhook_token", return_value="t"), mock.patch("futuresfund.alert_watch.note_alert"), \
                mock.patch.object(server, "_is_traded", return_value=True), \
                mock.patch.object(server, "trade_candle", lambda board, signal: heard.set()), \
                mock.patch.object(server, "handle_interval", lambda board, signal: stored.set()):
            server._later("candles", gate.wait, "hold")
            self.assertTrue(asyncio.run(server._take_alert("t", Posted()))["queued"])
            self.assertTrue(heard.wait(5))
            self.assertFalse(stored.is_set())
            gate.set()
            self.assertTrue(stored.wait(5))


class StoreTests(unittest.TestCase):
    """What one candle does to the chart file, which holds every contract, and to the archive, a file a contract and month."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for patch in (mock.patch.object(chart_feed, "LIVE_BARS_PATH", self.folder / "live.json"),
                      mock.patch.object(chart_feed, "_held", (None, [])), mock.patch.object(chart_feed, "_early", {})):
            patch.start()
            self.addCleanup(patch.stop)
        chart_feed._archive_dir().mkdir()

    def candle(self, minute, close=28000.0, name="NQ1!"):
        return {"id": "desk-bar", "instrument": name, "timeframe": "1m", "bar_time": f"2026-12-22T15:{minute:02}:00+00:00", "price": close, "open": close, "high": close, "low": close, "volume": 5}

    def record(self, *args, **kwargs):
        from futuresfund.ingestion import _bar

        signal = self.candle(*args, **kwargs)
        return chart_feed.record_live_bar(signal, _bar(signal))

    def archived(self, root):
        return [json.loads(line)["c"] for path in sorted(chart_feed._archive_dir().glob(f"{root}_*.jsonl")) for line in path.read_text(encoding="utf-8").splitlines()]

    def test_a_traded_candle_is_there_for_the_strategy_before_the_chart_file_has_it_and_is_filed_once(self):
        from futuresfund import session

        self.record(4)
        seen = []
        with mock.patch.object(live, "on_candle", lambda board, signal: seen.append((max(research_bars._live("NQ").values())[3], len(chart_feed.live_bars("NQ"))))):
            session.trade_candle(None, self.candle(5, 28010.0))
        self.assertEqual(seen, [(28010.0, 1)])
        self.record(5, 28010.0)
        self.assertEqual([row["c"] for row in chart_feed.live_bars("NQ")], [28000.0, 28010.0])
        self.assertEqual(self.archived("NQ"), [28000.0, 28010.0])
        self.record(5, 28011.0)   # the same minute sent again, with another close
        self.assertEqual(self.archived("NQ"), [28000.0, 28010.0, 28011.0])
        self.assertEqual([row["c"] for row in chart_feed.live_bars("NQ")], [28000.0, 28011.0])

    def test_a_traded_candle_under_the_wrong_name_goes_to_the_contract_of_its_price(self):
        from futuresfund import session

        self.record(4)
        self.record(4, 4300.0, "GC1!")
        with mock.patch.object(live, "on_candle"):
            session.trade_candle(None, self.candle(5, 4301.0))
        self.record(5, 4301.0)
        self.assertEqual((self.archived("NQ"), self.archived("GC")), ([28000.0], [4300.0, 4301.0]))

    def test_the_chart_file_is_read_again_only_after_somebody_else_wrote_it(self):
        self.record(4)
        with mock.patch.object(chart_feed, "_load", side_effect=AssertionError("read again")):
            self.record(5, 28001.0)
            self.record(6, 28002.0)
        rows = json.loads(chart_feed.LIVE_BARS_PATH.read_text(encoding="utf-8"))
        self.assertEqual([row["c"] for row in rows], [28000.0, 28001.0, 28002.0])
        chart_feed.LIVE_BARS_PATH.write_text(json.dumps(rows[1:]), encoding="utf-8")
        self.record(7, 28003.0)
        self.assertEqual([row["c"] for row in chart_feed.live_bars("NQ")], [28001.0, 28002.0, 28003.0])


if __name__ == "__main__":
    unittest.main()

import json
import random
import re
import shutil
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

import numpy as np

from futuresfund import confluence_search as cs

ROOT = Path(__file__).resolve().parent.parent
NY = ZoneInfo("America/New_York")
DAY = "2026-11-03"                                  # a Tuesday, on winter time
# On NQ ($20 a point, 0.25 a tick) a long entered at a close of 20000 fills at 20000.25; its $100 stop is 19995 and its
# $150 target 20007.5. A short fills at 19999.75 with the stop at 20005 and the target at 19992.5.
QUIET = (20000.0, 20001.0, 19999.0, 20000.0)        # a bar that reaches neither
STOPPED = -121.0                                    # the stop, one tick worse, and $11 of commission
AT_TARGET = 134.0


def at(day: str, clock: str) -> int:
    """The epoch second of a New York clock time."""
    return int(datetime.strptime(f"{day} {clock}", "%Y-%m-%d %H:%M").replace(tzinfo=NY).timestamp())


def clocked(clock: str, rows: list[tuple]) -> list[tuple]:
    """Five-minute bars one after the other from this clock: each (open, high, low, close) gets its time."""
    hour, minute = (int(part) for part in clock.split(":"))
    start = hour * 60 + minute
    return [(f"{(start + 5 * index) // 60:02d}:{(start + 5 * index) % 60:02d}", *row) for index, row in enumerate(rows)]


def tape_of(rows: list[tuple], day: str = DAY, **settings) -> cs.Tape:
    """A tape of NQ five-minute bars: rows are (New York clock, open, high, low, close)."""
    values = {"point": 20.0, "tick": 0.25, "bar_seconds": 300, **settings}
    return cs.Tape([at(day, row[0]) for row in rows], [row[1] for row in rows], [row[2] for row in rows],
                   [row[3] for row in rows], [row[4] for row in rows], **values)


def after_entry(*rows: tuple, side: int = 1, stop: float = 100, target: float = 150) -> tuple:
    """What a trade entered at the close of a quiet 09:00 bar does on the bars that follow."""
    return tape_of(clocked("09:00", [QUIET, *rows])).outcome(0, side, stop, target)


def steady_tape(count: int = 240) -> cs.Tape:
    """Quiet five-minute bars from Sunday 18:00: every bar is in the session and none is a daily-close bar."""
    start = at("2026-11-01", "18:00")
    return cs.Tape([start + 300 * index for index in range(count)], [20000.0] * count, [20001.0] * count,
                   [19999.0] * count, [20000.0] * count, point=20.0, tick=0.25, bar_seconds=300)


def signal(count: int, longs=(), shorts=()) -> np.ndarray:
    values = np.zeros(count, dtype=np.int8)
    values[list(longs)] = 1
    values[list(shorts)] = -1
    return values


def scripted(result):
    """A stand-in for the fill rules: every trade ends on the next bar with the profit result(bar, side, stop,
    target) gives, or (profit, guessed)."""
    def settle(_tape, i, side, stop, target):
        found = result(i, side, stop, target)
        profit, guessed = found if isinstance(found, tuple) else (found, False)
        return i + 1, float(profit), "XL" if side > 0 else "XS", False, guessed
    return settle


def made_bars(seed: int, count: int, tick: float, price: float) -> list[tuple]:
    """Made-up five-minute bars (epoch, open, high, low, close) built to reach the rare fill rules: gaps past a stop
    or a target, an open exactly between the high and the low, prices off the tick grid, holes before 16:00 and bars
    that open from 17:00 to 18:00."""
    rng = random.Random(seed)
    epoch = at("2026-10-25", "18:00")               # a Sunday, a week before the clocks change
    rows = []
    while len(rows) < count:
        moment = datetime.fromtimestamp(epoch, NY)
        minute = moment.hour * 60 + moment.minute
        day_rng = random.Random(seed * 77 + moment.toordinal())
        weekday = moment.weekday()
        weekend = weekday == 5 or (weekday == 4 and minute >= 17 * 60) or (weekday == 6 and minute < 18 * 60)
        shut = 17 * 60 <= minute < 18 * 60 and day_rng.random() < 0.3
        hole_from = 15 * 60 + 50 - 5 * day_rng.randint(0, 6)
        hole_to = 17 * 60 + 55 if day_rng.random() < 0.34 else 16 * 60 + 5 * day_rng.randint(0, 23)
        in_hole = day_rng.random() < 0.6 and hole_from <= minute < hole_to
        if weekend or shut or in_hole:
            epoch += 300
            continue
        wide = 4 if rng.random() < 0.05 else 1
        gap = rng.choice([0, 0, 0, 0, 1, -1, 2, -2]) * (rng.choice([6, 15, 40]) if rng.random() < 0.15 else 1)
        opened = price + gap * tick
        closed = opened + round(rng.gauss(0, 12 * wide)) * tick
        high = max(opened, closed) + rng.randint(0, 12 * wide) * tick
        low = min(opened, closed) - rng.randint(0, 12 * wide) * tick
        if rng.random() < 0.12:
            reach = rng.randint(1, 12 * wide) * tick
            high, low = opened + reach, opened - reach
            closed = min(high, max(low, closed))
        if rng.random() < 0.05:
            opened, high, low, closed = (value + tick / 2 for value in (opened, high, low, closed))
        rows.append((epoch, round(opened, 6), round(high, 6), round(low, 6), round(closed, 6)))
        price = round(closed / tick) * tick
        epoch += 300
    return rows


def made_tape(rows: list[tuple], **settings) -> cs.Tape:
    values = {"point": 20.0, "tick": 0.25, "bar_seconds": 300, **settings}
    return cs.Tape([row[0] for row in rows], [row[1] for row in rows], [row[2] for row in rows],
                   [row[3] for row in rows], [row[4] for row in rows], **values)


def shared_signals(seed: int, count: int, members: int = 4, events: int = 160) -> dict[str, np.ndarray]:
    """Signals of strategies that answer the same events, each taking some of them, up to two bars late."""
    rng = random.Random(seed)
    places = sorted(rng.sample(range(5, count - 5), events))
    ways = [rng.choice([1, -1]) for _ in places]
    found = {}
    for number in range(1, members + 1):
        values = np.zeros(count, dtype=np.int8)
        for place, way in zip(places, ways):
            if rng.random() < 0.7:
                values[place + rng.randint(0, 2)] = way if rng.random() < 0.85 else -way
        found[f"strategy {number}"] = values
    return found


class LatchTests(unittest.TestCase):
    def test_a_signal_stays_good_for_the_window_and_no_longer(self):
        self.assertEqual(cs.latch([0, 1, 0, 0, 0, -1, 0], 3).tolist(), [0, 1, 1, 1, 0, -1, -1])

    def test_a_window_of_one_is_the_signals_own_bar(self):
        self.assertEqual(cs.latch([0, 1, 0, -1, -1, 0], 1).tolist(), [0, 1, 0, -1, -1, 0])

    def test_a_newer_signal_replaces_the_older_one(self):
        self.assertEqual(cs.latch([1, -1, 0, 0], 3).tolist(), [1, -1, -1, -1])

    def test_a_bar_with_no_value_is_no_signal(self):
        # The engine's plot has no value on some bars: None, or not a number.
        self.assertEqual(cs.latch([None, 1.0, float("nan"), 0.0], 2).tolist(), [0, 1, 1, 0])
        self.assertEqual(cs.latch([], 3).tolist(), [])


class AgreementTests(unittest.TestCase):
    def test_agreement_starts_when_enough_strategies_agree(self):
        one, two, three = signal(8, longs=[2]), signal(8, longs=[2]), signal(8, shorts=[5])
        longs, shorts = cs.agreement([cs.latch(one, 1), cs.latch(two, 1), cs.latch(three, 1)], 2)
        self.assertEqual((longs.tolist(), shorts.tolist()), ([2], []))
        # All three are needed: two are not enough.
        longs, shorts = cs.agreement([cs.latch(one, 1), cs.latch(two, 1), cs.latch(three, 1)], 3)
        self.assertEqual((longs.tolist(), shorts.tolist()), ([], []))

    def test_a_signal_the_other_way_stops_the_agreement(self):
        states = [cs.latch(signal(8, longs=[2]), 3), cs.latch(signal(8, longs=[3]), 3), cs.latch(signal(8, shorts=[1]), 3)]
        # Two agree long on bar 3, but the third still says short there. On bar 4 its short has aged out.
        self.assertEqual(cs.agreement(states, 2)[0].tolist(), [4])
        self.assertEqual(cs.agreement(states[:2], 2)[0].tolist(), [3])

    def test_only_the_first_bar_of_an_agreement_is_an_edge(self):
        states = [cs.latch(signal(12, longs=[2, 8]), 3), cs.latch(signal(12, longs=[2, 9]), 3)]
        # Agreement holds on bars 2 to 4, ends, and starts again on bar 9.
        self.assertEqual(cs.agreement(states, 2)[0].tolist(), [2, 9])

    def test_an_agreement_on_the_first_bar_is_an_edge(self):
        states = [np.array([-1, -1, 0], dtype=np.int8), np.array([-1, 0, 0], dtype=np.int8)]
        self.assertEqual(cs.agreement(states, 2)[1].tolist(), [0])

    def test_no_bar_starts_both_a_long_and_a_short_agreement(self):
        rng = np.random.default_rng(3)
        states = [cs.latch(rng.choice([0, 0, 1, -1], size=400), 3) for _ in range(4)]
        longs, shorts = cs.agreement(states, 2)
        self.assertGreater(len(longs) + len(shorts), 20)
        self.assertEqual(set(longs.tolist()) & set(shorts.tolist()), set())

    def test_no_strategies_agree_on_nothing(self):
        longs, shorts = cs.agreement([], 2)
        self.assertEqual((longs.tolist(), shorts.tolist()), ([], []))


class TapeTests(unittest.TestCase):
    def test_the_desk_is_flat_on_bars_that_close_from_16_00_to_18_00(self):
        tape = tape_of([(clock, *QUIET) for clock in ("15:50", "15:55", "16:00", "16:55", "17:55", "18:00")])
        self.assertEqual(tape.desk_closed.tolist(), [False, True, True, True, False, False])
        # The session is told by the bar's open: 18:00 to 16:00.
        self.assertEqual(tape.in_session.tolist(), [True, True, False, False, False, True])
        self.assertEqual(tape.can_enter.tolist(), [True, False, False, False, False, True])

    def test_the_clock_is_new_yorks_in_summer_too(self):
        tape = tape_of([(clock, *QUIET) for clock in ("15:50", "15:55", "18:00")], day="2026-07-07")
        self.assertEqual(tape.open_clock.tolist(), [15 * 60 + 50, 15 * 60 + 55, 18 * 60])
        self.assertEqual(tape.desk_closed.tolist(), [False, True, False])

    def test_the_bar_length_is_the_commonest_step_and_a_hole_does_not_stretch_a_bar(self):
        clocks = ("15:35", "15:40", "15:45", "15:50", "18:00", "18:05")
        quiet = [[value] * len(clocks) for value in QUIET]
        # No bar length is given here: the tape works it out.
        tape = cs.Tape([at(DAY, clock) for clock in clocks], *quiet, point=20.0, tick=0.25)
        self.assertEqual(tape.bar_seconds, 300)
        # The 15:50 bar closes at 15:55 by its length, not at 18:00 where the next bar starts.
        self.assertEqual(tape.close_clock.tolist()[3], 15 * 60 + 55)
        self.assertFalse(tape.desk_closed[3])

    def test_each_bar_knows_the_next_bar_that_closes_every_trade_and_where_the_desk_was_last_flat(self):
        tape = tape_of([(clock, *QUIET) for clock in ("15:45", "15:50", "15:55", "16:00", "18:00", "18:05")])
        self.assertEqual(tape.next_desk_close.tolist(), [2, 2, 3, 6, 6, 6])
        self.assertEqual(tape.flat_from.tolist(), [0, 0, 0, 3, 4, 4])

    def test_a_tape_of_the_desks_bars_takes_the_contracts_point_value_and_tick(self):
        from futuresfund.backtrader_engine import Bar

        bars = [Bar(at(DAY, "09:00"), 4000.0, 4002.0, 3999.0, 4001.0, 10.0),
                Bar(at(DAY, "09:05"), 4001.0, 4005.0, 4000.0, 4004.0, 10.0)]
        tape = cs.Tape.from_bars(bars, "GC")
        self.assertEqual((tape.point, tape.tick, tape.slip, tape.count), (100.0, 0.1, 0.1, 2))
        # The middle bar's range in dollars: (3 + 5) / 2 points of gold.
        self.assertEqual(tape.bar_dollars(), 400.0)

    def test_a_chart_with_no_bars_gives_no_trades(self):
        tape = cs.Tape([], [], [], [], [], point=20.0, tick=0.25)
        self.assertEqual((tape.count, tape.bar_dollars()), (0, 0.0))
        self.assertEqual(cs.run(tape, [], [], "both", 100, 150), [])
        found = cs.search(tape, {"one": signal(0), "two": signal(0)}, find=(0, -1), exits=[(100.0, 150.0)])
        self.assertEqual((found["tried"], found["passed"], found["skipped"], found["rows"]), (0, 0, 0, []))


class OutcomeTests(unittest.TestCase):
    def test_the_stop_fills_first_when_the_open_is_nearer_the_low(self):
        tape = tape_of(clocked("09:00", [QUIET, (20001.0, 20009.0, 19994.0, 20000.0)]))
        self.assertEqual(tape.outcome(0, 1, 100, 150), (1, STOPPED, "XL", False))
        # The bar reached both: which filled is the engine's guess from the bar's shape.
        self.assertTrue(tape.guessed(0, 1, 100, 150))

    def test_the_target_fills_first_when_the_open_is_nearer_the_high(self):
        self.assertEqual(after_entry((20002.0, 20009.0, 19994.0, 20000.0)), (1, AT_TARGET, "XL", False))

    def test_an_open_exactly_between_the_high_and_the_low_goes_to_the_low_first(self):
        self.assertEqual(after_entry((20001.5, 20009.0, 19994.0, 20000.0)), (1, STOPPED, "XL", False))
        self.assertEqual(after_entry((20000.5, 20009.0, 19992.0, 20000.0), side=-1), (1, AT_TARGET, "XS", False))

    def test_a_short_stops_when_the_high_comes_first(self):
        self.assertEqual(after_entry((20002.0, 20009.0, 19992.0, 20000.0), side=-1), (1, STOPPED, "XS", False))
        # Nearer the low, the low comes first: the short's target.
        self.assertEqual(after_entry((20000.0, 20009.0, 19992.0, 20000.0), side=-1), (1, AT_TARGET, "XS", False))

    def test_a_bar_that_opens_past_the_stop_fills_at_its_open_less_a_tick(self):
        # It later reaches the target, and still stops: (19989.75 - 20000.25) * 20 - 11.
        tape = tape_of(clocked("09:00", [QUIET, (19990.0, 20010.0, 19988.0, 20009.0)]))
        self.assertEqual(tape.outcome(0, 1, 100, 150), (1, -221.0, "XL", False))
        self.assertFalse(tape.guessed(0, 1, 100, 150))
        self.assertEqual(after_entry((20010.0, 20012.0, 19990.0, 19991.0), side=-1), (1, -221.0, "XS", False))

    def test_a_bar_that_opens_past_the_target_fills_at_its_open(self):
        # It later reaches the stop, and still wins: (20012 - 20000.25) * 20 - 11.
        self.assertEqual(after_entry((20012.0, 20013.0, 19990.0, 19991.0)), (1, 224.0, "XL", False))
        self.assertEqual(after_entry((19988.0, 20010.0, 19987.0, 20009.0), side=-1), (1, 224.0, "XS", False))

    def test_a_bar_that_reaches_one_level_fills_that_one(self):
        tape = tape_of(clocked("09:00", [QUIET, QUIET, (20000.0, 20001.0, 19995.0, 19996.0)]))
        self.assertEqual(tape.outcome(0, 1, 100, 150), (2, STOPPED, "XL", False))
        self.assertFalse(tape.guessed(0, 1, 100, 150))
        self.assertEqual(after_entry(QUIET, QUIET, (20000.0, 20007.5, 19999.0, 20007.0)), (3, AT_TARGET, "XL", False))

    def test_the_stop_and_the_target_sit_on_the_tick_grid_away_from_the_close(self):
        # From a close of 20000.1 the stop 19995.1 moves down to 19995.0 and the target 20007.6 up to 20007.75, so
        # the second bar reaches neither. The third fills the target: (20007.75 - 20000.35) * 20 - 11.
        found = tape_of(clocked("09:00", [(20000.0, 20001.0, 19999.0, 20000.1), (20000.0, 20007.6, 19995.05, 20000.0),
                                          (20000.0, 20007.75, 19996.0, 20007.0)])).outcome(0, 1, 100, 150)
        self.assertEqual(found, (2, 137.0, "XL", False))

    def test_a_target_no_further_than_the_fill_is_not_placed(self):
        # A $5 target on NQ is one tick: the entry's own fill price. The engine drops it, so only the stop works.
        found = after_entry((20000.0, 20003.0, 19999.0, 20002.0), (20002.0, 20003.0, 19994.0, 19996.0), stop=100, target=5)
        self.assertEqual(found, (2, STOPPED, "XL", False))

    def test_a_loss_of_the_stops_dollars_at_a_close_ends_the_trade_on_that_close(self):
        # The low stays above the stop, and the close leaves the trade $100 down: (19995 - 20000.25) * 20 - 11.
        self.assertEqual(after_entry((20000.0, 20001.0, 19995.25, 19995.25)), (1, -116.0, "Open P&L > SL Risk", True))
        self.assertEqual(after_entry((20000.0, 20004.75, 19999.0, 20004.75), side=-1), (1, -116.0, "Open P&L > SL Risk", True))
        # One tick better and the trade goes on.
        self.assertEqual(after_entry((20000.0, 20001.0, 19995.5, 19995.5), QUIET)[2], "open")

    def test_golds_tick_leaves_that_loss_a_hair_short_and_it_still_closes(self):
        # 3795.8 - (3796.7 + 0.1) is -0.9999999999995 in binary: $99.99999999995 down. Pine calls that equal to $100.
        tape = cs.Tape([at(DAY, "01:05"), at(DAY, "01:10"), at(DAY, "01:15")], [3796.5, 3796.7, 3795.8],
                       [3797.0, 3797.0, 3796.0], [3796.0, 3795.75, 3795.0], [3796.7, 3795.8, 3795.5], point=100.0, tick=0.1)
        self.assertLess(abs((3795.8 - (3796.7 + 0.1)) * 100.0 + 100.0), 1e-10)
        self.assertGreater((3795.8 - (3796.7 + 0.1)) * 100.0, -100.0)
        self.assertEqual(tape.outcome(0, 1, 100, 150), (1, -121.0, "Open P&L > SL Risk", True))

    def test_the_desk_closes_the_trade_on_the_bar_that_ends_at_16_00(self):
        # (20001 - 0.25 - 20000.25) * 20 - 11.
        tape = tape_of(clocked("15:40", [QUIET, QUIET, QUIET, (20000.0, 20002.0, 19999.0, 20001.0), QUIET]))
        self.assertEqual(tape.outcome(0, 1, 100, 150), (3, -1.0, "Desk close 16:00", True))
        self.assertEqual(tape.outcome(0, -1, 100, 150), (3, -41.0, "Desk close 16:00", True))

    def test_the_daily_close_is_named_when_its_bar_also_holds_the_loss(self):
        # The script queues the open-loss close first, and the daily close cancels it and closes the trade itself.
        tape = tape_of(clocked("15:40", [QUIET, QUIET, QUIET, (19997.0, 19998.0, 19995.25, 19995.25)]))
        self.assertEqual(tape.outcome(0, 1, 100, 150), (3, -116.0, "Desk close 16:00", True))

    def test_a_stop_inside_the_daily_close_bar_fills_as_a_stop(self):
        tape = tape_of(clocked("15:40", [QUIET, QUIET, QUIET, (20000.0, 20001.0, 19994.0, 19996.0)]))
        self.assertEqual(tape.outcome(0, 1, 100, 150), (3, STOPPED, "XL", False))

    def test_a_bar_that_opens_outside_the_session_closes_the_trade(self):
        # A hole swallowed the daily-close bars; the 17:55 bar closes at 18:00, so only the session close acts on it.
        tape = tape_of([("15:40", *QUIET), ("17:55", 20001.0, 20003.0, 20000.0, 20002.0), ("18:00", *QUIET)])
        self.assertEqual(tape.outcome(0, 1, 100, 150), (1, 19.0, "Session", True))
        # With the loss reached on that bar the open-loss close, queued first, is the one that fills.
        tape = tape_of([("15:40", *QUIET), ("17:55", 19996.0, 19997.0, 19995.25, 19995.25), ("18:00", *QUIET)])
        self.assertEqual(tape.outcome(0, 1, 100, 150), (1, -116.0, "Open P&L > SL Risk", True))

    def test_a_trade_still_open_when_the_bars_end_is_no_trade(self):
        tape = tape_of(clocked("09:00", [QUIET, QUIET, QUIET]))
        self.assertEqual(tape.outcome(0, 1, 100, 150), (-1, 0.0, "open", False))
        # Entered on the last bar: nothing follows it.
        self.assertEqual(tape.outcome(2, -1, 100, 150), (-1, 0.0, "open", False))

    def test_an_outcome_is_worked_out_once(self):
        tape = tape_of(clocked("09:00", [QUIET, (20002.0, 20009.0, 19994.0, 20000.0)]))
        with mock.patch.object(cs.Tape, "_settle", autospec=True, side_effect=cs.Tape._settle) as settle:
            first = tape.outcome(0, 1, 100, 150)
            self.assertEqual(tape.outcome(0, 1, 100, 150), first)
            self.assertTrue(tape.guessed(0, 1, 100, 150))
            self.assertEqual(settle.call_count, 1)
            tape.forget()
            tape.outcome(0, 1, 100, 150)
            self.assertEqual(settle.call_count, 2)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tape = tape_of(clocked("09:00", [
            QUIET,
            QUIET,                                      # 1: a long edge, entered at 20000
            QUIET,                                      # 2: a long edge while that trade is open
            (20000.0, 20008.0, 19999.0, 20000.0),       # 3: the long reaches its target; a short edge on the same bar
            QUIET,
            (20000.0, 20004.75, 19999.0, 20004.75),     # 5: the short is $100 down at the close; a long edge here
            QUIET,                                      # 6: a long edge
            (20000.0, 20001.0, 19994.0, 19996.0),       # 7: that long stops
            QUIET,
        ]))
        self.longs, self.shorts = [1, 2, 5, 6], [3]

    def test_an_edge_is_taken_only_when_the_desk_is_flat(self):
        trades = cs.run(self.tape, self.longs, self.shorts, "both", 100, 150)
        # Bar 2 is lost in the trade. The target on bar 3 leaves the desk flat on that bar, so its edge is taken; the
        # close on bar 5 does not, so bar 5's edge is lost and bar 6's is taken.
        self.assertEqual([(t["entry"], t["exit"], t["side"], t["pnl"], t["reason"]) for t in trades],
                         [(1, 3, 1, AT_TARGET, "XL"), (3, 5, -1, -116.0, "Open P&L > SL Risk"), (6, 7, 1, STOPPED, "XL")])

    def test_a_trade_names_its_bars_and_their_times(self):
        first = cs.run(self.tape, self.longs, self.shorts, "both", 100, 150)[0]
        self.assertEqual(first, {"entry": 1, "exit": 3, "side": 1, "pnl": AT_TARGET, "reason": "XL",
                                 "in": at(DAY, "09:05"), "out": at(DAY, "09:15"), "guessed": False, "holed": False})

    def test_a_bar_with_both_edges_takes_neither(self):
        self.assertEqual(cs.run(self.tape, [1, 6], [1], "both", 100, 150)[0]["entry"], 6)
        self.assertEqual(cs.run(self.tape, [1], [1], "long", 100, 150), [])

    def test_one_side_takes_only_its_own_edges(self):
        longs = cs.run(self.tape, self.longs, self.shorts, "long", 100, 150)
        # Without the short, bar 5's long edge is taken: the desk is flat there.
        self.assertEqual([(t["entry"], t["side"]) for t in longs], [(1, 1), (5, 1), (6, 1)])
        shorts = cs.run(self.tape, self.longs, self.shorts, "short", 100, 150)
        self.assertEqual([(t["entry"], t["side"]) for t in shorts], [(3, -1)])
        with self.assertRaises(ValueError):
            cs.run(self.tape, self.longs, self.shorts, "sideways", 100, 150)

    def test_only_entries_from_first_to_last_are_listed(self):
        trades = cs.run(self.tape, self.longs, self.shorts, "both", 100, 150, first=2, last=5)
        # The trade entered on bar 1 is not listed and still blocks bar 2, as it does in the engine's run.
        self.assertEqual([t["entry"] for t in trades], [3])
        # Given only the window's own edges, the desk starts it flat.
        trades = cs.run(self.tape, [2, 5, 6], [3], "both", 100, 150, first=2, last=5)
        self.assertEqual([t["entry"] for t in trades], [2, 3])

    def test_no_entry_on_a_daily_close_bar_or_outside_the_session(self):
        tape = tape_of([("15:50", *QUIET), ("15:55", *QUIET), ("16:00", *QUIET), ("18:00", *QUIET),
                        ("18:05", 20000.0, 20008.0, 19999.0, 20000.0), ("18:10", *QUIET)])
        trades = cs.run(tape, [1, 2, 3], [], "both", 100, 150)
        self.assertEqual([(t["entry"], t["exit"]) for t in trades], [(3, 4)])

    def test_a_trade_still_open_at_the_end_is_not_listed_and_nothing_follows_it(self):
        tape = tape_of(clocked("09:00", [QUIET] * 6))
        self.assertEqual(cs.run(tape, [1], [3], "both", 100, 150), [])


class MeasureTests(unittest.TestCase):
    def test_the_figures_of_a_trade_list(self):
        trades = [{"pnl": 100.0}, {"pnl": -40.0, "guessed": True}, {"pnl": -30.0}, {"pnl": 50.0}]
        self.assertEqual(cs.measure(trades), {"trades": 4, "wins": 2, "win": 50.0, "profit": 80.0, "drawdown": 70.0,
                                              "factor": 2.14, "biggest_loss": 40.0, "guessed": 1, "average_win": 75.0,
                                              "average_loss": 35.0, "day_closes": 0, "holed": 0})

    def test_no_trades_and_no_losing_trade(self):
        self.assertEqual(cs.measure([]), {"trades": 0, "wins": 0, "win": None, "profit": 0.0, "drawdown": 0.0,
                                          "factor": None, "biggest_loss": 0.0, "guessed": 0, "average_win": 0.0,
                                          "average_loss": 0.0, "day_closes": 0, "holed": 0})
        found = cs.measure([{"pnl": 134.0}, {"pnl": 134.0}, {"pnl": 134.0}])
        self.assertEqual((found["win"], found["factor"], found["drawdown"], found["biggest_loss"]), (100.0, None, 0.0, 0.0))

    def test_the_drawdown_is_the_deepest_fall_from_a_high_of_the_running_total(self):
        found = cs.measure([{"pnl": -50.0}, {"pnl": 200.0}, {"pnl": -80.0}, {"pnl": -60.0}, {"pnl": 300.0}])
        # It starts at 0: the first loss is a fall of 50. From the high of 150 the total falls 140.
        self.assertEqual((found["profit"], found["drawdown"], found["win"]), (310.0, 140.0, 40.0))


class ExitsTests(unittest.TestCase):
    def test_each_stop_gets_the_targets_nearest_one_and_a_half_two_and_three_times_it(self):
        # The desk's stop ladder ends at the owner's $1,000 cap (2026-12-18) and its take profit rungs are the pair targets.
        pairs = cs.exits_for("GC", reach=10050.0)
        self.assertEqual([target for stop, target in pairs if stop == 500.0], [750.0, 1000.0, 1500.0])
        self.assertEqual([target for stop, target in pairs if stop == 1000.0], [1500.0, 2000.0, 3000.0])
        self.assertEqual(max(stop for stop, _target in pairs), 1000.0)
        # Every target is larger than its stop (owner, 2026-11-13) and no larger than the session's reach.
        self.assertTrue(all(stop < target <= 10050.0 for stop, target in pairs))
        self.assertEqual(len(pairs), len(set(pairs)))

    def test_no_target_is_larger_than_an_average_session_moves(self):
        # Three times $1,000 is $3,000, which a $2,600 session does not reach: the nearest rung inside it is taken.
        nasdaq, gold = cs.exits_for("NQ", reach=2600.0), cs.exits_for("GC", reach=2600.0)
        self.assertEqual([target for stop, target in nasdaq if stop == 750.0], [1000.0, 1500.0, 2250.0])
        self.assertEqual([target for stop, target in gold if stop == 1000.0], [1500.0, 2000.0, 2500.0])

    def test_a_stop_inside_one_bar_is_not_tried(self):
        # Without a floor given: four hundredths of the session's reach, about a five-minute bar.
        self.assertEqual(sorted({stop for stop, _target in cs.exits_for("GC", reach=10050.0)}), [500.0, 750.0, 1000.0])
        self.assertEqual(min(stop for stop, _target in cs.exits_for("ES", reach=4000.0)), 250.0)
        # The chart's own typical bar as the floor: a 15-minute gold bar spans about $600.
        self.assertEqual(sorted({stop for stop, _target in cs.exits_for("GC", floor=600.0, reach=10050.0)}), [750.0, 1000.0])

    def test_the_sessions_reach_is_read_from_the_desk_when_it_is_not_given(self):
        with mock.patch("futuresfund.research_rules.target_cap", return_value=2900.0) as reach:
            pairs = cs.exits_for("YM")
        reach.assert_called_once_with("YM")
        self.assertEqual(max(target for _stop, target in pairs), 2500.0)
        self.assertEqual(min(stop for stop, _target in pairs), 250.0)
        # A chart with too few bars has no reach: every rung is tried.
        with mock.patch("futuresfund.research_rules.target_cap", return_value=None):
            self.assertEqual(min(stop for stop, _target in cs.exits_for("YM")), 100.0)


class SearchTests(unittest.TestCase):
    EVEN = list(range(10, 240, 20))                 # twelve bars, six in each half of the tape

    def find(self, signals, result, exits=((100.0, 150.0),), rules=None, last=239, **settings):
        tape = steady_tape()
        # These tests read every side and every set's own row; the search's own defaults are tested below.
        settings = {"windows": (1,), "sizes": (2,), "sides": cs.SIDES, "distinct": False, **settings}
        with mock.patch.object(cs.Tape, "_settle", autospec=True, side_effect=scripted(result)):
            return cs.search(tape, signals, find=(0, last), exits=list(exits), rules=rules, **settings)

    def pair(self, bars=None, shorts=()):
        bars = self.EVEN if bars is None else bars
        return {"one": signal(240, longs=bars, shorts=shorts), "two": signal(240, longs=bars, shorts=shorts)}

    def test_a_checklist_that_passes_is_listed_with_its_figures(self):
        found = self.find(self.pair(), lambda *_: 100.0)
        # Both sides and longs only were simulated; there is no short edge to try.
        self.assertEqual((found["tried"], found["passed"], found["skipped"], len(found["rows"])), (2, 2, 0, 1))
        row = found["rows"][0]
        self.assertEqual((row["members"], row["need"], row["window"], row["side"], row["stop"], row["target"]),
                         (["one", "two"], 2, 1, "both", 100.0, 150.0))
        self.assertEqual(row["find"], {"trades": 12, "wins": 12, "win": 100.0, "profit": 1200.0, "drawdown": 0.0,
                                       "factor": None, "biggest_loss": 0.0, "guessed": 0, "average_win": 100.0,
                                       "average_loss": 0.0, "day_closes": 0, "holed": 0})
        self.assertEqual([half["trades"] for half in row["halves"]], [6, 6])

    def test_a_trade_still_open_at_the_end_of_the_window_is_not_counted(self):
        # The window ends on bar 230, where the last trade is entered: it closes on bar 231, outside the window.
        row = self.find(self.pair(), lambda *_: 100.0, last=230)["rows"][0]
        self.assertEqual((row["find"]["trades"], row["find"]["profit"]), (11, 1100.0))

    def test_a_checklist_with_too_few_edges_is_not_simulated(self):
        found = self.find(self.pair(self.EVEN[:9]), lambda *_: 100.0)
        self.assertEqual((found["tried"], found["skipped"], found["rows"]), (0, 1, []))

    def test_a_loss_does_not_pass(self):
        found = self.find(self.pair(), lambda *_: -50.0)
        self.assertEqual((found["tried"], found["passed"], found["rows"]), (2, 0, []))

    def test_wins_that_barely_cover_the_losses_do_not_pass(self):
        # In each half three wins of $100 and three losses of $80: a profit, at a factor of 1.25.
        thin = lambda bar, *_: 100.0 if (bar // 20) % 2 == 0 else -80.0
        self.assertEqual(self.find(self.pair(), thin)["rows"], [])
        row = self.find(self.pair(), thin, rules={"min_factor": 1.2})["rows"][0]
        self.assertEqual((row["find"]["profit"], row["find"]["factor"], row["find"]["win"]), (120.0, 1.25, 50.0))

    def test_each_half_of_the_window_has_to_trade_and_to_make_money(self):
        # The second half loses, though the whole window makes $560.
        late_loss = lambda bar, *_: 100.0 if bar < 120 or bar in (130, 150) else -60.0
        self.assertEqual(self.find(self.pair(), late_loss)["rows"], [])
        # Ten trades in the first half and two in the second.
        early = list(range(10, 110, 10)) + [130, 150]
        self.assertEqual(self.find(self.pair(early), lambda *_: 100.0)["rows"], [])
        self.assertEqual(len(self.find(self.pair(early), lambda *_: 100.0, rules={"min_half_trades": 2})["rows"]), 1)

    def test_a_checklist_that_leans_on_guessed_trades_is_not_listed(self):
        # One trade in twelve ended on a bar that reached both the stop and the target: over 5 in 100.
        one_guess = lambda bar, *_: (100.0, bar == 50)
        self.assertEqual(self.find(self.pair(), one_guess)["rows"], [])
        row = self.find(self.pair(), one_guess, rules={"max_guessed": 10})["rows"][0]
        self.assertEqual(row["find"]["guessed"], 1)

    def test_the_callers_rules_replace_the_modules_own(self):
        few = self.pair(list(range(10, 240, 30)))      # eight bars, four in each half
        self.assertEqual(self.find(few, lambda *_: 100.0)["rows"], [])
        for rules in ({"min_trades": 6}, {"min_find_trades": 6}, {"min_trades": 6, "min_edges": 8}):
            self.assertEqual(self.find(few, lambda *_: 100.0, rules=rules)["rows"][0]["find"]["trades"], 8, rules)
        # The answer names the gates it used, the caller's and the module's own.
        self.assertEqual(self.find(few, lambda *_: 100.0, rules={"min_find_trades": 6, "min_factor": 2.0})["rules"],
                         {"min_trades": 6, "min_factor": 2.0, "min_half_trades": 3, "min_edges": 6, "max_guessed": 5.0})
        # An edge count asked for on its own still holds.
        self.assertEqual(self.find(few, lambda *_: 100.0, rules={"min_trades": 6, "min_edges": 9})["skipped"], 1)

    def test_one_side_is_tried_on_its_own(self):
        # Longs win and shorts lose: both sides together do not pass, longs only do.
        signals = self.pair(self.EVEN, shorts=[bar + 5 for bar in self.EVEN])
        found = self.find(signals, lambda _bar, side, *_: 100.0 if side > 0 else -150.0)
        self.assertEqual([(row["side"], row["find"]["trades"]) for row in found["rows"]], [("long", 12)])
        self.assertEqual((found["tried"], found["passed"]), (3, 1))

    def test_each_set_of_strategies_keeps_its_best_row_and_the_sets_come_best_first(self):
        other = [5] + [bar + 3 for bar in self.EVEN] + [237]
        signals = {"one": signal(240, longs=self.EVEN), "two": signal(240, longs=self.EVEN),
                   "three": signal(240, longs=other), "four": signal(240, longs=other)}

        def result(bar, _side, stop, _target):
            if bar in other:
                return 100.0
            # The first pair wins every trade with the $100 stop and loses one with the $200 stop.
            return -90.0 if stop == 200.0 and bar == 50 else 100.0

        found = self.find(signals, result, exits=((200.0, 300.0), (100.0, 150.0)))
        rows = found["rows"]
        # Fourteen trades all won come before twelve all won: the win rate first, then more trades.
        self.assertEqual([(row["members"], row["find"]["win"], row["find"]["trades"]) for row in rows],
                         [(["three", "four"], 100.0, 14), (["one", "two"], 100.0, 12)])
        # With the same figures on both stops the smaller stop is kept.
        self.assertEqual([row["stop"] for row in rows], [100.0, 100.0])

    def test_rows_rank_by_win_rate_then_trades_then_profit_for_drawdown_then_the_smaller_stop(self):
        def row(win, trades, profit, drawdown, stop):
            found = {"win": win, "trades": trades, "profit": profit, "drawdown": drawdown}
            return {"stop": stop, "target": 2 * stop, "find": found}

        best_first = [
            row(90.0, 10, 500.0, 400.0, 500.0),     # the higher win rate, though it trades less and makes less
            row(80.0, 30, 900.0, 100.0, 500.0),     # then more trades
            row(80.0, 20, 900.0, 0.0, 500.0),       # then the profit for each dollar of drawdown: none at all first
            row(80.0, 20, 900.0, 300.0, 250.0),     # then the smaller stop
            row(80.0, 20, 900.0, 300.0, 500.0),
            row(80.0, 20, 600.0, 300.0, 100.0),
        ]
        self.assertEqual(sorted(reversed(best_first), key=cs._order, reverse=True), best_first)

    def test_more_strategies_and_longer_windows_are_tried(self):
        signals = {"one": signal(240, longs=self.EVEN), "two": signal(240, longs=[bar + 2 for bar in self.EVEN]),
                   "three": signal(240, longs=[bar + 4 for bar in self.EVEN])}
        found = self.find(signals, lambda *_: 100.0, windows=(1, 3, 5), sizes=(2, 3))
        by_set = {tuple(row["members"]): row for row in found["rows"]}
        # One and two are two bars apart: they agree once a signal stays good for three bars.
        self.assertEqual((by_set[("one", "two")]["window"], by_set[("one", "two")]["need"]), (3, 2))
        # All three within five bars.
        self.assertEqual(by_set[("one", "three")]["window"], 5)
        self.assertIn(("one", "two", "three"), by_set)
        # Nothing agrees on one bar (five checklists); within three bars one and three do not, nor all three.
        self.assertEqual(found["skipped"], 5 + 2)

    def test_a_signal_of_the_wrong_length_or_an_unknown_side_is_refused(self):
        with self.assertRaises(ValueError):
            self.find({"one": signal(240), "two": signal(200)}, lambda *_: 100.0)
        with self.assertRaises(ValueError):
            self.find(self.pair(), lambda *_: 100.0, sides=("both", "trend"))

    def test_a_row_holds_the_trades_run_gives_for_its_checklist(self):
        rows = made_bars(5, 2600, 0.25, 25000.0)
        tape = made_tape(rows)
        signals = shared_signals(11, tape.count)
        # From one midnight to the bar before a later one: a trade held over the first is not listed and blocks
        # what it blocks, and a trade held over the second is not counted.
        midnights = [index for index in range(600, tape.count) if tape.open_clock[index] == 0]
        first, last = midnights[0], midnights[-1] - 1
        rules = {"min_trades": 6, "min_half_trades": 2, "min_factor": 0.0, "max_guessed": 100.0}
        exits = [(100.0, 150.0), (300.0, 500.0)]
        found = cs.search(tape, signals, find=(first, last), exits=exits, windows=(1, 3), rules=rules,
                          sides=cs.SIDES, distinct=False)
        self.assertGreater(found["tried"], 50)
        self.assertGreater(len(found["rows"]), 3)
        for row in found["rows"]:
            states = [cs.latch(signals[key], row["window"], tape.breaks) for key in row["members"]]
            longs, shorts = cs.agreement(states, row["need"])
            trades = cs.run(tape, longs, shorts, row["side"], row["stop"], row["target"], first, last)
            closed = [trade for trade in trades if trade["exit"] <= last]
            self.assertEqual(cs.measure(closed), row["find"], row)
            self.assertEqual(sum(half["trades"] for half in row["halves"]), row["find"]["trades"])


class BreakAndHoleTests(unittest.TestCase):
    def test_a_signal_does_not_carry_across_a_break_in_the_bars(self):
        values = signal(8, longs=[1], shorts=[5])
        breaks = np.zeros(8, dtype=bool)
        breaks[3] = True
        # Without the break the long of bar 1 is still good on bars 2, 3 and 4; with it, it ends before bar 3.
        self.assertEqual(cs.latch(values, 4).tolist(), [0, 1, 1, 1, 1, -1, -1, -1])
        self.assertEqual(cs.latch(values, 4, breaks).tolist(), [0, 1, 1, 0, 0, -1, -1, -1])
        # A signal on the bar right after the break is that bar's own and counts.
        self.assertEqual(cs.latch(signal(8, longs=[3]), 2, breaks).tolist(), [0, 0, 0, 1, 1, 0, 0, 0])

    def test_the_tape_marks_the_bar_after_a_break_longer_than_half_an_hour(self):
        # 16:50 and 16:55, the daily halt, 18:00; then a single missing bar, which is not a break.
        rows = [("16:50", *QUIET), ("16:55", *QUIET), ("18:00", *QUIET), ("18:05", *QUIET), ("18:15", *QUIET)]
        self.assertEqual(tape_of(rows).breaks.tolist(), [False, False, True, False, False])

    def test_a_trade_open_across_a_hole_is_counted_apart_and_left_out_of_the_figures(self):
        rows = clocked("09:00", [QUIET] * 4 + [(20000.0, 20010.0, 19999.0, 20009.0)] + [QUIET] * 3)
        tape = tape_of(rows, holes=[2])              # the data has a hole after bar 2
        self.assertTrue(tape.spans_hole(1, 4))
        self.assertFalse(tape.spans_hole(3, 4))
        self.assertFalse(tape.spans_hole(1, 2))
        trades = cs.run(tape, [1, 5], [], "both", 100, 150)
        self.assertEqual([(trade["entry"], trade["exit"], trade["holed"]) for trade in trades], [(1, 4, True)])
        figures = cs.measure(trades)
        self.assertEqual((figures["trades"], figures["profit"], figures["holed"]), (0, 0.0, 1))

    def test_the_search_judges_without_the_trades_open_across_a_hole(self):
        tape = steady_tape()
        tape = cs.Tape(tape.epochs, tape.o, tape.h, tape.l, tape.c, point=20.0, tick=0.25, bar_seconds=300, holes=[10, 30])
        pair = {"one": signal(240, longs=range(10, 240, 20)), "two": signal(240, longs=range(10, 240, 20))}
        with mock.patch.object(cs.Tape, "_settle", autospec=True, side_effect=scripted(lambda *_: 100.0)):
            found = cs.search(tape, pair, find=(0, 239), exits=[(100.0, 150.0)], windows=(1,), sizes=(2,),
                              rules={"min_trades": 8})
        self.assertEqual((found["rows"][0]["find"]["trades"], found["rows"][0]["find"]["holed"]), (10, 2))


class DefaultSearchTests(unittest.TestCase):
    def test_only_both_sides_are_searched_unless_asked(self):
        tape = steady_tape()
        longs = list(range(10, 240, 20))
        signals = {"one": signal(240, longs=longs, shorts=[bar + 5 for bar in longs]),
                   "two": signal(240, longs=longs, shorts=[bar + 5 for bar in longs])}
        wins_long = scripted(lambda _bar, side, *_: 100.0 if side > 0 else -150.0)
        with mock.patch.object(cs.Tape, "_settle", autospec=True, side_effect=wins_long):
            found = cs.search(tape, signals, find=(0, 239), exits=[(100.0, 150.0)], windows=(1,), sizes=(2,))
        # Longs only would pass; it is not tried, so the search cannot pick the side the market drifted to.
        self.assertEqual((found["tried"], found["rows"]), (1, []))

    def test_rows_that_took_the_same_trades_are_one_checklist_with_the_fewest_strategies(self):
        tape = steady_tape()
        longs = list(range(10, 240, 20))
        # Three strategies signal on the same bars: any two of them, and all three, take the same twelve trades.
        signals = {name: signal(240, longs=longs) for name in ("one", "two", "three")}
        with mock.patch.object(cs.Tape, "_settle", autospec=True, side_effect=scripted(lambda *_: 100.0)):
            found = cs.search(tape, signals, find=(0, 239), exits=[(100.0, 150.0)], windows=(1,), sizes=(2, 3))
            every = cs.search(tape, signals, find=(0, 239), exits=[(100.0, 150.0)], windows=(1,), sizes=(2, 3),
                              distinct=False)
        self.assertEqual(found["sets_passed"], 4)
        self.assertEqual([len(row["members"]) for row in found["rows"]], [2])
        self.assertEqual(len(every["rows"]), 4)
        self.assertNotIn("entries", found["rows"][0])


class ChanceTests(unittest.TestCase):
    def days(self, count: int = 6) -> cs.Tape:
        """Five-minute bars over `count` whole trading days from Sunday 18:00, each 18:00 to 16:55."""
        epochs = []
        for day in range(count):
            start = at("2026-11-01", "18:00") + day * 86400
            epochs += [start + 300 * index for index in range(276)]
        size = len(epochs)
        return cs.Tape(epochs, [20000.0] * size, [20001.0] * size, [19999.0] * size, [20000.0] * size,
                       point=20.0, tick=0.25, bar_seconds=300)

    def test_the_trading_day_rolls_at_six_in_the_evening(self):
        days = cs.session_days([at("2026-11-03", "17:55"), at("2026-11-03", "18:00"), at("2026-11-04", "09:30")])
        self.assertEqual((days[1] - days[0], days[2] - days[1]), (1, 0))

    def test_shuffled_days_keep_each_days_signals_together_at_their_time_of_day(self):
        tape = self.days()
        one = np.zeros(tape.count, dtype=np.int8)
        two = np.zeros(tape.count, dtype=np.int8)
        for day in range(6):
            one[day * 276 + 10 + day] = 1            # a different bar of each day, so a day can be told apart
            two[day * 276 + 10 + day] = -1
        mixed = cs.scrambled({"one": one, "two": two}, tape, 0, tape.count - 1, seed=3)
        places = np.flatnonzero(mixed["one"])
        self.assertEqual(len(places), 6)
        self.assertEqual(sorted(places % 276), [10, 11, 12, 13, 14, 15])
        self.assertNotEqual(places.tolist(), np.flatnonzero(one).tolist())
        # Both strategies moved together, and the same seed gives the same shuffle.
        self.assertEqual(np.flatnonzero(mixed["two"]).tolist(), places.tolist())
        again = cs.scrambled({"one": one, "two": two}, tape, 0, tape.count - 1, seed=3)
        self.assertEqual(again["one"].tolist(), mixed["one"].tolist())
        # Bars outside the window are left as they were.
        part = cs.scrambled({"one": one, "two": two}, tape, 276, 3 * 276 - 1, seed=3)
        self.assertEqual(part["one"][:276].tolist(), one[:276].tolist())
        self.assertEqual(part["one"][3 * 276:].tolist(), one[3 * 276:].tolist())

    def test_the_search_on_shuffled_days_reports_each_run(self):
        tape = self.days(12)
        rng = random.Random(4)
        signals = {}
        for name in ("one", "two", "three"):
            values = np.zeros(tape.count, dtype=np.int8)
            for place in rng.sample(range(tape.count), 400):
                values[place] = rng.choice([1, -1])
            signals[name] = values
        with mock.patch.object(cs.Tape, "_settle", autospec=True, side_effect=scripted(lambda bar, *_: 100.0 if bar % 3 else -60.0)):
            found = cs.null_search(tape, signals, find=(0, tape.count - 1), exits=[(100.0, 150.0)], runs=3, seed=7,
                                   windows=(3,), sizes=(2,), rules={"min_trades": 5})
        self.assertEqual(found["runs"], 3)
        self.assertEqual((len(found["passed"]), len(found["top_win"])), (3, 3))

    def test_entering_on_every_bar_is_the_line_a_checklist_has_to_beat(self):
        tape = steady_tape(60)
        with mock.patch.object(cs.Tape, "_settle", autospec=True, side_effect=scripted(lambda _bar, side, *_: 100.0 if side > 0 else -50.0)):
            both = cs.every_bar(tape, "both", 100.0, 150.0, 0, 59)
            longs = cs.every_bar(tape, "long", 100.0, 150.0, 0, 59, sample=10)
        self.assertEqual((both["trades"], both["win"], both["per_trade"]), (120, 50.0, 25.0))
        self.assertEqual((longs["trades"], longs["win"], longs["per_trade"]), (10, 100.0, 100.0))


def as_text(value) -> str:
    return json.dumps(value, sort_keys=True, default=lambda item: item.tolist() if hasattr(item, "tolist") else str(item))


class JobTests(unittest.TestCase):
    """One chart's search handed over as plain values, as the Confluence researcher runs it in a process of its own."""

    def job(self) -> tuple[list[tuple], dict]:
        rows = made_bars(11, 2400, 0.25, 20000.0)
        return rows, {
            "epochs": [row[0] for row in rows], "o": [row[1] for row in rows], "h": [row[2] for row in rows],
            "l": [row[3] for row in rows], "c": [row[4] for row in rows], "point": 20.0, "tick": 0.25, "bar_seconds": 300,
            "holes": [40, 900], "signals": shared_signals(5, len(rows)), "find": (0, len(rows) - 1),
            "exits": [(1000.0, 1500.0), (2000.0, 3000.0)], "runs": 2, "seed": 9,
        }

    def test_the_job_gives_what_the_search_and_the_shuffled_searches_give(self):
        rows, job = self.job()
        tape = made_tape(rows, holes=[40, 900])
        found = cs.search(tape, job["signals"], find=job["find"], exits=job["exits"])
        tape.forget()
        null = cs.null_search(tape, job["signals"], find=job["find"], exits=job["exits"], runs=2, seed=9) if found["rows"] else None
        got = cs.search_job(job)
        self.assertGreater(got["found"]["tried"], 0)
        self.assertEqual(as_text(got["found"]), as_text(found))
        self.assertEqual(as_text(got["null"]), as_text(null))

    def test_the_shuffled_searches_run_only_when_the_search_listed_something(self):
        _rows, job = self.job()
        with mock.patch.object(cs, "search", return_value={"rows": [], "tried": 4, "passed": 0}), \
                mock.patch.object(cs, "null_search") as shuffled:
            self.assertIsNone(cs.search_job(job)["null"])
            shuffled.assert_not_called()
        with mock.patch.object(cs, "search", return_value={"rows": [{"need": 2}], "tried": 4, "passed": 1}), \
                mock.patch.object(cs, "null_search", return_value={"runs": 2}) as shuffled:
            self.assertEqual(cs.search_job(job)["null"], {"runs": 2})
            self.assertEqual((shuffled.call_args.kwargs["runs"], shuffled.call_args.kwargs["seed"]), (2, 9))

    def test_the_module_runs_one_job_from_a_file_and_writes_the_result_to_another(self):
        import pickle
        import tempfile

        _rows, job = self.job()
        with tempfile.TemporaryDirectory() as folder:
            job_file, result_file = Path(folder) / "job.pickle", Path(folder) / "found.pickle"
            job_file.write_bytes(pickle.dumps(job))
            with mock.patch.object(cs, "give_way") as gave_way:
                self.assertEqual(cs._main([str(job_file), str(result_file)]), 0)
            gave_way.assert_called_once()
            got = pickle.loads(result_file.read_bytes())
        self.assertEqual(as_text(got), as_text(cs.search_job(job)))

    def test_giving_way_never_fails(self):
        with mock.patch("os.nice", side_effect=OSError("not allowed"), create=True):
            cs.give_way()


class VerdictTests(unittest.TestCase):
    def test_the_break_even_rate_counts_the_costs(self):
        # GC: a $10 tick. A $1,000 stop loses $1,031 and a $1,500 target wins $1,479.
        self.assertEqual(cs.break_even(1000, 1500, 10.0), 41.1)
        self.assertEqual(cs.break_even(1000, 3000, 10.0), 25.7)

    def test_a_handful_of_wins_makes_sure_of_little(self):
        self.assertIsNone(cs.sure_win(0, 0))
        self.assertEqual(cs.sure_win(3, 3), 35.7)
        self.assertEqual(cs.sure_win(9, 10), 53.3)
        self.assertEqual(cs.sure_win(8, 10), 43.5)
        self.assertGreater(cs.sure_win(18, 20), cs.sure_win(9, 10))

    def test_held_takes_ten_trades_a_profit_and_a_sure_win_rate_ten_points_over_the_line(self):
        line = cs.break_even(1000, 1500, 10.0)
        self.assertEqual(cs.verdict({"trades": 3, "wins": 3, "profit": 4000.0}, line), "too early")
        self.assertEqual(cs.verdict({"trades": 10, "wins": 9, "profit": 9000.0}, line), "held")
        self.assertEqual(cs.verdict({"trades": 10, "wins": 8, "profit": 7000.0}, line), "not held")
        self.assertEqual(cs.verdict({"trades": 10, "wins": 9, "profit": -100.0}, line), "not held")
        # Against a higher line, such as shorts entered on every bar of a falling market, nine in ten is not enough.
        self.assertEqual(cs.verdict({"trades": 10, "wins": 9, "profit": 9000.0}, 48.5), "not held")


PARITY_FILL = """cf_need   = input.int({need}, "Signals that must agree", minval=1, maxval=3)
cf_window = input.int({window}, "Bars a signal stays good", minval=1, maxval=50)
cf_use_1  = input.bool(true, "Use signal 1: the volume's first digit")
cf_use_2  = input.bool(true, "Use signal 2: the volume's second digit")
cf_use_3  = input.bool(true, "Use signal 3: the volume's third digit")
m1_digit = math.floor(volume) % 3
int cf1_sig = m1_digit == 1 ? 1 : m1_digit == 2 ? -1 : 0
m2_digit = math.floor(volume / 3) % 3
int cf2_sig = m2_digit == 1 ? 1 : m2_digit == 2 ? -1 : 0
m3_digit = math.floor(volume / 9) % 3
int cf3_sig = m3_digit == 1 ? 1 : m3_digit == 2 ? -1 : 0
var int cf_dir_1 = 0
var int cf_age_1 = 1000000
if cf1_sig != 0
    cf_dir_1 := cf1_sig
    cf_age_1 := 0
else
    cf_age_1 := cf_age_1 + 1
int cf_on_1 = cf_use_1 and cf_age_1 < cf_window ? cf_dir_1 : 0
var int cf_dir_2 = 0
var int cf_age_2 = 1000000
if cf2_sig != 0
    cf_dir_2 := cf2_sig
    cf_age_2 := 0
else
    cf_age_2 := cf_age_2 + 1
int cf_on_2 = cf_use_2 and cf_age_2 < cf_window ? cf_dir_2 : 0
var int cf_dir_3 = 0
var int cf_age_3 = 1000000
if cf3_sig != 0
    cf_dir_3 := cf3_sig
    cf_age_3 := 0
else
    cf_age_3 := cf_age_3 + 1
int cf_on_3 = cf_use_3 and cf_age_3 < cf_window ? cf_dir_3 : 0
int cf_longs  = (cf_on_1 > 0 ? 1 : 0) + (cf_on_2 > 0 ? 1 : 0) + (cf_on_3 > 0 ? 1 : 0)
int cf_shorts = (cf_on_1 < 0 ? 1 : 0) + (cf_on_2 < 0 ? 1 : 0) + (cf_on_3 < 0 ? 1 : 0)
bool cf_long_ok  = cf_longs >= cf_need and cf_shorts == 0
bool cf_short_ok = cf_shorts >= cf_need and cf_longs == 0
bool long_signal  = cf_long_ok and not cf_long_ok[1]
bool short_signal = cf_short_ok and not cf_short_ok[1]
plot(cf1_sig, "Signal 1", display=display.none)
plot(cf2_sig, "Signal 2", display=display.none)
plot(cf3_sig, "Signal 3", display=display.none)
plot(cf_longs, "Agree long", display=display.none)
plot(cf_shorts, "Agree short", display=display.none)"""
PLOTS = ["Signal 1", "Signal 2", "Signal 3", "Agree long", "Agree short"]
TWO_LONG, TWO_SHORT = 1 + 3, 2 + 6                  # the volume that makes the first two strategies signal together


def checklist_script(root: str, need: int, window: int, stop: int, target: int) -> str:
    """A checklist on the desk's template whose three signals are read from the bar's volume, so a test places them."""
    from futuresfund.creation_template import template
    from futuresfund.strategy import _apply_inputs
    from futuresfund.strategy_team import prepare_backtest

    fill = PARITY_FILL.format(need=need, window=window)
    text = prepare_backtest(template(f"Checklist parity {root}", "signals carried in the volume", fill, root=root), root)
    text = _apply_inputs(text, {"stop_dollars": stop, "tp_dollars": target})
    # The desk's measuring account (weekly_blend.MEASURE_CAPITAL): the script's own 50,000 can run out.
    return re.sub(r"initial_capital\s*=\s*[0-9_.eE+]+", "initial_capital=100000000", text, count=1)


def scenes() -> list[tuple]:
    """NQ bars (day, clock, open, high, low, close, volume) written to reach each fill rule once, with a $100 stop and
    a $150 target."""
    quiet = (20000.0, 20001.0, 19999.0, 20000.0)
    lower = (19995.0, 19996.0, 19994.0, 19995.0)
    first, second, third = "2026-11-03", "2026-11-04", "2026-11-05"
    return [
        # The daily-close bar also holds the loss: the daily close is named. The 16:00 signal is outside the session.
        (first, "15:35", *quiet, 0),
        (first, "15:40", *quiet, TWO_LONG),
        (first, "15:45", 20000.0, 20001.0, 19998.0, 19999.0, 0),
        (first, "15:50", 19999.0, 20000.0, 19996.0, 19997.0, 0),
        (first, "15:55", 19997.0, 19998.0, 19995.25, 19995.25, TWO_LONG),
        (first, "16:00", *lower, TWO_SHORT),
        # A hole to the 17:55 bar, which holds the loss: the open-loss close is named, not the session.
        (second, "15:35", *quiet, 0),
        (second, "15:40", *quiet, TWO_LONG),
        (second, "17:55", 19996.0, 19997.0, 19995.25, 19995.25, 0),
        (second, "18:00", *quiet, 0),
        # The same hole without the loss: the session close.
        (third, "15:35", *quiet, 0),
        (third, "15:40", *quiet, TWO_SHORT),
        (third, "17:55", 20001.0, 20003.0, 20000.0, 20002.0, 0),
        (third, "18:00", *quiet, 0),
        # The loss on a plain bar that carries a signal: no entry on that bar.
        (third, "18:05", *quiet, TWO_LONG),
        (third, "18:10", 20000.0, 20001.0, 19995.25, 19995.25, TWO_SHORT),
        (third, "18:15", *lower, 0),
        (third, "18:20", *lower, 0),
        (third, "18:25", *lower, TWO_LONG),
        (third, "18:30", *lower, 0),
        # A stop inside a bar that carries a signal: the new entry is taken on that bar's close.
        (third, "18:35", 19995.0, 20003.0, 19989.0, 19990.0, TWO_SHORT),
        (third, "18:40", 19990.0, 19991.0, 19982.0, 19983.0, 0),
        (third, "18:45", 19983.0, 19984.0, 19982.0, 19983.0, 0),
        # A bar that opens past the stop, and one that opens past the target.
        (third, "19:00", *quiet, TWO_LONG),
        (third, "19:05", 19990.0, 20010.0, 19988.0, 20009.0, 0),
        (third, "19:10", 20009.0, 20010.0, 20008.0, 20009.0, 0),
        (third, "19:15", *quiet, TWO_LONG),
        (third, "19:20", 20012.0, 20013.0, 19990.0, 19991.0, 0),
        (third, "19:25", 19991.0, 19992.0, 19990.0, 19991.0, 0),
        # The open exactly between the high and the low: the low first, a long's stop and a short's target.
        (third, "19:30", *quiet, TWO_LONG),
        (third, "19:35", 20001.5, 20009.0, 19994.0, 20000.0, 0),
        (third, "19:40", *quiet, 0),
        (third, "19:45", *quiet, TWO_SHORT),
        (third, "19:50", 20000.5, 20009.0, 19992.0, 20000.0, 0),
        (third, "19:55", *quiet, 0),
        # The open nearer the high: the target first.
        (third, "20:00", *quiet, TWO_LONG),
        (third, "20:05", 20002.0, 20009.0, 19994.0, 20000.0, 0),
        (third, "20:10", *quiet, 0),
        # A close off the tick grid: the stop and the target move away from it onto the grid.
        (third, "20:15", 20000.0, 20001.0, 19999.0, 20000.1, TWO_LONG),
        (third, "20:20", 20000.0, 20007.6, 19995.05, 20000.0, 0),
        (third, "20:25", 20000.0, 20007.75, 19996.0, 20007.0, 0),
        (third, "20:30", *quiet, 0),
        # Still open when the bars end: no trade.
        (third, "20:35", *quiet, TWO_SHORT),
        (third, "20:40", *quiet, 0),
        (third, "20:45", *quiet, TWO_LONG),
    ]


@unittest.skipUnless(shutil.which("node") and (ROOT / ".tools" / "pinets" / "node_modules").is_dir(), "PineTS is not installed here")
class EngineParityTests(unittest.TestCase):
    def compare(self, bars, root, window, stop, target):
        """The engine's trades and this module's for one checklist on these bars, in the same words."""
        from futuresfund.pinets_engine import run_pinets_plots

        found = run_pinets_plots(checklist_script(root, 2, window, stop, target), bars, "5m", root, PLOTS)
        plots = {title: [int(value or 0) for value in values] for title, values in found["plots"].items()}
        signals = [plots[f"Signal {number}"] for number in (1, 2, 3)]
        # The script read the signals the test wrote into the volume.
        for number, values in enumerate(signals):
            self.assertEqual(values, [{0: 0, 1: 1, 2: -1}[int(bar.v) // 3 ** number % 3] for bar in bars])
        states = [cs.latch(values, window) for values in signals]
        # The agreement counts are the script's own, bar by bar.
        self.assertEqual(sum((state > 0).astype(int) for state in states).tolist(), plots["Agree long"])
        self.assertEqual(sum((state < 0).astype(int) for state in states).tolist(), plots["Agree short"])
        longs, shorts = cs.agreement(states, 2)
        tape = cs.Tape.from_bars(bars, root, bar_seconds=300)
        stamp = lambda index: datetime.fromtimestamp(int(bars[index].epoch), NY).strftime("%Y-%m-%d %H:%M")
        ours = [(stamp(t["entry"]), "long" if t["side"] > 0 else "short", stamp(t["exit"]), t["reason"], t["pnl"])
                for t in cs.run(tape, longs, shorts, "both", stop, target)]
        theirs = [(t["entry_time"], t["side"], t["exit_time"], t["exit_signal"], t["pnl"]) for t in found["trades"]]
        return ours, theirs

    def test_each_fill_rule_gives_the_engines_trade(self):
        from futuresfund.backtrader_engine import Bar

        bars = [Bar(at(day, clock), o, h, l, c, float(v)) for day, clock, o, h, l, c, v in scenes()]
        ours, theirs = self.compare(bars, "NQ", 1, 100, 150)
        self.assertEqual(ours, theirs)
        # The scenes did what they were written for, so the comparison covers every rule.
        self.assertEqual([(entry[11:], leave[11:], reason, pnl) for entry, _side, leave, reason, pnl in theirs], [
            ("15:40", "15:55", "Desk close 16:00", -116.0),
            ("15:40", "17:55", "Open P&L > SL Risk", -116.0),
            ("15:40", "17:55", "Session", -61.0),
            ("18:05", "18:10", "Open P&L > SL Risk", -116.0),
            ("18:25", "18:35", "XL", -121.0),
            ("18:35", "18:40", "XS", 134.0),
            ("19:00", "19:05", "XL", -221.0),
            ("19:15", "19:20", "XL", 224.0),
            ("19:30", "19:35", "XL", -121.0),
            ("19:45", "19:50", "XS", 134.0),
            ("20:00", "20:05", "XL", 134.0),
            ("20:15", "20:25", "XL", 137.0),
        ])

    def test_made_up_gold_and_nasdaq_bars_give_the_engines_trades(self):
        from futuresfund.backtrader_engine import Bar

        for root, tick, price, seed, pairs in (("GC", 0.1, 4000.0, 3, ((100, 150), (300, 500))),
                                               ("NQ", 0.25, 25000.0, 4, ((60, 100), (500, 1000)))):
            rng = random.Random(seed)
            # A signal on about half the bars, alone or two together, so that strategies agree often on either side.
            choices = [0] * 10 + [1, 2, 3, 6, 9, 18, TWO_LONG, TWO_SHORT, 1 + 9, 2 + 18, 3 + 9, 6 + 18]
            rows = made_bars(seed, 1500, tick, price)
            bars = [Bar(epoch, o, h, l, c, float(rng.choice(choices))) for epoch, o, h, l, c in rows]
            for window, (stop, target) in ((3, pairs[0]), (1, pairs[1])):
                ours, theirs = self.compare(bars, root, window, stop, target)
                self.assertGreater(len(theirs), 25, (root, window))
                self.assertEqual(ours, theirs, (root, window, stop, target))


if __name__ == "__main__":
    unittest.main()

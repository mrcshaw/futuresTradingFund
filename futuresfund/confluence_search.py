"""The confluence screen (owner, 2026-12-14): the arithmetic that tries many checklists of strategy signals on one chart
before the engine proves the few that pass.

The owner asked the desk to "combine the signals of strategies to try to get a confluence for an entry. try various
numbers of signals agreeing to obtain the best entry for a trade that has a 100% win rate as its goal or at least 80%."
A checklist is two to four strategies, how many of them must agree, and how many bars a signal stays good. A chart has
hundreds of thousands of checklists, sides, stops and targets, far too many to run through the engine one by one. So
this module works on arrays: each strategy's signal on every bar (1 long, -1 short, 0 none), the chart's bars, and the
fill rules of the desk's created-script template. It reads no file and runs no engine.

The fill rules are the engine's own (PineTS with the desk's changes, which is TradingView's broker emulator), read from
its source and checked trade for trade, to the cent, on a year of GC and NQ bars and on made-up bars built to reach the
rare cases. The entry fills at the signal bar's close, one tick against. The stop and the target are set from that
close and moved onto the tick grid, away from it. From the next bar on, a bar that opens past the stop fills there,
else one that opens past the target; else the bar's path decides (open, high, low, close when the open is nearer the
high, else open, low, high, close). A stop fills one tick worse and a target at its price. A trade still open at a
bar's close is closed there when the desk is flat (the bar closes from 16:00 to 18:00 New York), when it has lost the
stop's dollars, or when the bar opened outside the session.

What a result here does not prove. It is a screen: the Confluence researcher runs every checklist it keeps through the
engine and shows the engine's numbers. The strategies were tuned on the year, and the search tries so many combinations
that some pass by luck (twelve strategies signalling at random gave hundreds of passing combinations on GC), so a row
must also hold on bars the search never saw. A trade whose last bar touched both its stop and its target is the
engine's guess, and TradingView's, about which came first (2026-12-09: an NQ 1-hour result of +$10,056 was -$1,678 on
1-minute bars). Those trades are counted as "guessed", and a checklist that leans on them is not listed.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Iterator
from datetime import datetime
from itertools import combinations
from zoneinfo import ZoneInfo

import numpy as np

NEW_YORK = ZoneInfo("America/New_York")
# The desk is flat from 16:00 to 18:00 New York (owner, 2026-11-12), and the template's session runs 18:00 to 16:00.
FLAT_FROM = 16 * 60
FLAT_TO = 18 * 60
# The engine's own allowance when it moves a stop or a target onto the tick grid (PineTS roundToMintick).
TICK_SLACK = 1e-9
# Pine calls two numbers equal when they are this close (TradingView, and PineTS's __le). The template's open-loss
# test is the one comparison of dollars the script makes itself, and GC's 0.1 tick is not exact in binary: a loss of
# exactly the stop's dollars can come out a hair short of it and still close the trade.
PINE_EQUAL = 1e-10

# Why a trade ended, in the engine's words: the exit order's name for a stop or a target, else the close's comment.
LONG_EXIT = "XL"
SHORT_EXIT = "XS"
OPEN_LOSS = "Open P&L > SL Risk"
DESK_CLOSE = "Desk close 16:00"
SESSION_CLOSE = "Session"
STILL_OPEN = "open"

SIDES = ("both", "long", "short")
# A break in the bars longer than this, beyond one bar's length, ends every signal's stay: the daily halt from 17:00
# to 18:00, a weekend, a holiday, a hole in the data. A signal from before it does not agree with one after it
# (measured 2026-12-14: on GC 1-hour bars 15% of two-strategy agreements rested on a signal from an earlier session).
BREAK_SECONDS = 30 * 60
# The take profit is larger than the stop (owner, 2026-11-13): these multiples of the stop are tried.
TARGET_TIMES = (1.5, 2.0, 3.0)
# The smallest stop tried, as a share of how far an average session moves. A five-minute bar spans about 4.6% of it
# on GC and 4.7% on NQ (measured 2026-12-14), and a stop inside one bar is filled by the engine's guess, not by price.
STOP_FLOOR_SHARE = 0.04
# The gates a checklist passes on the bars it is found on, used where the caller's rules name no value.
RULES = {
    "min_trades": 10,        # fewer trades than this say nothing about a win rate
    "min_factor": 1.3,       # the wins cover the losses "plus some to a reasonable degree" (owner, 2026-12-14)
    "min_half_trades": 3,    # each half of the window trades, so one good month cannot carry it
    "min_edges": 10,         # a checklist that agrees fewer times than min_trades cannot pass, so it is not simulated
    "max_guessed": 5.0,      # percent of the trades that may end on a bar that touched both the stop and the target
}
# What it takes to say a checklist held on bars the search never saw (measured 2026-12-14 on GC 15m and NQ 5m with
# each day's real signals moved onto another day's prices: "3 trades, 60% won, a profit" was passed by luck by 13% and
# 19% of the listed rows; the test below by none of 1,426).
HELD_TRADES = 10          # fewer unseen trades than this is "too early to say", never held and never failed
HELD_MARGIN = 10.0        # points the sure win rate must clear the break-even rate (or the every-bar rate) by
SURE_Z = 2.326            # the sure win rate is the low end of the 99% range (Wilson's score interval)
GOAL_WIN = 80.0           # the owner's goal: "100% win rate as its goal or at least 80%"
GOAL_TRADES = 20          # on at least this many unseen trades
# Other spellings a caller may use for the same gates.
_RULE_NAMES = {
    "min_trades": ("min_trades", "min_find_trades", "trades"),
    "min_factor": ("min_factor", "factor"),
    "min_half_trades": ("min_half_trades", "half_trades", "min_trades_a_half"),
    "min_edges": ("min_edges", "edges"),
    "max_guessed": ("max_guessed", "max_guessed_percent"),
}
_NO_TRADE = (-1, 0.0, STILL_OPEN, False, False)


# --------------------------------------------------------------------------- agreement

def latch(signal, window: int, breaks=None) -> np.ndarray:
    """One strategy's agreement on every bar: its latest signal (1 or -1) while that signal is at most window - 1 bars
    old, else 0. A window of 1 is the signal's own bar only. A bar with no value counts as no signal. `breaks` marks
    the bars that come right after a break in the bars (Tape.breaks): a signal from before one no longer counts."""
    values = np.asarray(signal)
    if values.dtype == object:
        values = np.array([0 if value is None else value for value in values.tolist()], dtype=np.float64)
    if values.dtype.kind == "f":
        values = np.nan_to_num(values)
    values = np.sign(values).astype(np.int8)
    if values.size == 0:
        return values
    places = np.arange(values.size)
    latest = np.maximum.accumulate(np.where(values != 0, places, -1))
    fresh = (latest >= 0) & (places - latest < max(1, int(window)))
    if breaks is not None:
        cuts = np.asarray(breaks, dtype=bool)
        if cuts.size == values.size and cuts.any():
            # The newest break at or before each bar: a signal older than it has ended.
            fresh &= latest >= np.maximum.accumulate(np.where(cuts, places, -1))
    return np.where(fresh, values[np.maximum(latest, 0)], 0).astype(np.int8)


def _starts(longs: np.ndarray, shorts: np.ndarray, need: int) -> tuple[np.ndarray, np.ndarray]:
    """Where long and short agreement start, from how many strategies agree long and short on each bar."""
    need = max(1, int(need))
    found = []
    for ours, theirs in ((longs, shorts), (shorts, longs)):
        agreed = (ours >= need) & (theirs == 0)
        began = agreed.copy()
        # Only the first bar of an agreement: the checklist's signal is `ok and not ok[1]`.
        began[1:] &= ~agreed[:-1]
        found.append(np.flatnonzero(began))
    return found[0], found[1]


def agreement(states: list[np.ndarray], need: int) -> tuple[np.ndarray, np.ndarray]:
    """(long_edges, short_edges): the bar indexes where a long and a short agreement start. Long agreement on a bar is
    at least `need` strategies agreeing long and none agreeing short; the edge is its first bar. No bar has both."""
    if not states:
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
    longs = np.zeros(len(states[0]), dtype=np.int16)
    shorts = np.zeros(len(states[0]), dtype=np.int16)
    for state in states:
        state = np.asarray(state)
        longs += state > 0
        shorts += state < 0
    return _starts(longs, shorts, need)


# --------------------------------------------------------------------------- the bars and the fill rules

def new_york_minutes(epochs) -> np.ndarray:
    """The minute of the New York day, 0 to 1439, at each time given in epoch seconds."""
    epochs = np.asarray(epochs, dtype=np.int64)
    if epochs.size == 0:
        return epochs
    return ((epochs + _new_york_shift(epochs)) % 86400) // 60


def _new_york_shift(epochs: np.ndarray) -> np.ndarray:
    """The seconds New York's clock is ahead of UTC (a negative number) at each time."""
    hours, place = np.unique(epochs // 3600, return_inverse=True)
    # New York's clock changes on the hour, so one lookup for each hour on the chart is exact.
    shifts = np.array([int(datetime.fromtimestamp(int(hour) * 3600, NEW_YORK).utcoffset().total_seconds())
                       for hour in hours], dtype=np.int64)
    return shifts[place.reshape(epochs.shape)]


def session_days(epochs) -> np.ndarray:
    """The trading day of each time, as a day number: a trading day starts at 18:00 New York."""
    epochs = np.asarray(epochs, dtype=np.int64)
    if epochs.size == 0:
        return epochs
    return (epochs + _new_york_shift(epochs) + 6 * 3600) // 86400


def _bar_seconds(epochs: np.ndarray) -> int:
    """The chart's bar length in seconds: the commonest step from one bar to the next (60 with fewer than two bars)."""
    steps = np.diff(epochs)
    steps = steps[steps > 0]
    if steps.size == 0:
        return 60
    lengths, seen = np.unique(steps, return_counts=True)
    return int(lengths[np.argmax(seen)])


def _to_tick(price: float, close: float, tick: float) -> float:
    """A stop or a target on the tick grid, moved away from the close it was set from, as the engine places it."""
    if tick <= 0 or price == close or not math.isfinite(price):
        return price
    steps = price / tick
    if price > close:
        return math.ceil(steps - TICK_SLACK) * tick
    return math.floor(steps + TICK_SLACK) * tick


class Tape:
    """One chart's bars with what the fill rules need worked out once: each bar's New York clock at its open and its
    close, whether the desk is flat at its close, whether it opens in the session, and the next bar that closes any
    open trade. outcome() says what one trade entered at a bar's close does."""

    def __init__(self, epochs, o, h, l, c, *, point: float, tick: float, commission: float = 5.5, slip_ticks: int = 1,
                 bar_seconds: int | None = None, holes=None) -> None:
        self.epochs = np.asarray(epochs, dtype=np.int64)
        self.o = np.asarray(o, dtype=np.float64)
        self.h = np.asarray(h, dtype=np.float64)
        self.l = np.asarray(l, dtype=np.float64)
        self.c = np.asarray(c, dtype=np.float64)
        self.count = int(self.epochs.size)
        self.point = float(point)
        self.tick = float(tick)
        self.commission = float(commission)
        self.slip = slip_ticks * self.tick
        # The engine takes a bar's close time as its open plus the chart's bar length, also before a gap in the bars.
        self.bar_seconds = int(bar_seconds) if bar_seconds else _bar_seconds(self.epochs)
        self.open_clock = new_york_minutes(self.epochs)
        self.close_clock = new_york_minutes(self.epochs + self.bar_seconds)
        self.in_session = (self.open_clock < FLAT_FROM) | (self.open_clock >= FLAT_TO)
        self.desk_closed = (self.close_clock >= FLAT_FROM) & (self.close_clock < FLAT_TO)
        # A bar the template enters on. On the others the daily close cancels the order, or the session is over.
        self.can_enter = self.in_session & ~self.desk_closed
        closing = np.flatnonzero(~self.can_enter)
        places = np.arange(self.count)
        # next_desk_close[i]: the first bar after i that closes any open trade at its close (count when there is none).
        self.next_desk_close = np.append(closing, self.count)[np.searchsorted(closing, places, side="right")]
        # flat_from[i]: the bar after the last such bar before i. Nothing is open when that bar starts.
        before = np.searchsorted(closing, places, side="left")
        self.flat_from = np.where(before > 0, np.append(closing, 0)[before - 1] + 1, 0)
        # breaks[i]: bar i comes right after a break in the bars, so no signal from before it still agrees.
        self.breaks = np.zeros(self.count, dtype=bool)
        if self.count > 1:
            self.breaks[1:] = np.diff(self.epochs) > self.bar_seconds + BREAK_SECONDS
        # `holes` are the bars after which the data has a hole (the market was open and no bar came in). A trade
        # open across one is not a trade the desk can vouch for: it is counted apart and left out of every figure.
        gone = np.zeros(self.count + 1, dtype=np.int64)
        for place in holes or ():
            if 0 <= int(place) < self.count:
                gone[int(place) + 1] += 1
        self._holes_before = np.cumsum(gone)
        self._books: dict[tuple, dict[int, tuple]] = {}

    def spans_hole(self, entry: int, leave: int) -> bool:
        """Whether a trade entered at bar `entry` and ended at bar `leave` was open across a hole in the data."""
        if not 0 <= entry <= leave < self.count:
            return False
        return bool(self._holes_before[leave] - self._holes_before[entry] > 0)

    @classmethod
    def from_bars(cls, bars, root: str, **settings) -> "Tape":
        """The tape of a list of the desk's Bar objects (epoch, o, h, l, c) on this contract's point value and tick."""
        from futuresfund.contracts import POINT_VALUE, TICK_SIZE

        name = str(root or "").upper()
        settings.setdefault("point", float(POINT_VALUE.get(name, 50)))
        settings.setdefault("tick", float(TICK_SIZE.get(name, 0.25)))
        return cls([int(bar.epoch) for bar in bars], [bar.o for bar in bars], [bar.h for bar in bars],
                   [bar.l for bar in bars], [bar.c for bar in bars], **settings)

    def bar_dollars(self, first: int = 0, last: int | None = None) -> float:
        """The middle bar's high-to-low range in dollars on one contract, over the bars from first to last. A stop
        smaller than this sits inside one bar."""
        spans = (self.h - self.l)[max(0, int(first)):self.count if last is None else int(last) + 1]
        return float(np.median(spans) * self.point) if spans.size else 0.0

    def forget(self) -> None:
        """Drop the outcomes kept so far, to give their memory back after a search."""
        self._books.clear()

    def outcome(self, i: int, side: int, stop_dollars: float, target_dollars: float) -> tuple[int, float, str, bool]:
        """A trade entered at bar i's close: (exit bar index, profit after both commissions, reason, at_close). The
        reason is "XL" or "XS" (the stop or the target), "Open P&L > SL Risk", "Desk close 16:00", "Session", or
        "open" when the bars end first (then the index is -1 and there is no trade). at_close says the exit filled
        on the bar's close: the script still held the trade on that bar, so it takes no new entry there."""
        return self._kept(int(i), side, stop_dollars, target_dollars)[:4]

    def guessed(self, i: int, side: int, stop_dollars: float, target_dollars: float) -> bool:
        """Whether that trade's last bar touched both its stop and its target without opening past either. Which one
        filled is then the engine's guess from the bar's shape."""
        return self._kept(int(i), side, stop_dollars, target_dollars)[4]

    def _book(self, side: int, stop_dollars: float, target_dollars: float) -> dict[int, tuple]:
        return self._books.setdefault((1 if side > 0 else -1, float(stop_dollars), float(target_dollars)), {})

    def _kept(self, i: int, side: int, stop_dollars: float, target_dollars: float) -> tuple:
        book = self._book(side, stop_dollars, target_dollars)
        found = book.get(i)
        if found is None:
            found = book[i] = self._settle(i, 1 if side > 0 else -1, stop_dollars, target_dollars)
        return found

    def _settle(self, i: int, side: int, stop_dollars: float, target_dollars: float) -> tuple:
        """(exit bar, profit, reason, at_close, guessed) for one trade, by the engine's rules in the engine's own
        order and arithmetic, so the same bars give the same cents."""
        final = self.count - 1
        if i < 0 or i >= final:
            return _NO_TRADE
        close = float(self.c[i])
        slip, point = self.slip, self.point
        if side > 0:
            fill = close + slip
            stop = _to_tick(close - stop_dollars / point, close, self.tick)
            limit = _to_tick(close + target_dollars / point, close, self.tick)
            # The engine drops a level that is not beyond the fill when the exit is placed together with its entry.
            has_stop, has_limit = stop < fill, limit > fill
        else:
            fill = close - slip
            stop = _to_tick(close + stop_dollars / point, close, self.tick)
            limit = _to_tick(close - target_dollars / point, close, self.tick)
            has_stop, has_limit = stop > fill, limit < fill
        closing = int(self.next_desk_close[i])
        end = min(closing, final)
        highs, lows, closes = self.h[i + 1:end + 1], self.l[i + 1:end + 1], self.c[i + 1:end + 1]
        nowhere = np.zeros(closes.size, dtype=bool)
        if side > 0:
            at_stop = lows <= stop if has_stop else nowhere
            at_limit = highs >= limit if has_limit else nowhere
            open_profit = (closes - fill) * point
        else:
            at_stop = highs >= stop if has_stop else nowhere
            at_limit = lows <= limit if has_limit else nowhere
            open_profit = (fill - closes) * point
        # The script's own test, `strategy.openprofit <= -stop_dollars`, as Pine compares numbers.
        lost = (open_profit < -stop_dollars) | (np.abs(open_profit + stop_dollars) < PINE_EQUAL)
        ended = at_stop | at_limit | lost
        if ended.any():
            place = int(np.argmax(ended))
        elif closing <= final:
            place = end - i - 1
        else:
            return _NO_TRADE
        j = i + 1 + place
        guessed = False
        if at_stop[place] or at_limit[place]:
            # Inside the bar, before the script runs on its close: the stop or the target fills.
            opened, high, low = float(self.o[j]), float(self.h[j]), float(self.l[j])
            past_stop = bool(at_stop[place]) and (opened <= stop if side > 0 else opened >= stop)
            past_limit = bool(at_limit[place]) and (opened >= limit if side > 0 else opened <= limit)
            if at_stop[place] and at_limit[place]:
                if past_stop:
                    stopped = True
                elif past_limit:
                    stopped = False
                else:
                    # The bar's path: the high comes first only when the open is nearer the high than the low.
                    high_first = abs(high - opened) < abs(opened - low)
                    stopped = not high_first if side > 0 else high_first
                    guessed = True
            else:
                stopped = bool(at_stop[place])
            if stopped:
                price = (opened if past_stop else stop) - slip * side
            else:
                price = opened if past_limit else limit
            reason, at_close = (LONG_EXIT if side > 0 else SHORT_EXIT), False
        else:
            # At the bar's close the script closes the trade. The daily close cancels the closes queued before it,
            # so it is the one named on its bars; the open loss is queued before the session close.
            price = float(self.c[j]) - slip * side
            if self.desk_closed[j]:
                reason = DESK_CLOSE
            elif lost[place]:
                reason = OPEN_LOSS
            else:
                reason = SESSION_CLOSE
            at_close = True
        moved = (price - fill) if side > 0 else (fill - price)
        return j, round(float(moved * point - self.commission - self.commission), 2), reason, at_close, guessed


# --------------------------------------------------------------------------- one checklist's trades

def _edges(tape: Tape, long_edges, short_edges, side: str) -> tuple[list[int], list[int]]:
    """The edges the template can act on, in bar order, as (bars, sides). A bar with both edges takes neither; the
    other side's edges are left out, and so are bars the template never enters on."""
    if side not in SIDES:
        raise ValueError(f"Unknown side {side!r}.")
    longs = np.unique(np.asarray(long_edges, dtype=np.int64))
    shorts = np.unique(np.asarray(short_edges, dtype=np.int64))
    both = np.intersect1d(longs, shorts)
    if both.size:
        longs, shorts = np.setdiff1d(longs, both), np.setdiff1d(shorts, both)
    if side == "long":
        shorts = shorts[:0]
    elif side == "short":
        longs = longs[:0]
    bars = np.concatenate([longs, shorts])
    sides = np.concatenate([np.ones(longs.size, dtype=np.int64), -np.ones(shorts.size, dtype=np.int64)])
    on_tape = (bars >= 0) & (bars < tape.count)
    bars, sides = bars[on_tape], sides[on_tape]
    order = np.argsort(bars, kind="stable")
    bars, sides = bars[order], sides[order]
    allowed = tape.can_enter[bars]
    return bars[allowed].tolist(), sides[allowed].tolist()


def _walk(tape: Tape, bars: list[int], sides: list[int], stop: float, target: float, first: int, last: int) -> list[tuple]:
    """The trades of these edges as (entry bar, exit bar, side, profit, reason, guessed, holed), entered from first to last.
    The walk starts where the desk was last flat before `first`, so a trade opened earlier in that session still
    blocks the edges it blocks in the engine's run."""
    books = {1: tape._book(1, stop, target), -1: tape._book(-1, stop, target)}
    free = int(tape.flat_from[first]) if 0 <= first < tape.count else first
    place, total = bisect_left(bars, free), len(bars)
    found = []
    while place < total:
        bar = bars[place]
        if bar > last:
            break
        if bar < free:
            # In a trade: the edges up to its exit are lost, as the template only enters when flat.
            place = bisect_left(bars, free, place + 1)
            continue
        side = sides[place]
        ended = books[side].get(bar)
        if ended is None:
            ended = books[side][bar] = tape._settle(bar, side, stop, target)
        if ended[0] < 0:
            # Still open when the bars end: no trade, and nothing after it can be entered.
            break
        if bar >= first:
            found.append((bar, ended[0], side, ended[1], ended[2], ended[4], tape.spans_hole(bar, ended[0])))
        # An exit on the bar's close leaves the script in the trade on that bar; a stop or a target does not.
        free = ended[0] + 1 if ended[3] else ended[0]
        place += 1
    return found


def _trades(tape: Tape, steps: list[tuple]) -> list[dict]:
    return [{"entry": entry, "exit": leave, "side": side, "pnl": pnl, "reason": reason,
             "in": int(tape.epochs[entry]), "out": int(tape.epochs[leave]), "guessed": guessed, "holed": holed}
            for entry, leave, side, pnl, reason, guessed, holed in steps]


def run(tape: Tape, long_edges, short_edges, side: str, stop: float, target: float, first: int = 0,
        last: int | None = None) -> list[dict]:
    """The trades of one checklist as the template takes them: an edge is entered at its bar's close when the desk is
    flat, the bar is in the session and not a daily-close bar, the side allows it and first <= bar <= last. A trade
    is {"entry", "exit" (bar indexes), "side" (1 or -1), "pnl", "reason", "in", "out" (the two bars' open times in
    epoch seconds), "guessed", "holed" (it was open across a hole in the data)}. Give the whole chart's edges: a trade
    opened before `first` in the same session blocks edges as it does in the engine's run, and is not listed."""
    last = tape.count - 1 if last is None else min(int(last), tape.count - 1)
    bars, sides = _edges(tape, long_edges, short_edges, side)
    return _trades(tape, _walk(tape, bars, sides, stop, target, max(0, int(first)), last))


def measure(trades: list[dict]) -> dict:
    """A trade list's figures: {"trades", "wins", "win" (percent to one decimal, None with no trades), "profit",
    "drawdown" (the deepest fall of the closed-trade total from its high, starting at 0), "factor" (winning dollars
    over losing dollars, None with no losing trade), "biggest_loss" (dollars, 0 when none lost), "guessed" (trades
    whose last bar touched both the stop and the target), "average_win", "average_loss" (dollars, 0 when none),
    "day_closes" (trades the 16:00 close ended, not their stop or target), "holed" (trades open across a hole in the
    data: counted here and left out of every other figure)}."""
    holed = sum(1 for trade in trades if trade.get("holed"))
    trades = [trade for trade in trades if not trade.get("holed")]
    pnls = [float(trade["pnl"]) for trade in trades]
    wins = sum(1 for pnl in pnls if pnl > 0)
    won = sum(pnl for pnl in pnls if pnl > 0)
    lost = -sum(pnl for pnl in pnls if pnl < 0)
    total = high = fall = 0.0
    for pnl in pnls:
        total += pnl
        high = max(high, total)
        fall = max(fall, high - total)
    return {"trades": len(pnls), "wins": wins, "win": round(100.0 * wins / len(pnls), 1) if pnls else None,
            "profit": round(sum(pnls, 0.0), 2), "drawdown": round(fall, 2),
            "factor": round(won / lost, 2) if lost > 0 else None,
            "biggest_loss": round(max(0.0, -min(pnls)), 2) if pnls else 0.0,
            "guessed": sum(1 for trade in trades if trade.get("guessed")),
            "average_win": round(won / wins, 2) if wins else 0.0,
            "average_loss": round(lost / (len(pnls) - wins), 2) if len(pnls) > wins and lost > 0 else 0.0,
            "day_closes": sum(1 for trade in trades if trade.get("reason") in (DESK_CLOSE, SESSION_CLOSE)),
            "holed": holed}


# --------------------------------------------------------------------------- the stops and targets to try

def exits_for(root: str, floor: float | None = None, reach: float | None = None) -> list[tuple[float, float]]:
    """The (stop, target) dollar pairs to try on this contract: each rung of the desk's stop ladder from the floor up
    (the ladder ends at the desk's largest stop), with the target rungs nearest 1.5, 2 and 3 times the stop that are
    larger than the stop and no larger than how far an average session moves. `floor` is the smallest stop in
    dollars (a chart's Tape.bar_dollars(), say); without it, STOP_FLOOR_SHARE of the session's reach. `reach` is
    read from the desk (research_rules.target_cap) when it is not given."""
    from futuresfund import research_rules

    if reach is None:
        reach = research_rules.target_cap(root)
    if floor is None:
        floor = STOP_FLOOR_SHARE * reach if reach else 0.0
    targets = [float(rung) for rung in research_rules.target_ladder(root) if not reach or rung <= reach + 1e-9]
    pairs = []
    for stop in research_rules.stop_ladder(root):
        stop = float(stop)
        larger = [rung for rung in targets if rung > stop + 1e-9]
        if stop + 1e-9 < floor or not larger:
            continue
        for times in TARGET_TIMES:
            # The nearest rung; of two equally near, the smaller, which a trade reaches more often.
            pair = (stop, min(larger, key=lambda rung: (abs(rung - times * stop), rung)))
            if pair not in pairs:
                pairs.append(pair)
    return pairs


# --------------------------------------------------------------------------- the search

def _rules(rules: dict | None) -> dict:
    """The gates in force: the caller's values over this module's own, read under any spelling in _RULE_NAMES."""
    given = dict(rules or {})
    found = dict(RULES)
    named = set()
    for name, spellings in _RULE_NAMES.items():
        for spelling in spellings:
            if given.get(spelling) is not None:
                found[name] = given[spelling]
                named.add(name)
                break
    if "min_edges" not in named:
        found["min_edges"] = found["min_trades"]
    return found


def _order(row: dict) -> tuple:
    """How rows rank, the larger the better (owner, 2026-12-12): the win rate, then more trades, then the profit for
    each dollar of drawdown, then the smaller stop. The profit and the smaller target settle a tie."""
    found = row["find"]
    ratio = found["profit"] / found["drawdown"] if found["drawdown"] > 0 else math.inf
    return (found["win"], found["trades"], ratio, -row["stop"], found["profit"], -row["target"])


def _checklists(tape: Tape, signals: dict, windows, sizes, first: int, last: int, allowed=None) -> Iterator[tuple]:
    """Each (members, need, window) of these strategies with the edges the template can act on, as (bars, sides), from
    where the desk was last flat before `first` up to `last`. With `allowed` (pairs of keys), only sets whose every
    two strategies are an allowed pair: strategies that look for opposite things never agree (owner, 2026-12-15)."""
    keys = list(signals)
    # The walk starts where the desk was last flat, and the edge on that bar needs the bar before it.
    warm = int(tape.flat_from[first])
    low = max(0, warm - 1)
    for window in windows:
        ups, downs = {}, {}
        for key in keys:
            state = latch(signals[key], window, tape.breaks)[low:last + 1]
            ups[key], downs[key] = (state > 0).astype(np.int8), (state < 0).astype(np.int8)
        for size in sizes:
            for members in combinations(keys, int(size)):
                if allowed is not None and any(frozenset(pair) not in allowed for pair in combinations(members, 2)):
                    continue
                longs = sum(ups[key] for key in members)
                shorts = sum(downs[key] for key in members)
                for need in range(2, len(members) + 1):
                    long_edges, short_edges = _starts(longs, shorts, need)
                    long_edges, short_edges = long_edges + low, short_edges + low
                    bars, bar_sides = _edges(tape, long_edges[long_edges >= warm], short_edges[short_edges >= warm], "both")
                    yield members, need, int(window), bars, bar_sides


def _judge(tape: Tape, steps: list[tuple], middle: int, limits: dict) -> tuple[dict, list[dict], tuple] | None:
    """One combination's figures on the find window and on its two halves, with its entries as (bar, side) pairs, or
    None when it does not pass the gates. A trade open across a hole in the data is counted and left out."""
    holed = sum(1 for step in steps if step[6])
    if holed:
        steps = [step for step in steps if not step[6]]
    # The cheap gates first: most combinations stop here, before any figures are built.
    if len(steps) < limits["min_trades"]:
        return None
    split = bisect_left([step[0] for step in steps], middle)
    if min(split, len(steps) - split) < limits["min_half_trades"]:
        return None
    if sum(step[3] for step in steps[:split]) <= 0 or sum(step[3] for step in steps[split:]) <= 0:
        return None
    trades = _trades(tape, steps)
    found, halves = measure(trades), [measure(trades[:split]), measure(trades[split:])]
    if found["profit"] <= 0 or any(half["profit"] <= 0 for half in halves):
        return None
    if found["factor"] is not None and found["factor"] < limits["min_factor"]:
        return None
    if 100.0 * found["guessed"] > limits["max_guessed"] * found["trades"]:
        return None
    found["holed"] = holed
    return found, halves, tuple((step[0], step[2]) for step in steps)


def search(tape: Tape, signals: dict[str, np.ndarray], *, find: tuple[int, int], exits: list[tuple[float, float]],
           windows=(1, 2, 3, 5, 8), sizes=(2, 3, 4), sides=("both",), rules: dict | None = None,
           distinct: bool = True, allowed=None) -> dict:
    """Every checklist of these strategies on the bars find = (first, last): each set of `sizes` strategies, each
    number that must agree (2 up to the set's size), each window, side and (stop, target). Returns {"tried",
    "passed", "skipped", "sets_passed", "rows", "rules"}: the combinations simulated, those that passed the gates,
    the (set, need, window) left out for too few edges, the sets with a passing row, the best passing rows with the
    best first, and the gates used. A row is {"members", "need", "window", "side", "stop", "target", "find":
    measure(...), "halves": [first half, second half]}, on the trades entered and closed inside the window.

    Both sides only, unless `sides` says otherwise (measured 2026-12-14: left to choose, the search picked the side
    the market had drifted to; a strategy's own one-side version carries a side). Two rows that took exactly the
    same trades are one checklist listed twice, so only one is kept: the one with the fewest strategies, which
    drops a strategy that changed no trade. With distinct=False every set keeps its own best row."""
    limits = _rules(rules)
    first, last = max(0, int(find[0])), min(int(find[1]), tape.count - 1)
    result = {"tried": 0, "passed": 0, "skipped": 0, "sets_passed": 0, "rows": [], "rules": limits}
    if last < first or len(signals) < 2:
        return result
    for key, values in signals.items():
        if len(values) != tape.count:
            raise ValueError(f"The signal of {key!r} has {len(values)} bars and the chart has {tape.count}.")
    for side in sides:
        if side not in SIDES:
            raise ValueError(f"Unknown side {side!r}.")
    pairs = [(float(stop), float(target)) for stop, target in exits]
    # The window's two halves by the clock, so a gap in the bars does not move the middle.
    middle = int(np.searchsorted(tape.epochs, (int(tape.epochs[first]) + int(tape.epochs[last])) / 2.0, side="left"))
    best: dict[tuple, dict] = {}
    for members, need, window, both, both_sides in _checklists(tape, signals, windows, sizes, first, last, allowed):
        if len(both) - bisect_left(both, first) < limits["min_edges"]:
            result["skipped"] += 1
            continue
        for side in sides:
            if side == "both":
                bars, bar_sides = both, both_sides
            else:
                wanted = 1 if side == "long" else -1
                bars = [bar for bar, way in zip(both, both_sides) if way == wanted]
                bar_sides = [wanted] * len(bars)
                # One side alone has to reach the trade count by itself.
                if len(bars) - bisect_left(bars, first) < limits["min_trades"]:
                    continue
            for stop, target in pairs:
                result["tried"] += 1
                steps = _walk(tape, bars, bar_sides, stop, target, first, last)
                # A trade still open at the window's last bar is left out: how it ends is on bars the search must
                # not see, the ones a kept checklist is checked on afterwards.
                if steps and steps[-1][1] > last:
                    steps.pop()
                judged = _judge(tape, steps, middle, limits)
                if judged is None:
                    continue
                result["passed"] += 1
                row = {"members": list(members), "need": need, "window": window, "side": side, "stop": stop,
                       "target": target, "find": judged[0], "halves": judged[1], "entries": judged[2]}
                kept = best.get(members)
                if kept is None or _order(row) > _order(kept):
                    best[members] = row
    result["sets_passed"] = len(best)
    once: dict[tuple, dict] = {}
    for row in sorted(best.values(), key=_order, reverse=True):
        key = row["entries"] if distinct else tuple(row["members"])
        kept = once.get(key)
        if kept is None or len(row["members"]) < len(kept["members"]):
            once[key] = row
    result["rows"] = sorted(once.values(), key=_order, reverse=True)
    for row in result["rows"]:
        del row["entries"]
    return result


# --------------------------------------------------------------------------- is it better than chance

def scrambled(signals: dict, tape: Tape, first: int, last: int, seed: int) -> dict[str, np.ndarray]:
    """The same signals with the days shuffled: inside first..last each trading day's signals, every strategy's
    together, are moved onto another trading day's bars. What the strategies said to each other on a day is kept, and
    so is the time of day; what the price did that day is no longer theirs. A search on these shows what the search
    finds when the signals know nothing about the price."""
    first, last = max(0, int(first)), min(int(last), tape.count - 1)
    out = {key: np.array(np.sign(np.nan_to_num(np.asarray(values, dtype=np.float64))), dtype=np.int8)
           for key, values in signals.items()}
    if last <= first:
        return out
    days = session_days(tape.epochs[first:last + 1])
    edges = [0] + (np.flatnonzero(np.diff(days) != 0) + 1).tolist() + [last + 1 - first]
    blocks = [(first + start, first + end) for start, end in zip(edges, edges[1:])]
    order = np.random.default_rng(int(seed)).permutation(len(blocks))
    for key in out:
        given = out[key].copy()
        out[key][first:last + 1] = 0
        for (start, end), source in zip(blocks, order):
            taken, until = blocks[int(source)]
            length = min(end - start, until - taken)
            out[key][start:start + length] = given[taken:taken + length]
    return out


def null_search(tape: Tape, signals: dict[str, np.ndarray], *, find: tuple[int, int], exits: list[tuple[float, float]],
                runs: int = 20, seed: int = 0, top: int = 6, **settings) -> dict:
    """The same search on `runs` shuffled-day copies of the signals (scrambled). Returns {"runs", "passed": [the
    combinations that passed in each run], "top_win": [the mean find win rate of each run's best `top` rows, None
    with no row]}. A chart whose real search does not beat nearly all of these found nothing but luck."""
    passed, top_win = [], []
    for number in range(int(runs)):
        found = search(tape, scrambled(signals, tape, find[0], find[1], seed + number), find=find, exits=exits, **settings)
        passed.append(int(found["passed"]))
        rows = found["rows"][:int(top)]
        top_win.append(round(sum(row["find"]["win"] for row in rows) / len(rows), 1) if rows else None)
        # Each shuffled copy fills its own outcomes; the next copy's entries are on other bars.
        tape.forget()
    return {"runs": int(runs), "passed": passed, "top_win": top_win}


def give_way() -> None:
    """Run this process at a lower priority, so the desk's own work comes first. Windows has no os.nice."""
    import os

    try:
        os.nice(10)
    except (AttributeError, OSError):
        pass


def search_job(job: dict) -> dict:
    """One chart's search and its shuffled-day searches from plain values, so it can run in a process of its own.

    The search is minutes of arithmetic on a chart with a dozen strategies, and in the desk's own process it would
    slow every other thread, the price alerts among them (measured 2026-12-14: a request took 60% longer while it
    ran). `job` holds the bars ("epochs", "o", "h", "l", "c"), "point", "tick", "bar_seconds", "holes", "signals"
    (name to one value a bar), "find" (first and last bar), "exits", "runs", "seed" and "rules". Returns {"found":
    search(...), "null": null_search(...) or None when the search listed nothing}."""
    tape = Tape(job["epochs"], job["o"], job["h"], job["l"], job["c"], point=job["point"], tick=job["tick"],
                bar_seconds=job.get("bar_seconds"), holes=job.get("holes"))
    signals = {key: np.asarray(values, dtype=np.int8) for key, values in job["signals"].items()}
    find = (int(job["find"][0]), int(job["find"][1]))
    exits = [(float(stop), float(target)) for stop, target in job["exits"]]
    allowed = {frozenset(pair) for pair in job["allowed"]} if job.get("allowed") is not None else None
    found = search(tape, signals, find=find, exits=exits, rules=job.get("rules"), allowed=allowed)
    tape.forget()
    null = None
    if found["rows"] and int(job.get("runs") or 0) > 0:
        null = null_search(tape, signals, find=find, exits=exits, runs=int(job["runs"]), seed=int(job.get("seed") or 0),
                           rules=job.get("rules"), allowed=allowed)
    return {"found": found, "null": null}


def every_bar(tape: Tape, side: str, stop: float, target: float, first: int, last: int, sample: int = 1500) -> dict:
    """What entering on every bar would have done with this stop and target on this side, from first to last: {"trades",
    "win" (percent, None with none), "per_trade" (dollars)}. At most `sample` bars, evenly spaced, each entered alone.
    It is the market's own drift and the exits' own odds, which a checklist has to beat: over the last months GC fell,
    so shorts entered on every bar already won about half the time with a $5,000 stop and a $7,500 target."""
    first, last = max(0, int(first)), min(int(last), tape.count - 1)
    bars = np.flatnonzero(tape.can_enter[first:last + 1]) + first
    if bars.size > sample:
        bars = bars[np.linspace(0, bars.size - 1, int(sample)).astype(np.int64)]
    ways = (1, -1) if side == "both" else ((1,) if side == "long" else (-1,))
    pnls = []
    for bar in bars.tolist():
        for way in ways:
            ended = tape._settle(bar, way, stop, target)
            if ended[0] >= 0 and not tape.spans_hole(bar, ended[0]):
                pnls.append(ended[1])
    wins = sum(1 for pnl in pnls if pnl > 0)
    return {"trades": len(pnls), "win": round(100.0 * wins / len(pnls), 1) if pnls else None,
            "per_trade": round(sum(pnls) / len(pnls), 2) if pnls else 0.0}


def break_even(stop: float, target: float, tick_dollars: float, commission: float = 5.5) -> float:
    """The win rate, in percent, at which this stop and target make nothing: a win pays the target less both
    commissions and the entry's tick, and a loss costs the stop plus both commissions and two ticks."""
    lost = float(stop) + 2 * commission + 2 * float(tick_dollars)
    return round(100.0 * lost / (float(stop) + float(target) + float(tick_dollars)), 1)


def sure_win(wins: int, trades: int, z: float = SURE_Z) -> float | None:
    """The win rate these trades make sure of, in percent: the low end of the range the true rate lies in 99 times in
    100 (Wilson's score interval). 9 wins in 10 make sure of 53%; 3 in 3 only of 36%. None with no trades."""
    if trades <= 0:
        return None
    rate = wins / trades
    middle = rate + z * z / (2 * trades)
    spread = z * math.sqrt(rate * (1 - rate) / trades + z * z / (4.0 * trades * trades))
    return round(100.0 * (middle - spread) / (1 + z * z / trades), 1)


def verdict(figures: dict, line: float) -> str:
    """What a row's trades on unseen bars say: "too early" under HELD_TRADES trades; "held" when they made money and
    their sure win rate (sure_win) clears `line` by HELD_MARGIN points, where `line` is the higher of the break-even
    rate and the every-bar rate; else "not held"."""
    trades = int(figures.get("trades") or 0)
    if trades < HELD_TRADES:
        return "too early"
    sure = sure_win(int(figures.get("wins") or 0), trades)
    if float(figures.get("profit") or 0) > 0 and sure is not None and sure > float(line) + HELD_MARGIN:
        return "held"
    return "not held"


def _main(arguments: list[str]) -> int:
    """python -m futuresfund.confluence_search <job file> <result file>: one search_job in a process of its own. The
    job and the result are pickled files, and the process gives way to the desk's own work."""
    import pickle

    job_file, result_file = arguments[:2]
    give_way()
    with open(job_file, "rb") as handle:
        job = pickle.load(handle)
    found = search_job(job)
    with open(result_file, "wb") as handle:
        pickle.dump(found, handle, protocol=pickle.HIGHEST_PROTOCOL)
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(_main(sys.argv[1:]))

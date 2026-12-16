"""What the strategy developers write (owner, 2026-12-15: "have the researcher that creates strategies exclusively work
on what strategies give us the best result for the opening range daily").

Before this the developers wrote delta volume breakouts only (delta_core). Now every new script is an opening-range
strategy: it reads the day session's open on its own chart and trades at most once a day, in the opening window.

The desk checks a reply for the names below, the way it checked the delta core's names, and sends back a script
without them. What the developers learned on the 2026-12-15 study, so they do not start from nothing:
  - The direction of the first 5-minute candle's ROC (9) on NQ is right about 53% of days, the move before the open,
    the overnight move, the gap, VWAP, volume delta, moving averages, RSI and MACD 49-56%; none reaches 60%.
  - So the edge comes from the exit: a target larger than the stop (NQ: stop 25 points and target 50 won 36-38%,
    needing 34%), or holding a winner toward the close with the stop in place.
  - A loss at the open is mostly an early whipsaw: 87-95% of stops were hit before 10:00.
"""

from __future__ import annotations

import re

FOCUS = "opening range"
LABEL = "an opening-range strategy"

CORE_TEXT = (
    "the opening range of the day session: the high and low of the first or_minutes minutes from 09:30 New York "
    "(or_high and or_low), read from the chart's own bars, and a signal only after the range has formed and before "
    "the entry window closes (or_last_hr, or_last_mn), at most one trade a day"
)
CORE_NAMES = (
    "Use these names so the desk recognises an opening-range strategy: the inputs or_minutes, or_last_hr and or_last_mn, "
    "and the values or_high and or_low. Keep the trade count to one a day with a var bool that resets on a new day."
)
# The goal for every opening strategy (owner, 2026-12-15): "a two to one profit target with a 50% win rate".
GOAL_RATIO = 2.0
GOAL_WIN = 50.0
GOAL = (
    "The goal: the take profit at least twice the stop (tp_dollars >= 2 x stop_dollars) and at least half of the trades "
    "won. At two to one a strategy breaks even near 34% wins, so 50% is a strong edge; the best measured so far on NQ "
    "is 36-41% (the first candle's ROC, and the strong-morning entry at 10:30)."
)
GUIDE = (
    "What the desk measured on NQ, 2021-2026: no reading before the open (the first candle's ROC, the overnight move, the "
    "gap, the pre-open trend, VWAP, volume delta, moving averages, RSI, MACD) calls the day's direction better than about "
    "55% of the time. The edge comes from the exit: the take profit larger than the stop, or a winner held toward the "
    "close. Most losses are whipsaws stopped before 10:00, so try confirmations that wait for the range to break, a "
    "retest of or_high / or_low, or the second push the same way. The direction of the first 5-minute candle's ROC (9), "
    "with the stop 25 NQ points and the target 50, won 36-38% of trades against the 34% it needs."
)

# The owner's own opening-range strategy (2026-12-15), shown to the developers first as the starting point.
# 2026-12-16: the owner's final version replaced the Pure Momentum one ("add it as the golden strategy ... have the open
# range researcher research it").
EXAMPLE_FILE = "Final NQ Open ROC + Band Re-entry Any Chart.txt"

# Kinds of opening strategy the developers take in turn, so each new script is a different idea (owner, 2026-12-15:
# "I want completely different strategies used to try to find the best strategy for the open").
FAMILIES = (
    "The owner's opening strategy and the starting point (EXAMPLE_FILE), NQ 5-minute chart: at the close of the 09:30 "
    "candle trade its colour when it is at least 3.5 times the average of the 20 candles before it; when it is smaller, "
    "sell a rejection of the biggest red premarket candle (08:00-09:30) or buy a hold of the biggest green one, if that "
    "candle is at least 1.5 times the average premarket candle; skip after a quiet night; when trade 1 is stopped, "
    "re-enter the same way on the first close back inside the Bollinger Band (20, 2), never against the band's middle; "
    "pause after 6 losses in a row until a paper trade wins. Stop $1,000, take profit $2,000, out after 90 minutes. "
    "TradingView, last 365 days: 233 trades, 44.2% won, +$54,087, max drawdown $9,384, profit factor 1.42. Raise its "
    "win rate or cut its drawdown.",
    "Opening-range breakout and retest: wait for a close outside or_high / or_low, then enter on the first pullback that "
    "holds the broken level, not on the break itself.",
    "Trend pullback to the middle of the Bollinger Band: once the morning has a direction (price on one side of the "
    "09:30 open and the band's middle sloping that way), enter where price dips to the middle of the band and closes "
    "back on the trend's side.",
    "Failed breakout of the opening range: price closes outside or_high / or_low, then closes back inside; enter the "
    "other way with the stop past the failed extreme.",
    "VWAP at the open: the session VWAP from 09:30; enter when price crosses back over it the way the first 15 minutes "
    "moved, or when it rejects it against that way.",
    "The overnight range: the night's high and low (18:00 to 09:30); trade a break of one of them after the open, or a "
    "rejection from it.",
    "Gap behaviour: the gap from the day before's 16:00 close to the 09:30 open; trade the fill of a small gap or the "
    "continuation of a large one.",
    "Second push: after the first move off the open and its pullback, enter when price breaks the first move's extreme "
    "again the same way.",
    "Momentum burst: a ROC (9) spike of at least two times its usual size in the first hour, traded with the spike.",
)
_TURN = {"n": 0}


def next_family() -> str:
    """The kind of strategy the next opening script is, taking FAMILIES in turn."""
    family = FAMILIES[_TURN["n"] % len(FAMILIES)]
    _TURN["n"] += 1
    return family

_NAMES = (re.compile(r"\bor_minutes\b"), re.compile(r"\bor_high\b"), re.compile(r"\bor_low\b"), re.compile(r"\bor_last_(?:hr|mn)\b"))


def has_core(source: str) -> bool:
    """Whether a script is an opening-range strategy by the desk's names (CORE_NAMES)."""
    text = source or ""
    return all(name.search(text) for name in _NAMES)

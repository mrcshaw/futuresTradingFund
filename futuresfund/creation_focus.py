"""What the strategy developers write (owner, 2026-12-18): a one-shot 2-to-1 window strategy.

Before this the developers wrote delta volume breakouts (delta_core), then from 2026-12-15 opening-range
strategies. Now every new script trades one or two windows a day where the instrument is busy (the volume
clock), takes one entry and one retry after a stop in each window, never more than three entries a day, with a
target at least twice a stop that is never above $1,000 on one full-size contract, and is flat by its Flat by
time. The desk's template writes all of that (creation_template); the developer writes only the signal that
fires inside a window.

The desk checks a built script for the window names below (has_core) and sends back one without them. What the
developers learned so far, so they do not start from nothing, is in GUIDE and in CHANCE_RESULTS: the ideas the
desk measured and found to be chance, so no developer writes them again.
"""

from __future__ import annotations

import re

FOCUS = "one or two trading windows"
LABEL = "a one-shot 2-to-1 window strategy"

# The inputs the template writes (docs/one_shot_2to1_implementation_spec.md, section 1.1). A time is one HHMM integer.
CORE_INPUTS = ("w1_start", "w1_minutes", "w2_start", "w2_minutes", "flat_at", "stop_dollars", "w2_stop_dollars", "target_mult")
ENTRY_IDS = ("W1", "W1R", "W2", "W2R")

CORE_TEXT = (
    "one or two trading windows a day where the instrument is busy, one entry and one retry only after a stop in each "
    "(the entries W1, W1R, W2 and W2R), a 2-to-1 bracket whose stop is never above $1,000 on one full-size contract "
    "($100 on a micro), and flat by flat_at"
)
CORE_NAMES = (
    "The desk's template writes the windows, the bracket, the retry and the flat time with these inputs, so every new "
    "script keeps them: w1_start, w1_minutes, w2_start, w2_minutes (0 = no window 2), flat_at, stop_dollars, "
    "w2_stop_dollars and target_mult. A time is one HHMM integer such as 930 or 1800. You write the signal that fires "
    "inside a window; the opening-range names or_minutes, or_high and or_low stay valid as one family's signal, measured "
    "from the window start."
)
# The goal for every window strategy (owner, 2026-12-18): a 2-to-1 bracket that wins 43% or more of its trades.
GOAL_RATIO = 2.0
GOAL_WIN = 43.0
GOAL_REALISED = 1.7
GOAL_TRADES = 150
# The largest stop on one full-size contract, a tenth on a micro chart (spec section 0: anywhere, ever).
STOP_CEILING = 1000.0
MICRO_STOP_SHARE = 0.1
GOAL = (
    "The goal on the last 365 days: at most two windows a day with at most two entries each (one entry, one retry only "
    "after a stop) and three a day; the stop never above $1,000 on one full-size contract ($100 on a micro); the target at "
    "least 2.0 times the stop, both fixed when the order is placed; the average win at least 1.7 times the average loss; "
    "at least 43% of trades won (break-even at 2-to-1 is 33%); profit above zero; at least 150 trades a year, with a "
    "trade on at least 2 of every 5 trading days (a strategy that waits for a rare setup does not pass). The "
    "owner's Final (09:30, NQ 5-minute chart) makes 44% and about +$50k a year; the Final plus the 18:00 evening pull 45% "
    "and about +$70k."
)
GUIDE = (
    "What the desk measured on NQ, 2021-2026: no reading before the open (the first candle's ROC, the overnight move, the "
    "gap, the pre-open trend, VWAP, volume delta, moving averages, RSI, MACD) calls the day's direction better than about "
    "55% of the time. The edge comes from the exit: the target larger than the stop, placed when the trade opens. Most "
    "losses are whipsaws stopped early in the window, so try confirmations that wait for a level to break, a retest of "
    "the window's high or low, or the second push the same way. Pick the window from the volume clock below: the "
    "instrument's busiest hour, and the evening open where the instrument trades an evening."
)

# The owner's own scripts, shown to the developers first as the starting point (the combined Final + evening script
# since 2026-12-18; the Final alone from 2026-12-16; the Pure Momentum one before that). They carry none of the
# template's names, so they count as the desk's focus by file name (is_focus_file): the learningStrategies copies
# the engines run are named here, and a copy under another chart suffix (strategy_picks' "... Combined 5m.pine")
# counts by its stem.
EXAMPLE_FILE = "Final NQ Open + Evening Pull 2 to 1 Combined.txt"
OWNER_FILES = (
    EXAMPLE_FILE,
    "Final NQ Open ROC + Band Re-entry Any Chart.txt",
    "Broad market NQ Open + Evening Pull 2 to 1.txt",
    "NQ Evening Pull to the Day High-Low 2 to 1 1m.pine",
)
# A chart suffix on a script's name: "... 5m", "... 1m", "... 1h", "... Any Chart".
_CHART_SUFFIX = re.compile(r"(?i)(?:\s+(?:\d+\s*(?:m|min|minutes?|h|hr|hours?|d)|any chart))+$")
# The owner's example is shown at up to this many characters, so the developers see both of its windows.
OWNER_EXAMPLE_CHARS = 9000

# Kinds of strategy the developers take in turn, so each new script is a different idea (owner, 2026-12-15: "I want
# completely different strategies"). The nine opening families are signals that run in any window, measured from the
# window start (w1_from or w2_from in minutes of the New York day; w1_in and w2_in say which window is open); then the
# evening pull, the settlement hour and the index close (owner, 2026-12-18).
FAMILIES = (
    "The owner's opening strategy and the starting point (the day half of the example script), NQ 5-minute chart: at the "
    "close of the window's first candle trade its colour when it is at least 3.5 times the average of the 20 candles "
    "before it; when it is smaller, sell a rejection of the biggest red premarket candle (08:00 to the window start) or "
    "buy a hold of the biggest green one, if that candle is at least 1.5 times the average premarket candle; skip after a "
    "quiet night; when trade 1 is stopped, re-enter the same way on the first close back inside the Bollinger Band (20, 2), "
    "never against the band's middle. TradingView, last 365 days: about 44% won and +$50k a year. Raise its win rate or "
    "cut its drawdown.",
    "Window-range breakout and retest: the high and low of the first minutes from the window start (or_minutes, or_high, "
    "or_low); wait for a close outside the range, then enter on the first pullback that holds the broken level, not on "
    "the break itself.",
    "Trend pullback to the middle of the Bollinger Band: once the window has a direction (price on one side of the "
    "window's open and the band's middle sloping that way), enter where price dips to the middle of the band and closes "
    "back on the trend's side.",
    "Failed breakout of the window's range: price closes outside the range of the window's first minutes, then closes "
    "back inside; enter the other way with the stop past the failed extreme.",
    "VWAP in the window: a VWAP from the window start; enter when price crosses back over it the way the first 15 minutes "
    "of the window moved, or when it rejects it against that way.",
    "The overnight range: the night's high and low (18:00 to the window start); trade a break of one of them inside the "
    "window, or a rejection from it.",
    "Gap behaviour: the gap from the day before's 16:00 close to the window's open; trade the fill of a small gap or the "
    "continuation of a large one.",
    "Second push: after the first move off the window's open and its pullback, enter when price breaks the first move's "
    "extreme again the same way.",
    "Momentum burst: a ROC (9) spike of at least two times its usual size inside the window, traded with the spike.",
    "Evening pull to the day's high or low (held every year on NQ, the evening half of the example script): from the "
    "evening open (window 2 at 18:00), a buy when price pulls to within a few percent of the day's range under the day "
    "high and a sell the mirror at the day low, only when the evening open left room; the stop a share of the day's range, "
    "never above the ceiling; the target twice the stop.",
    "Settlement hour for crude oil and natural gas (window at 13:35 for 60 minutes): the break or the fade of the range "
    "built into the settlement.",
    "The close for the index futures (window at 15:05 to flat_at): the last hour's turn against the day, and its "
    "continuation, both measured; the flat time is an input.",
)
_TURN = {"n": 0}
# Families that fit only some instruments: the evening pull needs an evening session (cattle has none) and the
# settlement hour is crude oil's and natural gas's.
_EVENING_FAMILY = 9
_SETTLEMENT_FAMILY = 10
_NO_EVENING = frozenset({"LE", "GF", "HE"})
_ENERGY = frozenset({"CL", "MCL", "NG", "QG"})

# Ideas the desk measured and found to be chance (owner's studies, November and December 2026), each with its
# measured win rate. The prompt prints them so no developer writes them again.
CHANCE_RESULTS = (
    ("carrying the day's direction into the evening", "45 to 54% same way, no edge"),
    ("continuing the 16:00 to 17:00 move at 18:05 at 2-to-1", "30 to 39% reach the target, chance 33%"),
    ("rejection at the day's extremes in the evening", "chance"),
    ("wick fills", "chance"),
    ("the evening opening range and the evening first-candle colour", "chance or worse"),
    ("gap fill and VWAP cross at the open", "49 to 56%"),
    ("premarket buyer-level longs", "28 to 32% won, lost every year"),
    ('"sell after a no-trade opening candle" at the premarket ceiling', "8 of 37 and 16 of 45 won"),
    ("the first 5-minute candle's ROC direction alone", "53%"),
    ("delta spike size on gold 2m/5m", "no continuation"),
    ("24 chart patterns", "49 to 55% of even brackets"),
)


def chance_line() -> str:
    """One sentence for the prompt: what was measured and found to be chance, so it is not written again."""
    shown = "; ".join(f"{idea} ({measured})" for idea, measured in CHANCE_RESULTS)
    return "Already measured and found to be chance, so do not write them again: " + shown + "."


def _fits(index: int, root: str) -> bool:
    if index == _EVENING_FAMILY:
        return root not in _NO_EVENING
    if index == _SETTLEMENT_FAMILY:
        return not root or root in _ENERGY
    return True


def next_family(root: str | None = None) -> str:
    """The kind of strategy the next script is, taking FAMILIES in turn. A family that does not fit the instrument
    (the evening pull on cattle, the settlement hour away from crude oil and natural gas) is passed over."""
    name = str(root or "").upper()
    for _ in range(len(FAMILIES)):
        index = _TURN["n"] % len(FAMILIES)
        _TURN["n"] += 1
        if _fits(index, name):
            return FAMILIES[index]
    return FAMILIES[0]


def stop_ceiling(root: str | None = None) -> float:
    """The largest stop a window script may carry: $1,000 on one full-size contract, $100 on a micro chart."""
    from futuresfund.research_rules import is_micro

    return STOP_CEILING * MICRO_STOP_SHARE if is_micro(root) else STOP_CEILING


_NAMES = tuple(re.compile(rf"\b{name}\b") for name in CORE_INPUTS)
_IDS = (re.compile(r'"W1"'), re.compile(r'"W1R"'))


def has_core(source: str) -> bool:
    """Whether a script carries the desk's window skeleton: the inputs of CORE_INPUTS and the W1 and W1R entries."""
    text = source or ""
    return all(name.search(text) for name in _NAMES) and all(entry.search(text) for entry in _IDS)


def file_stem(name: str) -> str:
    """A script's name without its folder, extension and chart suffix, lower-cased: "Broad market NQ Open + Evening Pull
    2 to 1 Combined 5m.pine" and "Broad market NQ Open + Evening Pull 2 to 1.txt" share the stem's start."""
    stem = str(name or "").strip().replace("\\", "/").rsplit("/", 1)[-1]
    stem = re.sub(r"\.(?:txt|pine|pinescript)$", "", stem, flags=re.IGNORECASE)
    return _CHART_SUFFIX.sub("", stem).strip().lower()


def is_owner_file(name: str) -> bool:
    """One of the owner's own scripts: by its exact name, or by its stem starting with an owner script's stem (the same
    script saved under another chart suffix or a longer title)."""
    text = str(name or "").strip()
    if text in OWNER_FILES:
        return True
    stem = file_stem(text)
    return bool(stem) and any(stem.startswith(file_stem(owner)) for owner in OWNER_FILES)


def is_focus_file(name: str, source: str = "") -> bool:
    """A script of the developers' focus: one of the owner's own scripts by file name, or one with the skeleton."""
    return is_owner_file(name) or has_core(source)

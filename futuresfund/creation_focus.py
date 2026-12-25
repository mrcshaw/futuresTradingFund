"""What the created strategies have in common, and what the desk already measured as chance.

A created script trades one or two windows a day, with its stops under a ceiling and its flat time, all written by the
desk's template (setup_template since 2026-12-25; the two-window skeleton of 2026-12-18 before it). has_core tells such a
script by those inputs and its entries. CHANCE_RESULTS holds the ideas that were tested and found to be chance, so no
developer writes them again.
"""

from __future__ import annotations

import re

# The inputs the template writes (docs/one_shot_2to1_implementation_spec.md, section 1.1). A time is one HHMM integer.
CORE_INPUTS = ("w1_start", "w1_minutes", "w2_start", "w2_minutes", "flat_at", "stop_dollars", "w2_stop_dollars", "target_mult")
# The goal for every window strategy (owner, 2026-12-18): a 2-to-1 bracket that wins 43% or more of its trades.
GOAL_RATIO = 2.0
GOAL_WIN = 43.0
# The largest stop on one full-size contract, a tenth on a micro chart (spec section 0: anywhere, ever).
STOP_CEILING = 1000.0
MICRO_STOP_SHARE = 0.1
# The owner's own scripts (developers read NQV5's setups instead, setup_template.EXAMPLE_FILL): the combined Final + evening script
# since 2026-12-18; the Final alone from 2026-12-16; the Pure Momentum one before that. They carry none of the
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


_ENTRY_PAIRS = (("Setup A", "Setup B"), ("W1", "W1R"))


def stop_ceiling(root: str | None = None) -> float:
    """The largest stop a window script may carry: $1,000 on one full-size contract, $100 on a micro chart."""
    from futuresfund.research_rules import is_micro

    return STOP_CEILING * MICRO_STOP_SHARE if is_micro(root) else STOP_CEILING


_NAMES = tuple(re.compile(rf"\b{name}\b") for name in CORE_INPUTS)


def has_core(source: str) -> bool:
    """Whether a script carries the desk's windows and orders: the inputs of CORE_INPUTS, and the entries of the
    several-setups template or of the two-window skeleton before it."""
    text = source or ""
    return all(name.search(text) for name in _NAMES) and any(all(f'"{entry}"' in text for entry in pair) for pair in _ENTRY_PAIRS)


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

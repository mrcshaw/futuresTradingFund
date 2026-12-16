"""Key support and resistance from the 1-hour chart, whatever timeframe the desk chart shows.

A key level is a 1-hour swing high or low that price turned away from hard: the move off the
swing, measured in the 1-hour ATR, is at least MIN_REACTION_ATR. A level stays until a closed
1-hour bar (or the chart's latest close) closes through it; then it is gone for good and the next
level on that side takes its place. The chart draws at most two: the nearest unbroken resistance
above the price and the nearest unbroken support below it.
"""

from __future__ import annotations

# Bars on each side a swing high must top (a swing low must undercut) to count as a swing.
PIVOT_BARS = 3
# 1-hour bars after the swing over which the reaction is measured.
REACTION_BARS = 12
# The move off the swing, in ATRs, that makes it a key level.
MIN_REACTION_ATR = 2.0
ATR_LENGTH = 14
# Only swings in the newest this-many 1-hour bars are read (about ten weeks of a 23-hour session).
LOOKBACK_BARS = 1200


def atr_series(bars: list[dict], length: int = ATR_LENGTH) -> list[float | None]:
    """Wilder's ATR on each bar, None until `length` bars have been seen."""
    out: list[float | None] = []
    atr = None
    ranges: list[float] = []
    previous_close = None
    for bar in bars:
        high, low = float(bar["h"]), float(bar["l"])
        true_range = high - low if previous_close is None else max(
            high - low, abs(high - previous_close), abs(low - previous_close))
        previous_close = float(bar["c"])
        if atr is None:
            ranges.append(true_range)
            if len(ranges) >= length:
                atr = sum(ranges) / len(ranges)
        else:
            atr = (atr * (length - 1) + true_range) / length
        out.append(atr)
    return out


def swing_levels(bars: list[dict], *, pivot: int = PIVOT_BARS, window: int = REACTION_BARS,
                 min_reaction: float = MIN_REACTION_ATR, atr_length: int = ATR_LENGTH) -> list[dict]:
    """Every key swing in closed 1-hour bars, oldest first, with when (if ever) a later close broke it.

    Each is {kind: "resistance"|"support", price, t, index, reaction (in ATRs), broken_at (index or None)}.
    """
    closed = [bar for bar in bars if not bar.get("forming")]
    atr = atr_series(closed, atr_length)
    found = []
    for index in range(pivot, len(closed) - pivot):
        size = atr[index]
        if not size:
            continue
        bar = closed[index]
        high, low = float(bar["h"]), float(bar["l"])
        around = closed[index - pivot:index] + closed[index + 1:index + pivot + 1]
        after = closed[index + 1:index + 1 + window]
        if high >= max(float(other["h"]) for other in around) and high > float(closed[index - 1]["h"]):
            reaction = (high - min(float(other["l"]) for other in after)) / size
            if reaction >= min_reaction:
                found.append({"kind": "resistance", "price": high, "t": bar.get("t"), "index": index,
                              "reaction": round(reaction, 2)})
        if low <= min(float(other["l"]) for other in around) and low < float(closed[index - 1]["l"]):
            reaction = (max(float(other["h"]) for other in after) - low) / size
            if reaction >= min_reaction:
                found.append({"kind": "support", "price": low, "t": bar.get("t"), "index": index,
                              "reaction": round(reaction, 2)})
    for level in found:
        level["broken_at"] = None
        for later in range(level["index"] + 1, len(closed)):
            close = float(closed[later]["c"])
            if (level["kind"] == "resistance" and close > level["price"]) or (
                    level["kind"] == "support" and close < level["price"]):
                level["broken_at"] = later
                break
    return found


def nearest_levels(bars: list[dict], price: float | None = None, **settings) -> dict:
    """The nearest unbroken key resistance above `price` and support below it, from 1-hour bars.

    `price` is the chart's latest close; without it the newest 1-hour close is used. A level the
    price has already closed beyond is broken too, so the next one on that side is drawn.
    """
    recent = bars[-LOOKBACK_BARS:]
    closed = [bar for bar in recent if not bar.get("forming")]
    if price is None:
        price = float(recent[-1]["c"]) if recent else None
    result = {"timeframe": "1h", "resistance": None, "support": None, "price": price}
    if price is None or not closed:
        return result
    for level in swing_levels(recent, **settings):
        if level["broken_at"] is not None:
            continue
        shown = {"price": level["price"], "t": level["t"], "reaction": level["reaction"]}
        if level["kind"] == "resistance" and level["price"] > price:
            if result["resistance"] is None or level["price"] < result["resistance"]["price"]:
                result["resistance"] = shown
        elif level["kind"] == "support" and level["price"] < price:
            if result["support"] is None or level["price"] > result["support"]["price"]:
                result["support"] = shown
    return result

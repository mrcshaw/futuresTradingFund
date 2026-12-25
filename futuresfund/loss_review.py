"""What the market was doing when a backtest's trades lost, and the questions that raises (owner, 2026-12-07).

The owner looked at three longs stopped in a row and asked: the bigger trend was up, but was it there right
then? Would the VWMA have kept the script out? "These are the types of questions the strategy creation
researcher should be asking itself and trying to resolve."

states() sorts a run's trades by the state of the market at each entry, read from the chart's own bars up to
the entry bar. findings() turns the states where the losses sit into a question, what the trades show, and a
guard a new script can build in. A finding is hindsight on one run: it is a lead for the next draft and for
one revision of this draft, which engine 4 then tests. It is never added to a script the desk already runs.
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

MIN_TRADES = 12          # a run with fewer trades says nothing about its states
MAX_TRADES = 1500        # the newest trades of a longer run
BUCKET_MIN = 6           # a state holds at least this many trades,
BUCKET_SHARE = 0.10      # and this share of the run's trades, before it is a finding
TREND_HOURS = 40         # the bigger trend: the owner reads the last 40 one-hour candles
NOW_HOURS = 6            # the trend right now
VWMA_BARS = 55
VWMA_SLOPE_BARS = 5
CHOP_BARS = 60
CHOP_LINE = 0.10         # net move under a tenth of the path over CHOP_BARS is sideways
AFTER_LOSS_HOURS = 4
FAR_RANGES = 3.0         # an entry this many average bar ranges from the VWMA is chasing
TREND_LINE = 1.0         # a move past this many random-walk ranges is a trend

_MINUTES = {"1m": 1, "2m": 2, "3m": 3, "5m": 5, "10m": 10, "15m": 15, "30m": 30, "1h": 60, "2h": 120, "4h": 240}

# The questions, in the order a researcher asks them. Each names the state that loses, and the guard that answers it.
QUESTIONS = {
    "trend": {
        "bucket": "against",
        "question": "Does it lose when the trade goes against the bigger trend?",
        "state": "against the {hours}-hour trend",
        "guard": "Take a long only while price is above where it was {bars} bars ago ({hours} hours) by more than "
                 "the chart's usual movement, and a short only while it is below. Stay out when that move is small.",
    },
    "trend_flat": {
        "feature": "trend", "bucket": "flat",
        "question": "Does it lose when the bigger timeframe shows no trend at all?",
        "state": "while the last {hours} hours showed no trend",
        "guard": "Measure the move across the last {bars} bars ({hours} hours) against the chart's usual movement and "
                 "take no trade while it is small: a ranging market, not a trend.",
    },
    "now": {
        "bucket": "against",
        "question": "The bigger trend may be right, but is it there right now?",
        "state": "while the last {hours} hours moved against the trade",
        "guard": "Ask for the trend right now as well: the last {bars} bars ({hours} hours) have moved the trade's "
                 "way, or the volume profile's POC is higher (long) or lower (short) than it was {bars} bars ago.",
    },
    "vwma": {
        "bucket": "against",
        "question": "Would a VWMA slope have kept it out of these trades?",
        "state": "with the {bars}-bar VWMA sloping against the trade",
        "guard": "Add a VWMA trend line: long only while the {bars}-bar VWMA is rising over the last 5 bars, short "
                 "only while it is falling. Make the length and the minimum slope inputs.",
    },
    "chop": {
        "bucket": "sideways",
        "question": "Is it trading chop, where price goes back and forth and stops are hit in a row?",
        "state": "while price was going sideways (net move under a tenth of its path over {bars} bars)",
        "guard": "Add a chop guard: the net move over the last {bars} bars divided by the sum of the bar-to-bar "
                 "moves must be above an input (start at 0.10) before a signal counts.",
    },
    "after_loss": {
        "bucket": "after a loss",
        "question": "Does it walk straight back in after a stop on the same side?",
        "state": "within {hours} hours of a losing trade on the same side",
        "guard": "After a losing trade, wait for a new setup: a cooldown input in bars for that side, or the signal "
                 "must first reset (price back inside the POC band) before the same side can fire again.",
    },
    "stretch": {
        "bucket": "far",
        "question": "Is it chasing: entering after price has already run far from its average?",
        "state": "more than {ranges:g} average bar ranges away from the {bars}-bar VWMA",
        "guard": "Limit how far price may be from the VWMA at entry, in average bar ranges, as an input; or wait "
                 "for a pullback toward the VWMA before entering.",
    },
}


def bars_per_hour(timeframe: str) -> float:
    return 60.0 / _MINUTES.get(str(timeframe or "5m"), 5)


def _epoch(text) -> int | None:
    try:
        stamp = datetime.strptime(str(text)[:16], "%Y-%m-%d %H:%M").replace(tzinfo=ET)
    except (TypeError, ValueError):
        return None
    return int(stamp.astimezone(timezone.utc).timestamp())


def _with(value: float, side: int, line: float) -> str:
    return "with" if value * side > line else "against" if value * side < -line else "flat"


def states(trades: list[dict], bars: list, timeframe: str = "5m") -> dict:
    """{feature: {bucket: [profit, trades, won, first-half profit, second-half profit]}} for a run's closed trades.

    bars are the chart's Bar rows (epoch, o, h, l, c, v), oldest first. Every state is read from bars up to and
    including the entry bar, so nothing here sees past the entry. Empty when the run is too small to say anything.
    """
    rows = [t for t in trades or () if t.get("pnl") is not None and t.get("side") in ("long", "short") and t.get("entry_time")]
    if len(rows) < MIN_TRADES or len(bars or ()) < 200:
        return {}
    rows = sorted(rows, key=lambda t: str(t["entry_time"]))[-MAX_TRADES:]
    epochs = [bar.epoch for bar in bars]
    per_hour = bars_per_hour(timeframe)
    big = max(20, int(round(TREND_HOURS * per_hour)))
    now = max(6, int(round(NOW_HOURS * per_hour)))
    after = AFTER_LOSS_HOURS * 3600
    out: dict[str, dict[str, list]] = {}
    half = len(rows) // 2
    last_loss = {"long": None, "short": None}

    def add(feature: str, bucket: str, pnl: float, number: int) -> None:
        cell = out.setdefault(feature, {}).setdefault(bucket, [0.0, 0, 0, 0.0, 0.0])
        cell[0] += pnl
        cell[1] += 1
        cell[2] += 1 if pnl > 0 else 0
        cell[3 if number < half else 4] += pnl

    for number, trade in enumerate(rows):
        opened = _epoch(trade["entry_time"])
        if opened is None:
            continue
        index = bisect_right(epochs, opened) - 1
        pnl = float(trade["pnl"])
        side_name = trade["side"]
        side = 1 if side_name == "long" else -1
        prior = last_loss[side_name]
        add("after_loss", "after a loss" if prior is not None and opened - prior <= after else "other", pnl, number)
        if pnl < 0:
            last_loss[side_name] = _epoch(trade.get("exit_time")) or opened
        if index < CHOP_BARS + 1:
            continue
        close = bars[index].c
        # The average true range over the last day of bars: the chart's usual movement.
        span = min(index, max(now, int(round(24 * per_hour))))
        total = 0.0
        for k in range(index - span + 1, index + 1):
            bar, before = bars[k], bars[k - 1].c
            total += max(bar.h - bar.l, abs(bar.h - before), abs(bar.l - before))
        usual = total / span if span else 0.0
        if usual <= 0:
            continue
        # A move in random-walk ranges: the net change over n bars against the usual bar range times sqrt(n).
        if index >= big:
            move = (close - bars[index - big].c) / (usual * big ** 0.5)
            add("trend", _with(move, side, TREND_LINE), pnl, number)
        if index >= now:
            move = (close - bars[index - now].c) / (usual * now ** 0.5)
            add("now", _with(move, side, TREND_LINE / 2), pnl, number)
        if index >= VWMA_BARS + VWMA_SLOPE_BARS:
            def vwma(end: int) -> float:
                money = volume = 0.0
                for k in range(end - VWMA_BARS + 1, end + 1):
                    money += bars[k].c * bars[k].v
                    volume += bars[k].v
                return money / volume if volume > 0 else bars[end].c

            line = vwma(index)
            slope = line - vwma(index - VWMA_SLOPE_BARS)
            add("vwma", "with" if slope * side > 0 else "against", pnl, number)
            add("stretch", "far" if abs(close - line) > FAR_RANGES * usual else "near", pnl, number)
        path = 0.0
        for k in range(index - CHOP_BARS + 1, index + 1):
            path += abs(bars[k].c - bars[k - 1].c)
        net = abs(close - bars[index - CHOP_BARS].c)
        add("chop", "sideways" if path <= 0 or net / path < CHOP_LINE else "moving", pnl, number)
    return {feature: {bucket: [round(cell[0], 2), cell[1], cell[2], round(cell[3], 2), round(cell[4], 2)]
                      for bucket, cell in buckets.items()} for feature, buckets in out.items()}


def _words(key: str, timeframe: str) -> dict:
    per_hour = bars_per_hour(timeframe)
    if key in ("trend", "trend_flat"):
        return {"hours": TREND_HOURS, "bars": int(round(TREND_HOURS * per_hour))}
    if key == "now":
        return {"hours": NOW_HOURS, "bars": int(round(NOW_HOURS * per_hour))}
    if key == "vwma":
        return {"bars": VWMA_BARS}
    if key == "chop":
        return {"bars": CHOP_BARS}
    if key == "after_loss":
        return {"hours": AFTER_LOSS_HOURS}
    return {"bars": VWMA_BARS, "ranges": FAR_RANGES}


def findings(found: dict, timeframe: str = "5m", limit: int = 3) -> list[dict]:
    """The states where this run's losses sit, the most dollars first.

    A state is a finding when it holds enough trades, lost money, and the trades outside it did better. "steady"
    says it lost in both halves of the run, so it is not one bad week.
    """
    out = []
    for key, spec in QUESTIONS.items():
        buckets = (found or {}).get(spec.get("feature") or key) or {}
        cell = buckets.get(spec["bucket"])
        if not cell:
            continue
        total = sum(row[1] for row in buckets.values())
        net, count, won = cell[0], cell[1], cell[2]
        rest_net = sum(row[0] for name, row in buckets.items() if name != spec["bucket"])
        rest_count = total - count
        rest_won = sum(row[2] for name, row in buckets.items() if name != spec["bucket"])
        if count < max(BUCKET_MIN, BUCKET_SHARE * total) or rest_count < BUCKET_MIN or net >= 0:
            continue
        if rest_net / rest_count <= net / count:
            continue
        words = _words(key, timeframe)
        steady = cell[3] < 0 and cell[4] < 0
        shown = (
            f"{count} of {total} trades were taken {spec['state'].format(**words)}: {100 * won / count:.0f}% won and "
            f"they lost ${-net:,.0f}{', in both halves of the run' if steady else ''}. "
            f"The other {rest_count} made ${rest_net:,.0f} ({100 * rest_won / rest_count:.0f}% won)."
            if rest_net >= 0 else
            f"{count} of {total} trades were taken {spec['state'].format(**words)}: {100 * won / count:.0f}% won and "
            f"they lost ${-net:,.0f}{', in both halves of the run' if steady else ''}. "
            f"The other {rest_count} lost ${-rest_net:,.0f} ({100 * rest_won / rest_count:.0f}% won)."
        )
        out.append({
            "key": key, "question": spec["question"], "finding": shown, "guard": spec["guard"].format(**words),
            "lost": round(-net, 2), "trades": count, "of": total, "steady": steady,
            "without": round(rest_net, 2),
        })
    # A loss that held in both halves comes before a bigger one that did not.
    out.sort(key=lambda row: (not row["steady"], -row["lost"]))
    return out[:limit]


def lines(found: list[dict]) -> list[str]:
    """One line per finding: the question, what the trades show, the guard."""
    return [f"{row['question']} {row['finding']} Guard: {row['guard']}" for row in found or ()]


def affordable(found: list[dict], need: int) -> list[dict]:
    """The findings whose guard leaves at least `need` trades. Of 77 drafts, 50 ended with too few trades (2026-12-24): a
    guard that takes more away cannot help."""
    return [row for row in found or () if int(row["of"]) - int(row["trades"]) >= need]


def setup_lines(setups: dict | None, trades: int, need: int) -> list[str]:
    """What the draft's setups each made (trade_shape.setup_results), as things to do: too few trades first, then every
    setup that lost money, the worst first."""
    out = []
    if trades < need:
        out.append(f"It traded {trades} times and needs {need}. Add a setup that trades at another time of the day, or ask less of a "
                   "setup that made money. Add no filter.")
    cells = sorted((setups or {}).items(), key=lambda item: item[1][0])
    for name, (profit, count, won) in cells:
        if profit < 0 and count >= BUCKET_MIN and len(cells) > 1:
            out.append(f"{name} lost ${-profit:,.0f} in {count} trades, {100 * won / count:.0f}% won. Replace it with another kind "
                       "of setup, or change where it enters and where it is wrong.")
    return out

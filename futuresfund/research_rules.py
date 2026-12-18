"""Rules for every research run.

A research run starts with the daily loss limit and the daily profit cap off,
except on a chart where the trade cut turned them on, and never the desk_ trade limits.
Those inputs then change like any other input: the search can turn them on and
move the amounts, and a change that raises profit stays for the following runs.
The stop and the take profit are one pair (owner, 2026-12-18: the one-shot
2-to-1 desk). The stop is measured at $100, $250, $500, $750 and $1,000 and
never more on one full-size contract; the take profit is 2.0, 2.5 or 3.0 times
the stop and nothing else. Those are dollars on the full-size chart, where the
script runs; a micro chart uses a tenth of them (micro_account.py), so its cap
is $100. A stop entered as a percent of the account follows the same dollars.
The take profit is no larger than how far an average session moves on the chart
(session_reach.py, owner 2026-12-14): a pair the session cannot reach is skipped.
A window script's clock inputs (w1_start, w2_start, flat_at, written as HHMM New
York) move in 5-minute steps inside the instrument's busiest hours
(volume_clock.hours), and its window lengths in 15-minute steps.
"""

from __future__ import annotations

import contextvars
import re
from contextlib import contextmanager

_STOP_DOLLARS = ("stop_dollars", "stop_dollar", "sl_dollars", "stop_loss", "fixed_stop")
_STOP_PCT = ("stop_pct",)
_STOP_POINTS = ("stop_pts", "stop_points", "sl_points")
_TARGET_DOLLARS = ("tp_dollars", "take_profit", "tp_dollar", "target_dollars")
_TARGET_PCT = ("tp_pct",)
_TARGET_POINTS = ("take_profit_points", "tp_pts", "tp_points")
# The template's bracket input: the take profit is this many times the stop (the one-shot 2-to-1 desk, 2026-12-18).
_TARGET_MULT = ("target_mult",)
# A second window's stop (the template's w2_stop_dollars): the same cap and the same rungs as the first stop, the
# same multiple, and no pair of its own.
_SECOND_STOPS = ("w2_stop_dollars",)
# A ceiling on a stop the script works out itself (the evening script's ev_stop_ceiling): held at the cap, never walked.
_STOP_CEILINGS = ("ev_stop_ceiling",)
EXIT_DOLLAR_STEP = 50.0
# The ladder of pairs. The stop is measured at these dollars and no further: $1,000 is the owner's cap on one
# full-size contract (2026-12-18, "stop should be no more than 1000"), $100 on a micro.
STOP_LADDER = (100.0, 250.0, 500.0, 750.0, 1000.0)
# The take profit is one of these multiples of the stop, nothing else (owner, 2026-12-18: a 2-to-1 bracket at least).
TARGET_MULTIPLES = (2.0, 2.5, 3.0)
# The pairs in the order the search measures them: $100 at 2.0, 2.5 and 3.0, then $250 at 2.0, and so on.
PAIR_LADDER = tuple((stop, times) for stop in STOP_LADDER for times in TARGET_MULTIPLES)
# Every take profit dollar a pair can give, for the readers that print it or bound by it.
TARGET_LADDER = tuple(sorted({round(stop * times, 2) for stop, times in PAIR_LADDER}))
# A micro chart (MNQ, MES, M2K) moves a tenth of the dollars of its full-size chart for the same points, so the
# researchers use a tenth of every full-size stop and take profit dollar to fit the chart's scale (owner,
# 2026-11-14): the $100 to $1,000 stops are $10 to $100 on a micro chart, the cap is $100, and a step is $5.
MICRO_ROOTS = frozenset({"MES", "MNQ", "MYM", "M2K", "MCL", "MGC", "MBT", "SIL"})
MICRO_SCALE = 0.1
# A stop under this is not taken for dollars (it may be points), so it is never raised to the ladder.
EXIT_MINVAL = 50
# The lowest minval a script's dollar stop or take profit is given, so a micro search can open at its $10
# stop, a tenth of the full-size $100 (owner, 2026-11-18).
SCRIPT_MINVAL = 10
MICRO_STOP_LADDER = tuple(round(rung * MICRO_SCALE, 2) for rung in STOP_LADDER)
MICRO_TARGET_LADDER = tuple(round(rung * MICRO_SCALE, 2) for rung in TARGET_LADDER)
# No contract has a wider cap any more: the owner's $1,000 holds on crude too (2026-12-18; until then CL had $10,000).
# The two names stay, empty, for the readers that ask whether a contract has a wide cap.
WIDE_STOP_CAPS: dict[str, float] = {}
WIDE_STOP_RUNGS: tuple[float, ...] = ()

# A window script's clock inputs, written as HHMM New York (930, 1800, 1655), one whole number each so the search
# moves a time as one key. flat_at is the day's close, 16:00 to 16:55. A name ending in _hhmm is a clock too.
CLOCK_NAMES = ("w1_start", "w2_start", "flat_at")
FLAT_AT_BOUNDS = (1600, 1655)
CLOCK_STEP = 5          # minutes a clock input moves by
LENGTH_STEP = 15        # minutes a window length (w1_minutes, w2_minutes) moves by
_LENGTH_NAME = re.compile(r"w\d+_minutes")

# TradingView looks back at most 5,000 bars (owner, 2026-11-20: a 15,228-bar SMA and a 62,100-bar ATR cannot run
# there). A length, period or lookback input never goes past this.
TV_MAX_BARS_BACK = 5000
_LOOKBACK_WORDS = ("len", "period", "lookback", "window", "bars")
LOOKBACK_RULE = (f"TradingView looks back at most {TV_MAX_BARS_BACK:,} bars: no length, period or lookback input above "
                 f"{TV_MAX_BARS_BACK:,} (maxval={TV_MAX_BARS_BACK}), and no history reference x[n] past {TV_MAX_BARS_BACK:,} bars.")


def is_lookback(name: str) -> bool:
    """An input counted in bars of history: a length, period, lookback or window."""
    compact = (name or "").lower().replace("_", "").replace(" ", "")
    if exit_step(name) is not None:
        return False
    return any(word in compact for word in _LOOKBACK_WORDS) or compact.endswith("lb")


def over_lookback(params: dict | None) -> dict:
    """The lookback inputs set past what TradingView can look back."""
    return {name: value for name, value in (params or {}).items()
            if _number(value) and not isinstance(value, bool) and is_lookback(name) and float(value) > TV_MAX_BARS_BACK}


def cap_lookbacks(params: dict) -> dict:
    updated = dict(params)
    for name in over_lookback(updated):
        updated[name] = _typed(updated[name], TV_MAX_BARS_BACK)
    return updated


_chart_root: contextvars.ContextVar[str] = contextvars.ContextVar("research_chart_root", default="")


@contextmanager
def chart_root(root: str | None):
    """The search inside this block runs on this contract. A micro root uses the micro ladders."""
    token = _chart_root.set(str(root or "").upper().strip())
    try:
        yield
    finally:
        _chart_root.reset(token)


def _root_name(root: str | None = None) -> str:
    name = str(root if root is not None else _chart_root.get() or "").upper().strip()
    if name.endswith("1!"):
        name = name[:-2]
    return name.split(":")[-1]


def is_micro(root: str | None = None) -> bool:
    """MES, MNQ, and the other micro contracts. With no root, the contract of the search that is running."""
    return _root_name(root) in MICRO_ROOTS


def wide_stop_cap(root: str | None = None) -> float | None:
    """The larger stop and risk cap of a contract that has one, else None. No contract has one since 2026-12-18."""
    name = _root_name(root)
    if name in WIDE_STOP_CAPS or not name:
        return WIDE_STOP_CAPS.get(name)
    try:
        from futuresfund.contracts import root_of

        return WIDE_STOP_CAPS.get(root_of(name))
    except ValueError:
        return None


def stop_ladder(root: str | None = None) -> tuple[float, ...]:
    """The stop rungs on this chart: $100 to $1,000 full-size, a tenth on a micro, the live opening stop alone on a live copy."""
    from futuresfund.risk_style import LIVE_OPENING, is_live

    if is_micro(root):
        return MICRO_STOP_LADDER
    # The live copy keeps the old opening stop (risk_style.live_copy).
    if is_live():
        return (float(LIVE_OPENING[0]),)
    return STOP_LADDER


def target_ladder(root: str | None = None) -> tuple[float, ...]:
    """Every take profit dollar the pairs can give on this chart. One stop's own take profits are targets_for(stop)."""
    return MICRO_TARGET_LADDER if is_micro(root) else TARGET_LADDER


def targets_for(stop) -> tuple[float, ...]:
    """The take profits a stop may pair with: 2.0, 2.5 and 3.0 times it."""
    return tuple(round(float(stop) * times, 4) for times in TARGET_MULTIPLES)


def pair_ladder(root: str | None = None) -> tuple[tuple[float, float], ...]:
    """The (stop, multiple) pairs the search measures on this chart, in order. A micro chart's stops are a tenth."""
    return tuple((stop, times) for stop in stop_ladder(root) for times in TARGET_MULTIPLES)


def opening_target(root: str | None = None) -> float:
    """The take profit of the first pair: twice the first stop, $200 on a full-size chart, $20 on a micro chart."""
    return targets_for(stop_ladder(root)[0])[0]


def snap_multiple(ratio) -> float:
    """The ladder multiple nearest a take-profit-to-stop ratio: under 2.0 is 2.0, over 3.0 is 3.0, a tie goes to the smaller."""
    try:
        value = float(ratio)
    except (TypeError, ValueError):
        return TARGET_MULTIPLES[0]
    if value != value:
        return TARGET_MULTIPLES[0]
    return min(TARGET_MULTIPLES, key=lambda times: (abs(times - value), times))


def next_multiple(times) -> float | None:
    """The ladder multiple above this one. None at the top."""
    return next((item for item in TARGET_MULTIPLES if item > float(times) + 1e-6), None)


def previous_multiple(times) -> float | None:
    """The ladder multiple below this one. None at 2.0."""
    return next((item for item in reversed(TARGET_MULTIPLES) if item < float(times) - 1e-6), None)


def dollar_list(amounts) -> str:
    shown = [f"${amount:,.0f}" for amount in amounts]
    return ", ".join(shown[:-1]) + f", and {shown[-1]}" if len(shown) > 1 else shown[0]


def times_list() -> str:
    """The multiples as prose: 2.0, 2.5, and 3.0."""
    shown = [f"{times:.1f}" for times in TARGET_MULTIPLES]
    return ", ".join(shown[:-1]) + f", and {shown[-1]}" if len(shown) > 1 else shown[0]


def _reach_text(root: str | None = None) -> str:
    reach = target_cap(root)
    if reach is None:
        return " no further than an average session moves"
    return f" up to ${reach:,.0f}, how far an average session moves on this chart"


def ladder_text(root: str | None = None) -> str:
    """The pairs the search measures on this contract, and how the opening run is chosen, for a prompt."""
    stops = stop_ladder(root)
    return (
        f"The stop and the take profit are one pair. The stop is measured at {dollar_list(stops)} and is never more than "
        f"${stops[-1]:,.0f} on this chart; the take profit is {times_list()} times the stop and nothing else{_reach_text(root)}. "
        f"A script's own pair opens the search when its stop is inside the cap and its take profit at least {TARGET_MULTIPLES[0]:.1f} times "
        f"the stop; any other opens at ${stops[0]:,.0f} with a ${opening_target(root):,.0f} take profit."
    )


def is_daily_limit(name: str) -> bool:
    """A daily loss limit or a daily profit cap. A max-trades-per-day input is not one.

    The desk's own trade limits (desk_daily_loss and the other desk_ inputs) are not either: the trade
    cut set them, so a research run never turns them off.
    """
    if (name or "").lower().startswith("desk_"):
        return False
    compact = (name or "").lower().replace("_", "")
    if "max" in compact and "trade" in compact:
        return False
    if compact in {"usedailylimits", "usedailycap", "dailylosslimit", "dailylosslim", "dailyprofitcap"}:
        return True
    if "daily" not in compact:
        return False
    return compact.startswith("usedaily") or "loss" in compact or "profitcap" in compact


def reward_pair(params: dict) -> tuple[str, str] | None:
    """The stop and the take profit that share a unit, dollars with dollars or points with points.

    A template script has no take profit in dollars: its stop pairs with target_mult, the multiple of the
    stop the take profit is set at (section 1.1 of the one-shot 2-to-1 spec).
    """
    for stops, targets in (
        (_STOP_PCT, _TARGET_PCT),
        (_STOP_DOLLARS, _TARGET_DOLLARS),
        (_STOP_POINTS, _TARGET_POINTS),
    ):
        stop = next((name for name in stops if _number(params.get(name))), None)
        target = next((name for name in targets if _number(params.get(name))), None)
        if stop and target:
            return stop, target
    mult = next((name for name in _TARGET_MULT if _number(params.get(name))), None)
    if mult:
        for stops in (_STOP_DOLLARS, _STOP_PCT, _STOP_POINTS):
            stop = next((name for name in stops if _number(params.get(name))), None)
            if stop:
                return stop, mult
    return None


def pair_values(params: dict) -> tuple[float, float] | None:
    """The pair's stop and take profit in the stop's own unit (dollars, percent or points).

    A target_mult script's take profit is the multiple times the stop. None without a pair.
    """
    pair = reward_pair(params or {})
    if pair is None:
        return None
    stop_name, target_name = pair
    try:
        stop = float(params[stop_name])
        target = float(params[target_name])
    except (TypeError, ValueError):
        return None
    if target_name in _TARGET_MULT:
        target = stop * target
    return stop, target


def bracket(params: dict) -> float | None:
    """The take profit over the stop as set (2.0 is two to one), exact, not snapped. None without a pair or with a stop of 0."""
    values = pair_values(params)
    if values is None or values[0] <= 0:
        return None
    return values[1] / values[0]


def pair_multiple(params: dict) -> float | None:
    """The ladder multiple the pair sits at: the take profit over the stop snapped to 2.0, 2.5 or 3.0, or target_mult itself."""
    pair = reward_pair(params or {})
    if pair is None:
        return None
    if pair[1] in _TARGET_MULT:
        return snap_multiple(params[pair[1]])
    ratio = bracket(params)
    return None if ratio is None else snap_multiple(ratio)


def prepare_research(params: dict) -> dict:
    """The settings a research run starts from: no daily cap, and the take profit at the pair's ratio.

    The caps are not applied here: the opening rule (opening_pair) has to read the stop the script wrote, above
    the cap or not, and every plan is held to the caps when it is made (hold_reward through learn._clamp_plan).
    """
    updated = dict(params or {})
    for name, value in list(updated.items()):
        if not is_daily_limit(name):
            continue
        if isinstance(value, bool):
            updated[name] = False
        elif isinstance(value, float):
            updated[name] = 0.0
        elif isinstance(value, int):
            updated[name] = 0
    # A script whose own stop is 0 has no pair to hold (hold_reward refuses it); its settings open as written and
    # the opening rule (opening_pair) puts the stop on the ladder.
    held = hold_reward(updated, caps=False)
    return held if held is not None else updated


def _walk_reach(stop: float, times: float, reach: float) -> tuple[float, float]:
    """The pair held inside the session's reach: the multiple comes down first, then the stop to the highest rung
    whose pair fits (the reach over the multiple when no rung fits). The stop never rises here."""
    held = stop * times
    while held > reach + 1e-9:
        lower = previous_multiple(times)
        if lower is None:
            break
        times = lower
        held = stop * times
    if held > reach + 1e-9:
        fitting = [rung for rung in stop_ladder() if rung * times <= reach + 1e-9]
        stop = fitting[-1] if fitting else reach / times
    return stop, times


def hold_reward(params: dict | None, caps: bool = True) -> dict | None:
    """Hold a plan to the pair rule: the stop at or under the cap, the take profit at 2.0, 2.5 or 3.0 times it,
    and no further than an average session moves (target_cap).

    The ratio the plan asked for is snapped to the nearest multiple (under 2.0 becomes 2.0, so a stop of 100
    with a take profit of 100 gets 200). When that pair would reach past the session, a lower multiple is tried
    first, then the stop comes down to the highest rung whose pair fits; the stop never rises here. A template
    script's target_mult is snapped the same way and, with a dollar stop, walked inside the reach the same way.
    Percent pairs and point pairs follow the same ratio rule. A pair whose stop is 0 or less is refused (None):
    there is no bracket to hold, and a mover that asked for it must not take it as held.
    With caps False only the ratio is held: the caps and the session reach are left for the plan.
    """
    if not params:
        return params
    given = dict(params)
    updated = cap_lookbacks(_cap_dollars(given) if caps else given)
    pair = reward_pair(updated)
    if pair is None:
        return updated
    stop_name, target_name = pair
    stop = float(updated[stop_name])
    if stop <= 0:
        return None
    if target_name in _TARGET_MULT:
        times = float(snap_multiple(updated[target_name]))
        reach = target_cap() if caps and stop_name in _STOP_DOLLARS else None
        if reach is not None:
            fitted, times = _walk_reach(stop, times, reach)
            if fitted != stop:
                updated[stop_name] = _typed(updated[stop_name], fitted)
        updated[target_name] = times
        return updated
    # The bracket asked for, read from the stop and take profit as given before any cap moved them, decides the
    # multiple: a plan of 5,000 with 10,000 is a 2-to-1 bracket, so at the $1,000 cap it gets a $2,000 take profit.
    asked_stop = float(given[stop_name]) if _number(given.get(stop_name)) and float(given[stop_name]) > 0 else stop
    asked = float(given[target_name]) if _number(given.get(target_name)) else float(updated[target_name])
    times = snap_multiple(asked / asked_stop) if asked > 0 else TARGET_MULTIPLES[0]
    reach = target_cap() if caps and target_name in _TARGET_DOLLARS else None
    if reach is not None:
        fitted, times = _walk_reach(stop, times, reach)
        if fitted != stop:
            stop = fitted
            updated[stop_name] = _typed(updated[stop_name], stop)
    updated[target_name] = _typed(updated[target_name], stop * times)
    return updated


def _exit_kind(name: str) -> str | None:
    """Stop or take profit, by the exact names the desk knows: the pair names (reward_pair), a second window's stop
    (w2_stop_dollars) and the template's target_mult.

    Anything else is neither: a trail, a mode choice, a multiple that is not the pair's (ev_target_mult), a percent
    of the day's range (ev_stop_pct) or a stop ceiling (ev_stop_ceiling). The search does not walk those.
    """
    known = (name or "").lower()
    if known in _STOP_DOLLARS + _STOP_PCT + _STOP_POINTS + _SECOND_STOPS:
        return "stop"
    if known in _TARGET_DOLLARS + _TARGET_PCT + _TARGET_POINTS + _TARGET_MULT:
        return "target"
    return None


def _is_percent(name: str) -> bool:
    return (name or "").lower() in _STOP_PCT + _TARGET_PCT


def _is_points(name: str) -> bool:
    return (name or "").lower() in _STOP_POINTS + _TARGET_POINTS


def exit_ladder(name: str, account_size: float = 50_000.0, stop=None) -> list[float]:
    """The values this input is measured on.

    A stop's rungs; a take profit's three multiples of its stop (every pair take profit when no stop is given);
    target_mult's multiples. A percent input is the dollars divided by the account. A point distance has no ladder.
    """
    kind = _exit_kind(name)
    if kind is None or _is_points(name):
        return []
    known = (name or "").lower()
    if known in _TARGET_MULT:
        return list(TARGET_MULTIPLES)
    if kind == "target" and stop is not None:
        # The stop is given in the input's own unit, so its multiples are too.
        return [round(value, 4) for value in targets_for(stop)]
    dollars = target_ladder() if kind == "target" else stop_ladder()
    if _is_percent(name):
        account = float(account_size) if account_size else 50_000.0
        if account <= 0:
            return []
        return [round(amount / account * 100.0, 4) for amount in dollars]
    return list(dollars)


def next_rung(name: str, current, account_size: float = 50_000.0, stop=None):
    """The next ladder value above current. None when current is already at the top."""
    try:
        value = float(current)
    except (TypeError, ValueError):
        return None
    for rung in exit_ladder(name, account_size, stop):
        if value + 1e-9 < rung:
            return rung
    return None


def opening_pair(params: dict, account_size: float = 50_000.0) -> dict:
    """The stop and take profit a study's first search opens on.

    A script keeps its own pair when its stop is at or under the cap and its take profit at least 2.0 times the
    stop (the owner's values stand, 2026-12-18); any other pair opens at the first rung: $100 with a $200 take
    profit on a full-size chart, $10 and $20 on a micro. A stop with no pair of its own, a second window's stop
    among them, keeps its value under the cap and opens at the first rung above it. A percent pair is judged on
    the same dollars as a share of the account. Nothing else moves. hold_reward then snaps the kept pair's ratio
    to the nearest multiple.
    """
    updated = dict(params or {})
    pair = reward_pair(updated)
    pair_stop = pair[0] if pair else None
    for name, value in list(updated.items()):
        if name == pair_stop or not _number(value) or _exit_kind(name) != "stop":
            continue
        cap = exit_cap(name)
        rungs = exit_ladder(name, account_size)
        if rungs and cap is not None and float(value) > cap + 1e-9:
            updated[name] = _typed(value, rungs[0])
    if pair is None:
        return updated
    stop_name, target_name = pair
    stop = float(updated[stop_name])
    target = float(updated[target_name])
    rungs = exit_ladder(stop_name, account_size)
    if not rungs:
        return updated
    cap = exit_cap(stop_name)
    ratio = target if target_name in _TARGET_MULT else (target / stop if stop > 0 else 0.0)
    kept = stop > 0 and (cap is None or stop <= cap + 1e-9) and ratio >= TARGET_MULTIPLES[0] - 1e-6
    if kept:
        return updated
    first = rungs[0]
    updated[stop_name] = _typed(updated[stop_name], first)
    if target_name in _TARGET_MULT:
        updated[target_name] = float(TARGET_MULTIPLES[0])
    else:
        updated[target_name] = _typed(updated[target_name], first * TARGET_MULTIPLES[0])
    return updated


def opening_stop_value(name: str, value, account_size: float = 50_000.0, params: dict | None = None):
    """One input's opening value (opening_pair).

    With the run's params the pair rule decides. Alone, a stop above its cap opens at the first rung and
    anything else keeps its value: a take profit, a multiple, a trail, a point distance, a switch.
    """
    if params is not None:
        return opening_pair(params, account_size).get(name, value)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    if _exit_kind(name) != "stop":
        return value
    cap = exit_cap(name)
    rungs = exit_ladder(name, account_size)
    if not rungs or cap is None or float(value) <= cap + 1e-9:
        return value
    return _typed(value, rungs[0])


def exit_step(name: str, account_size: float = 50_000.0) -> float | None:
    """One $50 step for a dollar stop or take profit ($5 on a micro). A percent input steps by $50 of the account.

    A point distance, a trail, a multiple (target_mult) and a stop ceiling have no dollar step.
    """
    if _exit_kind(name) is None or _is_points(name) or (name or "").lower() in _TARGET_MULT:
        return None
    if _is_percent(name):
        account = float(account_size) if account_size else 50_000.0
        if account <= 0:
            return None
        return round(_scaled(EXIT_DOLLAR_STEP) / account * 100.0, 4)
    return _scaled(EXIT_DOLLAR_STEP)


def _scaled(dollars: float) -> float:
    """Full-size dollars, or a tenth of them while the search runs on a micro chart."""
    return round(dollars * MICRO_SCALE, 4) if is_micro() else dollars


def exit_cap(name: str, stop=None) -> float | None:
    """The largest value the search may try for a stop or take profit.

    A stop: the cap, $1,000 on a full-size chart and $100 on a micro (risk_style.stop_cap), 2 percent of the
    account for a percent stop. A take profit: 3.0 times the cap, and no further than an average session moves.
    target_mult: 3.0, or with the pair's dollar stop given, the largest multiple whose take profit the session
    can reach (2.0 when none can; the pair's stop then comes down in hold_reward). A point distance has none.
    """
    from futuresfund.risk_style import TP_CAP, TP_PCT_CAP, stop_cap, stop_pct_cap

    kind = _exit_kind(name)
    if kind is None or _is_points(name):
        return None
    known = (name or "").lower()
    if known in _TARGET_MULT:
        reach = target_cap() if _number(stop) and float(stop) > 0 else None
        if reach is None:
            return TARGET_MULTIPLES[-1]
        fitting = [times for times in TARGET_MULTIPLES if float(stop) * times <= reach + 1e-9]
        return fitting[-1] if fitting else TARGET_MULTIPLES[0]
    if known in _STOP_PCT:
        return _scaled(stop_pct_cap())
    if known in _TARGET_PCT:
        return min(TP_PCT_CAP, TARGET_MULTIPLES[-1] * _scaled(stop_pct_cap()))
    if kind == "target":
        top = min(TP_CAP, TARGET_MULTIPLES[-1] * stop_cap())
        reach = target_cap()
        return min(top, reach) if reach is not None else top
    return stop_cap()


def target_cap(root: str | None = None) -> float | None:
    """The largest dollar take profit on this chart: how far an average session moves (session_reach).

    With no root, the chart of the search that is running. None when no chart is set or it has too few bars.
    """
    name = _root_name(root)
    if not name:
        return None
    from futuresfund.session_reach import session_reach

    return session_reach(name)


def _cap_dollars(params: dict) -> dict:
    """A dollar stop stays at or under the cap, $1,000 on a full-size chart and $100 on a micro: the pair's stop,
    a second window's stop (w2_stop_dollars) and a stop ceiling (ev_stop_ceiling) alike. A percent stop stays at
    or under the cap as a share of the account. A dollar take profit stays at or under how far an average session
    moves on the chart (target_cap), so the trade can finish inside the session.
    """
    from futuresfund.risk_style import TP_CAP, TP_PCT_CAP, stop_cap, stop_pct_cap

    STOP_CAP, STOP_PCT_CAP = stop_cap(), _scaled(stop_pct_cap())
    updated = dict(params)
    for name in _STOP_PCT:
        value = updated.get(name)
        if _number(value) and float(value) > STOP_PCT_CAP:
            updated[name] = _typed(value, STOP_PCT_CAP)
    for name in _TARGET_PCT:
        value = updated.get(name)
        if _number(value) and float(value) > TP_PCT_CAP:
            updated[name] = _typed(value, TP_PCT_CAP)
    for name in _STOP_DOLLARS + _SECOND_STOPS + _STOP_CEILINGS:
        value = updated.get(name)
        if _number(value) and float(value) > STOP_CAP:
            updated[name] = _typed(value, STOP_CAP)
    reach = target_cap()
    target_top = min(TP_CAP, reach) if reach is not None else TP_CAP
    for name in _TARGET_DOLLARS:
        value = updated.get(name)
        if _number(value) and float(value) > target_top:
            updated[name] = _typed(value, target_top)
    return updated


def daily_restore(name: str, value, seeds: dict | None) -> int | float | None:
    """The script's own daily limit, used as the first step up from off."""
    if not is_daily_limit(name) or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if float(value) != 0:
        return None
    seed = (seeds or {}).get(name)
    if isinstance(seed, bool) or not isinstance(seed, (int, float)) or float(seed) <= 0:
        return None
    if isinstance(value, int):
        return int(round(float(seed)))
    return float(seed)


def focus_keys(before: dict, after: dict) -> list[str]:
    """The setting the researcher meant to move.

    A take profit that only followed the stop is the stop's move: it sits at a ladder multiple of the new stop,
    or it was raised to stay above the stop. A move of the multiple itself (target_mult) beside the stop is two.
    """
    keys = sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name))
    pair = reward_pair(after)
    if pair and set(keys) == set(pair):
        stop_name, target_name = pair
        if target_name in _TARGET_MULT:
            return keys
        try:
            new_stop = float(after[stop_name])
            new_target = float(after[target_name])
            old_target = float(before.get(target_name))
        except (TypeError, ValueError):
            return keys
        if new_stop > 0 and any(abs(new_target - new_stop * times) <= 1e-4 + 1e-6 * abs(new_target) for times in TARGET_MULTIPLES):
            return [stop_name]
        if new_target > new_stop and old_target <= new_stop:
            return [stop_name]
    return keys


# ----- the window clock: HHMM inputs and window lengths -----

def is_clock_name(name: str) -> bool:
    """A time of day written as HHMM New York: w1_start, w2_start, flat_at, or any name ending in _hhmm."""
    lowered = (name or "").lower()
    return lowered in CLOCK_NAMES or lowered.endswith("_hhmm")


def is_window_length(name: str) -> bool:
    """A window length in minutes: w1_minutes, w2_minutes."""
    return bool(_LENGTH_NAME.fullmatch((name or "").lower()))


def clock_minutes(hhmm) -> int:
    """Minutes of the day from an HHMM number: 930 is 570, 1800 is 1080."""
    hours, minutes = divmod(int(hhmm), 100)
    return hours * 60 + minutes


def clock_hhmm(minutes) -> int:
    """An HHMM number from minutes of the day, wrapped at midnight: 570 is 930, 1440 is 0."""
    minutes = int(minutes) % (24 * 60)
    return (minutes // 60) * 100 + minutes % 60


def window_spans(root: str | None = None) -> list[tuple[int, int]]:
    """The instrument's busiest hours as (start, end) minutes of the day (volume_clock.hours): where a window may
    start. Empty with no chart or an unmeasured clock, and then the search leaves the starts where the script put them."""
    name = _root_name(root)
    if not name:
        return []
    try:
        from futuresfund.volume_clock import hours

        return [(int(start), int(end)) for start, end in hours(name)]
    except Exception:
        return []


def inside_spans(minute: int, spans) -> bool:
    return any(start <= minute < end for start, end in spans)


def _nearest_inside(minute: int, spans) -> int:
    """The closest 5-minute slot inside one of the spans: a span's start, or its last slot."""
    choices = []
    for start, end in spans:
        last = end - CLOCK_STEP
        choices.append((abs(minute - start), start))
        choices.append((abs(minute - last), last))
    return min(choices)[1]


def _flat_bounds(root: str | None) -> tuple[int, int]:
    """flat_at's (minval, maxval) as HHMM for the chart: 16:00 to 16:55 on a Globex market, the last hour before the
    session end on a day-session market (cattle 13:10 to 14:05), the same bounds the template writes
    (creation_template.flat_bounds), so a step the search proposes is always inside the input's own range."""
    try:
        from futuresfund.creation_template import flat_bounds

        return flat_bounds(root)
    except Exception:  # noqa: BLE001 - the template is not needed to hold a clock
        return FLAT_AT_BOUNDS


def hold_clock(name: str, value, root: str | None = None):
    """A clock input held on its grid: whole 5-minute steps on a 24-hour clock; flat_at inside 16:00 to 16:55; a
    window start inside the instrument's busiest hours (window_spans), moved to the nearest slot inside when it is
    not, and left where it is when the clock is unmeasured."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return value
    minutes = (int(round(clock_minutes(number) / CLOCK_STEP)) * CLOCK_STEP) % (24 * 60)
    if (name or "").lower() == "flat_at":
        low, high = (clock_minutes(bound) for bound in _flat_bounds(root))
        minutes = max(low, min(high, minutes))
    else:
        spans = window_spans(root)
        if spans and not inside_spans(minutes, spans):
            minutes = _nearest_inside(minutes, spans)
    return clock_hhmm(minutes)


def clock_steps(name: str, value, root: str | None = None, dramatic: bool = False) -> list[int]:
    """The next values the search tries for a clock input: 5-minute steps either way (30-minute steps, and the other
    busy hours, when a larger move is wanted), each held by hold_clock. A window start whose clock is unmeasured
    offers nothing: it stays where the script put it. flat_at stays inside 16:00 to 16:55."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return []
    spans = None
    if (name or "").lower() != "flat_at":
        spans = window_spans(root)
        if not spans:
            return []
    minutes = clock_minutes(number)
    deltas = (30, -30, 60, -60) if dramatic else (5, -5, 10, -10, 15, -15)
    raw = [minutes + delta for delta in deltas]
    if dramatic and spans:
        raw += [start for start, _end in spans]
    out: list[int] = []
    for item in raw:
        held = hold_clock(name, clock_hhmm(item), root)
        if held != number and held not in out:
            out.append(held)
    return out


def hold_length(name: str, value):
    """A window length held on its 15-minute grid: the nearest multiple of LENGTH_STEP, never under 15 minutes,
    except that w2_minutes may be 0 (window 2 off). Every plan passes here (learn._clamp), so a widened or forced
    value cannot leave the grid the steppers keep."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return value
    floor = 0 if (name or "").lower() == "w2_minutes" else LENGTH_STEP
    return max(floor, int(round(number / LENGTH_STEP)) * LENGTH_STEP)


def length_steps(name: str, value, dramatic: bool = False) -> list[int]:
    """15-minute steps either way for a window length (60-minute steps when a larger move is wanted). Window 2 may
    fall to 0, which turns it off; no length goes under 0. The input's own minval and maxval hold the rest."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return []
    deltas = (60, -60, 120, -120) if dramatic else (15, -15, 30, -30, 45, -45)
    floor = 0 if (name or "").lower() == "w2_minutes" else LENGTH_STEP
    out: list[int] = []
    for delta in deltas:
        item = number + delta
        if item < floor or item == number or item in out:
            continue
        out.append(item)
    return out


# One contract is flattened at the session close, so the target has to be a move that session can print.
SESSION_POINTS = 250


def risk_problems(source: str) -> list[str]:
    """A dollar stop below a tick, or a target one session cannot reach.

    The search may still move a stop that is at least one tick. A default under its own minimum,
    or a take profit of hundreds of points on one contract, is sent back to be reasoned out.
    """
    from futuresfund.risk_style import RISK_DEFAULTS

    inputs = _float_inputs(source)
    point = _point_value(inputs)
    # One tick of the chart the script is checked on: silver's is 0.005, not the index futures' 0.25
    # (2026-12-04: every SI draft's $500 stop was sent back as "smaller than one tick ($1,250)").
    from futuresfund.contracts import TICK_SIZE

    tick = TICK_SIZE.get(_chart_root.get() or "", 0.25)
    tick_dollars = None if point is None else point * tick
    # A micro chart's stops are a tenth of the full-size dollars, so one tick is a tenth too ($10 stop, 2026-11-18).
    if tick_dollars is not None and is_micro():
        tick_dollars *= MICRO_SCALE
    problems = []
    for name in _STOP_DOLLARS:
        found = inputs.get(name)
        if found is None:
            continue
        default, low, _high = found
        if low is not None and default + 1e-9 < float(low):
            problems.append(
                f"{name} is {default}, below its own minimum of {low}. The default has to sit inside minval and maxval."
            )
        if tick_dollars is not None and default + 1e-9 < tick_dollars:
            problems.append(
                f"{name} is ${default}, smaller than one tick (${tick_dollars:g} at this point value). "
                "The search can still move the stop. Each stop has to be at least one tick."
            )
        elif tick_dollars is None and default < 1:
            problems.append(
                f"{name} is ${default}. A dollar stop has to be at least one tick, not a fraction of a cent. The search can still move it."
            )
    for name in _TARGET_DOLLARS:
        found = inputs.get(name)
        if found is None or point is None or point <= 0:
            continue
        default, _low, _high = found
        points = default / point
        # A take profit up to three times the largest stop is never the problem, though on YM ($5 a point) it is many points.
        from futuresfund.risk_style import STOP_CAP

        if points > SESSION_POINTS and default > max(RISK_DEFAULTS["tp_dollars"], TARGET_MULTIPLES[-1] * STOP_CAP):
            problems.append(
                f"{name} is ${default:g}, {points:.0f} points on one contract. "
                "The session closes the trade, so the take profit has to be a move that session can reach."
            )
    return problems


def _float_inputs(source: str) -> dict[str, tuple[float, float | None, float | None]]:
    from futuresfund.pine_report import input_calls

    found = {}
    for call in input_calls(source or ""):
        if call["kind"] not in {"int", "float"}:
            continue
        piece = (call["body"] or "").split(",")[0].strip()
        try:
            default = float(piece)
        except ValueError:
            continue
        found[call["name"]] = (default, _bound(call["body"], "minval"), _bound(call["body"], "maxval"))
    return found


def _bound(body: str, key: str) -> float | None:
    match = re.search(rf"\b{key}\s*=\s*(-?\d+(?:\.\d+)?)", body or "")
    if not match:
        return None
    return float(match.group(1))


def _point_value(inputs: dict) -> float | None:
    for name in ("pv", "point_value", "pointvalue"):
        found = inputs.get(name)
        if found is not None and found[0] > 0:
            return found[0]
    return None


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _typed(previous, floor: float):
    if isinstance(previous, int) and not isinstance(previous, bool):
        return int(round(floor))
    return round(float(floor), 4)


def _key(params: dict) -> str:
    import json

    return json.dumps(params, sort_keys=True, default=str)

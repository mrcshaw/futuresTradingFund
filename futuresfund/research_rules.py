"""Rules for every research run.

A research run starts with the daily loss limit and the daily profit cap off,
except on a chart where the trade cut turned them on, and never the desk_ trade limits.
Those inputs then change like any other input: the search can turn them on and
move the amounts, and a change that raises profit stays for the following runs.
The take profit stays larger than the stop: a stop of 100 keeps the take
profit above 100. A larger target is still tried. A stop entered as a percent
of the account is not larger than 3 percent. A dollar stop is not larger than
$5,000. Those are dollars on the full-size chart, where the script runs; its
trades are counted on the micro, a tenth of them (micro_account.py). The take
profit is no larger than how far an average session moves on the chart
(session_reach.py, owner 2026-12-14), so a trade can finish inside the session.
"""

from __future__ import annotations

import contextvars
from contextlib import contextmanager

_STOP_DOLLARS = ("stop_dollars", "stop_dollar", "sl_dollars", "stop_loss", "fixed_stop")
_STOP_PCT = ("stop_pct",)
_STOP_POINTS = ("stop_pts", "stop_points", "sl_points")
_TARGET_DOLLARS = ("tp_dollars", "take_profit", "tp_dollar", "target_dollars")
_TARGET_PCT = ("tp_pct",)
_TARGET_POINTS = ("take_profit_points", "tp_pts", "tp_points")
EXIT_DOLLAR_STEP = 50.0
# The stop is measured on these dollars. The take profit steps run on until the search stops gaining or reaches
# how far an average session moves (target_cap).
# A full-size chart starts at the first rung and walks the other two (owner, 2026-11-12). The trades are
# The stop starts at $100 and works up to $5,000, $10 to $500 on a micro (owner, 2026-11-18: "add 100 and 250";
# before that it started at $500, owner 2026-11-13: scripts with $500 to $750 did well).
STOP_LADDER = (100.0, 250.0, 500.0, 750.0, 1000.0, 1500.0, 2000.0, 3000.0, 4000.0, 5000.0)
# The take profit climbs past $10,000 (owner, 2026-11-13: a $2,000 stop with a $12,500 take profit beat $5,000 and $10,000).
TARGET_LADDER = (250.0, 500.0, 750.0, 1000.0, 1250.0, 1500.0, 1750.0, 2000.0, 2500.0, 3000.0, 4000.0, 5000.0, 7500.0, 10000.0,
                 12500.0, 15000.0, 20000.0, 25000.0)
STOP_CHECKPOINTS = STOP_LADDER
# A micro chart (MNQ, MES, M2K) moves a tenth of the dollars of its full-size chart for the same points, so the
# researchers use a tenth of every full-size stop and take profit dollar to fit the chart's scale (owner,
# 2026-11-14): a $500 to $5,000 stop is $50 to $500 on a micro chart, the cap is $500, and a step is $5.
MICRO_ROOTS = frozenset({"MES", "MNQ", "MYM", "M2K", "MCL", "MGC", "MBT", "SIL"})
MICRO_SCALE = 0.1
# A stop under this is not taken for dollars (it may be points), so it is never raised to the ladder.
EXIT_MINVAL = 50
# The lowest minval a script's dollar stop or take profit is given, so a micro search can open at its $10
# stop, a tenth of the full-size $100 (owner, 2026-11-18).
SCRIPT_MINVAL = 10
MICRO_STOP_LADDER = tuple(round(rung * MICRO_SCALE, 2) for rung in STOP_LADDER)
# Crude is $1,000 a point, so $5,000 is only 5 points: CL alone may set and risk a stop up to $10,000
# (owner, 2026-11-18), and its ladder goes on past $5,000 in $1,000 steps to $10,000.
WIDE_STOP_CAPS = {"CL": 10000.0}
WIDE_STOP_RUNGS = (6000.0, 7000.0, 8000.0, 9000.0, 10000.0)
MICRO_TARGET_LADDER = tuple(round(rung * MICRO_SCALE, 2) for rung in TARGET_LADDER if rung * MICRO_SCALE >= EXIT_MINVAL)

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
    """The larger stop and risk cap of a contract that has one (CL $10,000), else None."""
    name = _root_name(root)
    if name in WIDE_STOP_CAPS or not name:
        return WIDE_STOP_CAPS.get(name)
    try:
        from futuresfund.contracts import root_of

        return WIDE_STOP_CAPS.get(root_of(name))
    except ValueError:
        return None


def stop_ladder(root: str | None = None) -> tuple[float, ...]:
    from futuresfund.risk_style import LIVE_OPENING, is_live

    if is_micro(root):
        return MICRO_STOP_LADDER
    # The live copy keeps the old opening stop (risk_style.live_copy).
    if is_live():
        return (float(LIVE_OPENING[0]),)
    wide = wide_stop_cap(root)
    if wide:
        return STOP_LADDER + tuple(rung for rung in WIDE_STOP_RUNGS if rung <= wide)
    return STOP_LADDER


def target_ladder(root: str | None = None) -> tuple[float, ...]:
    return MICRO_TARGET_LADDER if is_micro(root) else TARGET_LADDER


def opening_target(root: str | None = None) -> float:
    """The first take profit larger than the opening stop: $750 on a full-size chart, $100 on a micro chart."""
    first = stop_ladder(root)[0]
    return next(rung for rung in target_ladder(root) if rung > first + 1e-9)


def dollar_list(amounts) -> str:
    shown = [f"${amount:,.0f}" for amount in amounts]
    return ", ".join(shown[:-1]) + f", and {shown[-1]}" if len(shown) > 1 else shown[0]


def _reach_text(root: str | None = None) -> str:
    reach = target_cap(root)
    if reach is None:
        return " no further than an average session moves"
    return f" up to ${reach:,.0f}, how far an average session moves on this chart"


def ladder_text(root: str | None = None) -> str:
    """The opening stop and take profit, and the stops the search measures, for this contract."""
    stops = stop_ladder(root)
    if not is_micro(root):
        return (
            f"On the full-size chart every dollar stop starts at ${stops[0]:,.0f}, whatever the script wrote, "
            "and the take profit at the script's own value, raised when it is not larger than the stop. "
            f"The stop is measured at {dollar_list(stops)}, then the take profit rises{_reach_text(root)}."
        )
    return (
        f"The stop starts at ${stops[0]:,.0f} and the take profit at ${opening_target(root):,.0f}. "
        f"The stop rises through {dollar_list(stops)}, then the take profit rises{_reach_text(root)}."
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
    """The stop and the take profit that share a unit, dollars with dollars or points with points."""
    for stops, targets in (
        (_STOP_PCT, _TARGET_PCT),
        (_STOP_DOLLARS, _TARGET_DOLLARS),
        (_STOP_POINTS, _TARGET_POINTS),
    ):
        stop = next((name for name in stops if _number(params.get(name))), None)
        target = next((name for name in targets if _number(params.get(name))), None)
        if stop and target:
            return stop, target
    return None


def prepare_research(params: dict) -> dict:
    """The settings a research run starts from: no daily cap, and the take profit at the ratio floor."""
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
    return hold_reward(updated)


def hold_reward(params: dict | None) -> dict | None:
    """Raise the take profit until it is larger than the stop, and keep the stop inside risk_style's cap ($5,000 on the full-size chart)."""
    if not params:
        return params
    updated = cap_lookbacks(_cap_dollars(dict(params)))
    pair = reward_pair(updated)
    if pair is None:
        return updated
    stop_name, target_name = pair
    stop = float(updated[stop_name])
    target = float(updated[target_name])
    if stop <= 0 or target > stop:
        return updated
    step = exit_step(target_name)
    if step is None:
        step = 1.0 if isinstance(updated[target_name], int) and not isinstance(updated[target_name], bool) else 0.01
    nxt = next_rung(target_name, stop)
    if nxt is None:
        nxt = stop + step
    updated[target_name] = _typed(updated[target_name], nxt)
    return updated


def _exit_kind(name: str) -> str | None:
    """Stop or take profit. A trail or a point distance is neither."""
    compact = (name or "").lower().replace("_", "")
    if "trail" in compact or "point" in compact or compact.endswith("pts") or "mode" in compact:
        return None
    if "takeprofit" in compact or "target" in compact or compact.startswith("tp"):
        return "target"
    # "sl" only as its own end. "loss" plus "limit" also contains those two letters.
    if "stop" in compact or compact.startswith("sl") or compact.endswith("sl"):
        return "stop"
    return None


def exit_ladder(name: str, account_size: float = 50_000.0) -> list[float]:
    """The dollars this input is measured on. A percent input is those dollars divided by the account."""
    kind = _exit_kind(name)
    if kind is None:
        return []
    dollars = target_ladder() if kind == "target" else stop_ladder()
    compact = (name or "").lower().replace("_", "")
    if compact.endswith("pct") or "percent" in compact:
        account = float(account_size) if account_size else 50_000.0
        if account <= 0:
            return []
        return [round(amount / account * 100.0, 4) for amount in dollars]
    return list(dollars)


def next_rung(name: str, current, account_size: float = 50_000.0):
    """The next ladder value above current. None when current is already at the top."""
    try:
        value = float(current)
    except (TypeError, ValueError):
        return None
    for rung in exit_ladder(name, account_size):
        if value + 1e-9 < rung:
            return rung
    return None


def stop_checkpoints(name: str, account_size: float = 50_000.0) -> list[float]:
    """Dollar stops the search measures: $500, $750, $1,000, $1,500, $2,000, $3,000, $4,000, and $5,000 on a full-size chart, or $50, $100, and $150 on a micro chart."""
    if _exit_kind(name) != "stop":
        return []
    return exit_ladder(name, account_size)


def opening_stop_value(name: str, value, account_size: float = 50_000.0):
    """A full-size chart starts at a $500 stop and the script's own take profit. A percent stop starts at 1 percent.

    Every dollar stop opens at the first rung, whether the script wrote less or more (owner, 2026-11-12):
    the $250 many scripts carry is the desk's old template, and the trades are counted on the micro, where
    $500 is $50. A percent stop opens at the same dollars as a percent of the account. A stop under
    $50, or one whose name does not say dollars (stop_loss, a multiple), is never raised, because it may
    not be dollars. Any stop above the first rung is lowered to it.
    On a micro chart every stop above $50 starts at $50, and every take profit above $100 starts at $100.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    compact = (name or "").lower().replace("_", "")
    if "trail" in compact:
        return value
    target = "takeprofit" in compact or "target" in compact or compact.startswith("tp")
    percent = compact.endswith("pct") or "percent" in compact
    number = float(value)
    if is_micro() and _exit_kind(name) is not None:
        first = exit_ladder(name, account_size)
        if target:
            stop_first = stop_checkpoints("stop_pct" if percent else "stop_dollars", account_size)
            first = [rung for rung in first if not stop_first or rung > stop_first[0] + 1e-9]
        if not first or number <= first[0] + 1e-9:
            return value
        nxt = first[0]
    elif not target and stop_checkpoints(name, account_size):
        nxt = stop_checkpoints(name, account_size)[0]
        known = (name or "").lower()
        # Lowered from any stop above the rung. Raised only when the name says it is dollars (stop_dollars,
        # sl_dollars) or the account percent: a stop_loss of 40 may be points.
        raised = (number > 0 and known in _STOP_PCT) if percent else (number >= EXIT_MINVAL and known in _STOP_DOLLARS and "dollar" in known)
        if abs(number - nxt) <= 1e-9 or (number < nxt and not raised):
            return value
    else:
        return value
    if isinstance(value, int) and not isinstance(value, bool) and nxt >= 1:
        return int(round(nxt))
    return nxt


def exit_step(name: str, account_size: float = 50_000.0) -> float | None:
    """One $50 step for a stop or take profit. A percent input steps by $50 of the account."""
    compact = (name or "").lower().replace("_", "")
    if "trail" in compact:
        return None
    if not any(token in compact for token in ("stop", "takeprofit", "target")) and not compact.startswith("tp") and not compact.startswith("sl"):
        return None
    if "point" in compact or compact.endswith("pts"):
        return None
    if compact.endswith("pct") or "percent" in compact:
        account = float(account_size) if account_size else 50_000.0
        if account <= 0:
            return None
        return round(_scaled(EXIT_DOLLAR_STEP) / account * 100.0, 4)
    return _scaled(EXIT_DOLLAR_STEP)


def _scaled(dollars: float) -> float:
    """Full-size dollars, or a tenth of them while the search runs on a micro chart."""
    return round(dollars * MICRO_SCALE, 4) if is_micro() else dollars


def exit_cap(name: str) -> float | None:
    """The largest stop or take profit the search may try."""
    from futuresfund.risk_style import TP_CAP, TP_PCT_CAP, stop_cap, stop_pct_cap

    STOP_CAP, STOP_PCT_CAP = stop_cap(), stop_pct_cap()
    compact = (name or "").lower().replace("_", "")
    if exit_step(name) is None:
        return None
    percent = compact.endswith("pct") or "percent" in compact
    target = "takeprofit" in compact or "target" in compact or compact.startswith("tp")
    if percent:
        return TP_PCT_CAP if target else _scaled(STOP_PCT_CAP)
    if target:
        reach = target_cap()
        return min(TP_CAP, reach) if reach is not None else TP_CAP
    return _scaled(STOP_CAP)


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
    """A percent stop stays at or under 10 percent of the account. A dollar stop stays at or under $5,000.

    Both are risk_style's caps, in dollars on the full-size chart. A dollar take profit stays at or under
    how far an average session moves on the chart (target_cap), so the trade can finish inside the session.
    """
    from futuresfund.risk_style import TP_CAP, TP_PCT_CAP, stop_cap, stop_pct_cap

    STOP_CAP, STOP_PCT_CAP = _scaled(stop_cap()), _scaled(stop_pct_cap())
    updated = dict(params)
    for name in _STOP_PCT:
        value = updated.get(name)
        if _number(value) and float(value) > STOP_PCT_CAP:
            updated[name] = _typed(value, STOP_PCT_CAP)
    for name in _TARGET_PCT:
        value = updated.get(name)
        if _number(value) and float(value) > TP_PCT_CAP:
            updated[name] = _typed(value, TP_PCT_CAP)
    for name in _STOP_DOLLARS:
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
    """The setting the researcher meant to move. A take profit that only keeps the ratio follows the stop."""
    keys = sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name))
    pair = reward_pair(after)
    if pair and set(keys) == set(pair):
        stop_name, target_name = pair
        try:
            new_stop = float(after[stop_name])
            new_target = float(after[target_name])
            old_target = float(before.get(target_name))
        except (TypeError, ValueError):
            return keys
        if new_target > new_stop and old_target <= new_stop:
            return [stop_name]
    return keys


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
        # A take profit up to twice the largest stop is never the problem, though on YM ($5 a point) it is many points.
        from futuresfund.risk_style import STOP_CAP

        if points > SESSION_POINTS and default > max(RISK_DEFAULTS["tp_dollars"], 2 * STOP_CAP, TARGET_LADDER[-1]):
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
    import re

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

"""The research objective: stay inside the account's limits on micros, then profit / drawdown.

Every desk that ranks a backtest reads this module, so the researchers, the library, headquarters,
the meetings, and the creation team all pull in the same direction.

A script runs on the full-size chart and its trades are counted on the micro (micro_account). A result
holds one-micro dollars, and its size is solved: the most micros that keep the risk on one trade at or
under risk_cap and the drawdown at or under max_fall, never more than max_micros (owner, 2026-11-12).
A script passes when it clears the acceptance rules at that size (acceptance_misses): the profit asked
for its window, the risk on one trade, the drawdown, the profit factor, enough trades, and on a year no
more than 45 percent of its weeks losing money. The numbers are saved on the strategy library page.
The one-shot rules (owner, 2026-12-18; shape_misses) hold a run to a target at least a bracket times its
stop, a stop at or under a ceiling, an average win at least a realised ratio times the average loss, and
the shape of its trades: at most two windows a day, a few entries a window and a day, and no repeat of a trade that won.
The proving stages use the same rules with the profit and the trade count pro-rated to their sessions
(stage_bars): a 7-day test is 5 of the 260 sessions in a year.
The search steers by one number, profit divided by drawdown (micro_account.ratio_of), and research_rank
orders results by it. Two or three trades is not a strategy that can be tried in the market, so it does
not count however large the number. A result that never trades has no drawdown and no place in the
ranking. The headquarters order (tier, rank) is kept for the headquarters leaders and the cards, and
the helpers of the rules acceptance no longer uses stay in place for their other callers.
"""

from __future__ import annotations

import math
import re
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from futuresfund import micro_account

BAND_SHARE = 0.05         # a drawdown band is this share of the headquarters drawdown ($125 at $2,500)
PACE_WEEK_MIN = 4         # not read by acceptance, the search order, or the stamp; kept for older readers
LIBRARY_PACE_WEEK = 3     # read only by library_pace, which no filing gate calls; filing follows acceptance_misses
PACE_WEEK_MAX = 7         # not read by acceptance, the search order, or the stamp; kept for older readers
TRADES_YEAR_MIN = 130     # the low end of the headquarters pace band (paced, tradable); research_rank does not read it
TRADES_YEAR_MAX = 600     # the high end of the old headquarters pace band; neither acceptance nor the trade cut reads it
PACE_SLACK = 0            # under 4 a week does not count; 2 or 3 trades total is not a strategy
PACE_MIN = 4 / 5          # the same band, in trades a trading day, for older comparisons
PACE_MAX = 7 / 5
MIN_TRADES = 4            # two or three trades cannot be tried in the market
YEAR_DRAWDOWN_CAP = 750.0  # the size of one step on the research scale, on a $50,000 account
FIRM_PROFIT = 50_000.0    # the profit the portfolio manager files and emails
FIRM_DRAWDOWN = 22_000.0  # the drawdown beside that profit
FIRM_BUFFER = 10_000.0    # profit may be this much lower and still count
PROFIT_DRAWDOWN_SHARE = 0.30  # past the profit target, the drawdown limit grows by this share of each dollar above it
RATIO_FLOOR = 1 / PROFIT_DRAWDOWN_SHARE  # the same rule as profit over drawdown
YEAR_DRAWDOWN_MULTIPLE = 3.0  # read by profit_covers_drawdown only; acceptance holds the drawdown to max_fall at the solved size

# The one-shot shape (owner, 2026-12-18; widened 2026-12-23 so the owner's NQV5 script passes): the most trading
# windows a day, entries in a window and entries a trading day. Constants, not boxes: the use_shape box turns them on
# and off together. The engine measures a run's shape from its trades (trade_shape.shape_of) and stores it as row["shape"].
WINDOWS_MAX = 2
PER_WINDOW_MAX = 3
PER_DAY_MAX = 4
# The numbers the one-shot boxes fall back to when the saved limits do not carry them (book.ACCEPTANCE_DEFAULTS holds
# the desk's): the target at least this many times the stop, the largest stop on one full-size contract (a tenth on a
# micro chart), and the average win at least this many times the average loss.
BRACKET_MIN = 2.0
STOP_CEILING = 1000.0
REALISED_MIN = 1.7
# The share of the window's sessions with at least one entry (owner, 2026-12-18: 'there needs to be trades made daily or
# close to it ... at least 2 out of 5 days a week on average'), as a percent.
ACTIVE_DAYS_MIN = 40.0
MICRO_STOP_SHARE = 0.1    # a micro chart's stop ceiling is a tenth of the full-size one

TIER_NONE = 0             # error, no trades, or nothing measured
TIER_LOSING = 1           # lost money, crossed the trailing drawdown, or drew down past the limit
TIER_OFF_PACE = 2         # made money but traded outside the weekly pace
TIER_SHORT = 3            # made money at pace but did not reach the profit target
TIER_COUNTS = 4           # hit the target inside the drawdown at pace: acceptable

ET = ZoneInfo("America/New_York")
_SESSION_SHIFT = timedelta(hours=6)   # a futures day opens at 6pm New York, so 6pm bars belong to the next date

_cache: dict = {"key": None, "value": None}
_days: dict = {}
_days_lock = threading.Lock()


def _account_size() -> float:
    try:
        from futuresfund.learn import ACCOUNT_SIZE

        return float(ACCOUNT_SIZE)
    except Exception:
        return 50000.0


def limits() -> dict:
    """The headquarters account rules: size, profit target, and the trailing drawdown. Read again when the book changes."""
    from futuresfund.prop_rules import active_limits

    size = _account_size()
    try:
        from futuresfund.book import BOOK_PATH

        stamp = (str(BOOK_PATH), BOOK_PATH.stat().st_mtime_ns if BOOK_PATH.is_file() else 0)
    except Exception:
        stamp = ("", 0)
    key = (size, stamp)
    if _cache["key"] != key or _cache["value"] is None:
        _cache["value"] = active_limits(size)
        _cache["key"] = key
    return dict(_cache["value"])


def profit_target() -> float:
    return float(limits()["profit_target"])


def drawdown_limit() -> float:
    return float(limits()["max_drawdown"])


def band_width() -> float:
    return max(round(drawdown_limit() * BAND_SHARE, 2), 1.0)


def numbers(row: dict | None) -> tuple[float, float, int] | None:
    """Profit, drawdown, and trades as numbers, or None when the result cannot be read."""
    if not isinstance(row, dict) or not row:
        return None
    if row.get("error") or row.get("fatal") or row.get("blocked"):
        return None
    try:
        profit = float(row.get("net_profit"))
        drawdown = float(row.get("max_drawdown") or 0.0)
        trades = int(row.get("trades") or 0)
    except (TypeError, ValueError):
        return None
    return profit, drawdown, trades


def band(drawdown: float) -> int:
    """The drawdown band a result sits in. Band 0 is the smallest drawdown."""
    return int(max(float(drawdown), 0.0) // band_width())


RESEARCH_SESSIONS = 260      # one year: 52 weeks of five futures sessions. The file on disk is still the five-year download.
WEEKS_PER_YEAR = 52
# A script proves itself on the last 7, 30, 90, and 180 days before the one-year search. Each stage is
# (calendar days, futures sessions). A stage passes on the acceptance boxes pro-rated to its sessions.
# The six-month stage (owner, 2026-12-21: "none are making it past the 90 day check, add 6 month check for the
# researchers to have a checkpoint to make adjustments") sits between the 90-day stage and the year, so the
# settings that passed a quarter are adjusted on half a year before the year search.
PROVING_STAGES = ((7, 5), (30, 21), (90, 64), (180, 130))
STAGE_SESSIONS = {**{days: sessions for days, sessions in PROVING_STAGES}, 365: RESEARCH_SESSIONS}
# An optional floor of trades a week on top of the library trade count. 0 is off, and then the
# fewest trades come from the library count only, pro-rated to the window.
STAGE_TRADES_PER_WEEK = 0


def stage_passed(row: dict | None, days: int, account_size: float = 50_000.0) -> bool:
    """A short-window run moves to the next stage when it is profitable and clears the saved boxes pro-rated to it.

    stage_bars(days) holds the numbers: the profit box and the library trade count times the stage's
    share of a 260-session year (5, 21, and 64 sessions). The risk on one trade, the drawdown, and the
    profit factor are the same as for the year, and the dollars are at the solved size.
    """
    return not acceptance_misses(row, days=days)


def stage_sessions(days: int | None) -> float:
    """Futures sessions in a window of this many calendar days. None is the one-year search, 260 sessions.

    The stages are 5, 21, 64, and 130 sessions. Another day count is its trading days, five in every seven.
    """
    if days is None:
        return float(RESEARCH_SESSIONS)
    try:
        count = int(days)
    except (TypeError, ValueError):
        return float(RESEARCH_SESSIONS)
    if count in STAGE_SESSIONS:
        return float(STAGE_SESSIONS[count])
    return max(1, count) * 5 / 7


def stage_share(days: int | None) -> float:
    """The share of a 260-session year a window covers: 5/260 for 7 days, 21/260, 64/260, and 1 for the year."""
    if days is None:
        return 1.0
    return stage_sessions(days) / RESEARCH_SESSIONS


def _window_days(days: int | None) -> int | None:
    """A stage's day count, or None for the year. 365 days or more is the year search, judged as the year."""
    try:
        return None if not days or int(days) >= 365 else int(days)
    except (TypeError, ValueError):
        return None


def stage_name(days: int | None) -> str:
    """The window in words: "7-day test", or "year" for the one-year search."""
    if days is None or int(days) >= 365:
        return "year"
    return f"{int(days)}-day test"


def _window_words(days: int | None) -> str:
    if days is None or int(days) >= 365:
        return "a year"
    return f"{int(days)} days"


def stage_bars(days: int | None = None, limits: dict | None = None) -> dict:
    """What a run of this length must show. The one source for the checks, the posts, and the library page.

    The numbers come from the boxes saved on the strategy library page (book.strategy_acceptance), pro-rated
    to the window's share of a 260-session year:
    profit is the profit box times the share; the fewest trades are the library trade count times the share,
    rounded up. The drawdown limit (max_fall) is not scaled: a short window's drawdown can never be larger
    than the drawdown of the year that holds it. The risk on one trade (risk_cap) and the profit factor are
    not scaled either. Every dollar is at the solved size, never more than max_micros. goal_ratio is the
    profit / drawdown a year needs for four scripts to pass the evaluation in a month; it is shown and
    passes or fails nothing. STAGE_TRADES_PER_WEEK, when it is above 0, is an extra floor of that many
    trades for every five sessions. The one-shot boxes (owner, 2026-12-18: use_bracket and bracket, use_stop_cap
    and stop_cap, use_realised and realised, use_shape) pass through unchanged on every window, with the shape
    caps (windows_max, per_window_max, per_day_max) beside them.
    The keys of the rules that are no longer checked stay for older readers and decide nothing: max_trades
    is None, the old drawdown numbers hold the flat limit (drawdown_start is max_fall and it never grows),
    trade_loss is risk_cap, and use_win_rate, under_drawdown, and growth are False.
    """
    if limits is None:
        from futuresfund.book import strategy_acceptance

        limits = strategy_acceptance()
    sessions = stage_sessions(days)
    share = sessions / RESEARCH_SESSIONS
    year = _window_days(days) is None
    try:
        min_profit = max(0.0, float(limits.get("min_profit") or 0.0))
    except (TypeError, ValueError):
        min_profit = 0.0
    try:
        library_count = max(0, int(limits.get("min_trades") or 0))
    except (TypeError, ValueError):
        library_count = 0
    use_profit = bool(limits.get("use_profit"))
    use_trades = bool(limits.get("use_trades"))
    try:
        floor_week = max(0.0, float(STAGE_TRADES_PER_WEEK or 0))
    except (TypeError, ValueError):
        floor_week = 0.0
    library_trades = math.ceil(library_count * share - 1e-9) if use_trades else 0
    # Two or three trades is not a strategy: the year needs at least MIN_TRADES whatever the boxes say,
    # and a shorter window that share of it.
    least = math.ceil(MIN_TRADES * share - 1e-9)
    floor_trades = math.ceil(floor_week * sessions / 5 - 1e-9) if floor_week > 0 else 0
    fewest = max(library_trades, least, floor_trades)
    use_drawdown = bool(limits.get("use_drawdown", True))
    sizing = micro_account.settings(limits)
    try:
        factor = float(limits.get("profit_factor"))
    except (TypeError, ValueError):
        factor = PROFIT_FACTOR_MIN
    try:
        rate = float(limits.get("win_rate"))
    except (TypeError, ValueError):
        rate = WIN_RATE_GOAL
    # The one-shot boxes pass through unchanged (owner, 2026-12-18): a bracket, a stop ceiling and a realised ratio are
    # the same on every window, and the shape caps are constants.
    bracket = _box_number(limits, "bracket", BRACKET_MIN)
    stop_cap = _box_number(limits, "stop_cap", STOP_CEILING)
    realised = _box_number(limits, "realised", REALISED_MIN)
    active_days = _box_number(limits, "active_days", ACTIVE_DAYS_MIN)
    return {
        "days": 365 if days is None else int(days),
        "name": stage_name(days),
        "year": year,
        "sessions": sessions,
        "share": round(share, 6),
        "use_profit": use_profit,
        "profit": round(min_profit * share, 2) if use_profit else 0.0,
        "year_profit": min_profit,
        "monthly_profit": round(min_profit / 12.0, 2),
        "weekly_profit": round(min_profit / WEEKS_PER_YEAR, 4),
        "use_trades": use_trades,
        "min_trades": fewest,
        "library_trades": library_trades,
        "year_trades": library_count,
        "weekly_trades": round(library_count / WEEKS_PER_YEAR, 4),
        "floor_week": floor_week,
        "floor_trades": floor_trades,
        "least_trades": least,
        "max_trades": None,
        "trades_year_max": TRADES_YEAR_MAX,
        "use_drawdown": use_drawdown,
        "risk_cap": sizing["risk_cap"],
        "max_fall": sizing["max_fall"],
        "max_micros": sizing["max_micros"],
        "micro_commission": sizing["micro_commission"],
        "goal_ratio": micro_account.goal_ratio(sizing),
        "weeks_down_max": round(100.0 - WEEKLY_UP_MIN, 1),
        "drawdown_start": sizing["max_fall"],
        "drawdown_target": 0.0,
        "drawdown_share": 0.0,
        "trade_loss": sizing["risk_cap"],
        "use_factor": bool(limits.get("use_factor")),
        "profit_factor": factor,
        "use_win_rate": bool(limits.get("use_win_rate")),
        "win_rate": rate,
        "use_bracket": bool(limits.get("use_bracket")),
        "bracket": bracket,
        "use_stop_cap": bool(limits.get("use_stop_cap")),
        "stop_cap": stop_cap,
        "use_realised": bool(limits.get("use_realised")),
        "realised": realised,
        "use_shape": bool(limits.get("use_shape")),
        "use_active_days": bool(limits.get("use_active_days")),
        "active_days": active_days,
        "windows_max": WINDOWS_MAX,
        "per_window_max": PER_WINDOW_MAX,
        "per_day_max": PER_DAY_MAX,
        "under_drawdown": False,
        "growth": False,
    }


def _box_number(limits: dict, key: str, fallback: float) -> float:
    """A box's number from the saved limits, or the code's fallback when it is missing or not a number."""
    try:
        value = limits.get(key)
        return float(value) if value is not None and not isinstance(value, bool) else float(fallback)
    except (TypeError, ValueError):
        return float(fallback)


def weekly_trade_floor(limits: dict | None = None) -> float:
    """The fewest trades a week the year asks for: the library count over 52 weeks, or the optional floor when higher."""
    bars = stage_bars(None, limits)
    return round(max(bars["min_trades"] / WEEKS_PER_YEAR, bars["floor_week"]), 4)


def _plain_count(value: float) -> str:
    """A count to one decimal, without a trailing .0: 1.2, 3."""
    shown = f"{float(value):.1f}"
    return shown[:-2] if shown.endswith(".0") else shown


def stage_bars_text(days: int | None = None, limits: dict | None = None) -> str:
    """The bars of one window as one plain sentence, for the posts and the researcher's questions."""
    if limits is None:
        from futuresfund.book import strategy_acceptance

        limits = strategy_acceptance()
    bars = stage_bars(days, limits)
    where = "The year" if bars["year"] else f"The {bars['name']}"
    parts = []
    if bars["use_profit"]:
        micro = _micro_year(limits) * bars["share"]
        parts.append(f"more than ${bars['profit']:,.0f} profit on a full-size chart (${micro:,.0f} on a micro chart)")
    else:
        parts.append("a profit above $0")
    parts.append(f"at least {bars['min_trades']} trade{'' if bars['min_trades'] == 1 else 's'}")
    if bars["use_factor"]:
        parts.append(f"a profit factor above {bars['profit_factor']:g}")
    if bars["use_win_rate"]:
        parts.append(f"at least {bars['win_rate']:g} percent of the trades winning")
    parts.extend(_shape_bar_words(bars))
    text = f"{where} needs " + _joined(parts) + ", and a biggest loss no bigger than its biggest win."
    if bars["year"]:
        text += " " + weekly_rule_text().strip()
    return text


def _shape_bar_words(bars: dict) -> list[str]:
    """The one-shot boxes that are on, each as a clause for stage_bars_text and acceptance_line (owner, 2026-12-18)."""
    parts = []
    if bars.get("use_bracket"):
        parts.append(f"a target at least {bars['bracket']:g} times the stop")
    if bars.get("use_stop_cap"):
        parts.append(
            f"a stop at or under ${bars['stop_cap']:,.0f} on one full-size contract "
            f"(${bars['stop_cap'] * MICRO_STOP_SHARE:,.0f} on a micro chart)"
        )
    if bars.get("use_realised"):
        parts.append(f"an average win at least {bars['realised']:g} times the average loss")
    if bars.get("use_active_days"):
        parts.append(f"trades on at least {bars['active_days']:g} percent of the trading days (2 of 5 days is 40)")
    if bars.get("use_shape"):
        parts.append(
            f"at most {WINDOWS_MAX} trading windows a day, {PER_WINDOW_MAX} entries in a window, "
            f"{PER_DAY_MAX} a day, and never the same kind of trade again in a window after it won"
        )
    return parts


def _micro_year(limits: dict | None) -> float:
    try:
        return max(0.0, float((limits or {}).get("min_profit_micro") or 0.0))
    except (TypeError, ValueError):
        return 0.0


def _session_day(epoch: int):
    when = datetime.fromtimestamp(epoch, timezone.utc).astimezone(ET)
    return (when + _SESSION_SHIFT).date()


def session_days(epochs) -> int:
    """How many futures trading days these bar times cover. A day runs from 6pm New York to 5pm the next afternoon."""
    found = set()
    for epoch in epochs:
        try:
            found.add(_session_day(int(epoch)))
        except (TypeError, ValueError, OverflowError, OSError):
            continue
    return len(found)


def window_start(epochs, sessions: int | None = None) -> int | None:
    """First bar of the research window. The default keeps the last year of futures sessions.

    Pass a session count to keep only the last that many futures days. A chart shorter than that is kept whole.
    """
    if sessions is None:
        sessions = RESEARCH_SESSIONS
    first_of_day: dict = {}
    for epoch in epochs:
        try:
            stamp = int(epoch)
            day = _session_day(stamp)
        except (TypeError, ValueError, OverflowError, OSError):
            continue
        current = first_of_day.get(day)
        if current is None or stamp < current:
            first_of_day[day] = stamp
    if not first_of_day:
        return None
    days = sorted(first_of_day)
    if sessions is None or len(days) <= sessions:
        return first_of_day[days[0]]
    return first_of_day[days[-sessions]]


def research_days(root: str, timeframe: str) -> int | None:
    """Trading days in the research window of one chart, from the bars on disk. None when there are none."""
    key = (str(root or "ES").upper(), str(timeframe or ""))
    with _days_lock:
        if key in _days:
            return _days[key]
    try:
        from futuresfund.research_bars import research_series

        bars = research_series(key[0], key[1], until_hole=True)
        start_epoch = window_start(int(bar["t"]) for bar in bars)
        counted = bars if start_epoch is None else [bar for bar in bars if int(bar["t"]) >= start_epoch]
        count = session_days(int(bar["t"]) for bar in counted) or None
    except Exception:
        count = None
    with _days_lock:
        _days[key] = count
    return count


def forget_days() -> None:
    """Drop the cached day counts, so the next question reads the charts again."""
    with _days_lock:
        _days.clear()


_CHART_ROOT = {"MGC": "GC", "MES": "ES", "MNQ": "NQ", "QO": "GC"}   # the research chart that stands for a contract


def _root_of(row: dict) -> str:
    instrument = str(row.get("instrument") or "").strip()
    contract = str(row.get("contract") or "").strip()
    if instrument:
        root = instrument.upper()
    elif contract:
        try:
            from futuresfund.contracts import root_of

            root = root_of(contract)
        except Exception:
            root = contract.upper().replace("1!", "")
    else:
        root = "ES"
    return _CHART_ROOT.get(root, root)


def days_for(row: dict | None) -> float | None:
    """Trading days the result was tested over. Measured results carry it; older notes take it from the research chart."""
    if not isinstance(row, dict):
        return None
    try:
        days = float(row.get("days")) if row.get("days") is not None else None
    except (TypeError, ValueError):
        days = None
    if days is not None and days > 0:
        return days
    timeframe = str(row.get("timeframe") or "")
    if not timeframe:
        return None
    count = research_days(_root_of(row), timeframe)
    return float(count) if count else None


def pace(row: dict | None) -> float | None:
    """Trades a trading day, or None when the days are unknown."""
    found = numbers(row)
    days = days_for(row)
    if found is None or not days:
        return None
    return round(found[2] / days, 2)


def trades_per_week(row: dict | None) -> float | None:
    """Trades a week. A futures week is five trading sessions."""
    rate = pace(row)
    if rate is None:
        return None
    return round(rate * 5, 2)


def trades_per_year(row: dict | None) -> float | None:
    """Trades on a 260-session year. None when the span is unknown."""
    found = numbers(row)
    days = days_for(row)
    if found is None or not days:
        return None
    return round(found[2] / days * RESEARCH_SESSIONS, 2)


def in_trade_band(yearly: float) -> bool:
    return TRADES_YEAR_MIN - 1e-9 <= yearly <= TRADES_YEAR_MAX + 1e-9


def paced(row: dict | None) -> bool | None:
    """130 to 600 trades on a 260-session year.

    Fewer than 130 is too quiet. More than 600 is too many trades. None when the
    span is unknown, which no desk holds against a result.
    """
    yearly = trades_per_year(row)
    if yearly is None:
        return None
    return in_trade_band(yearly)


def tradable(row: dict | None) -> bool:
    """A profit the desk can try: at least four trades, and 130 to 600 trades a year.

    Two or three trades is not a strategy. More than 600 trades a year is too many.
    Unknown days do not count as that pace.
    """
    found = numbers(row)
    if found is None or found[2] < MIN_TRADES:
        return False
    return paced(row) is True


def pace_gap(row: dict | None) -> float:
    """How far the yearly trade count sits outside 130 to 600. Zero inside the band, or when unknown."""
    yearly = trades_per_year(row)
    if yearly is None or in_trade_band(yearly):
        return 0.0
    if yearly < TRADES_YEAR_MIN:
        return round(TRADES_YEAR_MIN - yearly, 2)
    return round(yearly - TRADES_YEAR_MAX, 2)


def hit_target(row: dict | None) -> bool:
    """The profit target set on headquarters was reached, or the engine stopped the test there."""
    found = numbers(row)
    if found is None:
        return False
    if "Profit target" in str(row.get("stop_reason") or ""):
        return found[2] >= 1
    return found[0] >= profit_target()


def research_drawdown_cap(account_size: float) -> float:
    """One step on the research scale, $750 on a $50,000 account. The limit itself is year_allowance."""
    size = max(float(account_size), 0.0)
    return round(YEAR_DRAWDOWN_CAP * size / 50_000.0, 2)


def year_allowance(profit: float, account_size: float) -> float:
    """The drawdown allowed once the profit has reached this high. See drawdown_allowance."""
    return drawdown_allowance(profit, account_size)


def profit_grows(spans: dict | None) -> bool:
    """The profit on the last 7 days is above zero, and each longer window of 30, 90, and 365 days made more than the one before.

    A result without its windows passes this rule.
    """
    if not isinstance(spans, dict) or not spans:
        return True
    previous = 0.0
    for days in CONSISTENCY_DAYS:
        window = spans.get(str(days))
        if not isinstance(window, dict):
            return True
        try:
            profit = float(window.get("net_profit"))
        except (TypeError, ValueError):
            return True
        if profit <= previous:
            return False
        previous = profit
    return True


def firm_ratio(row: dict | None) -> bool:
    """Near $50,000 profit and $22,000 drawdown.

    Profit may be $10,000 lower, so $40,000 still counts, and any higher profit counts.
    At $40,000 the drawdown may be $22,000. Above that, the drawdown may grow only in the
    same proportion, so more profit does not excuse a worse ratio.
    """
    found = numbers(row)
    if found is None:
        return False
    profit, drawdown, _trades = found
    floor = FIRM_PROFIT - FIRM_BUFFER
    if profit + 0.01 < floor or drawdown < 0:
        return False
    allowed = FIRM_DRAWDOWN * profit / floor
    return drawdown <= allowed + 0.01


def goal_distance(row: dict | None, account_size: float, limits: dict | None = None) -> float | None:
    """Higher is closer to the goal. None when the result did not trade.

    The number is the ratio the search steers by: profit divided by drawdown (micro_account.ratio_of),
    read from the row as it is judged today (micro_account.view). The size cancels out of it, so
    account_size is not used. limits lets a caller that has the saved numbers pass them in.
    """
    found = numbers(row)
    if found is None or found[2] < 1:
        return None
    # The profit (owner, 2026-11-12: make profitable strategies), in the dollars of the chart the run is on,
    # less drawdown_times drawdowns (owner, 2026-11-13: profit coupled with a low drawdown).
    if limits is None:
        try:
            from futuresfund.book import strategy_acceptance

            limits = strategy_acceptance()
        except Exception:
            limits = {}
    seen = micro_account.view(row, micro_account.settings(limits))
    if seen.get("net_profit") is None:
        return None
    return weighed(profit_score(seen, drawdown_times(limits)), row, limits)


def drawdown_goal(profit: float, account_size: float) -> float:
    """The drawdown the search aims under: the larger of $750 on a $50,000 account or 30 percent of the profit.

    This keeps the drawdown low before the limit starts. It guides the search and passes or fails nothing.
    """
    return max(research_drawdown_cap(account_size), PROFIT_DRAWDOWN_SHARE * max(float(profit), 0.0))


def scale_move(previous: dict | None, row: dict | None, account_size: float) -> str:
    """closer, farther, or flat. Flat is no helpful change toward the goal.

    The goal is a higher profit / drawdown (goal_distance): a higher ratio is closer, a lower one is
    farther. A run that stopped entering is farther. A change that puts the risk on one trade past
    risk_cap at one micro is farther, and a change that brings it back inside is closer.
    """
    before_numbers, after_numbers = numbers(previous), numbers(row)
    if before_numbers and after_numbers and before_numbers[2] >= 1 and after_numbers[2] < 1:
        # A run that stopped entering has no drawdown, but it is no closer to the goal.
        return "farther"
    # The saved numbers are read once for both results.
    chosen = micro_account.settings()
    before_ok, after_ok = trade_loss_ok(previous, limits=chosen), trade_loss_ok(row, limits=chosen)
    if before_ok and not after_ok:
        return "farther"
    if not before_ok and after_ok:
        return "closer"
    before = goal_distance(previous, account_size, chosen)
    after = goal_distance(row, account_size, chosen)
    if before is None and after is None:
        return "flat"
    if before is None:
        return "closer"
    if after is None:
        return "farther"
    # Dollars: a change of under a dollar is no move.
    if after > before + 0.5:
        return "closer"
    if after < before - 0.5:
        return "farther"
    return "flat"


FACTOR_GOAL = 3.0
WIN_RATE_GOAL = 60.0
PROFIT_FACTOR_MIN = 1.1
DRAWDOWN_STARTS_PCT = 5.0   # the drawdown limit starts when the profit reaches the allowed drawdown, $2,500 on a $50,000 account
TRADE_LOSS_PCT = 1.5        # one trade, as a share of the account (1.5% of $50,000 is $750)
MAX_TRADE_LOSS = 750.0      # the same single-trade limit on a $50,000 account
TRADE_SAVE_MAX = 900        # a run with more trades than this is never filed; the search cuts trades (learn trade cut)
CONSISTENCY_DAYS = (7, 30, 90, 365)
ACCOUNT_LOSS_CAP = 750.0  # 1.5% of a $50,000 account
ACCOUNT_PROFIT_LOCK = 3_000.0


def scale_win_rate() -> float:
    """The win rate at the goal end of the scale. It is the win rate on the strategy library page."""
    try:
        from futuresfund.book import strategy_acceptance

        rate = float(strategy_acceptance().get("win_rate"))
    except (TypeError, ValueError, OSError):
        return WIN_RATE_GOAL
    if rate <= 0 or rate > 100:
        return WIN_RATE_GOAL
    return rate


def scale_goal() -> str:
    """The checked acceptance number the scale moves toward.

    Drawdown is handled before this. The trade count is the scale when its box is on
    and the saved goal's box is off. An empty string means no number box is on.
    """
    try:
        from futuresfund.book import acceptance_goal

        goal = acceptance_goal()
    except (TypeError, ValueError, OSError):
        return "min_trades"
    if goal in {"win_rate", "profit_factor", "min_profit", "min_trades"}:
        return goal
    return ""


def scale_min_profit() -> float:
    """The profit at the goal end of the scale when profit is the chosen goal."""
    try:
        from futuresfund.book import strategy_acceptance

        profit = float(strategy_acceptance().get("min_profit"))
    except (TypeError, ValueError, OSError):
        return 20_000.0
    if profit < 0:
        return 20_000.0
    return profit


def scale_min_trades() -> int:
    """The trade count at the goal end of the scale when trades are the chosen goal."""
    try:
        from futuresfund.book import strategy_acceptance

        trades = int(strategy_acceptance().get("min_trades"))
    except (TypeError, ValueError, OSError):
        return 100
    if trades < 1:
        return 100
    return trades


def _toward_goal(value: float, target: float) -> float:
    """0 is below the chosen number. 1 is at that number or above it."""
    try:
        value = float(value)
        target = float(target)
    except (TypeError, ValueError):
        return 0.0
    if target <= 0:
        return 1.0 if value > 0 else 0.0
    if value >= target:
        return 1.0
    if value <= 0:
        return 0.0
    return round(min(0.99, value / target), 4)


def _cap_scale_loss(row: dict | None, reading: float) -> float:
    if not trade_loss_ok(row):
        return round(min(reading, 0.25), 4)
    return round(reading, 4)


def scale_profit_factor() -> float:
    """The profit factor the scale has to clear. It is the profit factor on the strategy library page."""
    try:
        from futuresfund.book import strategy_acceptance

        factor = float(strategy_acceptance().get("profit_factor"))
    except (TypeError, ValueError, OSError):
        return PROFIT_FACTOR_MIN
    if factor <= 0:
        return PROFIT_FACTOR_MIN
    return factor


def drawdown_start(size: float | None = None) -> float:
    """The profit where the drawdown limit starts. A box that is turned off never starts it."""
    if not _drawdown_box_on():
        return float("inf")
    account = _account_size() if size is None else float(size)
    return account * DRAWDOWN_STARTS_PCT / 100.0


_target_seen = {"at": 0.0, "value": None}


def drawdown_target(size: float | None = None) -> float:
    """The headquarters profit target, $3,000 on a $50,000 account, for an account of this size.

    Read at most every 5 seconds, because ranking a search checks the drawdown on every row.
    """
    import time as _time

    account = _account_size()
    now = _time.monotonic()
    target = _target_seen["value"]
    if target is None or now - _target_seen["at"] > 5.0:
        try:
            target = float(profit_target())
        except Exception:
            target = ACCOUNT_PROFIT_LOCK * account / 50_000.0
        _target_seen.update(at=now, value=target)
    if size is None or not account:
        return float(target)
    return float(target) * float(size) / account


def drawdown_allowance(profit: float, size: float | None = None) -> float:
    """The most drawdown allowed from a profit high.

    A new pro account may only draw down the allowed drawdown, $2,500 on $50,000, so that is the limit
    until the profit passes the profit target. Past the target the rules set no limit, but the drawdown
    is kept low: the limit grows by 30 percent of each dollar above the target. $6,000 allows $3,400,
    $10,000 allows $4,600, and $20,000 allows $7,600 on a $50,000 account.
    """
    base = drawdown_start(size)
    if base == float("inf"):
        return base
    target = drawdown_target(size)
    return base + PROFIT_DRAWDOWN_SHARE * max(0.0, float(profit) - target)


def _drawdown_box_on() -> bool:
    try:
        from futuresfund.book import strategy_acceptance

        return bool(strategy_acceptance().get("use_drawdown", True))
    except (TypeError, ValueError, OSError):
        return True


def account_trade_loss_cap(size: float | None = None) -> float:
    """1.5 percent of the account, $750 on $50,000. Acceptance does not read it: the risk on one trade is
    held to the saved risk_cap at the solved size (trade_loss_ok)."""
    account = _account_size() if size is None else float(size)
    return account * TRADE_LOSS_PCT / 100.0


def drawdown_share_text() -> str:
    """The drawdown limit, in words: max_fall at the solved size."""
    if not _drawdown_box_on():
        return "the drawdown box on the strategy library page"
    return f"${micro_account.settings()['max_fall']:,.0f} at the solved size"


def account_line() -> str:
    """The account rule, in the words the researchers read."""
    sizing = micro_account.settings()
    return (
        "Results are in the dollars of the chart the script runs on. "
        f"The stop on one trade stays at or under ${sizing['risk_cap']:,.0f}. "
        "There is no maximum on the profit. "
        "A fill past the stop is the market, and the run still counts."
    )


def drawdown_line() -> str:
    return f"The drawdown is past the limit, {drawdown_share_text()}, so the result is not included."


def goal_line() -> str:
    """The scale goal: more profit, with the rules a result has to stay inside while it climbs."""
    from futuresfund.book import strategy_acceptance

    limits = strategy_acceptance()
    bars = stage_bars(None, limits)
    head = (
        "More profit. That is the goal on the scale (owner, 2026-11-12): a run that makes more moves toward it, "
        "a run that makes less moves away. "
    )
    extras = [f"Keep the stop on one trade at or under ${bars['risk_cap']:,.0f}."]
    if limits.get("use_profit"):
        extras.append(
            f"Profit above ${bars['year_profit']:,.0f} a year on a full-size chart, ${_micro_year(limits):,.0f} on a micro chart, "
            f"with at least {MONTHS_UP_MIN:g} percent of the months making money."
        )
    if limits.get("use_factor"):
        extras.append(f"A profit factor above {bars['profit_factor']:g}.")
    if limits.get("use_win_rate"):
        extras.append(f"At least {float(limits.get('win_rate') or 0):g} percent of the trades winning.")
    if limits.get("use_trades"):
        extras.append(f"At least {bars['year_trades']} trades.")
    return head + " ".join(extras)


def acceptance_line() -> str:
    """The acceptance rules with the numbers saved on the strategy library page, read when the sentence is built.

    Filing, the research guide, the agents, and the portfolio manager emails use this
    sentence, so a saved change is the bar from then on.
    """
    from futuresfund.book import strategy_acceptance

    limits = strategy_acceptance()
    bars = stage_bars(None, limits)
    parts = []
    if bars["use_profit"]:
        parts.append(
            f"the year's profit is above ${bars['year_profit']:,.0f} on a full-size chart (ES, NQ, YM, GC) "
            f"or above ${_micro_year(limits):,.0f} on a micro chart (MES, MNQ, MYM, MGC, M2K)"
        )
    else:
        parts.append("the profit is above $0")
    parts.append(f"the stop on one trade is at or under ${bars['risk_cap']:,.0f}")
    if limits.get("use_drawdown"):
        parts.append(f"the drawdown is at or under ${bars['max_fall']:,.0f}")
    if float(limits.get("drawdown_times") or 0) > 0:
        parts.append(f"the year's profit is at least {float(limits['drawdown_times']):g} times its drawdown")
    if limits.get("use_factor"):
        parts.append(f"the profit factor is above {bars['profit_factor']:g}")
    if limits.get("use_win_rate"):
        parts.append(f"at least {float(limits.get('win_rate') or 0):g} percent of the trades win")
    if limits.get("use_trades"):
        parts.append(f"the run has at least {bars['year_trades']} trades")
    parts.extend(_shape_bar_words(bars))
    floor = float(STAGE_TRADES_PER_WEEK or 0)
    pace_scale = scale_text(limits) if bars["use_profit"] else ""
    pace = f"It must also trade at least {floor:g} times a week. " if floor > 0 else ""
    return (
        "A strategy is filed when "
        + _joined(parts)
        + ". Those numbers are saved on the strategy library page. "
        + pace_scale
        + weekly_rule_text()
        + "The biggest losing trade may not be bigger than the biggest winning trade. "
        + pace
        + "Every dollar is in the chart's own dollars, as the TradingView Strategy Tester shows it. "
        "The 7, 30, 90 and 180-day tests need the year's profit pro-rated to their sessions. "
        "The most profitable run is the best one."
    )


def weekly_line(limits: dict | None = None) -> str:
    """The library numbers as a week and as each proving stage at a steady pace. Empty when neither box is on."""
    bars = {days: stage_bars(days, limits) for days, _sessions in PROVING_STAGES}
    year = stage_bars(None, limits)
    week = []
    if year["use_profit"]:
        week.append(f"${year['weekly_profit']:,.0f} a week")
    if year["use_trades"]:
        week.append(f"about {_plain_count(year['weekly_trades'])} trades a week")
    if not week:
        return ""
    text = "That is " + " and ".join(week) + " at a steady pace. "
    named = _joined([str(days) for days in bars])
    needs = []
    if year["use_profit"]:
        needs.append("more than " + _joined([f"${bars[days]['profit']:,.0f}" for days in bars]) + " profit")
    needs.append("at least " + _joined([str(bars[days]["min_trades"]) for days in bars]) + " trades")
    return text + f"The {named}-day tests need " + " and ".join(needs) + ". "


def _joined(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return ", ".join(items[:-1]) + ", and " + items[-1]


def win_rate_percent(row: dict | None) -> float | None:
    """Win rate as a percent from 0 to 100.

    Closed wins over closed trades win when both are present. A stored win rate
    of 1 or less is a fraction. The engine stores the percent, so 60 is 60 percent.
    """
    if not isinstance(row, dict):
        return None
    try:
        trades = int(row.get("trades") or 0)
        if row.get("wins") is not None and trades > 0:
            return max(0.0, min(100.0, 100.0 * float(row["wins"]) / trades))
    except (TypeError, ValueError):
        pass
    if row.get("win_rate") is None:
        return None
    try:
        value = float(row["win_rate"])
    except (TypeError, ValueError):
        return None
    if value < 0:
        return 0.0
    if value <= 1.0:
        return value * 100.0
    return min(value, 100.0)


def account_survives(row: dict | None, start: float | None = None) -> bool:
    """The pro account rule on the drawdown. Acceptance does not call it: it holds the drawdown to max_fall
    at the solved size.

    Each dip is held to the limit at the profit high it fell from (drawdown_allowance): the allowed
    drawdown, start, until the profit passes the profit target, then more as the profit grows. A run
    that records its dips is checked dip by dip. An older run without them is checked at its final
    profit, which is never above its profit high, so it is not let through by mistake.
    There is no maximum on the profit. A missing drawdown is not a breach. One trade down more than
    1.5 percent of the account is a separate rule.
    """
    if not isinstance(row, dict) or row.get("max_drawdown") is None:
        return True
    base = drawdown_start() if start is None else float(start)
    if base == float("inf"):
        return True
    target = drawdown_target()

    def allowed(high: float) -> float:
        return base + PROFIT_DRAWDOWN_SHARE * max(0.0, high - target)

    dips = row.get("dips")
    if isinstance(dips, list) and dips:
        try:
            return all(float(dip) <= allowed(float(high)) + 1e-6 for high, dip in dips)
        except (TypeError, ValueError):
            pass
    try:
        drawdown = float(row["max_drawdown"])
    except (TypeError, ValueError):
        return True
    if drawdown <= 0:
        return True
    try:
        profit = float(row.get("net_profit"))
    except (TypeError, ValueError):
        return False
    return drawdown <= allowed(profit) + 1e-6


def profit_covers_drawdown(row: dict | None) -> bool:
    """The profit is at least YEAR_DRAWDOWN_MULTIPLE times the largest drawdown. A missing drawdown is not a breach.
    Acceptance does not call it."""
    if not isinstance(row, dict) or row.get("max_drawdown") is None:
        return True
    try:
        drawdown = float(row["max_drawdown"])
        profit = float(row.get("net_profit"))
    except (TypeError, ValueError):
        return False
    return drawdown <= 0 or profit + 1e-6 >= YEAR_DRAWDOWN_MULTIPLE * drawdown


def year_drawdown_text() -> str:
    """The drawdown rule as the words after "needs": the same flat limit on the year and on every stage."""
    return f"a drawdown at or under {drawdown_share_text()}"


def too_many_to_save(row: dict | None) -> bool:
    """A run with more than TRADE_SAVE_MAX trades. It is never filed; the search cuts its trades instead."""
    if not isinstance(row, dict):
        return False
    try:
        return int(row.get("trades") or 0) > TRADE_SAVE_MAX
    except (TypeError, ValueError):
        return False


def trade_pace(row: dict | None, days: int | None = None) -> float | None:
    """A run's trades on a 260-session year. A stage run uses the sessions it covered, or the stage's own."""
    if not isinstance(row, dict):
        return None
    try:
        trades = int(float(row.get("trades") or 0))
    except (TypeError, ValueError):
        return None
    if not days:
        return trades_per_year(row)
    return _stage_yearly(row, trades, {"sessions": stage_sessions(days)})


def over_trade_cap(row: dict | None, days: int | None = None) -> bool:
    """Too many trades to research on: more than TRADE_SAVE_MAX in the run, or on a proving stage a pace
    over TRADE_SAVE_MAX a year. A run like that is kept but can never pass or be filed, and the search
    turns to cutting trades (daily limits, a longer cooldown, most trades a day)."""
    if too_many_to_save(row):
        return True
    if not days:
        return False
    yearly = trade_pace(row, days)
    return yearly is not None and yearly > TRADE_SAVE_MAX


def trade_cap_text(row: dict | None, days: int | None = None) -> str:
    """Why a run is over the trade cap, in one plain sentence."""
    try:
        count = int(float((row or {}).get("trades") or 0))
    except (TypeError, ValueError):
        count = 0
    if days and not too_many_to_save(row):
        yearly = trade_pace(row, days) or 0.0
        return (
            f"took {count:,} trades in the {days}-day test, about {yearly:,.0f} a year. "
            f"The trade cut starts above {TRADE_SAVE_MAX:,.0f} trades a year"
        )
    return f"took {count:,} trades in a year. A run with more than {TRADE_SAVE_MAX:,} trades is never filed"


def chart_over_cap(notes: dict | None, root: str = "", timeframe: str = "") -> int:
    """The largest trade count over TRADE_SAVE_MAX already measured on this one chart, or 0.

    Only that instrument and timeframe count, so a 2m count over the cap does not touch the 15m chart
    or another instrument. The trade cut starts at once on a chart that already saw one.
    """
    if not isinstance(notes, dict) or not root or not timeframe:
        return 0
    found = 0

    def take(value) -> None:
        nonlocal found
        try:
            count = int(value or 0)
        except (TypeError, ValueError):
            return
        found = max(found, count)

    charts = notes.get("over_trade_charts")
    if isinstance(charts, dict):
        take(charts.get(f"{root}|{timeframe}"))
    record = ((notes.get("instruments") or {}).get(root) or {}) if isinstance(notes.get("instruments"), dict) else {}
    chart = ((record.get("charts") or {}).get(timeframe) or {}) if isinstance(record, dict) and isinstance(record.get("charts"), dict) else {}
    if isinstance(chart, dict):
        take(chart.get("trades"))
        best = chart.get("best")
        if isinstance(best, dict):
            take(best.get("trades"))
        for row in chart.get("trials") or []:
            if isinstance(row, dict):
                take(row.get("trades"))
    return found if found > TRADE_SAVE_MAX else 0


def trades_already_over_cap(notes: dict | None) -> int:
    """The largest trade count over TRADE_SAVE_MAX anywhere in the notes, or 0.

    Information only: no chart refuses a script on it any more. chart_over_cap reads one chart.
    """
    if not isinstance(notes, dict):
        return 0
    found = 0

    def take(value) -> None:
        nonlocal found
        try:
            count = int(value or 0)
        except (TypeError, ValueError):
            return
        if count > found:
            found = count

    def walk(record) -> None:
        if not isinstance(record, dict):
            return
        take(record.get("over_trade_cap"))
        take(record.get("trades"))
        best = record.get("best")
        if isinstance(best, dict):
            take(best.get("trades"))
        for row in record.get("trials") or []:
            if isinstance(row, dict):
                take(row.get("trades"))
        charts = record.get("charts")
        if isinstance(charts, dict):
            for chart in charts.values():
                walk(chart)

    walk(notes)
    instruments = notes.get("instruments")
    if isinstance(instruments, dict):
        for record in instruments.values():
            walk(record)
    return found if found > TRADE_SAVE_MAX else 0


def _trade_exit(trade: dict) -> datetime | None:
    text = str(trade.get("exit_time") or "")
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def trade_spans(trades: list, end: datetime) -> dict:
    """Profit on the last 7, 30, 90, and 365 days, taken from trades that closed in each window."""
    report = {}
    for days in CONSISTENCY_DAYS:
        start = end - timedelta(days=days)
        pnls = []
        held = []
        for trade in trades:
            if not isinstance(trade, dict):
                continue
            when = _trade_exit(trade)
            if when is None or when < start:
                continue
            try:
                pnls.append(float(trade["pnl"]))
                held.append(pnls[-1] + float(trade.get("jump") or 0.0))
            except (TypeError, ValueError, KeyError):
                continue
        report[str(days)] = {
            "net_profit": round(sum(pnls), 2) if pnls else 0.0,
            "trades": len(pnls),
            "biggest_loser": round(min(pnls), 2) if pnls else None,
            "held_loser": round(min(held), 2) if held else None,
        }
    return report


# Weekly consistency (owner, 2026-11-09): the year should build from winning weeks, not from a few big ones.
# A week is five futures sessions in a row from the start of the run.
# Owner, 2026-11-12: a week with no trades is flat, not a losing week. The rule is that at most 45 percent of the
# year's weeks lose money (at least 55 percent made money or stayed flat). Under the old count a strategy that
# trades once a week failed for the weeks it sat out, though those weeks lost nothing.
# That 45 percent rule is the one weekly rule acceptance checks. The best-weeks share, the worst week, and the
# steady track's numbers below are kept for older readers and decide nothing.
WEEK_SESSIONS = 5
WEEKLY_UP_MIN = 55.0          # percent of the year's weeks that made money or were flat, to be filed
WEEKLY_TOP_WEEKS = 5
# A calendar week (Monday to Friday session days) counts in the week-by-week series when the run covers
# at least this many of its sessions, so a run's half-filled first and last weeks do not skew a mix.
CALENDAR_WEEK_MIN_SESSIONS = 4
WEEKLY_TOP_SHARE_MAX = 70.0   # the best five weeks may make at most this percent of the year's profit
WEEKLY_WORST_MIN = -2500.0    # no week worse than the account's daily loss limit
WEEKLY_FILE_WEEKS = 26        # only a run of half a year or more is filed on its weeks
WEEKLY_RANK_WEEKS = 4         # a run this many weeks long or more is ranked on its weeks
WEEKLY_RANK_STEP = 5.0        # the search compares the share of winning weeks in 5-point steps
# The steady track (owner, 2026-11-11): a strategy that risks at most STEADY_RISK on one trade (the stop times
# the contracts) is judged on its profit factor and its weeks, not its win rate. A small stop against a larger
# target wins less often by design. It is held to a higher profit factor and steadier weeks than the big track,
# which keeps the rules above. The account runs the steady track from day one and adds the big track later.
STEADY_RISK = 500.0
STEADY_FACTOR_MIN = 1.3
STEADY_UP_MIN = 60.0          # the steady track: at most 40 percent of weeks lose money
STEADY_WORST_MIN = -1500.0


def weekly_results(trades: list, epochs) -> dict:
    """The run's profit week by week: how many weeks made money, the worst and median week, and how much of
    the profit the best five weeks made. epochs are the run's bar times, so weeks without a trade count."""
    days = sorted({_session_day(int(epoch)) for epoch in epochs})
    count = len(days) // WEEK_SESSIONS
    if count < 1:
        return {}
    slot = {day: index // WEEK_SESSIONS for index, day in enumerate(days)}
    totals = [0.0] * count
    for trade in trades or []:
        if not isinstance(trade, dict):
            continue
        when = _trade_exit(trade)
        if when is None:
            continue
        week = slot.get((when + _SESSION_SHIFT).date())
        if week is None or week >= count:
            continue
        try:
            totals[week] += float(trade["pnl"])
        except (TypeError, ValueError, KeyError):
            continue
    by_week = calendar_weeks(trades, days)
    up = sum(1 for value in totals if value > 0)
    down = sum(1 for value in totals if value < 0)
    profit = sum(totals)
    best = sorted((value for value in totals if value > 0), reverse=True)[:WEEKLY_TOP_WEEKS]
    ordered = sorted(totals)
    middle = len(ordered) // 2
    median = ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
    return {
        "weeks": count,
        "weeks_up": up,
        "up_share": round(100.0 * up / count, 1),
        "weeks_down": down,
        "down_share": round(100.0 * down / count, 1),
        "worst_week": round(min(totals), 2),
        "median_week": round(median, 2),
        "best_week": round(max(totals), 2),
        "top_share": round(100.0 * sum(best) / profit, 1) if profit > 0 else None,
        "by_week": by_week,
        "by_month": calendar_months(trades, days),
    }


def calendar_weeks(trades: list, days) -> dict:
    """Profit by calendar week, keyed by the week's Monday, for every week the run covers (weeks without a trade
    are 0). The account mix lines strategies up on these keys, since each run's own five-session weeks differ."""
    sessions: dict = {}
    for day in days:
        monday = day - timedelta(days=day.weekday())
        sessions[monday] = sessions.get(monday, 0) + 1
    totals = {monday: 0.0 for monday, count in sessions.items() if count >= CALENDAR_WEEK_MIN_SESSIONS}
    for trade in trades or []:
        if not isinstance(trade, dict):
            continue
        when = _trade_exit(trade)
        if when is None:
            continue
        day = (when + _SESSION_SHIFT).date()
        monday = day - timedelta(days=day.weekday())
        if monday not in totals:
            continue
        try:
            totals[monday] += float(trade["pnl"])
        except (TypeError, ValueError, KeyError):
            continue
    return {monday.isoformat(): round(value, 2) for monday, value in sorted(totals.items())}


def not_losing_share(weekly: dict | None) -> float | None:
    """The percent of weeks that made money or were flat. A result kept before losing weeks were counted has
    only its winning weeks, which is the stricter number, so that one is used."""
    if not isinstance(weekly, dict):
        return None
    try:
        if weekly.get("down_share") is not None:
            return round(100.0 - float(weekly["down_share"]), 1)
        return float(weekly["up_share"]) if weekly.get("up_share") is not None else None
    except (TypeError, ValueError):
        return None


def weekly_rank_key(row: dict | None) -> float:
    """The share of weeks that did not lose, in 5-point steps, for the search order. -1 when the run has too few weeks."""
    weekly = (row or {}).get("weekly")
    if not isinstance(weekly, dict) or int(weekly.get("weeks") or 0) < WEEKLY_RANK_WEEKS:
        return -1.0
    share = not_losing_share(weekly)
    if share is None:
        return -1.0
    return math.floor(share / WEEKLY_RANK_STEP + 1e-9) * WEEKLY_RANK_STEP


def weekly_misses(row: dict | None, *, steady: bool = False) -> dict:
    """The weekly rule a run of half a year or more misses: more than 45 percent of its weeks lost money.

    A week with no trades is flat. A result measured before weeks were recorded passes. steady is
    accepted and ignored: every run is held to the same share.
    """
    weekly = (row or {}).get("weekly")
    if not isinstance(weekly, dict) or int(weekly.get("weeks") or 0) < WEEKLY_FILE_WEEKS:
        return {}
    missed = {}
    share = not_losing_share(weekly)
    if share is None or float(share) + 1e-9 < WEEKLY_UP_MIN:
        missed["weeks_up"] = share
    return missed


def _sizing(limits: dict | None = None, cap: float | None = None) -> dict:
    """The sizing numbers a result is judged under: the saved ones, with cap in place of risk_cap when given."""
    chosen = micro_account.settings(limits)
    if cap is not None and float(cap) > 0:
        chosen["risk_cap"] = float(cap)
    return chosen


def trade_risk(row: dict | None, limits: dict | None = None) -> float | None:
    """The risk on one trade at the solved size, in account dollars.

    A result counted on a micro: a tenth of the stop plus the commissions, times the solved micros.
    A result on its own contract: its stop times its contracts. A run with no dollar stop is read on the
    largest loss it took. None when the row has neither. limits lets a caller pass the saved numbers in.
    """
    if not isinstance(row, dict):
        return None
    chosen = _sizing(limits)
    return micro_account.sized(micro_account.view(row, chosen), chosen)["risk"]


def steady_track(row: dict | None) -> bool:
    """True when the run risks at most STEADY_RISK on one trade. Acceptance has one set of rules and does not call it."""
    risk = trade_risk(row)
    return risk is not None and risk <= STEADY_RISK + 1e-9


def track_of(row: dict | None) -> str:
    """'steady' for a run inside the steady risk line, 'big' for every other run."""
    return "steady" if steady_track(row) else "big"


def steady_rule_text() -> str:
    """Empty: there is one set of rules for every run, so the steady track has no sentence."""
    return ""


def _factor_bar(best: dict, bars: dict) -> float:
    """The profit factor a run is held to: the steady track's, or the library box."""
    return STEADY_FACTOR_MIN if steady_track(best) else float(bars["profit_factor"])


def weekly_text(row: dict | None) -> str:
    """The weekly numbers in words, or empty when the run has no weeks recorded."""
    weekly = (row or {}).get("weekly")
    if not isinstance(weekly, dict) or not weekly.get("weeks"):
        return ""
    top = weekly.get("top_share")
    best = f", best {WEEKLY_TOP_WEEKS} weeks {top:g} percent of the profit" if top is not None else ""
    return (
        f"up in {weekly['weeks_up']} of {weekly['weeks']} weeks ({weekly['up_share']:g} percent)"
        + (f", down in {weekly['weeks_down']}" if weekly.get("weeks_down") is not None else "") + ", "
        f"worst week {_dollars(weekly.get('worst_week'))}, median week {_dollars(weekly.get('median_week'))}{best}"
    )


def weekly_rule_text() -> str:
    """The monthly filing rule as one sentence."""
    return f"On the year, at least {MONTHS_UP_MIN:g} percent of the months must make money. "


def consistent_spans(spans: dict | None) -> bool:
    """Each of 7, 30, 90, and 365 days made money. The stop is checked on the whole run."""
    if not isinstance(spans, dict):
        return False
    for days in CONSISTENCY_DAYS:
        row = spans.get(str(days))
        if not isinstance(row, dict):
            return False
        try:
            profit = float(row.get("net_profit"))
            count = int(row.get("trades") or 0)
        except (TypeError, ValueError):
            return False
        if count < 1 or profit <= 0:
            return False
    return True


def held_loss(row: dict | None):
    """The largest loss without the part where price jumped past the stop. An older result only has the full loss."""
    if not isinstance(row, dict):
        return None
    return row["held_loser"] if row.get("held_loser") is not None else row.get("biggest_loser")


_STOP_INPUT = re.compile(r"(?m)^\s*stop_dollars\s*=\s*input(?:\.\w+)?\(\s*(?:defval\s*=\s*)?(-?\d+(?:\.\d+)?)")


def stop_in_script(text: str | None) -> float | None:
    """The stop_dollars default in the script as it ran. Every research run carries that input."""
    match = _STOP_INPUT.search(text or "")
    return float(match.group(1)) if match else None


def stop_setting(row: dict | None) -> float | None:
    """The dollar stop a run was set to. A newer run records it.

    An older run has it in its settings when an attempt moved it. The engine ran
    a setting above the stop cap (risk_style.STOP_CAP) at the cap, so that is the stop it had.
    The risk on one trade is trade_risk; this is the setting on the chart, in the chart's own dollars.
    """
    if not isinstance(row, dict):
        return None
    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    for value, capped in ((row.get("stop_dollars"), False), (params.get("stop_dollars"), True)):
        if value is None or isinstance(value, bool):
            continue
        try:
            stop = float(value)
        except (TypeError, ValueError):
            continue
        if capped:
            from futuresfund.risk_style import STOP_CAP
            from futuresfund.research_rules import wide_stop_cap

            stop = min(stop, wide_stop_cap(str(row.get("instrument") or row.get("contract") or "")) or STOP_CAP)
        return stop
    return None


def largest_stop(row: dict | None) -> float | None:
    """The largest dollar stop a run was set to, in the chart's own dollars, for the stop ceiling: the stop it
    recorded, the stop_dollars of its settings as written and, for a two-window script, its w2_stop_dollars.

    The settings are read raw, never through stop_setting's clamp at today's cap: a row filed without a recorded
    stop ran under the cap of its day, so a $2,000 setting was a $2,000 stop, and the owner's ceiling holds
    anywhere, ever (docs/one_shot_2to1_implementation_spec.md, 0).
    """
    if not isinstance(row, dict):
        return None
    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    found = [stop for stop in (_number_or_none(row.get("stop_dollars")), _number_or_none(params.get("stop_dollars")),
                               _number_or_none(params.get("w2_stop_dollars"))) if stop is not None]
    return max(found) if found else None


def stop_ceiling(row: dict | None, bars: dict) -> float:
    """The largest stop this run's chart may set: the stop_cap box on a full-size chart, a tenth of it on a micro chart."""
    from futuresfund.research_rules import is_micro

    row = row if isinstance(row, dict) else {}
    cap = float(bars.get("stop_cap", STOP_CEILING))
    chart = str(row.get("signals_on") or row.get("instrument") or row.get("contract") or "")
    return round(cap * MICRO_STOP_SHARE, 2) if chart and is_micro(chart) else cap


def bracket_ratio(params: dict | None) -> float | None:
    """The target over the stop a run was set to, read from its settings: the smallest bracket the script declares.

    A target multiple (target_mult in the template, ev_target_mult in the evening half of the combined script)
    is the ratio itself. A stop and a target in the same unit (research_rules.reward_pair: dollars with dollars,
    points with points) give target / stop. None when the settings name no bracket, so a script without one is
    not judged on it.
    """
    if not isinstance(params, dict) or not params:
        return None
    from futuresfund.research_rules import reward_pair

    ratios = []
    for name, value in params.items():
        if str(name).endswith("target_mult"):
            mult = _number_or_none(value)
            if mult is not None and mult > 0:
                ratios.append(mult)
    pair = reward_pair(params)
    if pair and not str(pair[1]).endswith("target_mult"):
        stop, target = _number_or_none(params.get(pair[0])), _number_or_none(params.get(pair[1]))
        if stop is not None and stop > 0 and target is not None:
            ratios.append(target / stop)
    return min(ratios) if ratios else None


def shape_misses(row: dict | None, bars: dict) -> dict:
    """The one-shot rules (owner, 2026-12-18), each with its number when missed. Every box is read from bars.

      bracket     (bracket box on) the target is under `bracket` times the stop, read from the run's settings
      stop_cap    (stop ceiling box on) the stop is above `stop_cap` on one full-size contract, a tenth on a micro
      realised    (realised box on) the average win is under `realised` times the average loss (profit_ratio)
      windows     (shape box on) more than WINDOWS_MAX windows, or an entry outside the declared windows
      per_window  (shape box on) more than PER_WINDOW_MAX entries in one window on one trading day
      per_day     (shape box on) more than PER_DAY_MAX entries on one trading day
      retry       (shape box on) the same kind of trade again in a window on a day after it won there
      active_days (trading days box on) entries on fewer than `active_days` percent of the window's sessions
      holes       day sessions missing from the bars of the window tested (always on)

    The shape rules read row["shape"], measured by the engine from the trade list (trade_shape.shape_of).
    A row without one, filed before the change or made by hand, misses none of them. A row whose settings
    name no bracket, or that has no realised ratio, is not judged on that rule either.
    """
    if not isinstance(row, dict):
        return {}
    missed: dict = {}
    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    if bars.get("use_bracket"):
        ratio = bracket_ratio(params)
        if ratio is not None and ratio < float(bars["bracket"]) - 1e-9:
            missed["bracket"] = round(ratio, 2)
    if bars.get("use_stop_cap"):
        stop = largest_stop(row)
        if stop is not None and stop > stop_ceiling(row, bars) + 1e-9:
            missed["stop_cap"] = stop
    if bars.get("use_realised"):
        realised = _number_or_none(row.get("profit_ratio"))
        if realised is not None and realised < float(bars["realised"]) - 1e-9:
            missed["realised"] = round(realised, 2)
    shape = row.get("shape") if isinstance(row.get("shape"), dict) else {}
    if bars.get("use_shape") and shape:
        windows = shape.get("windows") if isinstance(shape.get("windows"), list) else []
        outside = int(_number_or_none(shape.get("outside_window")) or 0)
        if len(windows) > WINDOWS_MAX or (shape.get("declared") and outside > 0):
            missed["windows"] = outside if outside > 0 else len(windows)
        per_window = int(_number_or_none(shape.get("max_per_window")) or 0)
        if per_window > PER_WINDOW_MAX:
            missed["per_window"] = per_window
        per_day = int(_number_or_none(shape.get("max_per_day")) or 0)
        if per_day > PER_DAY_MAX:
            missed["per_day"] = per_day
        retries = int(_number_or_none(shape.get("retries_after_win")) or 0)
        if retries > 0:
            missed["retry"] = retries
    share = active_share(row)
    if bars.get("use_active_days") and share is not None and share < float(bars["active_days"]) - 1e-9:
        missed["active_days"] = round(share, 1)
    holes = _number_or_none(row.get("holes"))
    if holes is not None and holes > 0:
        missed["holes"] = int(holes)
    return missed


def active_share(row: dict | None) -> float | None:
    """The percent of the window's sessions on which the run entered at least once: the shape's trading days over the
    sessions the run covered (row["days"]). None when either is missing, so an older row is not judged on it."""
    if not isinstance(row, dict):
        return None
    shape = row.get("shape") if isinstance(row.get("shape"), dict) else {}
    traded = _number_or_none(shape.get("days"))
    sessions = _number_or_none(row.get("days"))
    if traded is None or not sessions or sessions <= 0:
        return None
    return min(100.0, 100.0 * float(traded) / float(sessions))


def trade_loss_ok(row: dict | None, cap: float | None = None, limits: dict | None = None) -> bool:
    """The risk on one trade at the solved size (trade_risk) is at or under cap: the saved risk_cap, $500, by default.

    The size is solved to fit the cap, so this fails only when one micro already risks more, or when
    a result on its own contract does. With a stop set, a trade that lost more was filled past the
    stop. That is the market, not the script, and it does not fail the run. A run that does not record
    its stop is held to its largest loss without a price jump past the stop, and a missing loss is not
    treated as a huge one.
    """
    chosen = _sizing(limits, cap)
    risk = trade_risk(row, chosen)
    return risk is None or risk <= micro_account.risk_cap_of(row, chosen) + 1e-9


def profit_factor_of(row: dict | None) -> float | None:
    """Gross profit divided by gross loss. None when this result did not report it."""
    if not isinstance(row, dict) or row.get("profit_factor") is None:
        return None
    try:
        value = float(row["profit_factor"])
    except (TypeError, ValueError):
        return None
    if value < 0:
        return 0.0
    return value


def _stage_yearly(row: dict, trades: int, bars: dict) -> float | None:
    """A stage run's trades on a 260-session year. The engine records the sessions the run covered; without
    them the stage's own sessions stand in, never the year chart's."""
    try:
        sessions = float(row.get("days")) if row.get("days") is not None else 0.0
    except (TypeError, ValueError):
        sessions = 0.0
    if sessions <= 0:
        sessions = float(bars["sessions"])
    if sessions <= 0:
        return None
    return round(trades / sessions * RESEARCH_SESSIONS, 2)


def acceptance_misses(row: dict | None, *, days: int | None = None, limits: dict | None = None, start: float | None = None, loss_cap: float | None = None) -> dict:
    """The one acceptance check. Every table, filing, email, and count reads its pass or fail from here.

    Returns what the result misses, each with its number. Empty means it passes.
    The result is read as it is judged today (micro_account.view: a result stored in full-size dollars
    on a chart that has a micro is re-priced first), and its dollars are taken at the solved size
    (micro_account.sized): the most micros that keep the risk on one trade at or under risk_cap and
    the drawdown at or under max_fall. A result on its own contract is judged on its own dollars.
    The rules, with the key each one records and the number at the solved size beside it:
      error       the run did not finish
      profit      the profit is not above $0, or (profit box on) not above the window's profit
      trade_loss  the risk on one trade is above risk_cap; only when one micro already breaks it
      drawdown    (drawdown box on) the drawdown is above max_fall; only when one micro already breaks it
      trades      fewer trades than the window needs: the library trade count, never fewer than four
                  on a year, plus the optional STAGE_TRADES_PER_WEEK floor when it is above 0
      factor      (profit factor box on) the profit factor is not above the box
      win_rate    (win rate box on, or under the profit box on the sliding scale) too few of the trades won
      loss_win    the biggest losing trade is bigger than the biggest winning trade
      months_up   a year of 26 weeks or more: under 60 percent of the months made money
      drawdown_times  a year whose profit is under drawdown_times its drawdown
      bracket, stop_cap, realised, windows, per_window, per_day, retry, holes
                  the one-shot rules (owner, 2026-12-18), read from the run's settings, its realised ratio
                  and the shape the engine measured from its trades: see shape_misses

    days is a proving stage on that many days. stage_bars(days) pro-rates the profit and the trade
    numbers to it, and the weekly rule waits for the full result because a few weeks cannot show
    it. The caller passes days; a row's own stage_days is never read here, so a stage row judged
    without days is judged as a year. limits and loss_cap let a report over many rows read the book
    once; loss_cap stands in for risk_cap. start is accepted and not used.
    """
    if not isinstance(row, dict) or any(row.get(name) for name in ("error", "fatal", "stopped", "blocked")):
        return {"error": None}
    if limits is None:
        from futuresfund.book import strategy_acceptance

        limits = strategy_acceptance()
    days = _window_days(days)
    bars = stage_bars(days, limits)
    chosen = _sizing(limits, loss_cap)
    row = micro_account.view(row, chosen)
    at = micro_account.sized(row, chosen)
    missed: dict = {}
    profit = at["net_profit"]
    bar = _profit_bar(row, bars, limits) if bars["use_profit"] else 0.0
    # The sliding scale (owner, 2026-11-13): under the profit box, down to PROFIT_FLOOR_SHARE of it, a run
    # still passes when its win rate is higher in step, up to SCALE_TOP_WIN at the floor.
    if profit is None or profit <= 0 or (bars["use_profit"] and profit <= bar * PROFIT_FLOOR_SHARE):
        missed["profit"] = profit
    if at["risk"] is not None and at["risk"] > micro_account.risk_cap_of(row, chosen) + 1e-9:
        missed["trade_loss"] = at["risk"]
    # One limit for the year and every stage: a short window's drawdown is never deeper than its year's.
    if limits.get("use_drawdown") and at["max_drawdown"] is not None and at["max_drawdown"] > chosen["max_fall"] + 1e-9:
        missed["drawdown"] = at["max_drawdown"]
    try:
        trades = int(float(row.get("trades") or 0))
    except (TypeError, ValueError):
        trades = None
    if trades is None:
        if bars["use_trades"] or days:
            missed["trades"] = None
    elif days:
        if trades < bars["min_trades"]:
            missed["trades"] = float(trades)
    else:
        # The year counts the library number (never under four trades). The optional weekly floor is a
        # rate, so a year measured on more or fewer sessions than 260 is held to the same pace.
        weekly = None
        fewest = max(bars["library_trades"], bars["least_trades"])
        if bars["floor_week"] > 0:
            sessions = days_for(row)
            weekly = trades / sessions * 5 if sessions else None
            if weekly is None:
                # A year with no session count is held to the floor's count over 260 sessions.
                fewest = max(fewest, bars["floor_trades"])
        if trades < fewest or (
            weekly is not None and weekly + 1e-9 < bars["floor_week"]
        ):
            missed["trades"] = float(trades)
    if limits.get("use_factor"):
        factor = profit_factor_of(row)
        # A run whose trades all won has no loss to divide by: the engine reports no factor, and it does not miss.
        if factor is None and trades > 0 and (_number_or_none(row.get("win_rate")) or 0) >= 100:
            pass
        elif factor is None or factor <= float(limits["profit_factor"]):
            missed["factor"] = factor
    needed = needed_win_rate(profit, bar, limits) if bars["use_profit"] else (
        float(limits.get("win_rate") or 0.0) if limits.get("use_win_rate") else None)
    if needed is not None and "profit" not in missed:
        rate = win_rate_percent(row)
        if rate is None or rate < needed - 1e-9:
            missed["win_rate"] = rate
    # The biggest losing trade is never bigger than the biggest winning trade (owner, 2026-11-13).
    loser, winner = _number_or_none(row.get("biggest_loser")), _number_or_none(row.get("biggest_winner"))
    if loser is not None and loser < 0 and (winner is None or -loser > max(winner, 0.0) + 1e-9):
        missed["loss_win"] = loser
    # The one-shot rules (owner, 2026-12-18): the bracket, the stop ceiling, the realised ratio, the shape and the holes.
    missed.update(shape_misses(row, bars))
    if not days:
        missed.update(monthly_misses(row))
        # The year's profit at least drawdown_times its drawdown (owner, 2026-11-13).
        times = float(limits.get("drawdown_times") or 0.0)
        fall = at["max_drawdown"]
        if times > 0 and profit is not None and profit > 0 and fall is not None and fall > 0 and profit < times * fall - 1e-9:
            missed["drawdown_times"] = round(profit / fall, 2)
    return missed


def drawdown_times(limits: dict | None = None) -> float:
    """The saved profit-over-drawdown multiple; 0 when it is off or the book cannot be read."""
    if limits is None:
        try:
            from futuresfund.book import strategy_acceptance

            limits = strategy_acceptance()
        except Exception:
            return 0.0
    try:
        return max(float((limits or {}).get("drawdown_times") or 0.0), 0.0)
    except (TypeError, ValueError):
        return 0.0


def profit_score(seen: dict | None, times: float) -> float:
    """What research steers by: the profit less `times` drawdowns, times the profit factor (owner, 2026-11-13:
    the most profit with the least risk; of two runs with the same profit, the one with the higher profit
    factor is better). A run that only makes more by setting the stop and the take profit wider, with a
    drawdown growing faster than its profit, scores lower. With times 0 it is the profit."""
    seen = seen or {}
    profit = float(seen.get("net_profit") or 0.0)
    fall = _number_or_none(seen.get("max_drawdown"))
    if times <= 0 or fall is None:
        return profit
    score = profit - times * abs(fall)
    factor = profit_factor_of(seen)
    if factor is None or factor <= 0:
        return score
    factor = min(factor, 5.0)   # a run with almost no losing trades is not ranked on a runaway factor
    return score * factor if score > 0 else score / factor


TOO_FEW_FLOOR = 0.05   # a run is never marked down past a twentieth, so two rare traders still compare


def enough_trades(row: dict | None, limits: dict | None) -> float:
    """How much of the trading the acceptance asks for a run does: 1.0 with enough trades on enough days, half with half.

    The smaller of its trades over the trades box (scaled to the run's own days) and its trading days over the trading-days
    box. A box that is off, and a figure the row does not hold, asks for nothing."""
    limits = limits or {}
    shares = [1.0]
    least = _number_or_none(limits.get("min_trades")) if limits.get("use_trades") else None
    yearly = trades_per_year(row)
    if least and yearly is not None:
        shares.append(yearly / least)
    days, traded = _number_or_none(limits.get("active_days")) if limits.get("use_active_days") else None, active_share(row)
    if days and traded is not None:
        shares.append(traded / days)
    return max(TOO_FEW_FLOOR, min(shares))


def weighed(score: float, row: dict | None, limits: dict | None) -> float:
    """A search score counted against a run that trades too rarely (owner, 2026-12-25: 50 of 77 drafts ended with too few
    trades, because the search kept every change that filtered losing trades away). A gain shrinks by enough_trades and a
    loss grows by it."""
    share = enough_trades(row, limits)
    return score * share if score > 0 else score / share


def steer_score(ratio: float, row: dict | None, limits: dict | None) -> float:
    """The profit / drawdown the search steers by, counted by how much of the acceptance's trading and profit the run reaches.

    On the ratio alone a search left a version that made $14,000 for one that made $8,000 in 95 trades with a smaller
    drawdown, a third of the profit box (2026-12-25). Past the profit box the ratio decides alone; under it, a run that makes
    half the box counts half. A loss is only counted against its trades."""
    score = weighed(ratio, row, limits)
    if score <= 0 or not (limits or {}).get("use_profit"):
        return score
    profit, days = _number_or_none((row or {}).get("net_profit")), days_for(row)
    bar = _profit_bar(row or {}, stage_bars(None, limits), limits or {})
    if profit is None or not days or bar <= 0:
        return score
    return score * min(1.0, max(TOO_FEW_FLOOR, profit / days * RESEARCH_SESSIONS / bar))


def _number_or_none(value):
    try:
        return float(value) if value is not None and not isinstance(value, bool) else None
    except (TypeError, ValueError):
        return None


PROFIT_FLOOR_SHARE = 0.75   # three quarters of the profit box: under it no win rate is enough (owner, 2026-11-13)
SCALE_TOP_WIN = 65.0        # the win rate a run at that floor needs


def needed_win_rate(profit, bar: float, limits: dict | None) -> float | None:
    """The win rate a run needs at this profit: the win-rate box at or above the profit box, then rising in
    a straight line to SCALE_TOP_WIN at PROFIT_FLOOR_SHARE of the box. None when no win rate is asked for
    (box off and the profit at or above the box)."""
    base = float((limits or {}).get("win_rate") or 0.0) if (limits or {}).get("use_win_rate") else 0.0
    try:
        profit = float(profit)
    except (TypeError, ValueError):
        return base or None
    floor = bar * PROFIT_FLOOR_SHARE
    if bar <= 0 or profit >= bar:
        return base or None
    if profit <= floor:
        return SCALE_TOP_WIN
    share = (bar - profit) / (bar - floor)
    start = max(base, 0.0)
    return round(start + (max(SCALE_TOP_WIN, start) - start) * share, 2)


def scale_text(limits: dict | None = None) -> str:
    """The sliding scale in one sentence, with the year's numbers. limits None reads the saved book."""
    if limits is None:
        from futuresfund.book import strategy_acceptance

        limits = strategy_acceptance()
    bar = stage_bars(None, limits)
    top = bar["year_profit"]
    micro = _micro_year(limits)
    base = float((limits or {}).get("win_rate") or 0.0) if (limits or {}).get("use_win_rate") else 0.0
    return (
        f"Under that profit a run can still pass with a higher win rate: the win rate needed rises from {base:g} percent at "
        f"${top:,.0f} (${micro:,.0f} on a micro chart) to {SCALE_TOP_WIN:g} percent at ${top * PROFIT_FLOOR_SHARE:,.0f} "
        f"(${micro * PROFIT_FLOOR_SHARE:,.0f}), and under that no win rate is enough. "
    )


def _profit_bar(row: dict, bars: dict, limits: dict) -> float:
    """The window's profit box: min_profit on a full-size chart, min_profit_micro on a micro chart (owner,
    2026-11-12), pro-rated to the window's share of a year."""
    from futuresfund.research_rules import is_micro

    chart = str(row.get("instrument") or row.get("contract") or "")
    if chart and is_micro(chart):
        try:
            return round(max(0.0, float(limits.get("min_profit_micro") or 0.0)) * bars["share"], 2)
        except (TypeError, ValueError):
            return bars["profit"]
    return bars["profit"]


MONTH_MIN_SESSIONS = 10   # a month the run covers for at least this many sessions is held to the monthly rule


MONTHS_UP_MIN = 60.0   # percent of the year's months that must make money (owner, 2026-11-13; 8 of 12 is 67)


def monthly_misses(row: dict | None) -> dict:
    """A year of 26 weeks or more misses "months_up" when fewer than MONTHS_UP_MIN percent of the months it
    fully covers made money. The value is the percent that did. A result measured before months were
    recorded passes."""
    weekly = (row or {}).get("weekly")
    if not isinstance(weekly, dict) or int(weekly.get("weeks") or 0) < WEEKLY_FILE_WEEKS:
        return {}
    months = weekly.get("by_month")
    if not isinstance(months, dict) or not months:
        return {}
    up = sum(1 for value in months.values() if isinstance(value, (int, float)) and value > 0)
    share = round(100.0 * up / len(months), 1)
    return {"months_up": share} if share + 1e-9 < MONTHS_UP_MIN else {}


def calendar_months(trades: list, days) -> dict:
    """Profit by calendar month ("2026-03"), for every month the run covers on MONTH_MIN_SESSIONS sessions or
    more; a month without a trade is 0. Months the run only touches at its two ends are left out."""
    sessions: dict = {}
    for day in days:
        key = f"{day.year:04d}-{day.month:02d}"
        sessions[key] = sessions.get(key, 0) + 1
    totals = {key: 0.0 for key, count in sessions.items() if count >= MONTH_MIN_SESSIONS}
    for trade in trades or []:
        if not isinstance(trade, dict):
            continue
        when = _trade_exit(trade)
        if when is None:
            continue
        day = (when + _SESSION_SHIFT).date()
        key = f"{day.year:04d}-{day.month:02d}"
        if key not in totals:
            continue
        try:
            totals[key] += float(trade["pnl"])
        except (TypeError, ValueError, KeyError):
            continue
    return {key: round(value, 2) for key, value in sorted(totals.items())}


def passes_acceptance(row: dict | None) -> bool:
    """True when the full result misses nothing."""
    return not acceptance_misses(row)


def _dollars(value) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "not measured"
    sign = "-" if number < 0 else ""
    return f"{sign}${abs(number):,.0f}"


def _trades_source(bars: dict) -> str:
    """Where a window's fewest trades come from, in words."""
    fewest = bars["min_trades"]
    if bars["floor_trades"] and bars["floor_trades"] >= fewest and bars["floor_trades"] > bars["library_trades"]:
        return f"{bars['floor_week']:g} a week, the floor set on the Research workflow page"
    if bars["library_trades"] and bars["library_trades"] >= fewest:
        return f"{bars['year_trades']} a year at a steady pace"
    return f"at least {MIN_TRADES} a year, because two or three trades is not a strategy"


def acceptance_reason(row: dict | None, days: int | None = None, *, misses: dict | None = None, limits: dict | None = None) -> str:
    """The first thing this result misses, as a sentence that names the bar it was held to. Empty when it passes.

    days is a proving stage. Its sentence gives that stage's numbers from stage_bars, for example
    "needs more than $115 profit in 7 days (a $6,000 year at a steady pace)". misses lets a caller that
    already ran acceptance_misses pass the answer in.
    """
    if limits is None:
        from futuresfund.book import strategy_acceptance

        limits = strategy_acceptance()
    days = _window_days(days)
    missed = acceptance_misses(row, days=days, limits=limits) if misses is None else misses
    best = _at_size(row, limits)
    bars = stage_bars(days, limits)
    if days:
        return _stage_reason(missed, best, bars, limits)
    if "error" in missed:
        return "The backtest did not finish, so this strategy was not included."
    if "trade_loss" in missed:
        return f"{_risk_miss(missed, best, bars)}, so this strategy was not included."
    if "drawdown" in missed:
        return f"{_drawdown_miss(missed, best, bars)}, so this strategy was not included."
    if "trades" in missed:
        count = int(best.get("trades") or 0)
        if count < 3:
            return "Two trades is not a strategy that can be tried in the market, so it was not filed."
        # The same unrounded rate acceptance_misses tests, so the sentence never names a bar the run clears.
        sessions = days_for(best) if bars["floor_week"] > 0 else None
        weekly = count / sessions * 5 if sessions else None
        if weekly is not None and weekly + 1e-9 < bars["floor_week"]:
            return f"The library keeps a strategy that trades at least {bars['floor_week']:g} times a week. This run trades {weekly:.2f} times a week, so it was not filed."
        needed = max(bars["library_trades"], bars["least_trades"], bars["floor_trades"] if weekly is None else 0)
        return f"The library keeps a strategy after at least {needed} trades. This run has {count}, so it was not filed."
    if "profit" in missed:
        made = f"{_dollars(best.get('net_profit'))}{_size_words(best)}"
        if not bars["use_profit"]:
            return f"The run made {made}. The library keeps only a profit above $0, so it was not filed."
        # The bar of this run's own chart: min_profit on a full-size chart, min_profit_micro on a micro chart.
        year = _profit_bar(row if isinstance(row, dict) else {}, bars, limits)
        where = "at the solved size" if micro_account.COUNT_ON_MICRO else "on this chart"
        return (
            f"The library keeps a profit over ${year:,.0f} a year (${year / 12.0:,.0f} a month) {where}. "
            f"This run made {made}, so it was not filed."
        )
    if "factor" in missed:
        shown = best.get("profit_factor")
        return f"The library keeps a profit factor above {bars['profit_factor']:g}. This run's profit factor is {shown if shown is not None else 'not measured'}."
    if "win_rate" in missed:
        return f"{_win_rate_miss(missed, best, bars, limits)}, so it was not filed."
    shape = _shape_lines(missed, best, bars)
    if shape:
        return shape[0]
    weekly = _weekly_lines(missed, best)
    if weekly:
        return weekly[0]
    return ""


def _at_size(row: dict | None, limits: dict | None = None) -> dict:
    """The result as the miss sentences show it: read as it is judged today (micro_account.view), with
    its profit, drawdown, and risk at the solved size, and that size in words under "size" ("3 MES";
    empty for a result on its own contract)."""
    if not isinstance(row, dict):
        return {}
    chosen = micro_account.settings(limits)
    seen = micro_account.view(row, chosen)
    at = micro_account.sized(seen, chosen)
    size = f"{at['micros']} {seen['trades_on']}" if seen.get("trades_on") else ""
    seen.update(net_profit=at["net_profit"], max_drawdown=at["max_drawdown"], risk=at["risk"], size=size)
    return seen


def _size_words(best: dict) -> str:
    """' at 3 MES' after a dollar figure, or nothing for a result on its own contract."""
    return f" at {best['size']}" if best.get("size") else ""


def size_line(row: dict | None, limits: dict | None = None) -> str:
    """Where a result's signals come from, the size it is traded at, and its dollars at that size, as one sentence:
    "Signals on the ES chart, orders on 3 MES: $456 at risk on a trade, $3,600 profit and $900 drawdown at
    that size, profit / drawdown 4.0." A result on its own contract names that contract and no micros.
    Empty for a row with no numbers. limits lets a caller pass the saved numbers in.
    """
    best = _at_size(row, limits)
    if best.get("net_profit") is None:
        return ""
    figures = f"{_dollars(best['risk'])} at risk on a trade, " if best.get("risk") is not None else ""
    figures += f"{_dollars(best['net_profit'])} profit"
    if best.get("max_drawdown") is not None:
        figures += f" and {_dollars(best['max_drawdown'])} drawdown"
    ratio = f", profit / drawdown {best['ratio']:.1f}" if best.get("ratio") is not None else ""
    name = micro_account.root_name(best.get("signals_on") or best.get("instrument") or best.get("contract") or "")
    if best.get("size"):
        return f"Signals on the {name} chart, orders on {best['size']}: {figures} at that size{ratio}."
    return (f"Signals and orders on {name}: " if name else "") + f"{figures}{ratio}."


def _risk_miss(missed: dict, best: dict, bars: dict) -> str:
    """The risk rule's miss, without its ending. On a micro it can only be missed at the smallest size."""
    where = f"{_size_words(best)}, the smallest size" if best.get("size") else ""
    return f"The risk on one trade is {_dollars(missed['trade_loss'])}{where}, more than the ${bars['risk_cap']:,.0f} limit"


def _drawdown_miss(missed: dict, best: dict, bars: dict) -> str:
    """The drawdown rule's miss, without its ending. On a micro it can only be missed at the smallest size."""
    where = f"{_size_words(best)}, the smallest size" if best.get("size") else ""
    return f"The drawdown is {_dollars(missed['drawdown'])}{where}, more than the ${bars['max_fall']:,.0f} limit"


def _weekly_lines(missed: dict, best: dict) -> list[str]:
    """The weekly rule a year missed, as a sentence."""
    weekly = best.get("weekly") if isinstance(best.get("weekly"), dict) else {}
    lines = []
    if "drawdown_times" in missed:
        fall = _number_or_none(best.get("max_drawdown"))
        lines.append(
            f"The profit was only {missed['drawdown_times']:g} times the drawdown"
            + (f" ({_dollars(fall)})" if fall is not None else "")
            + "; the library keeps a year whose profit is at least the multiple on the strategy library page, so it was not filed."
        )
    if "loss_win" in missed:
        winner = _number_or_none(best.get("biggest_winner"))
        lines.append(
            f"The biggest losing trade was {_dollars(missed['loss_win'])}, bigger than the biggest winning trade"
            + (f" ({_dollars(winner)})" if winner is not None else "") + ", so it was not filed."
        )
    if "months_up" in missed:
        months = weekly.get("by_month") if isinstance(weekly.get("by_month"), dict) else {}
        losing = [month for month, value in months.items() if isinstance(value, (int, float)) and value <= 0]
        lines.append(
            f"The library keeps a strategy that makes money in at least {MONTHS_UP_MIN:g} percent of its months. "
            f"This run lost money in {len(losing)} of {len(months)} months"
            + (f" ({', '.join(losing)})" if losing else "") + ", so it was not filed."
        )
    if "weeks_up" in missed:
        lines.append(
            f"The library keeps a strategy that loses money in no more than {100 - WEEKLY_UP_MIN:g} percent of its weeks (a week with no trades is flat). "
            + (f"This run lost money in {weekly['weeks_down']} of {weekly.get('weeks')} weeks, so only {missed['weeks_up']} percent made money or were flat, and it was not filed."
               if weekly.get("weeks_down") is not None else
               f"This run made money in {weekly.get('weeks_up')} of {weekly.get('weeks')} weeks ({missed['weeks_up']} percent), so it was not filed.")
        )
    return lines


def _win_rate_miss(missed: dict, best: dict, bars: dict, limits: dict | None) -> str:
    """The win rate this run needed at its profit (the sliding scale, owner 2026-11-13) and the one it had."""
    bar = _profit_bar(best, bars, limits or {}) if bars["use_profit"] else 0.0
    box = {"win_rate": bars["win_rate"], "use_win_rate": bars["use_win_rate"]}
    needed = needed_win_rate(best.get("net_profit"), bar, box) if bars["use_profit"] else bars["win_rate"]
    rate = missed.get("win_rate")
    shown = f"{float(rate):.1f} percent" if rate is not None else "not measured"
    return (
        f"At {_dollars(best.get('net_profit'))}{_size_words(best)} the {bars['name']} needs a win rate of at least "
        f"{float(needed or 0.0):g} percent. This run's win rate is {shown}"
    )


def _stage_reason(missed: dict, best: dict, bars: dict, limits: dict | None = None) -> str:
    """The first miss on a proving stage, with that stage's pro-rated number."""
    lines = _stage_lines(missed, best, bars, limits)
    return lines[0] if lines else ""


def stage_miss_lines(row: dict | None, days: int, limits: dict | None = None, misses: dict | None = None) -> list[str]:
    """Every bar a stage run missed, one sentence each, with that stage's numbers. Empty when it passes."""
    if limits is None:
        from futuresfund.book import strategy_acceptance

        limits = strategy_acceptance()
    days = _window_days(days)
    missed = acceptance_misses(row, days=days, limits=limits) if misses is None else misses
    return _stage_lines(missed, _at_size(row, limits), stage_bars(days, limits), limits)


def _stage_lines(missed: dict, best: dict, bars: dict, limits: dict | None = None) -> list[str]:
    """Every missed rule of a window, one sentence each. best is the result at its solved size (_at_size)."""
    name = bars["name"]
    span = _window_words(bars["days"])
    try:
        count = int(float(best.get("trades") or 0))
    except (TypeError, ValueError):
        count = 0
    lines = []
    if "error" in missed:
        return [f"The backtest did not finish, so it did not pass the {name}."]
    if "trade_loss" in missed:
        lines.append(f"{_risk_miss(missed, best, bars)}, so it did not pass the {name}.")
    same = "" if bars["year"] else ", the same as the year"
    if "drawdown" in missed:
        lines.append(f"{_drawdown_miss(missed, best, bars)}{same}, so it did not pass the {name}.")
    if "trades" in missed:
        lines.append(f"The {name} needs at least {bars['min_trades']} trades in {span} ({_trades_source(bars)}). This run took {count}.")
    if "profit" in missed:
        made = f"{_dollars(best.get('net_profit'))}{_size_words(best)}"
        if not bars["use_profit"]:
            lines.append(f"The {name} needs a profit above $0. This run made {made}.")
        else:
            lines.append(
                f"The {name} needs more than ${bars['profit']:,.0f} profit in {span} (a ${bars['year_profit']:,.0f} year at a steady pace). "
                f"This run made {made}."
            )
    if "factor" in missed:
        shown = best.get("profit_factor")
        lines.append(f"The {name} needs a profit factor above {bars['profit_factor']:g}{same}. This run's profit factor is {shown if shown is not None else 'not measured'}.")
    if "win_rate" in missed:
        lines.append(f"{_win_rate_miss(missed, best, bars, limits)}.")
    lines.extend(_shape_lines(missed, best, bars))
    lines.extend(_weekly_lines(missed, best))
    return lines


def _shape_lines(missed: dict, best: dict, bars: dict) -> list[str]:
    """The one-shot rules a window missed (shape_misses), one sentence each with the bar it was held to."""
    from futuresfund.trade_shape import window_text

    ending = "so it was not filed." if bars.get("year", True) else f"so it did not pass the {bars['name']}."
    shape = best.get("shape") if isinstance(best.get("shape"), dict) else {}
    lines = []
    if "bracket" in missed:
        lines.append(
            f"The library keeps a target at least {bars['bracket']:g} times the stop. "
            f"This run's target is {float(missed['bracket']):g} times its stop, {ending}"
        )
    if "stop_cap" in missed:
        cap = stop_ceiling(best, bars)
        micro = " on this micro chart" if cap < float(bars["stop_cap"]) - 1e-9 else " on one contract"
        lines.append(f"The stop may not be above {_dollars(cap)}{micro}. This run's stop is {_dollars(missed['stop_cap'])}, {ending}")
    if "realised" in missed:
        lines.append(
            f"The library keeps an average win at least {bars['realised']:g} times the average loss. "
            f"This run's average win is {float(missed['realised']):g} times its average loss, {ending}"
        )
    if "active_days" in missed:
        lines.append(
            f"The library keeps strategies that trade on at least {bars['active_days']:g} percent of the trading days "
            f"(2 of every 5). This run traded on {float(missed['active_days']):g} percent of them, {ending}"
        )
    if "windows" in missed:
        windows = shape.get("windows") if isinstance(shape.get("windows"), list) else []
        outside = int(_number_or_none(shape.get("outside_window")) or 0)
        if outside > 0:
            lines.append(
                f"This run entered {outside} time{'' if outside == 1 else 's'} outside its windows ({window_text(windows)} New York), {ending}"
            )
        else:
            lines.append(f"The library keeps at most {WINDOWS_MAX} trading windows a day. This run declares {len(windows)}, {ending}")
    if "per_window" in missed:
        lines.append(
            f"The library keeps at most {PER_WINDOW_MAX} entries in a window on one day. "
            f"This run took {int(missed['per_window'])} in one window, {ending}"
        )
    if "per_day" in missed:
        lines.append(f"The library keeps at most {PER_DAY_MAX} entries on one trading day. This run took {int(missed['per_day'])}, {ending}")
    if "retry" in missed:
        count = int(missed["retry"])
        lines.append(
            f"The library keeps a strategy that does not take the same kind of trade again in a window after it won there. "
            f"This run did {count} time{'' if count == 1 else 's'}, {ending}"
        )
    if "holes" in missed:
        count = int(missed["holes"])
        # The chart is named, so the owner knows which export fills the hole (NQ 2m, GC 1m).
        chart = " ".join(part for part in (str(best.get("instrument") or best.get("contract") or "").upper(),
                                           str(best.get("timeframe") or "")) if part)
        lines.append(
            f"The {chart + ' ' if chart else ''}bars of the window tested are missing {count} day session{'' if count == 1 else 's'}, "
            f"and a run across a hole is not the whole story, {ending}"
        )
    return lines

# The label of each miss key. The keys of the rules acceptance no longer checks keep their labels,
# because older ledger lines still hold them.
MISS_NAMES = {
    "error": "did not finish",
    "profit": "profit",
    "trade_loss": "the risk on one trade",
    "drawdown": "drawdown",
    "under_drawdown": "profit under the drawdown",
    "trades": "trade count",
    "pace": "trades a year",
    "factor": "profit factor",
    "win_rate": "win rate",
    "growth": "profit growing over 7, 30, 90, and 365 days",
    "weeks_up": "weeks that made money or were flat",
    "months_up": "months that made money",
    "loss_win": "biggest loss bigger than the biggest win",
    "drawdown_times": "profit too small for its drawdown",
    "best_weeks": "profit from the best five weeks",
    "worst_week": "worst week",
    # The one-shot rules (owner, 2026-12-18).
    "bracket": "target too small for the stop",
    "stop_cap": "stop over the ceiling",
    "realised": "average win too small for the average loss",
    "windows": "entries outside the windows",
    "per_window": "too many entries in a window",
    "per_day": "too many entries in a day",
    "retry": "the same trade again after a win",
    "holes": "a data hole in the window",
    "active_days": "trades on too few days",
}


def acceptance_summary(row: dict | None) -> str:
    """What the tables show for a result that fails. Empty when it passes."""
    return ", ".join(MISS_NAMES.get(name, name) for name in acceptance_misses(row))


def library_pace(row: dict | None) -> bool:
    """Whether this run can be filed on the strategy library.

    130 to 600 trades a year files. More than 600 does not, however large the profit.
    Three trades a week still files when the count is inside that band and the profit
    factor is 3 or more, or the profit and drawdown are near $50,000 and $22,000.
    Two trades does not file.
    """
    yearly = trades_per_year(row)
    if yearly is not None and not in_trade_band(yearly):
        return False
    if tradable(row):
        return True
    found = numbers(row)
    if found is None or found[2] < LIBRARY_PACE_WEEK:
        return False
    weekly = trades_per_week(row)
    if weekly is None or weekly + 1e-9 < LIBRARY_PACE_WEEK:
        return False
    factor = profit_factor_of(row)
    if factor is not None and factor + 1e-9 >= FACTOR_GOAL:
        return True
    return firm_ratio(row)


def result_scale(row: dict | None, account_size: float) -> float:
    """0 is the opposite of the goal. 1 is the chosen number on the strategy library page.

    The profit factor also has to be above the profit factor on that page, and the
    risk on one trade has to fit risk_cap (trade_loss_ok). A result that does not
    report a win rate still uses its profit factor.
    """
    found = numbers(row)
    if found is None or found[2] < 1:
        return 0.0
    limited = _drawdown_goal_scale(found[1], account_size, found[0])
    if limited is not None:
        return _scale_for_trade_count(row, limited)
    goal = scale_goal()
    if not goal:
        return _cap_scale_loss(row, 0.5)
    if goal == "profit_factor":
        factor = profit_factor_of(row)
        reading = _toward_goal(factor, scale_profit_factor()) if factor is not None else 0.0
        return _cap_scale_loss(row, reading)
    if goal == "min_profit":
        return _cap_scale_loss(row, _toward_goal(found[0], scale_min_profit()))
    if goal == "min_trades":
        return _cap_scale_loss(row, _toward_goal(found[2], scale_min_trades()))
    rate = win_rate_percent(row)
    if rate is not None:
        goal = scale_win_rate()
        floor = scale_profit_factor()
        if rate + 1e-9 >= goal:
            reading = 1.0
        else:
            reading = round(min(0.99, max(0.0, rate / goal)), 4)
        factor = profit_factor_of(row)
        if factor is None:
            reading = min(reading, 0.99)
        elif factor <= floor:
            reading = min(reading, round(min(0.99, max(0.0, factor / floor)), 4))
        if not trade_loss_ok(row):
            reading = min(reading, 0.25)
        return round(reading, 4)
    factor = profit_factor_of(row)
    if factor is not None:
        if factor >= FACTOR_GOAL:
            reading = 1.0
        else:
            reading = round(min(0.99, max(0.0, factor / FACTOR_GOAL)), 4)
        return _scale_for_trade_count(row, reading)
    profit, drawdown, _trades = found
    cap = max(research_drawdown_cap(account_size), 1.0)
    score = profit - max(0.0, drawdown - drawdown_goal(profit, account_size))
    if score < 0:
        weight = abs(score) / (abs(score) + cap * 0.25)
        return _scale_for_trade_count(row, round(0.45 * (1.0 - weight), 4))
    if score == 0:
        return _scale_for_trade_count(row, 0.5)
    weight = score / (score + cap)
    return _scale_for_trade_count(row, round(min(0.99, 0.5 + 0.49 * weight), 4))


def _past_drawdown_goal(row: dict | None, account_size: float) -> bool:
    """True when this result's drawdown is past the goal the search aims under. A box that is off sets no goal."""
    found = numbers(row)
    if found is None or not _drawdown_box_on():
        return False
    cap = drawdown_goal(found[0], account_size)
    return cap > 0 and found[1] > cap


def _drawdown_goal_scale(drawdown: float, account_size: float, profit: float = 0.0) -> float | None:
    """None when the drawdown is inside the goal the search aims under.

    Past that line the marker stays below the consistency scores. Closer to the
    line is higher, and it never reaches 0.5.
    """
    cap = drawdown_goal(profit, account_size)
    if not _drawdown_box_on() or cap <= 0 or drawdown <= cap:
        return None
    over = drawdown - cap
    weight = over / (over + cap)
    return round(0.49 * (1.0 - weight), 4)


def _scale_for_trade_count(row: dict | None, reading: float) -> float:
    """Keep a full reward only inside 130 to 600 trades a year. Far outside pulls the marker down."""
    yearly = trades_per_year(row)
    if yearly is None or in_trade_band(yearly):
        return reading
    if yearly > TRADES_YEAR_MAX:
        over = yearly - TRADES_YEAR_MAX
    else:
        over = TRADES_YEAR_MIN - yearly
    weight = over / (over + TRADES_YEAR_MAX)
    return round(max(0.0, reading * (1.0 - weight)), 4)


def next_scale(position: float, row: dict | None, account_size: float, previous: dict | None = None) -> float:
    """Move the marker one result, in either direction.

    A higher win rate moves toward the win rate on the strategy library page.
    The goal also needs the profit factor on that page. A result with no win
    rate still ticks on its profit factor,
    and a result with neither still ticks on profit.
    """
    if scale_goal() != "win_rate" or win_rate_percent(row) is not None or profit_factor_of(row) is not None:
        reading = result_scale(row, account_size)
        before = result_scale(previous, account_size) if previous is not None else None
        try:
            current = float(position)
        except (TypeError, ValueError):
            current = 0.5
        if before is None:
            return reading
        if reading > before + 0.001:
            return round(max(current, reading) if reading < 1 else 1.0, 4)
        if reading < before - 0.001:
            return round(min(current, reading), 4)
        return round(min(1.0, max(0.0, current)), 4)
    found = numbers(row)
    if found is None or found[2] < 1:
        return 0.0
    profit = found[0]
    cap = max(research_drawdown_cap(account_size), 1.0)
    try:
        current = float(position)
    except (TypeError, ValueError):
        current = 0.5
    if profit < 0:
        weight = min(1.0, abs(profit) / cap)
        tick = 0.08 + 0.12 * weight
        return _scale_for_trade_count(row, round(max(0.0, current - tick), 4))
    if profit > 0:
        before = numbers(previous) if previous is not None else None
        improving = before is None or profit > before[0] + 0.5
        weight = min(1.0, profit / cap)
        tick = 0.08 + 0.12 * weight
        if improving:
            return _scale_for_trade_count(row, round(min(0.99, current + tick), 4))
        return _scale_for_trade_count(row, round(max(0.5, current - tick), 4))
    return _scale_for_trade_count(row, round(min(0.5, max(0.0, current)), 4))


def walk_scale(rows: list | None, account_size: float) -> float:
    """Where the marker sits after every result, starting from the middle."""
    position = 0.5
    previous = None
    for row in rows or []:
        position = next_scale(position, row, account_size, previous)
        previous = row
    return position


def research_success(row: dict | None, account_size: float) -> bool:
    """A run the chart can stop on: one that passes acceptance."""
    return passes_acceptance(row)


def profit_to_drawdown(row: dict | None) -> float | None:
    """Profit divided by drawdown. None when the result did not trade."""
    found = numbers(row)
    if found is None or found[2] < 1:
        return None
    profit, drawdown, _trades = found
    if drawdown <= 0:
        return float("inf") if profit > 0 else None
    return profit / drawdown


def ratio_success(row: dict | None) -> bool:
    """A drawdown no more than 30 percent of the profit, and the trade count is not low.

    The trade count is the year's library count from stage_bars (never under four trades), and more
    than 600 trades a year does not count when the span is known. Unknown days are not held against
    the run. The 130-a-year band only steers the search; it does not decide this.
    """
    found = numbers(row)
    if found is None:
        return False
    profit, _drawdown, trades = found
    try:
        fewest = max(stage_bars(None)["min_trades"], MIN_TRADES)
    except Exception:
        fewest = MIN_TRADES
    if profit <= 0 or trades < fewest:
        return False
    yearly = trades_per_year(row)
    if yearly is not None and yearly > TRADES_YEAR_MAX + 1e-9:
        return False
    ratio = profit_to_drawdown(row)
    return ratio is not None and ratio + 1e-9 >= RATIO_FLOOR


def counted_success(row: dict | None, account_size: float) -> bool:
    """A run the engine counts: one that passes acceptance."""
    return passes_acceptance(row)


def within_drawdown(row: dict | None) -> bool:
    """The drawdown is inside the pro account rule."""
    found = numbers(row)
    if found is None:
        return False
    return found[1] <= year_allowance(found[0], float(limits()["size"]))


def tier(row: dict | None) -> int:
    found = numbers(row)
    if found is None:
        return TIER_NONE
    profit, _drawdown, trades = found
    if trades < 1:
        return TIER_NONE
    if trades < MIN_TRADES:
        return TIER_OFF_PACE if profit > 0 else TIER_LOSING
    if profit <= 0 or not within_drawdown(row):
        return TIER_LOSING
    if paced(row) is False:
        return TIER_OFF_PACE
    if not hit_target(row):
        return TIER_SHORT
    return TIER_COUNTS


def acceptable(row: dict | None) -> bool:
    """Hit the target with drawdown inside the pro account rule, at 130 to 600 trades a year."""
    return tier(row) == TIER_COUNTS


NO_RATIO = -1e12   # stands in the search order for the ratio of a row that did not trade; below any real ratio


def research_rank(row: dict | None) -> tuple:
    """Search order. Higher is better. Always the plain tuple (tier, ratio, trades): an int and two floats.

    tier 0: no result, an error, no trades, or fewer than MIN_TRADES trades.
    tier 1: one micro already risks more than risk_cap on a trade, so no size fits the account.
    tier 2: traded and lost.
    tier 3: made money.
    ratio is the number the search steers by: the profit, less the saved drawdown multiple (profit_score), read from the
    row as it is judged today (micro_account.view) and marked down when it trades too rarely (weighed). A row that did
    not trade carries NO_RATIO, so it ranks below every row that traded.
    trades only breaks a tie.
    The window is not known here. A caller that knows it puts "passes acceptance for its window" ahead
    of this key.
    """
    found = numbers(row)
    if found is None or (row or {}).get("error") or (row or {}).get("fatal") or found[2] < 1:
        return (0, NO_RATIO, 0.0)
    trades = float(found[2])
    try:
        from futuresfund.book import strategy_acceptance

        limits = strategy_acceptance()
    except Exception:
        limits = {}
    chosen = micro_account.settings(limits)
    seen = micro_account.view(row, chosen)
    # The second key is the profit less drawdown_times drawdowns (owner, 2026-11-12 the profit; 2026-11-13
    # coupled with a low drawdown, so widening the stop and the take profit to the most is not rewarded), counted
    # against a run that trades too rarely to be filed (weighed, 2026-12-25).
    profit = float(seen.get("net_profit") or 0.0)
    score = weighed(profit_score(seen, drawdown_times(limits)), row, limits)
    if trades < MIN_TRADES:
        return (0, score, trades)
    risk = micro_account.one_risk(seen, chosen)
    if risk is not None and risk > micro_account.risk_cap_of(seen, chosen) + 1e-9:
        return (1, score, trades)
    return (3 if profit > 0 else 2, score, trades)


def rank(row: dict | None) -> tuple:
    """Sort key. Higher is better.

    Acceptable results: the lower drawdown band, then the profit. Paced results under the target: the larger
    profit, then the lower drawdown, so the search climbs to the target. Profitable results outside the pace
    band: the one nearest the band, then the profit. Losers: the smaller loss. Trade count is the last
    component, so it breaks a tie and nothing else.
    """
    found = numbers(row)
    if found is None:
        return (TIER_NONE, 0, -10**12, 0.0, 0)
    profit, drawdown, trades = found
    level = tier(row)
    if level == TIER_COUNTS:
        return (level, -band(drawdown), profit, -drawdown, trades)
    if level == TIER_OFF_PACE:
        return (level, -pace_gap(row), profit, -drawdown, trades)
    return (level, profit, -drawdown, 0.0, trades)


def improved(row: dict | None, previous: dict | None) -> bool:
    """Did this result beat the one before it on the objective?"""
    return rank(row) > rank(previous)


def counts(row: dict | None) -> bool:
    """Acceptable: the profit target inside the trailing drawdown, at 130 to 600 trades a year."""
    return tier(row) == TIER_COUNTS


def best(rows, key=None) -> dict | None:
    """The row that ranks highest, or None when nothing ranks."""
    chosen = None
    for row in rows or []:
        item = key(row) if key else row
        if chosen is None or rank(item) > rank(key(chosen) if key else chosen):
            chosen = row
    return chosen


def pace_text() -> str:
    return f"{TRADES_YEAR_MIN:g} to {TRADES_YEAR_MAX:g} trades a year"


def describe() -> str:
    """One paragraph every desk can quote."""
    risk_cap = micro_account.settings()["risk_cap"]
    return (
        "The research objective: stay inside the account's limits, then the most profit. "
        "Profit and the profit factor count only when their boxes are checked. "
        "Guideline 1 is to flatten every open trade at 16:45 New York. "
        "A trade left open after 16:45 can liquidate the account. "
        f"The risk on one trade may not exceed ${risk_cap:,.0f} at the solved size, and the drawdown may not exceed {drawdown_share_text()}. "
        "There is no maximum on the profit. "
        f"{goal_line()} {acceptance_line()} "
        "That acceptance line is the bar for every agent and every report. "
        "The take profit is larger than the stop loss. "
        "The 7, 30, and 90-day tests use the same rules, with the profit and the trade count pro-rated to their sessions. "
        "Two or three trades is not a strategy that can be tried in the market, however large the profit. "
        "Among results that pass, the higher profit wins. "
        "Trade count only breaks a tie. "
        "A result that never trades is not a result."
    )


# The curve reads the same columns as the engine table.
# Time is the days the test covered. The clock stamp on a row is not a quality.
_CURVE_WEIGHTS = {
    "time": 0.08,
    "profit": 0.24,
    "drawdown": 0.20,
    "factor": 0.12,
    "ratio": 0.12,
    "trades": 0.12,
    "win": 0.12,
}
_CURVE_FLOOR = 0.02
_CURVE_ALPHA = 0.35


def _logistic(value: float, center: float, width: float) -> float:
    """A smooth step from 0 to 1. The middle of the rise is `center`."""
    span = max(abs(width), 1e-6)
    z = max(-12.0, min(12.0, (float(value) - float(center)) / span))
    return 1.0 / (1.0 + math.exp(-z))


def _curve_value(row: dict, *keys: str) -> float | None:
    for key in keys:
        if row.get(key) is None or row.get(key) == "":
            continue
        try:
            return float(row[key])
        except (TypeError, ValueError):
            continue
    return None


def curve_parts(row: dict | None) -> dict[str, float]:
    """Each table column as a smooth 0 to 1 piece. A missing column is left out.

    Profit, factor, ratio, and win rate rise toward the library numbers.
    Drawdown falls as the loss grows past 5 percent of a $50,000 account.
    Trades rise through 60 and fall after 600. Time rises with the days covered,
    and a full year sits near the top of that piece.
    """
    if not isinstance(row, dict):
        return {}
    parts: dict[str, float] = {}
    days = _curve_value(row, "days")
    if days is not None and days >= 0:
        parts["time"] = _logistic(days, 130.0, 50.0)
    profit = _curve_value(row, "net_profit", "profit")
    if profit is not None:
        parts["profit"] = _logistic(profit, 5_000.0, 2_500.0)
    drawdown = _curve_value(row, "max_drawdown", "drawdown")
    if drawdown is not None and drawdown >= 0:
        parts["drawdown"] = 1.0 - _logistic(drawdown, 2_500.0, 1_250.0)
    factor = _curve_value(row, "profit_factor", "factor")
    if factor is not None:
        parts["factor"] = _logistic(max(0.0, factor), 1.1, 0.3)
    ratio = _curve_value(row, "profit_ratio", "ratio")
    if ratio is not None:
        parts["ratio"] = _logistic(max(0.0, ratio), 1.12, 0.3)
    trades = _curve_value(row, "trades")
    if trades is not None and trades >= 0:
        rise = _logistic(trades, 60.0, 20.0)
        fall = 1.0 - _logistic(trades, 600.0, 120.0)
        parts["trades"] = rise * fall
    win = _curve_value(row, "win_rate", "win")
    if win is not None:
        if 0.0 < win <= 1.0:
            win *= 100.0
        parts["win"] = _logistic(win, 40.0, 8.0)
    return parts


def result_curve(row: dict | None) -> float | None:
    """One smooth height for a backtest, from 0 to 1.

    The height is the weighted geometric mean of the columns that are present.
    A one-dollar change moves it a little. It cannot jump at $5,000 or at 40 percent.
    None when the row has none of the columns.
    """
    parts = curve_parts(row)
    if not parts:
        return None
    weight = sum(_CURVE_WEIGHTS[name] for name in parts)
    if weight <= 0:
        return None
    total = 0.0
    for name, value in parts.items():
        clamped = min(1.0 - _CURVE_FLOOR, max(_CURVE_FLOOR, value))
        total += (_CURVE_WEIGHTS[name] / weight) * math.log(clamped)
    return round(math.exp(total), 4)


def smooth_result_curve(rows: list | None, alpha: float = _CURVE_ALPHA) -> list[float]:
    """The curve across results in time order.

    Each new result pulls the line part of the way toward that result.
    A run of better backtests lifts the line. A run of worse ones lowers it.
    Rows with nothing to score are skipped.
    """
    pace = min(1.0, max(0.05, float(alpha)))
    line: list[float] = []
    level = None
    for row in rows or []:
        raw = result_curve(row)
        if raw is None:
            continue
        level = raw if level is None else level + pace * (raw - level)
        line.append(round(level, 4))
    return line


def short() -> str:
    return f"{acceptance_line()} Take profit larger than the stop."


def stamp() -> str:
    """Names the objective and the headquarters figures it reads. When either changes, the notes are ranked again
    and the library is folded again at the next start."""
    from futuresfund.library import OBJECTIVE_TAG

    return f"{OBJECTIVE_TAG}@{profit_target():.0f}/{drawdown_limit():.0f}"

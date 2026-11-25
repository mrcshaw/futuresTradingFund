"""Signals on the full-size chart, trades on the micro (owner, 2026-11-12).

The owner trades small accounts. One full-size contract with a $700 stop loses an account's whole
drawdown in three or four trades, and the three scripts he meant to start breached both of his
accounts in the first week of the last year. So a script is still run on the full-size chart (ES, NQ,
YM, GC), where its volume and price signals were written, but its trades are counted on the micro
contract (MES, MNQ, MYM, MGC). A micro moves point for point with its full-size contract and is worth
a tenth as much: a $1,500 stop on ES is $150 on one MES.

What a result holds
  Every dollar figure of a result on a full-size chart is for ONE micro for each contract the script
  traded: a tenth of the price move, and the micro's commission (micro_commission a side) in place of
  the script's. The search compares these one-micro figures, so a change of size never looks like a
  change in the strategy. The result names the chart the signals came from ("signals_on") and the
  contract the trades are counted on ("trades_on").
  The size is not searched. It is solved: the most micros that keep the risk on one trade at or under
  risk_cap and the drawdown at or under max_fall, never more than max_micros. sized() gives a result's
  size, risk, profit and drawdown at that size under the limits saved today; the acceptance rules and
  the pages read those account dollars.
  The one number the search steers by is the ratio (ratio_of): profit divided by the drawdown. The
  size cancels out of it.

price_run does this for one backtest. view does the same arithmetic on a result that was stored in
full-size dollars before this module existed, from its totals, so old rows are judged and shown the
same way. A contract with no micro on the desk (a micro itself, or any root outside MICRO_OF) keeps
its own dollars and its own size.

The four sizing numbers are saved with the acceptance boxes (book.strategy_acceptance); DEFAULTS
apply when nothing is saved.
"""

from __future__ import annotations

MICRO_OF = {"ES": "MES", "NQ": "MNQ", "YM": "MYM", "GC": "MGC", "RTY": "M2K"}
# A micro is a tenth of its full-size contract.
SHARE = 0.1
# Off (owner, 2026-11-12, later the same day): results are judged in the dollars of the chart they ran on, and
# the owner converts a strategy to the micro himself. price_run leaves the trades as they are, and view shows a
# row stored on the micro in its full-size dollars again.
COUNT_ON_MICRO = False
DEFAULTS = {
    "micro_commission": 1.0,   # dollars a side for one micro
    "risk_cap": 500.0,         # the most one trade may be set to lose, in account dollars
    "max_fall": 1000.0,        # the deepest drawdown one script may have at its size
    "max_micros": 10,          # ten micros are one full-size contract
}
# The commission research charges on the full-size chart (strategy_team.ensure_costs), a side.
SCRIPT_COMMISSION = 5.5
# The owner's first aim: the 100k evaluation, $6,000 before a $3,500 fall, in one month, with a blend
# of four scripts on four markets, each inside max_fall.
EVALUATION_TARGET = 6000.0
BLEND_SCRIPTS = 4
GOAL_MONTHS = 1.0
SESSIONS_A_YEAR = 260.0
# What price_run adds to a result. A row without "trades_on" keeps its own contract's dollars.
ROW_KEYS = (
    "signals_on", "trades_on", "unit_contracts", "unit_risk", "micro_commission", "full_size",
    "micros", "risk", "sized", "ratio",
)


def root_name(instrument) -> str:
    """ES for 'ES', 'es1!' or 'ES 12-26'."""
    text = str(instrument or "").upper().strip()
    for mark in ("1!", "2!"):
        text = text.replace(mark, "")
    parts = text.split()
    return parts[0] if parts else ""


def micro_of(instrument) -> str | None:
    """The micro this contract's trades are counted on, or None when the desk has none for it."""
    return MICRO_OF.get(root_name(instrument))


def signal_root(instrument) -> bool:
    """True for a full-size contract whose trades are counted on its micro."""
    return micro_of(instrument) is not None


def settings(limits: dict | None = None) -> dict:
    """The four sizing numbers: the saved ones, or the defaults. Tests pass limits so the live book is not read."""
    if limits is None:
        try:
            from futuresfund.book import strategy_acceptance

            limits = strategy_acceptance()
        except Exception:
            limits = {}
    found = dict(DEFAULTS)
    for key in DEFAULTS:
        value = _number(limits.get(key)) if isinstance(limits, dict) else None
        if value is None:
            continue
        if value > 0:
            found[key] = int(value) if key == "max_micros" else value
        elif key == "micro_commission" and value == 0:
            found[key] = 0.0
    return found


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _contracts(trade: dict) -> float:
    count = _number(trade.get("size"))
    return abs(count) if count else 1.0


def _count(value: float):
    return int(value) if float(value).is_integer() else round(float(value), 2)


def _times(amount, times):
    return round(amount * times, 2) if amount is not None else None


def unit_trade(trade: dict, point: float, commission: float) -> dict:
    """The trade as one micro for each contract the script traded would have had it.

    The profit before commission is read from the fill prices (slippage is already in them), a tenth of
    it is kept, and the micro's commission is charged on both sides. The worst and best open prices
    (adverse, favorable) carry the entry half of the commission, as the Strategy Tester lists them.
    The engine's own trade is not changed: the copy keeps its result as "full_pnl". A trade with no
    result yet is returned as a plain copy.
    """
    out = dict(trade)
    pnl = _number(trade.get("pnl"))
    if pnl is None:
        return out
    size = _contracts(trade)
    side = 1.0 if trade.get("side") == "long" else -1.0
    entry, leave = _number(trade.get("entry_price")), _number(trade.get("exit_price"))
    # With no prices to read, the result is taken as it stands.
    gross = (leave - entry) * side * float(point) * size if entry is not None and leave is not None else pnl
    paid = gross - pnl               # the script's own commission, both sides
    fee = float(commission) * size   # the micro's commission, one side
    out["full_pnl"] = round(pnl, 2)
    out["pnl"] = round(gross * SHARE - 2 * fee, 2)
    for key, bound in (("adverse", min), ("favorable", max)):
        value = _number(trade.get(key))
        if value is None:
            continue
        out[key] = round(bound(0.0, (value + paid / 2.0) * SHARE) - fee, 2)
    jump = _number(trade.get("jump"))
    if jump is not None:
        out["jump"] = round(jump * SHARE, 2)
    return out


def unit_risk(stop_dollars, contracts: float = 1.0, commission: float = DEFAULTS["micro_commission"], worst_loss=None) -> float | None:
    """What one losing trade is set to cost at one micro a contract: a tenth of the stop plus both commissions.

    A script with no dollar stop is judged on the largest loss it took (worst_loss, a negative number).
    None when there is neither.
    """
    stop = _number(stop_dollars)
    if stop is not None and stop > 0:
        return round((stop * SHARE + 2 * float(commission)) * float(contracts), 2)
    loss = _number(worst_loss)
    if loss is not None and loss < 0:
        return round(-loss, 2)
    return None


def solve_micros(risk, fall, risk_cap: float = DEFAULTS["risk_cap"], max_fall: float = DEFAULTS["max_fall"],
                 max_micros: int = DEFAULTS["max_micros"]) -> int:
    """How many times the one-micro result fits inside the limits: the most that keep the risk on one
    trade at or under risk_cap and the drawdown at or under max_fall, never more than max_micros.

    risk and fall are for one micro a contract. At least 1 comes back: a result that breaks a limit at
    one micro keeps one micro and fails the rule it breaks.
    """
    most = max(1, int(max_micros))
    for amount, limit in ((risk, risk_cap), (fall, max_fall)):
        amount = _number(amount) or 0.0
        if amount > 0:
            most = min(most, int((float(limit) + 1e-9) // amount))
    return max(1, most)


def _script_contracts(row: dict) -> float:
    """The contracts the script trades on each entry: what the engine recorded, else the Contracts setting."""
    recorded = _number(row.get("unit_contracts"))
    if recorded:
        return max(1.0, recorded)
    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    return max(1.0, _number(params.get("trade_contracts")) or 1.0)


def _stop_of(row: dict):
    """The dollar stop the run was set to, on its own chart: the recorded one, else the setting."""
    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    for value in (row.get("stop_dollars"), params.get("stop_dollars")):
        stop = _number(value)
        if stop is not None and stop > 0:
            return stop
    return None


def _worst_loss(row: dict):
    return row.get("held_loser") if row.get("held_loser") is not None else row.get("biggest_loser")


def one_risk(row: dict | None, limits: dict | None = None) -> float | None:
    """What one losing trade is set to cost, in the row's own dollars.

    A row counted on a micro: its recorded one-micro risk, else a tenth of its stop plus the commissions.
    A row on its own contract: its stop times its contracts. With no stop, the largest loss it took.
    """
    if not isinstance(row, dict):
        return None
    if row.get("trades_on"):
        recorded = _number(row.get("unit_risk"))
        if recorded is not None and recorded > 0:
            return recorded
        return unit_risk(_stop_of(row), _script_contracts(row), settings(limits)["micro_commission"], _worst_loss(row))
    stop = _stop_of(row)
    if stop is not None:
        return round(stop * _script_contracts(row), 2)
    loss = _number(_worst_loss(row))
    return round(-loss, 2) if loss is not None and loss < 0 else None


def risk_cap_of(row: dict | None, chosen: dict) -> float:
    """The most one trade of this row may risk: the saved risk_cap, or CL's $10,000 when that is larger
    (research_rules.WIDE_STOP_CAPS, owner 2026-11-18: crude is $1,000 a point)."""
    cap = float(chosen["risk_cap"])
    if not isinstance(row, dict):
        return cap
    from futuresfund.research_rules import wide_stop_cap

    name = str(row.get("instrument") or row.get("contract") or "")
    wide = wide_stop_cap(name) if name else None
    return max(cap, wide) if wide else cap


def _most_times(row: dict, chosen: dict) -> int:
    """The largest multiple of the one-micro result the size limit allows."""
    return max(1, int(chosen["max_micros"] // _script_contracts(row)))


def sized(row: dict | None, limits: dict | None = None) -> dict:
    """The row at the size the account trades it, under the limits saved today.

    {"micros", "times", "risk", "net_profit", "max_drawdown"}. A row counted on a micro is multiplied
    by the solved number ("times"), and "micros" is the micros on each entry. A row on its own contract
    is read as it stands: "times" is 1 and "micros" is None.
    """
    if not isinstance(row, dict):
        return {"micros": None, "times": 1, "risk": None, "net_profit": None, "max_drawdown": None}
    chosen = settings(limits)
    profit, fall = _number(row.get("net_profit")), _number(row.get("max_drawdown"))
    risk = one_risk(row, chosen)
    if not row.get("trades_on"):
        return {"micros": None, "times": 1, "risk": risk, "net_profit": profit, "max_drawdown": fall}
    times = solve_micros(risk, fall, risk_cap_of(row, chosen), chosen["max_fall"], _most_times(row, chosen))
    return {
        "micros": _count(_script_contracts(row) * times),
        "times": times,
        "risk": _times(risk, times),
        "net_profit": _times(profit, times),
        "max_drawdown": _times(fall, times),
    }


def ratio_of(row: dict | None, limits: dict | None = None) -> float | None:
    """Profit divided by the drawdown: the one number the search steers by. The size cancels out of it.

    The drawdown is never counted as less than two losing trades (max_fall over risk_cap of them), and
    on a micro never as less than a tenth of max_fall, because the size stops at max_micros. So the
    ratio times max_fall is what the account makes at the largest size both limits allow, and a short
    run that happened not to fall does not read as a perfect strategy. A losing run is its loss over
    that floor alone: a deeper drawdown never makes a loss look better. None with no profit figure.
    """
    if not isinstance(row, dict):
        return None
    profit = _number(row.get("net_profit"))
    if profit is None:
        return None
    chosen = settings(limits)
    floor = (one_risk(row, chosen) or 0.0) * chosen["max_fall"] / risk_cap_of(row, chosen)
    if row.get("trades_on"):
        floor = max(floor, chosen["max_fall"] / _most_times(row, chosen))
    floor = max(floor, 1.0)
    if profit <= 0:
        return round(profit / floor, 3)
    return round(profit / max(_number(row.get("max_drawdown")) or 0.0, floor), 3)


def _solved(row: dict, chosen: dict) -> dict:
    """The size keys of a row counted on a micro, under these limits."""
    at = sized(row, chosen)
    return {
        "micros": at["micros"],
        "risk": at["risk"],
        "sized": {"net_profit": at["net_profit"], "max_drawdown": at["max_drawdown"]},
        "ratio": ratio_of(row, chosen),
    }


def price_run(trades: list[dict], instrument, stop_dollars, limits: dict | None = None) -> tuple[list[dict], dict | None]:
    """(the trades as one micro a contract, the keys the result gains) for one backtest.

    On a contract with no micro the trades come back untouched and the second value is None.
    "full_size" keeps what the same trades made on the chart's own contract, which is what the
    TradingView Strategy Tester shows for the script on that chart.
    """
    root = root_name(instrument)
    if not COUNT_ON_MICRO or root not in MICRO_OF:
        return trades, None
    from futuresfund.contracts import POINT_VALUE
    from futuresfund.tv_broker import tv_metrics

    chosen = settings(limits)
    commission = chosen["micro_commission"]
    unit = [unit_trade(trade, float(POINT_VALUE[root]), commission) for trade in trades]
    contracts = max((_contracts(trade) for trade in trades), default=1.0)
    figures, full = tv_metrics(unit), tv_metrics(trades)
    gained = {
        "signals_on": root,
        "trades_on": MICRO_OF[root],
        "unit_contracts": _count(contracts),
        "unit_risk": unit_risk(stop_dollars, contracts, commission, figures.get("held_loser")),
        "micro_commission": commission,
        "full_size": {"net_profit": full.get("net_profit"), "max_drawdown": full.get("max_drawdown")},
    }
    gained.update(_solved({**figures, **gained}, chosen))
    return unit, gained


def _tenth(value):
    number = _number(value)
    return round(number * SHARE, 2) if number is not None else value


def view(row: dict | None, limits: dict | None = None) -> dict | None:
    """A stored result as it is judged and shown today. The stored row is not changed.

    A row counted on a micro gets its size, risk and ratio again under the limits saved today.
    A row stored in full-size dollars on a chart that has a micro (filed before 2026-11-12) is re-priced
    from its totals first: a tenth of every dollar figure, the script's commission taken back out of the
    profit and the micro's charged. It is marked "repriced", because its profit factor, win rate and
    weeks are kept as stored and would move a little if the trades were counted again; "full_size" keeps
    the profit and drawdown as filed. A row on a contract with no micro only gains its risk and ratio.
    """
    if not isinstance(row, dict):
        return row
    chosen = settings(limits)
    out = dict(row)
    if not COUNT_ON_MICRO:
        return _as_filed(out, chosen)
    root = root_name(row.get("signals_on") or row.get("instrument") or row.get("contract") or "")
    profit = _number(row.get("net_profit"))
    if not row.get("trades_on") and root in MICRO_OF and profit is not None:
        commission = chosen["micro_commission"]
        contracts = _script_contracts(row)
        sides = 2 * (_number(row.get("trades")) or 0.0) * contracts
        out["full_size"] = {"net_profit": row.get("net_profit"), "max_drawdown": row.get("max_drawdown")}
        out["net_profit"] = round((profit + SCRIPT_COMMISSION * sides) * SHARE - commission * sides, 2)
        for key in ("max_drawdown", "biggest_winner", "biggest_loser", "held_loser", "gross_profit", "gross_loss"):
            if row.get(key) is not None:
                out[key] = _tenth(row[key])
        if isinstance(row.get("dips"), list):
            out["dips"] = [[_tenth(pair[0]), _tenth(pair[1])] for pair in row["dips"]
                           if isinstance(pair, (list, tuple)) and len(pair) == 2]
        if isinstance(row.get("spans"), dict):
            out["spans"] = {
                name: ({key: (_tenth(value) if key in ("net_profit", "biggest_winner", "biggest_loser", "held_loser") else value)
                        for key, value in span.items()} if isinstance(span, dict) else span)
                for name, span in row["spans"].items()
            }
        if isinstance(row.get("weekly"), dict):
            weekly = dict(row["weekly"])
            for key in ("worst_week", "median_week", "best_week"):
                if weekly.get(key) is not None:
                    weekly[key] = _tenth(weekly[key])
            if isinstance(weekly.get("by_week"), dict):
                weekly["by_week"] = {week: _tenth(value) for week, value in weekly["by_week"].items()}
            out["weekly"] = weekly
        out.update({
            "signals_on": root,
            "trades_on": MICRO_OF[root],
            "unit_contracts": _count(contracts),
            "micro_commission": commission,
            "repriced": True,
        })
        out["unit_risk"] = unit_risk(_stop_of(row), contracts, commission, _worst_loss(out))
    if out.get("trades_on"):
        out.update(_solved(out, chosen))
    elif profit is not None:
        out["risk"] = one_risk(out, chosen)
        out["ratio"] = ratio_of(out, chosen)
    return out


def _as_filed(out: dict, chosen: dict) -> dict:
    """A row in the dollars of the chart it ran on. A row counted on the micro while that was on gets its
    full-size profit and drawdown back (full_size); its other figures stay as they were counted."""
    full = out.get("full_size") if isinstance(out.get("full_size"), dict) else {}
    if out.get("trades_on") and full.get("net_profit") is not None:
        out["net_profit"] = full.get("net_profit")
        out["max_drawdown"] = full.get("max_drawdown")
        out["was_micro"] = True
    for key in ("trades_on", "signals_on", "micros", "sized", "unit_risk", "unit_contracts", "micro_commission", "repriced"):
        out.pop(key, None)
    if _number(out.get("net_profit")) is not None:
        out["risk"] = one_risk(out, chosen)
        out["ratio"] = ratio_of(out, chosen)
    return out


def account_dollars(row: dict | None, key: str, limits: dict | None = None):
    """A row's profit ('net_profit') or drawdown ('max_drawdown') in the dollars the account sees: at its solved size."""
    return sized(row, limits).get(key)


def months_to_pass(row: dict | None, days: float | None = None, limits: dict | None = None) -> float | None:
    """Months a blend of four scripts like this one needs to make the evaluation's $6,000.

    The row's profit at its solved size is taken as a year's (or as the profit of days sessions when
    given), four of them are added, and the target is divided by what they make in a month.
    None when the row made no profit.
    """
    profit = account_dollars(row, "net_profit", limits)
    if profit is None or profit <= 0:
        return None
    if not COUNT_ON_MICRO and isinstance(row, dict) and root_name(row.get("instrument") or row.get("contract") or "") in MICRO_OF:
        # The owner trades a full-size chart's script on its micro: a tenth of its dollars.
        profit *= SHARE
    sessions = _number(days) or SESSIONS_A_YEAR
    monthly = profit * (SESSIONS_A_YEAR / sessions) / 12.0
    return round(EVALUATION_TARGET / (BLEND_SCRIPTS * monthly), 1)


def goal_ratio(limits: dict | None = None) -> float:
    """The ratio a script needs on a year for a blend of four to pass the evaluation in one month: 18 with a $1,000 drawdown."""
    yearly = EVALUATION_TARGET / BLEND_SCRIPTS / GOAL_MONTHS * 12.0
    return round(yearly / settings(limits)["max_fall"], 2)


def size_text(row: dict | None, limits: dict | None = None) -> str:
    """'2 MES' for a row counted on a micro, or '' for one on its own contract."""
    if not isinstance(row, dict) or not row.get("trades_on"):
        return ""
    return f"{sized(row, limits)['micros']} {row['trades_on']}"

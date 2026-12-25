"""Account-percent risk used by every research backtest.

The stop, the take profit, and the trail are a percent of the account. The
engine turns that percent into dollars from the account size. The point value
follows the contract, so the same percent is the same share of the account on
NQ, ES, and gold. The risk manager reads the last hour of completed backtests
and suggests a fix for the problem that shows up most. Apply adds that line to
the research guide. Deny leaves the guide as it is.
"""

from __future__ import annotations

import contextvars
import json
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from futuresfund.safe_write import write_text

# Dollars on the full-size chart, where the script runs. The trades are counted on the micro, a tenth of them.
# The take profit is 2.0 times the stop: a script given these opens on a 2-to-1 bracket, the floor of the pair
# rule (research_rules.TARGET_MULTIPLES; owner, 2026-12-18), so the opening run keeps its own pair.
RISK_DEFAULTS = {
    "stop_dollars": 500.0,
    "tp_dollars": 1000.0,
    "use_trail": False,
    "trail_pct": 50.0,
    "trail_step_amt": 500.0,
    "trail_step_pct": 50.0,
    "trail_min_dollars": 1000.0,
}
STOP_PCT_CAP = 2.0   # STOP_CAP as a percent of the $50,000 account
TP_PCT_CAP = float("inf")  # the pair rule (research_rules.hold_reward) holds the take profit at 2.0 to 3.0 times the stop
# The largest stop on one full-size contract, anywhere (owner, 2026-12-18: "stop should be no more than 1000"): $100 on one micro.
STOP_CAP = 1000.0
TP_CAP = float("inf")
# The desk stop under every live trade, in dollars a contract. The traders still send full-size orders,
# so it does not follow the research cap (owner, 2026-11-12).
LIVE_STOP_CAP = 700.0
# The copy the desk's own traders run (live_trading.live_script) keeps the values it traded before the
# micro workflow: a $700 cap, a $700 stop and $1,500 take profit where the script sets none, and the
# old $250 and $500 opening of a converted or added exit. Research uses the values above.
LIVE_RISK_DEFAULTS = {**RISK_DEFAULTS, "stop_dollars": 700.0, "tp_dollars": 1500.0}
LIVE_STOP_PCT_CAP = 1.4
LIVE_OPENING = (250, 500)
_LIVE = contextvars.ContextVar("risk_style_live_copy", default=False)


@contextmanager
def live_copy():
    """Inside this block the run copy is built with the live values, not the research ones."""
    token = _LIVE.set(True)
    try:
        yield
    finally:
        _LIVE.reset(token)


def is_live() -> bool:
    return _LIVE.get()


def stop_cap(root: str | None = None) -> float:
    """The largest dollar stop on this chart: STOP_CAP on a full-size contract, a tenth of it on a micro, never more
    on any instrument (the owner's cap, 2026-12-18); LIVE_STOP_CAP inside live_copy(). With no root, the contract
    of the search that is running."""
    if _LIVE.get():
        return LIVE_STOP_CAP
    from futuresfund.research_rules import MICRO_SCALE, is_micro, wide_stop_cap

    cap = min(wide_stop_cap(root) or STOP_CAP, STOP_CAP)
    return round(cap * MICRO_SCALE, 2) if is_micro(root) else cap


def stop_pct_cap() -> float:
    return LIVE_STOP_PCT_CAP if _LIVE.get() else STOP_PCT_CAP


def risk_defaults() -> dict:
    """The stop and take profit filled in where a script sets none: RISK_DEFAULTS, or the live ones.

    On a micro chart the research dollars are a tenth (owner, 2026-11-14), to fit that chart's scale."""
    if _LIVE.get():
        return LIVE_RISK_DEFAULTS
    from futuresfund.research_rules import MICRO_SCALE, is_micro

    if not is_micro():
        return RISK_DEFAULTS
    dollars = ("stop_dollars", "tp_dollars", "trail_step_amt", "trail_min_dollars")
    return {key: (round(value * MICRO_SCALE, 2) if key in dollars else value) for key, value in RISK_DEFAULTS.items()}

GUIDE_PATH = Path(__file__).resolve().parent / "researchNotes" / "how_to_research.md"
SUGGESTIONS_PATH = Path(__file__).resolve().parent / "researchNotes" / "risk_suggestions.json"
HOUR_SECONDS = 3600
_LOCK = threading.Lock()
_ISSUE_ORDER = ("loss-past-stop", "drawdown-before-profit", "losing-and-too-many-trades")
_PROPOSED = {
    "loss-past-stop": (
        "Do not raise the stop to cover a fill that went past it. "
        "A result whose risk on one trade is above the limit on the strategy library page stays off the list. "
        "A fill past a stop set inside it is fine. "
        f"On the full-size chart the stop starts at ${RISK_DEFAULTS['stop_dollars']:,.0f} and rises to ${STOP_CAP:,.0f}."
    ),
    "drawdown-before-profit": (
        "When a run's drawdown goes past the limit on the strategy library page, try the trail before raising the stop. "
        "use_trail true keeps 50 percent of the peak, starts after 2 percent of the account, "
        "and tightens by 50 percent every 1 percent of the account. "
        f"The stop on the full-size chart caps at ${STOP_CAP:,.0f} and the take profit stays inside how far an average session moves."
    ),
    "losing-and-too-many-trades": (
        "On a losing script with more than 600 trades a year, tighten the entry before moving the stop "
        f"or the take profit. On the full-size chart the stop starts at ${RISK_DEFAULTS['stop_dollars']:,.0f} "
        "and the take profit starts above it."
    ),
}
_REASON = {
    "loss-past-stop": "The risk on one trade was above the limit on the strategy library page.",
    "drawdown-before-profit": "The drawdown went past the limit on the strategy library page.",
    "losing-and-too-many-trades": "The run lost money and traded more than 600 times a year.",
}


def point_value(root: str) -> float:
    """Dollars per point for this contract. An unknown root uses the ES value."""
    from futuresfund.contracts import POINT_VALUE, root_of

    return float(POINT_VALUE.get(root_of(root or "ES"), 50))


def merge_risk(inputs: dict | None, root: str, source: str | None = None) -> dict:
    """The settings for this run, with the dollar risk filled in where the script did not set it.

    source is the script as written. A risk input it declares keeps the script's
    own default, so a run on original settings is the run TradingView shows.
    """
    merged = dict(inputs or {})
    declared = declared_inputs(source)
    for key, value in risk_defaults().items():
        if merged.get(key) in (None, "") and key not in declared:
            merged[key] = value
    merged["pv"] = point_value(root)
    merged["_risk_style"] = True
    given = inputs or {}
    stop_pct = _number(given.get("stop_pct"))
    target_pct = _number(given.get("tp_pct"))
    if stop_pct is not None:
        merged["stop_pct"] = min(float(stop_pct), stop_pct_cap())
        merged["stop_dollars"] = _account_size() * merged["stop_pct"] / 100.0
    if target_pct is not None:
        merged["tp_pct"] = min(float(target_pct), TP_PCT_CAP)
        merged["tp_dollars"] = _account_size() * merged["tp_pct"] / 100.0
    stop = _number(merged.get("stop_dollars"))
    target = _number(merged.get("tp_dollars"))
    # The cap of the chart the run is on: $1,000 full-size, $100 on a micro, whether the stop was given in dollars
    # or as a percent of the account (2 percent is $1,000, ten times a micro's cap); the percent follows it down.
    cap = stop_cap(root)
    if stop is not None and stop > cap:
        merged["stop_dollars"] = cap
        if stop_pct is not None:
            merged["stop_pct"] = round(cap / _account_size() * 100.0, 4)
    if target_pct is None and target is not None and target > TP_CAP:
        merged["tp_dollars"] = TP_CAP
    return merged


_INPUT_NAME = re.compile(r"(?m)^\s*(?:(?:var|varip|simple|const|int|float|bool)\s+)*(\w+)\s*=\s*input(?:\.\w+)?\s*\(")


def declared_inputs(source: str | None) -> set[str]:
    """The names the script declares with input()."""
    return set(_INPUT_NAME.findall(source or ""))


def _account_size() -> float:
    try:
        from futuresfund.learn import ACCOUNT_SIZE

        return float(ACCOUNT_SIZE)
    except Exception:
        return 50000.0


def note_risk(row: dict, filename: str, title: str, now: float | None = None) -> str | None:
    """Remember this completed backtest, then suggest a fix for the most common problem in the last hour."""
    if not isinstance(row, dict) or row.get("net_profit") is None or row.get("error") or row.get("fatal"):
        return None
    stamp = time.time() if now is None else float(now)
    with _LOCK:
        data = _read()
        data["runs"].append({"at": stamp, "stats": _stats(row, filename, title)})
        message, _changed = _review(data, stamp)
        _write(data)
        return message


def look(now: float | None = None) -> tuple[str | None, list[dict]]:
    """Read the last hour and return a new suggestion message plus the current list."""
    stamp = time.time() if now is None else float(now)
    with _LOCK:
        data = _read()
        message, changed = _review(data, stamp)
        if changed:
            _write(data)
        return message, [dict(item) for item in data["suggestions"]]


def suggestions(now: float | None = None) -> list[dict]:
    _, rows = look(now)
    return rows


def apply(suggestion_id: str) -> dict:
    """Add the suggested line to the research guide."""
    with _LOCK:
        data = _read()
        found = _find(data, suggestion_id)
        sentence = str(found.get("proposed") or "").strip()
        if sentence and found.get("status") != "applied":
            _add_guideline(sentence)
        found["status"] = "applied"
        _write(data)
        return dict(found)


def approve(suggestion_id: str) -> dict:
    """The earlier name for apply."""
    return apply(suggestion_id)


def deny(suggestion_id: str, now: float | None = None) -> dict:
    """Leave the research guide unchanged, mark denied, and wait an hour before the next suggestion."""
    stamp = time.time() if now is None else float(now)
    with _LOCK:
        data = _read()
        found = _find(data, suggestion_id)
        if found.get("status") != "applied":
            found["status"] = "denied"
            data["last_suggestion_at"] = stamp
            _write(data)
        return dict(found)


def _review(data: dict, now: float) -> tuple[str | None, bool]:
    """Generate a new suggestion at most once an hour.

    A pending or applied line stays as it is. A denied line can be suggested again
    after the hour, from the backtests in that new hour.
    """
    changed = False
    if _refresh_pending(data):
        changed = True
    fresh = [run for run in data["runs"] if _number(run.get("at")) is not None and now - float(run["at"]) <= HOUR_SECONDS]
    if len(fresh) != len(data["runs"]):
        data["runs"] = fresh
        changed = True

    last_at = _number(data.get("last_suggestion_at")) or 0.0
    if now - last_at < HOUR_SECONDS:
        return None, changed

    counts: dict[str, list[dict]] = {issue: [] for issue in _ISSUE_ORDER}
    for run in fresh:
        stats = run.get("stats") if isinstance(run.get("stats"), dict) else {}
        for issue in _issues(stats):
            counts[issue].append(run)

    waiting = {
        _issue_of(item)
        for item in data["suggestions"]
        if item.get("status") in {"applied", "approved", "pending"}
    }
    ranked = sorted(
        (issue for issue, runs in counts.items() if runs),
        key=lambda issue: (-len(counts[issue]), _ISSUE_ORDER.index(issue)),
    )
    chosen = next((issue for issue in ranked if issue not in waiting), None)
    if chosen is None:
        return None, changed

    idea = _pack(chosen, counts[chosen], len(fresh))
    if any(item.get("id") == chosen for item in data["suggestions"]):
        idea["id"] = f"{chosen}-{int(now)}"
    data["suggestions"].append(idea)
    data["last_suggestion_at"] = now
    return idea["message"], True


def _trade_loss_cap() -> float:
    """The most one trade may be set to lose at the solved size: the box on the strategy library page."""
    from futuresfund.micro_account import settings

    return float(settings()["risk_cap"])


def _drawdown_allowance(profit: float) -> float:
    """The deepest drawdown a script may have at its solved size: the box on the strategy library page."""
    from futuresfund.micro_account import settings

    return float(settings()["max_fall"])


def _issues(stats: dict) -> list[str]:
    found = []
    from futuresfund.micro_account import account_dollars, view
    from futuresfund.objective import trade_loss_ok

    # Judged as the acceptance judges it: on the micro, at the solved size.
    shown = view(stats)
    if not trade_loss_ok(shown, _trade_loss_cap()):
        found.append("loss-past-stop")
    profit = _number(stats.get("net_profit"))
    drawdown = _number(account_dollars(shown, "max_drawdown"))
    if drawdown is not None and drawdown > _drawdown_allowance(profit or 0.0):
        found.append("drawdown-before-profit")
    yearly = stats.get("trades_per_year")
    if profit is not None and profit <= 0 and isinstance(yearly, (int, float)) and not isinstance(yearly, bool) and yearly > 600:
        found.append("losing-and-too-many-trades")
    return found


def _issue_of(item: dict) -> str:
    issue = str(item.get("issue") or item.get("id") or "")
    if issue in _PROPOSED:
        return issue
    for name in _ISSUE_ORDER:
        if issue == name or issue.startswith(f"{name}-"):
            return name
    return issue


def _proposed(issue: str) -> str:
    """The suggestion sentence. The drawdown line uses the box on the strategy library page."""
    if issue == "drawdown-before-profit":
        from futuresfund.objective import drawdown_share_text

        share = drawdown_share_text()
        return (
            f"When a run draws down past {share}, try the trail before raising the stop. "
            "use_trail true keeps 50 percent of the peak, starts after 2 percent of the account, "
            "and tightens by 50 percent every 1 percent of the account. "
            f"The stop on the full-size chart caps at ${STOP_CAP:,.0f} and the take profit stays inside how far an average session moves."
        )
    return _PROPOSED.get(issue, "")


def _reason(issue: str) -> str:
    if issue == "drawdown-before-profit":
        from futuresfund.objective import drawdown_share_text

        return f"Drawdown went past {drawdown_share_text()}."
    return _REASON.get(issue, "")


def _refresh_pending(data: dict) -> bool:
    """A waiting card uses the current sentence, so Apply does not write an old dollar stop."""
    changed = False
    for item in data["suggestions"]:
        if item.get("status") != "pending":
            continue
        issue = _issue_of(item)
        sentence = _proposed(issue)
        if not sentence:
            continue
        stats = item.get("stats") if isinstance(item.get("stats"), dict) else {}
        justification = _because(stats, _reason(issue)) if stats else str(item.get("justification") or "")
        if item.get("proposed") == sentence and item.get("justification") == justification:
            continue
        item["issue"] = issue
        item["proposed"] = sentence
        item["justification"] = justification
        item["message"] = f"Suggestion for the research guide: {sentence} {justification}".strip()
        changed = True
    return changed


def _pack(issue: str, runs: list[dict], hour_count: int) -> dict:
    stats = _hour_stats(runs, hour_count)
    proposed = _proposed(issue)
    justification = _because(stats, _reason(issue))
    return {
        "id": issue,
        "issue": issue,
        "proposed": proposed,
        "justification": justification,
        "stats": stats,
        "status": "pending",
        "message": f"Suggestion for the research guide: {proposed} {justification}",
    }


def _hour_stats(runs: list[dict], hour_count: int) -> dict:
    stats = {"hour_runs": hour_count, "issue_runs": len(runs)}
    rows = [run.get("stats") or {} for run in runs]

    def pick(key: str, choose):
        values = [_number(row.get(key)) for row in rows]
        values = [value for value in values if value is not None]
        if values:
            stats[key] = choose(values)

    pick("biggest_loser", min)
    pick("held_loser", min)
    pick("max_drawdown", max)
    pick("net_profit", min)
    pick("trades_per_year", max)
    sample = rows[0] if rows else {}
    for key in ("script", "file", "timeframe", "instrument", "trades", "win_rate", "profit_factor"):
        if sample.get(key) is not None:
            stats[key] = sample[key]
    if any(row.get("trades_on") for row in rows):
        stats["one_micro"] = True
    names = []
    for row in rows:
        name = row.get("script")
        if name and name not in names:
            names.append(str(name))
        if len(names) == 3:
            break
    if names:
        stats["scripts"] = names
    return stats


def _because(stats: dict, reason: str) -> str:
    parts = [
        f"In the last hour, {stats.get('issue_runs')} of {stats.get('hour_runs')} completed backtests had this problem",
        reason,
    ]
    names = stats.get("scripts") or []
    if names:
        extra = stats.get("issue_runs", 0) - len(names)
        shown = ", ".join(names)
        if extra > 0:
            shown += f", and {extra} more"
        parts.append(shown)
    for label, key in (
        ("worst profit", "net_profit"),
        ("worst drawdown", "max_drawdown"),
        ("most trades a year", "trades_per_year"),
        ("largest loss", "biggest_loser"),
    ):
        if stats.get(key) is not None:
            parts.append(f"{label} {stats[key]}")
    if stats.get("one_micro"):
        parts.append("The dollars are for one micro for each contract the script trades")
    return ". ".join(str(part) for part in parts) + "."


def _find(data: dict, suggestion_id: str) -> dict:
    found = next((item for item in data["suggestions"] if item.get("id") == suggestion_id), None)
    if found is None:
        raise KeyError(suggestion_id)
    return found


def _stats(row: dict, filename: str, title: str) -> dict:
    from futuresfund.micro_account import ROW_KEYS
    from futuresfund.objective import trades_per_year

    stats = {"script": title or filename, "file": filename}
    for key in ("timeframe", "instrument", "net_profit", "max_drawdown", "trades", "win_rate", "profit_factor", "biggest_loser", "held_loser", "stop_dollars", "days", *ROW_KEYS):
        if row.get(key) is not None:
            stats[key] = row.get(key)
    yearly = trades_per_year(row)
    if yearly is not None:
        stats["trades_per_year"] = yearly
    return stats


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _read() -> dict:
    try:
        data = json.loads(SUGGESTIONS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    suggestions = data.get("suggestions")
    runs = data.get("runs")
    return {
        "suggestions": [row for row in suggestions if isinstance(row, dict)] if isinstance(suggestions, list) else [],
        "runs": [row for row in runs if isinstance(row, dict)] if isinstance(runs, list) else [],
        "last_suggestion_at": _number(data.get("last_suggestion_at")) or 0.0,
    }


def _write(data: dict) -> None:
    SUGGESTIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_text(
        SUGGESTIONS_PATH,
        json.dumps({
            "suggestions": data.get("suggestions") or [],
            "runs": data.get("runs") or [],
            "last_suggestion_at": _number(data.get("last_suggestion_at")) or 0.0,
        }, indent=2),
    )


def _add_guideline(sentence: str) -> None:
    try:
        text = GUIDE_PATH.read_text(encoding="utf-8")
    except OSError:
        text = ""
    if sentence in text:
        return
    heading = "Risk adjustments"
    if heading not in text:
        text = text.rstrip() + f"\n\n{heading}\n{sentence}\n"
    else:
        text = text.rstrip() + f"\n{sentence}\n"
    GUIDE_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_text(GUIDE_PATH, text)

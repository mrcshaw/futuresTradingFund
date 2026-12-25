"""The live futures strategy: one timeframe, one direction, and whether alerts may trade it."""

from __future__ import annotations

import json
import re
from pathlib import Path

from futuresfund.book import load, save
from futuresfund.contracts import root_of
from futuresfund.crosstrade import trade_side
from futuresfund.research import active_rules

TIMEFRAMES = {
    "1m": "1 minute",
    "2m": "2 minutes",
    "5m": "5 minutes",
    "15m": "15 minutes",
    "30m": "30 minutes",
    "1h": "1 hour",
    "4h": "4 hours",
    "1D": "1 day",
}

_ALIASES = {
    "1": "1m", "1m": "1m", "1min": "1m", "1minute": "1m",
    "2": "2m", "2m": "2m", "2min": "2m",
    "5": "5m", "5m": "5m", "5min": "5m",
    "15": "15m", "15m": "15m", "15min": "15m",
    "30": "30m", "30m": "30m", "30min": "30m",
    "60": "1h", "60m": "1h", "1h": "1h", "1hr": "1h", "1hour": "1h",
    "240": "4h", "240m": "4h", "4h": "4h", "4hr": "4h",
    "d": "1D", "1d": "1D", "1day": "1D", "day": "1D", "daily": "1D",
}


def normalize_timeframe(value: str) -> str:
    key = str(value or "").strip().lower().replace(" ", "")
    found = _ALIASES.get(key)
    if not found:
        raise ValueError("Timeframe must be 1m, 2m, 5m, 15m, 30m, 1h, 4h, or 1D.")
    return found


def same_direction(left: str, right: str) -> bool:
    return trade_side(left or "") == trade_side(right or "")


def meeting_decision(current: str, new_rating: str) -> str:
    """Keep when the new rating has the same side. Adjust when it flips or goes flat."""
    return "keep" if same_direction(current, new_rating) else "adjust"


def get_strategy() -> dict | None:
    strategy = load().get("strategy")
    return strategy if isinstance(strategy, dict) else None


def lead_script() -> dict | None:
    """The script on headquarters. A meeting choice stays until the next meeting. Otherwise the best study."""
    book = load()
    strategy = book.get("strategy") if isinstance(book.get("strategy"), dict) else {}
    if strategy.get("last_meeting"):
        chosen = book.get("headquarters_meeting")
        if isinstance(chosen, dict) and chosen.get("pine"):
            chosen = dict(chosen)
            chosen["pine"] = _legal_defaults(chosen["pine"])
            return chosen
    research = book.get("headquarters_research")
    if isinstance(research, dict) and research.get("engine") == "backtrader" and research.get("pine"):
        research = dict(research)
        research["pine"] = _legal_defaults(research["pine"])
        return research
    stored = _best_saved_strategy(strategy)
    return stored


def remember_meeting(item: dict | None) -> None:
    """The meeting's choice replaces the research stand-in until the next meeting."""
    if not item or not item.get("pine"):
        return
    backtest = item.get("backtest") or {}
    book = load()
    book["headquarters_meeting"] = {
        "id": item.get("id"),
        "title": item.get("title"),
        "formula": item.get("formula") or "",
        "pine": item.get("pine") or "",
        "net_profit": backtest.get("net_profit"),
        "max_drawdown": backtest.get("max_drawdown"),
        "trades": backtest.get("trades"),
        "timeframe": item.get("timeframe") or "5m",
        "take_profit": item.get("take_profit"),
        "source": "meeting",
        "passed": bool(item.get("proven")),
    }
    save(book)


def remember_research(row: dict, filename: str, title: str) -> None:
    """Keep headquarters on the best study under the objective until a meeting decides."""
    book = load()
    strategy = book.get("strategy") if isinstance(book.get("strategy"), dict) else {}
    if strategy.get("last_meeting"):
        return
    if str(row.get("engine") or row.get("runner") or "") != "backtrader":
        return
    note = str(row.get("note") or "")
    if row.get("blocked") or int(row.get("trades") or 0) < 1:
        return
    if "price rule" in note or "not substituted" in note or "cannot enter" in note:
        return
    current = book.get("headquarters_research")
    # The score reads only the numbers, so a run that does not beat headquarters is not rendered as a script.
    if isinstance(current, dict) and _score(current) >= _score(_candidate_numbers(row, filename, title)):
        return
    candidate = _candidate(row, filename, title)
    if not candidate or not candidate.get("pine"):
        return
    if isinstance(current, dict) and _score(current) >= _score(candidate):
        return
    book["headquarters_research"] = candidate
    if isinstance(strategy, dict) and candidate.get("timeframe"):
        strategy = dict(strategy)
        strategy["timeframe"] = candidate["timeframe"]
        book["strategy"] = strategy
    save(book)


def absorb_research_notes() -> None:
    """Read finished studies once so headquarters is current before the next attempt."""
    notes = Path(__file__).resolve().parent / "researchNotes"
    if not notes.is_dir():
        return
    book = load()
    strategy = book.get("strategy") if isinstance(book.get("strategy"), dict) else {}
    if strategy.get("last_meeting"):
        return
    book.pop("headquarters_research", None)
    best = None
    changed = False
    for path in notes.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        row = data.get("best") if isinstance(data.get("best"), dict) else {}
        if not row or _stand_in(row):
            continue
        if str(row.get("engine") or row.get("runner") or "") != "backtrader":
            continue
        candidate = _candidate(row, str(data.get("file") or path.stem), str(data.get("title") or path.stem))
        if not candidate or not candidate.get("pine"):
            continue
        if best is None or _score(candidate) > _score(best):
            best = candidate
            changed = True
    if best:
        book["headquarters_research"] = best
        if isinstance(strategy, dict) and best.get("timeframe"):
            strategy = dict(strategy)
            strategy["timeframe"] = best["timeframe"]
            book["strategy"] = strategy
    if changed or "headquarters_research" not in book:
        save(book)


_STAND_INS = {"donchian", "ema_cross", "rsi_revert", "vwap_side", "bollinger", "macd", "poc_pullback", "supertrend"}
_LEADER_CACHE: dict = {"stamp": None, "rows": None}
_LEADER_FILE_CACHE: dict[str, tuple[int, dict | None]] = {}


def _stand_in(row: dict) -> bool:
    note = str(row.get("note") or "")
    if "price rule" in note or "not substituted" in note or "cannot enter" in note:
        return True
    runner = str(row.get("runner") or "")
    return runner in _STAND_INS


def book_account(strategy: dict | None) -> str:
    """The account already stored on the book, otherwise the first configured name, otherwise paper."""
    named = str((strategy or {}).get("account") or "").strip()
    if named:
        return named
    from futuresfund.config import prop_accounts

    configured = sorted(prop_accounts())
    return configured[0] if configured else "paper"


def consistent_leaders(limit: int = 3) -> list[dict]:
    """The headquarters leaders: studies whose best result passes the acceptance on the strategy library page,
    judged as research judges it today (on the micro, at the solved size; micro_account.view). The highest
    profit / drawdown first (objective.research_rank).

    How many charts finished green is shown, not ranked. A stand-in price rule is not included. The
    account number is not part of the ranking.
    """
    from futuresfund.objective import research_rank as rank

    notes = Path(__file__).resolve().parent / "researchNotes"
    stamp = _notes_stamp(notes)
    cached = _LEADER_CACHE.get("rows")
    if _LEADER_CACHE.get("stamp") == stamp and cached is not None:
        return [dict(row) for row in cached[:limit]]
    ranked: dict[str, dict] = {}
    if notes.is_dir():
        for path in notes.glob("*.json"):
            row = _leader_row(path)
            if row is None:
                continue
            key = str(row["title"]).strip().lower()
            current = ranked.get(key)
            if current is None or rank(row) > rank(current):
                ranked[key] = row
    rows = sorted(ranked.values(), key=rank, reverse=True)
    _LEADER_CACHE["stamp"] = stamp
    _LEADER_CACHE["rows"] = rows
    return [dict(row) for row in rows[:limit]]


def _notes_stamp(notes: Path) -> tuple:
    """Changes when a study is added, removed, or rewritten. A rewrite alone does not move the folder's own time."""
    if not notes.is_dir():
        return (0, 0, 0)
    latest = 0
    count = 0
    for path in notes.glob("*.json"):
        try:
            latest = max(latest, path.stat().st_mtime_ns)
        except OSError:
            continue
        count += 1
    return (notes.stat().st_mtime, latest, count)


def _leader_row(path: Path) -> dict | None:
    key = str(path)
    try:
        modified = path.stat().st_mtime_ns
    except OSError:
        _LEADER_FILE_CACHE.pop(key, None)
        return None
    cached = _LEADER_FILE_CACHE.get(key)
    if cached is not None and cached[0] == modified:
        return cached[1]
    row = _read_leader_row(path)
    _LEADER_FILE_CACHE[key] = (modified, row)
    return row


def _read_leader_row(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    best = data.get("best") if isinstance(data.get("best"), dict) else {}
    runner = str(best.get("runner") or "")
    engine = str(best.get("engine") or runner)
    if runner in _STAND_INS or engine in _STAND_INS:
        return None
    if engine != "backtrader" and runner != "backtrader":
        return None
    if _stand_in(best) or best.get("net_profit") is None:
        return None
    try:
        profit = float(best["net_profit"])
        drawdown = float(best.get("max_drawdown") or 0)
        trades = int(best.get("trades") or 0)
    except (TypeError, ValueError):
        return None
    from futuresfund.micro_account import ROW_KEYS, size_text, view
    from futuresfund.objective import acceptance_misses, pace

    seen = view(best)
    if acceptance_misses(seen):
        return None
    green, chart_count = _chart_tally(data, best)
    title = str(data.get("title") or "").strip()
    if not title or title.lower().startswith("untitled"):
        title = path.stem.replace("_", " ")
    return {
        "id": path.stem,
        "title": title,
        "file": str(data.get("file") or ""),
        "timeframe": str(best.get("timeframe") or "5m"),
        "net_profit": seen.get("net_profit", profit),
        "max_drawdown": seen.get("max_drawdown", drawdown),
        "trades": trades,
        "trades_per_day": pace(best),
        **{name: seen[name] for name in ROW_KEYS if seen.get(name) is not None},
        "size": size_text(seen),
        "green": green,
        "charts": f"{green} of {chart_count} charts finished green",
    }


def _chart_tally(data: dict, best: dict) -> tuple[int, int]:
    """How many finished charts made money. Reported next to a leader, not part of its rank."""
    rows = []
    instruments = data.get("instruments") if isinstance(data.get("instruments"), dict) else {}
    for record in instruments.values():
        if not isinstance(record, dict):
            continue
        charts = record.get("charts") if isinstance(record.get("charts"), dict) else {}
        for chart in charts.values():
            if isinstance(chart, dict) and isinstance(chart.get("best"), dict):
                rows.append(chart["best"])
        if not charts and isinstance(record.get("best"), dict):
            rows.append(record["best"])
    if not rows:
        rows = [frame for frame in (best.get("frames") or []) if isinstance(frame, dict)] or [best]
    tested = 0
    green = 0
    for row in rows:
        try:
            row_trades = int(row.get("trades") or 0)
            row_profit = float(row.get("net_profit") or 0)
        except (TypeError, ValueError):
            continue
        if row_trades <= 0:
            continue
        tested += 1
        if row_profit > 0:
            green += 1
    return green, tested


def pine_text(filename: str) -> str:
    return _read_pine(filename)


def leader_script(strategy_id: str) -> dict | None:
    """The Pine script for one of the three headquarters strategies."""
    row = next((item for item in consistent_leaders(3) if item["id"] == strategy_id), None)
    if row is None:
        return None
    from futuresfund.library import for_contract

    pine = for_contract(pine_text(row.get("file") or ""), row.get("contract") or row.get("instrument"))
    return {"id": row["id"], "title": row["title"], "pine": pine}


def _score(item: dict | None) -> tuple:
    """The research objective: the profit target inside the headquarters drawdown, the lowest drawdown, then the profit."""
    from futuresfund.objective import rank

    if not item:
        return (-1, 0, -10**12, 0.0, 0)
    return rank(item)


def _prefer(left: dict | None, right: dict | None) -> dict | None:
    if _score(left) >= _score(right):
        return left or right
    return right


def _best_saved_strategy(strategy: dict) -> dict | None:
    rows = []
    for item in strategy.get("strategies") or []:
        if not item.get("pine"):
            continue
        backtest = item.get("backtest") or {}
        rows.append({
            "id": item.get("id"),
            "title": item.get("title"),
            "formula": item.get("formula") or "",
            "pine": item.get("pine") or "",
            "net_profit": backtest.get("net_profit"),
            "max_drawdown": backtest.get("max_drawdown"),
            "trades": backtest.get("trades"),
            "timeframe": item.get("timeframe") or strategy.get("timeframe") or "5m",
            "take_profit": item.get("take_profit"),
            "passed": bool(item.get("proven")),
            "source": "book",
        })
    if not rows:
        return None
    return max(rows, key=_score)


def _candidate(row: dict, filename: str, title: str) -> dict | None:
    pine = _pine_for(row, filename, title)
    if not pine:
        return None
    names = {"5m": "5-minute", "2m": "2-minute", "15m": "15-minute", "1h": "1-hour"}
    found = _candidate_numbers(row, filename, title)
    timeframe = found["timeframe"]
    take_profit = found["take_profit"]
    target = f" Take profit ${float(take_profit):,.0f}." if isinstance(take_profit, (int, float)) and float(take_profit) > 0 else ""
    rate = found["trades_per_day"]
    paced = f", {rate:g} a day" if rate is not None else ""
    formula = (
        f"PineTS ran this Pine script on the {names.get(timeframe, timeframe)} chart. "
        f"Profit {row.get('net_profit')}, drawdown {row.get('max_drawdown')}, trades {row.get('trades')}{paced}.{target}"
    )
    return {"id": filename, "title": title, "formula": formula, "pine": pine, **{key: value for key, value in found.items() if key not in {"id", "title"}}}


def _candidate_numbers(row: dict, filename: str, title: str) -> dict:
    """The candidate without its script: everything _score reads."""
    from futuresfund.objective import pace

    timeframe = row.get("timeframe") or "5m"
    take_profit = row.get("take_profit")
    rate = pace(row)
    return {
        "id": filename,
        "title": title,
        "net_profit": row.get("net_profit"),
        "max_drawdown": row.get("max_drawdown"),
        "trades": row.get("trades"),
        "trades_per_day": rate,
        "days": row.get("days"),
        "instrument": row.get("instrument") or "",
        "timeframe": timeframe,
        "take_profit": take_profit,
        "passed": bool(row.get("passed")),
        "source": "research",
        "engine": "backtrader",
    }


def _pine_for(row: dict, filename: str, title: str) -> str:
    from futuresfund.contracts import POINT_VALUE, root_of
    from futuresfund.library import for_contract
    from futuresfund.pines import render

    runner = str(row.get("runner") or "")
    params = dict(row.get("params") or {})
    names = {"5m": "5-minute", "2m": "2-minute", "15m": "15-minute", "1h": "1-hour"}
    chart = names.get(row.get("timeframe") or "5m", row.get("timeframe") or "5-minute")
    banner = (
        f"// Headquarters. Tested on the {chart} chart. "
        f"Profit {row.get('net_profit')}, drawdown {row.get('max_drawdown')}, trades {row.get('trades')}.\n"
    )
    instrument = row.get("contract") or row.get("instrument") or "ES"
    if runner in {"donchian", "ema_cross", "rsi_revert", "vwap_side", "bollinger", "macd", "poc_pullback"}:
        tuned = _family_params(runner, params)
        try:
            point = float(POINT_VALUE.get(root_of(str(instrument)), 50))
        except ValueError:
            point = 50.0
        return _version_five(render(runner, tuned, f"{title} {chart}", point, 50000), banner)
    text = _read_pine(filename)
    if not text:
        return ""
    return _version_five(for_contract(_apply_inputs(text, params), instrument), banner)


def _version_five(text: str, banner: str) -> str:
    """Headquarters shows version 5, with the version line first so it can be pasted."""
    body = re.sub(r"//@version\s*=\s*\d+", "//@version=5", text, count=1)
    if body.startswith("//@version=5"):
        rest = body.split("\n", 1)[1] if "\n" in body else ""
        return f"//@version=5\n{banner}{rest}"
    return f"//@version=5\n{banner}{body}"


def _family_params(runner: str, params: dict) -> dict:
    length = params.get("length") or params.get("profile_lookback") or params.get("ema_len") or 20
    try:
        length = max(10, min(60, int(float(length))))
    except (TypeError, ValueError):
        length = 20
    stop = params.get("stop") or params.get("stop_dollars") or 250
    try:
        stop = float(stop)
    except (TypeError, ValueError):
        stop = 250.0
    if runner == "ema_cross":
        fast = max(5, min(20, max(5, length // 3)))
        slow = max(fast + 5, min(120, max(length, fast + 10)))
        return {"fast": fast, "slow": slow, "stop": stop}
    if runner == "rsi_revert":
        return {"period": max(8, min(21, length // 3 or 14)), "low": 30, "high": 70, "stop": stop}
    if runner == "bollinger":
        return {"length": length, "dev": float(params.get("dev") or 2), "stop": stop}
    if runner == "macd":
        return {"fast": int(params.get("fast") or 12), "slow": int(params.get("slow") or 26), "signal": int(params.get("signal") or 9), "stop": stop}
    if runner == "poc_pullback":
        return {"lookback": length, "rows": int(params.get("profile_rows") or params.get("rows") or 12), "stop": stop}
    if runner == "vwap_side":
        return {"length": length, "stop": stop}
    return {"length": length, "stop": stop}


def _read_pine(filename: str) -> str:
    root = Path(__file__).resolve().parent
    name = Path(filename)
    stem = name.stem[:-9] if name.stem.endswith("_strategy") else name.stem
    candidates = [name.name, f"{stem}.pine", f"{name.stem}.pine", f"{stem}.txt", f"{name.stem}.txt"]
    if name.name and not name.name.startswith("created_"):
        candidates.append(f"created_{name.name}")
        candidates.append(f"created_{stem}.txt")
    # draftStrategies and unprovenStrategies come last, so a filed row still finds a script the creation team moved.
    # awaitingAnswerStrategies (project root) holds a script while the owner's emailed answer is awaited.
    folders = (
        root / "learningStrategies", root / "learnedStrategies", root / "createdStrategies", root / "draftStrategies",
        root / "unprovenStrategies", root.parent / "awaitingAnswerStrategies",
    )
    for folder in folders:
        for candidate in candidates:
            path = folder / candidate
            if not path.is_file() or path.suffix.lower() not in {".pine", ".txt"}:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix.lower() == ".txt" and "//@version" not in "\n".join(text.splitlines()[:40]):
                continue
            return text
    return ""


def fit_stop_maxval(text: str, root: str | None = None) -> str:
    """Hold the maxval of the script's own dollar-stop inputs to the cap (risk_style.stop_cap): a maxval above the cap
    is lowered to it, a missing or lower one is raised to it.

    The owner's cap is $1,000 on one full-size contract and $100 on a micro, anywhere, so the run copy and the
    script that is handed out can never set more; a maxval that was lower (the desk's old 700) is lifted so the
    search can walk the whole ladder. A default above the cap (the leading number, or defval=) is lowered to it,
    whether the maxval was lowered or written in, so the script stays legal in TradingView. The inputs are
    research_rules._STOP_DOLLARS and a second window's stop (w2_stop_dollars). A
    name that does not say dollars (stop_loss, fixed_stop) is touched only when its title has a $ in it, and a
    maxval under $50 is a multiple or a percent, not a dollar stop: both are left as written. A take profit's
    maxval under 3.0 times the cap is raised to that, so the take profit can follow the stop up the ladder; a
    higher one stays.
    """
    from futuresfund.pine_report import input_calls
    from futuresfund.research_rules import _SECOND_STOPS, _STOP_DOLLARS, _TARGET_DOLLARS, EXIT_MINVAL, MICRO_ROOTS, MICRO_SCALE, TARGET_MULTIPLES
    from futuresfund.risk_style import STOP_CAP as FULL_CAP

    # The research cap, inside the live copy too: the trader runs the copy research proved, text for text
    # (live_trading.live_script), and the live values are held by merge_risk, not by the input's maxval.
    STOP_CAP = FULL_CAP * MICRO_SCALE if str(root or "").upper() in MICRO_ROOTS else FULL_CAP
    target_cap = TARGET_MULTIPLES[-1] * STOP_CAP
    stops = _STOP_DOLLARS + _SECOND_STOPS
    edits = []
    for call in input_calls(text or ""):
        name = call["name"].lower()
        if call["kind"] not in {"int", "float"} or name not in stops + _TARGET_DOLLARS:
            continue
        if "dollar" not in name and "$" not in call["body"]:
            continue
        is_stop = name in stops
        cap = STOP_CAP if is_stop else target_cap
        found = re.search(r"\bmaxval\s*=\s*(\d+(?:\.\d+)?)", call["body"])
        # The default: the leading number, or the defval= keyword form.
        default = re.match(r"\s*(?:defval\s*=\s*)?(\d+(?:\.\d+)?)", call["body"])
        default_over = is_stop and default is not None and float(default.group(1)) > cap
        if found is None:
            if is_stop:
                # No maxval to hold the stop: one is written before the call's closing parenthesis, and a default
                # above the cap comes down to it, so the default never sits above the maxval.
                edits.append((call["close"], call["close"], f", maxval={int(cap)}"))
                if default_over:
                    edits.append((call["number_at"] + default.start(1), call["number_at"] + default.end(1), str(int(cap))))
            continue
        written = float(found.group(1))
        if written < EXIT_MINVAL or abs(written - cap) < 1e-9 or (written > cap and not is_stop):
            continue
        edits.append((call["number_at"] + found.start(1), call["number_at"] + found.end(1), str(int(cap))))
        if written > cap and default_over:
            edits.append((call["number_at"] + default.start(1), call["number_at"] + default.end(1), str(int(cap))))
    for start, end, shown in sorted(edits, reverse=True):
        text = text[:start] + shown + text[end:]
    return text


def lift_stop_maxval(text: str, root: str | None = None) -> str:
    """The earlier name of fit_stop_maxval, kept for its callers."""
    return fit_stop_maxval(text, root)


def _keep_target_above_stop(text: str, params: dict) -> dict:
    """The settings with the stop below the take profit once each is held inside its own minval and maxval
    (owner, 2026-11-13: never a stop larger than the take profit). When the take profit is held at its
    maxval under the stop, the stop comes down to three quarters of the take profit. The values a run was
    asked for are otherwise written as given: the search's own plans already hold the pair rule
    (research_rules.hold_reward), and a script run as written keeps its own pair. A template script's
    target_mult is a multiple, so there is nothing to hold.

    Only a take profit the script declares counts: the $1,000 risk_style.merge_risk fills in for the others pulled a
    window script's $1,000 stop down to $750 in every search run, while the same script as written kept it (2026-12-25)."""
    from futuresfund.research_rules import _TARGET_MULT, reward_pair
    from futuresfund.risk_style import declared_inputs

    declared = declared_inputs(text)
    pair = reward_pair({name: value for name, value in (params or {}).items() if name in declared})
    if pair is None or pair[1] in _TARGET_MULT:
        return params
    stop_name, target_name = pair
    stop = _clamp_default(text, stop_name, params[stop_name])
    target = _clamp_default(text, target_name, params[target_name])
    try:
        if float(stop) < float(target):
            return params
    except (TypeError, ValueError):
        return params
    lowered = float(target) * 0.75
    updated = dict(params)
    updated[stop_name] = int(round(lowered)) if isinstance(params[stop_name], int) and not isinstance(params[stop_name], bool) else round(lowered, 4)
    return updated


def _apply_inputs(text: str, params: dict) -> str:
    from futuresfund.pine_report import set_text_input

    # Before any value is written, so the stop's maxval is the cap: a stop above the script's old maxval is not
    # clamped back to it, and one above the cap is clamped to the cap.
    text = fit_stop_maxval(text)
    params = _keep_target_above_stop(text, params)
    for key, value in params.items():
        if isinstance(value, bool):
            literal = "true" if value else "false"
        elif isinstance(value, (int, float)):
            literal = _literal(_clamp_default(text, key, value))
        else:
            if isinstance(value, str):
                # An input.session or an input.string: set by the owner's email, or an option the search picked.
                text = set_text_input(text, key, value)
            continue
        # The whole name: ema_len must not set the desk's flt_ema_len (the desk filters came first in the
        # prepared copy, so every tested ema_len value landed there from 2026-11-08 to 2026-11-11).
        text = re.sub(
            rf"((?<![\w.]){re.escape(key)}\s*=\s*input\.(?:int|float|bool)\s*\()\s*[^,\)]+",
            rf"\g<1>{literal}",
            text,
            count=1,
        )
    from futuresfund.contract_size import sync_contracts
    from futuresfund.side_switch import apply_param

    # The strategy() header trades the number of contracts the Contracts input holds. A side research chose from its
    # backtests (side_switch.PARAM) puts the desk side switch in, set to that side (owner, 2026-11-28).
    return apply_param(sync_contracts(_legal_defaults(text)), params)


def _clamp_default(text: str, key: str, value):
    from futuresfund.pine_report import input_calls

    call = next((item for item in input_calls(text) if item["name"] == key), None)
    if call is None or isinstance(value, bool):
        return value
    low = _bound_in(call["body"], "minval")
    high = _bound_in(call["body"], "maxval")
    number = float(value)
    if low is not None:
        number = max(float(low), number)
    if high is not None:
        number = min(float(high), number)
    if isinstance(value, int) and not isinstance(value, bool):
        return int(round(number))
    return number


def _literal(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    return str(value)


def _bound_in(body: str, key: str):
    match = re.search(rf"\b{key}\s*=\s*(-?\d+(?:\.\d+)?)", body or "")
    if not match:
        return None
    number = float(match.group(1))
    return int(number) if number.is_integer() else number


def _legal_defaults(text: str) -> str:
    """A pasted script has to be legal in TradingView: the default stays inside min and max.

    The title may contain parentheses, as in Cooldown (bars) or Daily Profit Cap ($).
    Those parentheses are part of the title. They do not end the input call.
    """
    from futuresfund.pine_report import input_calls

    edits = []
    for call in input_calls(text or ""):
        if call["kind"] not in {"int", "float"}:
            continue
        number = re.match(r"\s*(-?\d+(?:\.\d+)?)", call["body"])
        if number is None:
            continue
        low = _bound_in(call["body"], "minval")
        high = _bound_in(call["body"], "maxval")
        value = float(number.group(1))
        if low is not None:
            value = max(float(low), value)
        if high is not None:
            value = min(float(high), value)
        shown = str(int(value)) if re.fullmatch(r"-?\d+", number.group(1)) else format(value, ".10g")
        if shown == number.group(1):
            continue
        start = call["number_at"] + number.start(1)
        edits.append((start, call["number_at"] + number.end(1), shown))
    for start, end, shown in reversed(edits):
        text = text[:start] + shown + text[end:]
    return text


def store_strategy(strategy: dict) -> dict:
    book = load()
    saved = dict(strategy)
    saved.pop("running", None)
    book["strategy"] = saved
    save(book)
    return saved


def series_match(strategy: dict | None, signal: dict) -> tuple[bool, str]:
    """An alert may add its bar only for the account, contract, and timeframe of this book."""
    if not strategy or not (strategy.get("strategies") or strategy.get("rule") or strategy.get("account") or strategy.get("running")):
        return False, "No tested strategy yet. Upload the bar file and run the initial analysis first."
    alert_frame = signal.get("timeframe")
    book_frame = strategy.get("timeframe")
    if alert_frame and book_frame:
        from futuresfund.timeframe import bar_minutes

        if bar_minutes(alert_frame) > bar_minutes(book_frame):
            return False, (
                f"Alert timeframe {alert_frame} is coarser than the strategy timeframe {book_frame}. "
                "A finer alert can watch the stop while the strategy candle is open."
            )
    try:
        if strategy.get("contract") and root_of(signal["instrument"]) != root_of(str(strategy.get("contract") or "")):
            return False, "Alert contract does not match the strategy contract."
    except ValueError as exc:
        return False, str(exc)
    from futuresfund.alerts import BAR_FEED_ID

    if signal.get("id") == BAR_FEED_ID:
        return True, "The price alert is recorded for the chart."
    running = [row for row in strategy.get("running") or [] if isinstance(row, dict)]
    if running:
        found, detail = _named_strategy(running, signal.get("strategy"))
        if found is None:
            return False, detail
        return True, f"The alert is {found.get('title')} for {signal.get('account')}."
    named = str(signal.get("account") or strategy.get("account") or "").strip()
    if not named:
        return False, "The alert has no account, so the order was not sent."
    return True, f"The order uses account {named}."


def _named_strategy(running: list[dict], name) -> tuple[dict | None, str]:
    """The running strategy named in the TradingView alert. The account can be shared."""
    text = str(name or "").strip()
    if not text:
        return None, "The alert needs a strategy name."
    folded = _fold_name(text)
    for row in running:
        if folded in {_fold_name(row.get("title")), _fold_name(row.get("id"))}:
            return row, ""
    return None, f"No running strategy is named {text}."


def _fold_name(value) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


def accept_alert(strategy: dict | None, signal: dict) -> tuple[bool, str]:
    """An interval alert may trade only when a proven strategy is active for this book."""
    matched, detail = series_match(strategy, signal)
    if not matched:
        return False, detail
    if not active_rules(strategy):
        return False, "No active strategy is armed. The bar was still added for the next meeting."
    return True, detail

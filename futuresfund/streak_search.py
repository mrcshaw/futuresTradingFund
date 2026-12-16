"""The Streak researcher (owner, 2026-12-11): from the strategies the desk has, find the versions that won every trade
for the longest time, back from the newest bars.

Measured the way TradingView shows it (owner, 2026-12-12: "TradingView is the validation"). A streak of N weeks is the
script started COLD at midnight New York 7*N days before its last bar's day and run to the newest bar: what the
Strategy Tester shows when its date range is set to the dates on the row. It holds when every trade of that run won
and each of its N weeks took at least MIN_TRADES_A_WEEK trades. The first table read the year's run with history
instead, and listed 7 winning trades for a week in which TradingView, started on the row's first date, took one.

Ranking (owner, 2026-12-12): the win rate first, then more trades in less time; the length of time comes last,
because few trades over a long time is the weaker strategy. The win rate and trades are those of the cold run over
the last MIN_WEEKS weeks.

The search changes values only (owner: no rewrites, scripts keep their own exits). It starts from each instrument's
best versions in the Weekly strategies store, moves one input at a time to its neighbouring values, and keeps a
change that scores better on the cold run over the last MIN_WEEKS weeks. Each run carries on from the values the last
one reached. A version is named by its own side: a shorts-only copy's own run is "Shorts only", not "Both sides".

A streak says what the backtest did on the latest bars; it is not a forecast. Searching values for a perfect record
fits the past. Bars the desk filled from Yahoo while the alerts were down are named on the row: TradingView can
differ there until its own bars are imported.
"""

from __future__ import annotations

import threading
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path

from futuresfund import weekly_blend as wb

RESEARCHER = "Streak researcher"
MIN_WEEKS = 4                    # the shortest streak listed (owner: "starting with 4 weeks")
MIN_TRADES_A_WEEK = 2            # every week of the streak took at least this many trades (owner)
TOP_PER_MARKET = 2               # strategies listed on each instrument (owner: "the top two")
SEEDS_PER_MARKET = 4             # versions on each instrument whose values are searched each run
TRIES_PER_SEED = 30              # backtests for one version in one run
NEAR_WEEKS = 8                   # the recent weeks read to tell a closer miss from a farther one
MAX_WEEKS = 26                   # the longest streak looked for
THREADS = 3
REFRESH_SECONDS = 4 * 3600
BOOT_DELAY_SECONDS = 1200
STALE_DAYS = 3                   # a version whose run ends more than this many days before its chart's newest is left out

# Inputs the search leaves alone: the contract count and the instrument's point value are the desk's, not the script's,
# and the side switch is the version itself.
FIXED_WORDS = ("contract", "point", "pv", "capital", "commission", "slippage", "tick", "qty", "side")
# On a 1-hour chart a stop and target inside one bar are guesses (2026-12): those are not moved there.
EXIT_WORDS = ("stop", "tp", "target", "profit", "trail", "sl")
MAX_LENGTH = 5000                # TradingView's lookback (owner, 2026-12)

_LOCK = threading.Lock()
_RUN_LOCK = threading.Lock()
_STATUS = {"running": False, "step": "", "done": 0, "total": 0, "current": "", "started": "", "finished": ""}
_SUPERVISED = {"on": False}
_BOARD = {"board": None}


def result_path() -> Path:
    return wb._notes() / "streak_search.json"


def state_path() -> Path:
    return wb._notes() / "streak_search_state.json"


# --------------------------------------------------------------------------- the streak

def _moment(stamp: str) -> datetime:
    return datetime.strptime(str(stamp)[:16], "%Y-%m-%d %H:%M")


def range_start(through: str, weeks: int) -> str:
    """Midnight New York 7*weeks days before the run's last bar's day: the first date of the TradingView range."""
    day = _moment(through).date() - timedelta(days=7 * int(weeks))
    return f"{day.isoformat()} 00:00"


def measure(trades: list[dict] | None, through: str, weeks: int, min_trades: int = MIN_TRADES_A_WEEK) -> dict:
    """One run over the `weeks` weeks before `through`, read week by week (week 0 is the newest; a trade belongs to
    the week it was placed in). holds: every trade won and every week took at least `min_trades`. run_weeks: the
    newest weeks in a row that did."""
    last = _moment(through).date()
    start = _moment(range_start(through, weeks))
    by_week: list[list[float]] = [[] for _ in range(int(weeks))]
    placed = []
    for trade in trades or []:
        try:
            moment, pnl = _moment(str(trade.get("in") or trade.get("out"))), float(trade["pnl"])
        except (KeyError, TypeError, ValueError):
            continue
        if moment < start:
            continue
        by_week[min(int(weeks) - 1, max(0, (last - moment.date()).days // 7))].append(pnl)
        placed.append((moment, pnl))
    placed.sort()
    good = [bool(len(pnls) >= min_trades and all(p > 0 for p in pnls)) for pnls in by_week]
    run_weeks = next((i for i, ok in enumerate(good) if not ok), len(good))
    ended = ""
    if run_weeks < len(good):
        pnls = by_week[run_weeks]
        end = (last - timedelta(days=7 * run_weeks)).isoformat()
        ended = (f"a loss in the week ending {end}" if any(p <= 0 for p in pnls)
                 else f"{len(pnls)} trade{'s' if len(pnls) != 1 else ''} in the week ending {end}")
    all_pnl = [p for _m, p in placed]
    won = sum(1 for p in all_pnl if p > 0)
    return {"weeks_asked": int(weeks), "holds": all(good) and bool(good), "run_weeks": run_weeks,
            "run_trades": sum(len(by_week[i]) for i in range(run_weeks)),
            "run_profit": round(sum(sum(by_week[i]) for i in range(run_weeks)), 2),
            "trades": len(all_pnl), "won": won, "losses": len(all_pnl) - won,
            "win": round(100.0 * won / len(all_pnl), 1) if all_pnl else None,
            "profit": round(sum(all_pnl), 2), "busy_weeks": sum(1 for pnls in by_week if len(pnls) >= min_trades),
            "first": placed[0][0].strftime("%Y-%m-%d %H:%M") if placed else None,
            "last": placed[-1][0].strftime("%Y-%m-%d %H:%M") if placed else None,
            "from": start.strftime("%Y-%m-%d %H:%M"), "through": _moment(through).strftime("%Y-%m-%d %H:%M"),
            "ended_by": ended}


def as_streak(held: dict | None, recent: dict, failed: dict | None = None, week: dict | None = None) -> dict:
    """The row's streak: `held` is the longest range that held (None when not even one week did), `recent` the run over
    the last MIN_WEEKS weeks whose win rate ranks, `failed` the first range that did not hold, `week` the newest week."""
    weeks = held["weeks_asked"] if held else 0
    shown = held or week or recent
    return {"weeks": weeks, "trades": held["trades"] if held else 0, "profit": held["profit"] if held else 0.0,
            "per_week": round(held["trades"] / weeks, 2) if held else 0.0,
            "from": (held or recent)["from"], "through": recent["through"],
            "first": shown.get("first"), "last": shown.get("last"), "days": 7 * weeks,
            "ended_by": (failed or recent).get("ended_by") or "",
            "recent_win": recent["win"], "recent_trades": recent["trades"], "recent_profit": recent["profit"],
            "recent_from": recent["from"], "busy_weeks": recent["busy_weeks"], "losses_recent": recent["losses"],
            "week_trades": (week or {}).get("trades"), "week_won": (week or {}).get("won"),
            "week_profit": (week or {}).get("profit"), "week_from": (week or {}).get("from")}


def search_streak(found: dict) -> dict:
    """A run over the last MIN_WEEKS weeks as the search scores it: the newest weeks in a row that held."""
    held = None
    if found["run_weeks"]:
        held = {**found, "weeks_asked": found["run_weeks"], "trades": found["run_trades"], "profit": found["run_profit"]}
    return as_streak(held, found, found)


def score(streak: dict) -> tuple:
    """The owner's order (2026-12-12): the win rate drives it, and more trades in less time beats fewer trades over a
    longer time; the length of time comes last. Listed streaks (MIN_WEEKS or more) first; then the win rate over the
    last MIN_WEEKS weeks; then the weeks among them with enough trades; then trades a week (the streak's, or the last
    MIN_WEEKS weeks' when it is shorter); then the trades; then fewer recent losses; then the weeks; then profit."""
    listed = streak["weeks"] >= MIN_WEEKS
    rate = streak.get("per_week", 0.0) if listed else streak.get("recent_trades", 0) / MIN_WEEKS
    return (listed, streak.get("recent_win") or 0.0, streak.get("busy_weeks", 0), round(rate, 2), streak["trades"],
            -streak.get("losses_recent", 0), streak["weeks"], streak["profit"])


# --------------------------------------------------------------------------- the version's side

def own_side(candidate: dict) -> str:
    """The side a candidate's own script trades: a one-side copy holds its side in its values."""
    from futuresfund import side_switch

    side = candidate.get("side") or (candidate.get("params") or {}).get(side_switch.PARAM)
    return side if side in side_switch.PARAM_SIDES else "both"


def version_label(candidate: dict, side: str) -> str:
    """The words for a version: "both" is the candidate's own run, so a shorts-only copy reads Shorts only."""
    from futuresfund.side_switch import SIDES

    return SIDES.get(own_side(candidate) if side == "both" else side, "Both sides")


# --------------------------------------------------------------------------- versions to start from

def _fresh(run, newest: int) -> bool:
    return (isinstance(run, dict) and not run.get("error") and isinstance(run.get("trades"), list)
            and (wb._epoch_of(run.get("through")) or 0) >= newest - STALE_DAYS * 86400)


def seeds(store: dict | None = None, trend_store: dict | None = None, pool: list[dict] | None = None) -> list[dict]:
    """Every current version in the Weekly strategies store with a first reading of its last MIN_WEEKS weeks:
    [{candidate, side, run, streak}]."""
    store = wb.fresh_trades() if store is None else store
    if trend_store is None:
        from futuresfund.trend_blend import load_trades

        trend_store = load_trades()
    pool = wb.candidates(store) if pool is None else pool
    newest_of: dict[tuple, int] = {}
    for cand in pool:
        entry = store.get(cand["key"])
        if isinstance(entry, dict) and entry.get("through"):
            chart = (cand["root"], cand["timeframe"])
            newest_of[chart] = max(newest_of.get(chart, 0), wb._epoch_of(entry["through"]) or 0)
    out = []
    for cand in pool:
        entry = store.get(cand["key"])
        if not isinstance(entry, dict) or not entry.get("trades") or wb.stop_over_cap(cand):
            continue
        newest = newest_of.get((cand["root"], cand["timeframe"]), 0)
        for side, run in wb.version_runs(cand, entry, trend_store.get(cand["key"])).items():
            if not _fresh(run, newest) or (side != "both" and side == own_side(cand)):
                continue     # a one-side copy's own run is that side already: the same script is not read twice
            # A first order only, from the kept run with history; what is listed is measured cold (cold_streak).
            rough = search_streak(measure(run["trades"], run["through"], MIN_WEEKS))
            out.append({"candidate": cand, "side": side, "run": run, "streak": rough})
    return out


def pick_seeds(found: list[dict], per_market: int = SEEDS_PER_MARKET) -> dict[str, list[dict]]:
    """Each instrument's best versions to search, one per strategy (owner, 2026-12-01: never the same strategy twice)."""
    by_market: dict[str, list[dict]] = {}
    for item in sorted(found, key=lambda item: score(item["streak"]), reverse=True):
        market = item["candidate"]["market"]
        listed = by_market.setdefault(market, [])
        if len(listed) >= per_market or any(wb.strategy_name(x["candidate"]) == wb.strategy_name(item["candidate"]) for x in listed):
            continue
        listed.append(item)
    return by_market


# --------------------------------------------------------------------------- the value search

def _inputs(pine: str) -> list[dict]:
    from futuresfund.pine_report import pine_facts

    try:
        return list(pine_facts(pine).get("inputs") or [])
    except Exception:
        return []


def tunable(inputs: list[dict], timeframe: str) -> list[dict]:
    """The inputs the search may move: numbers and on/off switches, not the desk's own settings, and on a 1-hour chart
    not the stop or target."""
    out = []
    for item in inputs:
        name = str(item.get("name") or "")
        lowered = name.lower()
        if item.get("kind") not in ("int", "float", "bool") or not name:
            continue
        if any(word in lowered for word in FIXED_WORDS):
            continue
        if timeframe == "1h" and any(word in lowered.split("_") or lowered.startswith(word) for word in EXIT_WORDS):
            continue
        if item.get("min") is not None and item.get("max") is not None and item["min"] == item["max"]:
            continue
        out.append(item)
    return out


def moves(item: dict, value) -> list:
    """The neighbouring values of one input, inside its min and max and TradingView's lookback."""
    from futuresfund.learn import _limit_value, neighbors

    name = str(item["name"])
    if isinstance(value, bool) or item.get("kind") == "bool":
        return [not bool(value)]
    try:
        number = int(value) if item.get("kind") == "int" else float(value)
    except (TypeError, ValueError):
        return []
    bounds = {name: (item.get("min"), item.get("max"))}
    out = []
    for raw in neighbors(name, number)[:6]:
        moved = _limit_value(name, raw, bounds)
        if isinstance(moved, (int, float)) and moved > MAX_LENGTH and "len" in name.lower():
            continue
        if moved != number and moved not in out:
            out.append(moved)
    return out


def _over_cap(candidate: dict, params: dict) -> bool:
    """The owner's stop rule (2026-11-28): no trade risks more than $5,000 on a full-size contract, $500 on a micro."""
    return bool(wb.stop_over_cap({**candidate, "params": params}))


def backtest(candidate: dict, side: str, bars: list, setting: dict | None = None) -> dict:
    """One run of a version on these bars: its trades on one contract, its newest bar's time."""
    from futuresfund.pinets_engine import run_pinets

    pine = wb._script_for(candidate)
    if not pine:
        raise ValueError("script not found")
    text = wb.measure_text(candidate, pine, None if side == "both" else side, setting if side == "trend" else None)
    raw = run_pinets(text, bars, candidate["timeframe"], candidate["root"])
    trades = [kept for kept in (wb._per_contract(t, candidate["root"]) for t in raw) if kept and kept["in"] and kept["out"]]
    return {"trades": trades, "through": wb._stamp(int(bars[-1].epoch)), "from": wb._stamp(int(bars[0].epoch))}


def _bars(root: str, timeframe: str, frames: dict, weeks: int | None) -> list:
    """The chart's bars; with weeks, only those from range_start: the script then starts cold there, as TradingView's
    Strategy Tester does on a date range."""
    from futuresfund.backtrader_engine import _chart_of
    from futuresfund.research_bars import research_series

    key = (root, timeframe)
    if key not in frames:
        frames[key] = research_series(root, timeframe)
    series = frames[key]
    if not series:
        return []
    chart = _chart_of(series)
    run = chart.bars(chart.first(None))
    if run and weeks:
        first = wb._epoch_of(range_start(wb._stamp(int(run[-1].epoch)), weeks)) or 0
        run = [bar for bar in run if bar.epoch >= first]
    return run


def cold_streak(candidate: dict, side: str, frames: dict, setting: dict | None = None, run=None,
                max_weeks: int = MAX_WEEKS) -> dict:
    """The version's streak as TradingView shows it: cold runs over 1, 2, 3... weeks until one does not hold. The
    longest that held is the streak; the run over MIN_WEEKS weeks gives the win rate that ranks."""
    run = backtest if run is None else run
    held = failed = week = recent = None
    for weeks in range(1, int(max_weeks) + 1):
        bars = _bars(candidate["root"], candidate["timeframe"], frames, weeks)
        if not bars:
            raise ValueError("no bars")
        through = wb._stamp(int(bars[-1].epoch))
        found = measure(run(candidate, side, bars, setting)["trades"], through, weeks)
        if weeks == 1:
            week = found
        if weeks == MIN_WEEKS:
            recent = found
        if not found["holds"]:
            failed = found
            break
        held = found
    if recent is None:
        bars = _bars(candidate["root"], candidate["timeframe"], frames, MIN_WEEKS)
        recent = measure(run(candidate, side, bars, setting)["trades"], wb._stamp(int(bars[-1].epoch)), MIN_WEEKS)
    return as_streak(held, recent, failed, week)


def version_id(candidate: dict, side: str) -> str:
    return f"{candidate['key']}:{side}"


def search(seed: dict, state: dict, frames: dict, tries: int = TRIES_PER_SEED, setting: dict | None = None,
           run=backtest) -> dict:
    """Move one input at a time to its neighbouring values and keep a change that scores better (score) on the cold run
    over the last MIN_WEEKS weeks. Carries on from the values and the input the last run reached (state, saved under
    the version's id)."""
    base, side = seed["candidate"], seed["side"]
    ident = version_id(base, side)
    saved = state.get(ident) or {}
    if base.get("as_written"):
        # The owner's own scripts run as written: nothing to move.
        return {"candidate": base, "side": side, "tries": 0, "improved": 0, "note": "your own script, run as written"}
    pine = wb._script_for(base)
    items = tunable(_inputs(pine or ""), base["timeframe"])
    bars = _bars(base["root"], base["timeframe"], frames, MIN_WEEKS)
    if not items or not bars:
        return {"candidate": base, "side": side, "tries": 0, "improved": 0, "note": "no input to move" if bars else "no bars"}
    defaults = {str(item["name"]): item.get("default") for item in items}
    params = {**defaults, **dict(base.get("params") or {}), **dict(saved.get("params") or {})}
    try:
        best = search_streak(measure(run({**base, "params": params}, side, bars, setting)["trades"],
                                     wb._stamp(int(bars[-1].epoch)), MIN_WEEKS))
    except Exception as error:
        return {"candidate": base, "side": side, "tries": 1, "improved": 0, "note": f"did not run: {str(error)[:200]}"}
    done, improved, at = 1, 0, int(saved.get("next") or 0) % len(items)
    looked = 0
    while done < tries and looked < len(items):
        item = items[at]
        name = str(item["name"])
        at = (at + 1) % len(items)
        looked += 1
        winner = None
        for value in moves(item, params.get(name)):
            if done >= tries:
                break
            trial = {**params, name: value}
            if _over_cap(base, trial):
                continue
            done += 1
            _STATUS["done"] = _STATUS.get("done", 0) + 1
            try:
                found = search_streak(measure(run({**base, "params": trial}, side, bars, setting)["trades"],
                                              wb._stamp(int(bars[-1].epoch)), MIN_WEEKS))
            except Exception:
                continue
            if score(found) > score(best if winner is None else winner[1]):
                winner = (value, found)
        if winner is not None:
            params[name], best = winner[0], winner[1]
            improved += 1
            looked = 0     # a change can open new moves on the inputs already looked at
    changed = {k: v for k, v in params.items() if (base.get("params") or {}).get(k, defaults.get(k)) != v}
    state[ident] = {"params": changed, "next": at, "streak": best, "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    tuned = {**base, "params": {**dict(base.get("params") or {}), **changed}}
    if changed:
        tuned["key"] = wb.candidate_key(base.get("source_sha"), base.get("file"), base["root"], base["timeframe"], tuned["params"])
    return {"candidate": tuned, "side": side, "changed": changed, "tries": done, "improved": improved,
            "search_streak": best}


# --------------------------------------------------------------------------- the table

def _year(run: dict | None) -> dict | None:
    """The kept year run's figures, for the row's last column (a version found by the search has none)."""
    trades = (run or {}).get("trades") or []
    if not trades:
        return None
    worst = peak = equity = 0.0
    for trade in sorted(trades, key=lambda t: str(t.get("out"))):
        equity += float(trade["pnl"])
        peak = max(peak, equity)
        worst = min(worst, equity - peak)
    wins = sum(1 for t in trades if float(t["pnl"]) > 0)
    return {"trades": len(trades), "win": round(100.0 * wins / len(trades), 1),
            "profit": round(sum(float(t["pnl"]) for t in trades), 2), "drawdown": round(-worst, 2),
            "from": run.get("from"), "through": run.get("through")}


def _row(candidate: dict, side: str, run: dict | None, streak: dict, base: dict, changed: dict | None, source: str,
         cache: dict | None = None) -> dict:
    days = 7 * max(streak["weeks"], MIN_WEEKS) + 1
    try:
        filled = wb.filled_spans(candidate["root"], streak["through"], days=days, cache=cache)
    except Exception:
        filled = []
    return {
        "key": version_id(candidate, side), "title": base["title"], "root": candidate["root"],
        "timeframe": candidate["timeframe"], "market": candidate["market"], "side": side,
        "version": version_label(candidate, side),
        "source": base.get("source"), "changed": changed or {}, "found_by": source,
        "streak": streak, "qualifies": streak["weeks"] >= MIN_WEEKS,
        # Bars in the range that came from Yahoo, not TradingView: its own run can differ there.
        "filled_bars": filled,
        "year": _year(run),
        "candidate": {k: v for k, v in candidate.items() if k != "noted_profit"},
    }


def table(rows: list[dict], top: int = TOP_PER_MARKET) -> dict[str, dict]:
    """Each instrument's top strategies by streak, one version each, and its best short of MIN_WEEKS when none made it."""
    out: dict[str, dict] = {}
    for row in sorted(rows, key=lambda r: score(r["streak"]), reverse=True):
        market = out.setdefault(row["market"], {"top": [], "best_short": None})
        if not row["qualifies"]:
            if market["best_short"] is None and not market["top"]:
                market["best_short"] = row
            continue
        name = " ".join(str(row["title"]).lower().split())
        if len(market["top"]) < top and all(" ".join(str(x["title"]).lower().split()) != name for x in market["top"]):
            market["top"].append(row)
    for market in out.values():
        if market["top"]:
            market["best_short"] = None
    # One order across every instrument, the best first (score), for the table's # column.
    shown = [row for market in out.values() for row in market["top"] + ([market["best_short"]] if market["best_short"] else [])]
    for order, row in enumerate(sorted(shown, key=lambda r: score(r["streak"]), reverse=True), start=1):
        row["order"] = order
    return out


# --------------------------------------------------------------------------- running it

def _post(text: str, kind: str = "report") -> None:
    board = _BOARD["board"]
    if board is None:
        return
    try:
        if kind == "log":
            board.log(RESEARCHER, text)
        else:
            board.post(RESEARCHER, text, kind=kind, channel=RESEARCHER)
    except Exception:
        traceback.print_exc()


def _set_status(status: str) -> None:
    board = _BOARD["board"]
    if board is None:
        return
    try:
        board.set_status(RESEARCHER, status)
    except Exception:
        traceback.print_exc()


def _trend_setting() -> dict | None:
    try:
        from futuresfund.trend_blend import trend_setting

        return trend_setting()
    except Exception:
        return None


def refresh(markets: list[str] | None = None, tries: int = TRIES_PER_SEED, threads: int = THREADS) -> dict:
    """One run: order every kept version, search the values of each instrument's best few, measure those and what the
    search found cold on their ranges (cold_streak), and save the table."""
    from concurrent.futures import ThreadPoolExecutor

    with _RUN_LOCK:
        if _STATUS["running"]:
            return {"started": False, "reason": "already running"}
        _STATUS.update({"running": True, "step": "reading streaks", "done": 0, "total": 0, "current": "",
                        "started": time.strftime("%Y-%m-%d %H:%M:%S")})
    _set_status("working")
    try:
        found = seeds()
        picked = pick_seeds(found)
        if markets:
            picked = {m: v for m, v in picked.items() if m in markets or any(i["candidate"]["root"] in markets for i in v)}
        work = [item for listed in picked.values() for item in listed]
        _post(f"Searching values for the longest run of weeks with every trade won and at least {MIN_TRADES_A_WEEK} trades "
              f"a week: {len(work)} versions, the best {SEEDS_PER_MARKET} on each of {len(picked)} instruments, up to "
              f"{tries} backtests each, started cold {MIN_WEEKS} weeks back as TradingView's date range does.", "log")
        _STATUS.update({"step": "searching values", "total": len(work) * tries})
        state = wb._read(state_path(), {})
        setting = _trend_setting()
        local = threading.local()
        results = []
        spans: dict = {}

        def one(item):
            frames = getattr(local, "frames", None)
            if frames is None:
                frames = local.frames = {}
            _STATUS["current"] = f"{item['candidate']['title']} {item['candidate']['root']} {item['candidate']['timeframe']} ({item['side']})"
            try:
                found_one = search(item, state, frames, tries, setting)
            except Exception as error:
                traceback.print_exc()
                found_one = {"candidate": item["candidate"], "side": item["side"], "tries": 0, "improved": 0,
                             "note": str(error)[:200]}
            # What is listed: each version started cold on its range, as TradingView's date range shows it.
            made = []
            versions = [(item["candidate"], item["run"], {}, "as kept")]
            if found_one.get("changed"):
                versions.append((found_one["candidate"], None, found_one["changed"], "value search"))
            for candidate, kept_run, changed, source in versions:
                try:
                    streak = cold_streak(candidate, item["side"], frames, setting)
                    made.append(_row(candidate, item["side"], kept_run, streak, item["candidate"], changed, source, spans))
                except Exception:
                    traceback.print_exc()
            with _LOCK:
                wb._write(state_path(), state)
                results.append((item, found_one, made))

        with ThreadPoolExecutor(max_workers=max(1, int(threads)), thread_name_prefix="streak-search") as workers:
            list(workers.map(one, work))
        rows = [row for _item, _found, made in results for row in made]
        markets_table = table(rows)
        listed = sum(len(m["top"]) for m in markets_table.values())
        result = {
            "computed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "rules": {"min_weeks": MIN_WEEKS, "min_trades_a_week": MIN_TRADES_A_WEEK, "top_per_market": TOP_PER_MARKET,
                      "search_weeks": MIN_WEEKS, "tries_per_seed": tries, "seeds_per_market": SEEDS_PER_MARKET},
            "versions_read": len(found), "searched": len(work),
            "improved": sum(1 for _i, f, _y in results if f.get("improved")),
            "markets": markets_table,
        }
        wb._write(result_path(), result)
        _post(" ".join(lines(result)))
        return {"started": True, "listed": listed}
    except Exception as error:
        _post(f"The streak search stopped: {error}", "error")
        raise
    finally:
        _STATUS.update({"running": False, "step": "", "current": "", "finished": time.strftime("%Y-%m-%d %H:%M:%S")})
        _set_status("idle")


def refresh_in_background() -> dict:
    if _STATUS["running"]:
        return {"started": False, **status()}
    threading.Thread(target=_safe_refresh, daemon=True, name="streak-search").start()
    return {"started": True}


def _safe_refresh() -> None:
    try:
        refresh()
    except Exception:
        traceback.print_exc()


def supervise(board=None) -> None:
    """The Streak researcher works on its own: twenty minutes after the desk starts, then every four hours."""
    if board is not None:
        _BOARD["board"] = board
    if _SUPERVISED["on"]:
        return
    _SUPERVISED["on"] = True

    def loop():
        time.sleep(BOOT_DELAY_SECONDS)
        while True:
            _safe_refresh()
            time.sleep(REFRESH_SECONDS)

    threading.Thread(target=loop, daemon=True, name="streak-search-supervisor").start()


def status() -> dict:
    return dict(_STATUS)


def view() -> dict:
    saved = wb._read(result_path(), {})
    markets = {}
    for name, found in (saved.get("markets") or {}).items():
        strip = lambda row: {k: v for k, v in row.items() if k != "candidate"} if row else row
        markets[name] = {"top": [strip(r) for r in found.get("top") or []], "best_short": strip(found.get("best_short"))}
    return {**saved, "markets": markets, "status": status(),
            "rules": saved.get("rules") or {"min_weeks": MIN_WEEKS, "min_trades_a_week": MIN_TRADES_A_WEEK,
                                            "top_per_market": TOP_PER_MARKET}}


def script(key: str) -> dict | None:
    """A listed version's script, its values and side set."""
    saved = wb._read(result_path(), {})
    for found in (saved.get("markets") or {}).values():
        for row in (found.get("top") or []) + [found.get("best_short")]:
            if row and row.get("key") == key:
                side = row.get("side")
                view_row = wb.script_view(row["candidate"], None if side == "both" else side,
                                          _trend_setting() if side == "trend" else None)
                if view_row:
                    streak = row.get("streak") or {}
                    start, end = str(streak.get("from") or "")[:10], str(streak.get("through") or "")[:10]
                    check = (f"TradingView check: {row['root']}1! on the {row['timeframe']} chart only, Strategy Tester date "
                             f"range {start} to {end}: the desk ran the script started cold on {start}, as that range does.")
                    if row.get("filled_bars"):
                        check += (" Bars the desk filled from Yahoo in that range (" + "; ".join(row["filled_bars"]) +
                                  ") can differ from TradingView's.")
                    view_row["pine"] = "\n".join(f"// {check}" if line.startswith("// TradingView check:") else line
                                                 for line in str(view_row.get("pine") or "").split("\n"))
                    view_row["note"] = check + " " + str(view_row.get("note") or "")
                if view_row and row.get("changed"):
                    view_row["note"] = (f"Values the Streak researcher changed: "
                                        f"{', '.join(f'{k} {v}' for k, v in sorted(row['changed'].items()))}. " + view_row["note"])
                return view_row
    return None


# --------------------------------------------------------------------------- words

def _day(stamp) -> str:
    return str(stamp or "")[:10]


def lines(found: dict | None = None) -> list[str]:
    found = view() if found is None else found
    if not found.get("computed_at"):
        return ["Streak researcher: the first run has not finished yet."]
    rules = found.get("rules") or {}
    out = [f"Win streaks found {found['computed_at']}: every trade won for {rules.get('min_weeks', MIN_WEEKS)} weeks or more, "
           f"at least {rules.get('min_trades_a_week', MIN_TRADES_A_WEEK)} trades each week."]
    for market, item in sorted((found.get("markets") or {}).items()):
        if item.get("top"):
            parts = [f"{r['title']} {r['root']} {r['timeframe']} ({r['version']}): {r['streak']['weeks']} weeks, "
                     f"{r['streak']['trades']} trades, TradingView range {_day(r['streak']['from'])} to {_day(r['streak']['through'])}" for r in item["top"]]
            out.append(f"{market}: " + "; ".join(parts) + ".")
        elif item.get("best_short"):
            r = item["best_short"]
            out.append(f"{market}: none reached {rules.get('min_weeks', MIN_WEEKS)} weeks; the longest is "
                       f"{r['streak']['weeks']} ({r['title']} {r['timeframe']}).")
    return out

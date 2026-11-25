"""The steady mix: blends of filed strategies ranked by profit / drawdown on micro contracts (owner, 2026-11-12).

The owner's goal is not the most money. It is to lose less, and to make money as reliably as possible, then
scale a steady blend up with more contracts. Tests on the stored trades (2026-11-12) showed that daily and
weekly loss caps, pausing after losing streaks, hour filters and tighter stops all lowered profit / drawdown,
while blends of 2 to 4 strategies on different markets about doubled it on the half-year they were not picked
on. So this ranks blends, not single scripts.

Each filed strategy is rerun once and its trades are kept (researchNotes/account_mix_trades.json). The kept
trades are always the chart's own contract at the size the script trades: the rerun reads the engine's
full-size trades. A trade on a full-size contract with a micro (micro_account.MICRO_OF: ES, NQ, YM, GC, RTY)
is shown as one micro would have had it (as_micro): a tenth of the price move for one contract, and the
micro's saved commission (micro_commission, $1.00 a side unless the owner saved another) in place of the
script's. A blend is one micro of each strategy; scale() then says how many of each fit a drawdown budget.

Drawdown is counted the cautious way: at each trade's exit the blend's banked profit plus the worst open loss
of that trade and of every other trade open at that moment, whether or not those worst prices came together.
Closing prices alone hide most of a drawdown (see the evaluation mix of 2026-11-09).

A blend is up to four strategies, one per market. It is ranked by profit / drawdown over the weeks all its
strategies were tested on, then by the share of weeks that made money. The report also says what picking on
the first half did on the second half, next to an average blend there: on the stored trades, picking the best
blend in hindsight did no better than an average one. Spreading across markets is what helped.
"""

from __future__ import annotations

import json
import threading
import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from statistics import median

from futuresfund.account_mix import MIX_MAX_SIZE, _epoch_of, _member, _mixes, filed_rows, market_of, root_of, row_key
from futuresfund.micro_account import MICRO_OF, SHARE

STEADY_MIN_WEEKS = 26
STEADY_BUDGET = 2000.0
# The full-size contracts whose trades are shown on a micro, and the micro's share of a move: the desk's one list.
MICRO = MICRO_OF
MICRO_SHARE = SHARE

_LOCK = threading.Lock()
_CACHE = {"at": 0.0, "key": None, "payload": None}
CACHE_SECONDS = 300
_MEASURING = {"running": False, "done": 0, "total": 0, "started": ""}


def _store_path() -> Path:
    from futuresfund.learn import NOTES

    return NOTES / "account_mix_trades.json"


def load_store(path: Path | None = None) -> dict:
    try:
        data = json.loads((path or _store_path()).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_store(store: dict, path: Path | None = None) -> None:
    target = path or _store_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(store, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    temp.replace(target)


def kept_trade(trade: dict, root: str) -> dict | None:
    """The parts of an engine trade the blend needs: times, profit, worst open loss and the move before costs."""
    from futuresfund.contracts import POINT_VALUE

    try:
        side = 1.0 if trade.get("side") == "long" else -1.0
        qty = abs(float(trade.get("size") or 1)) or 1.0
        gross = (float(trade["exit_price"]) - float(trade["entry_price"])) * side * float(POINT_VALUE.get(root, 50)) * qty
        pnl = float(trade["pnl"])
    except (KeyError, TypeError, ValueError):
        return None
    adverse = trade.get("adverse")
    adverse = float(adverse) if adverse is not None else min(0.0, pnl)
    return {"in": str(trade.get("entry_time") or ""), "out": str(trade.get("exit_time") or ""), "pnl": round(pnl, 2),
            "gross": round(gross, 2), "adverse": round(min(adverse, 0.0), 2)}


def contracts_of(row: dict) -> float:
    """The contracts the row's script trades on each entry: what the engine recorded, else the Contracts setting, else one."""
    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    for value in (row.get("unit_contracts"), params.get("trade_contracts")):
        try:
            count = float(value)
        except (TypeError, ValueError):
            continue
        if count >= 1:
            return count
    return 1.0


def as_micro(trades: list[dict], root: str, contracts: float = 1.0, commission: float | None = None) -> list[dict]:
    """A full-size contract's kept trades as ONE micro would have had them; a micro's or other root's unchanged.

    The kept trades are the chart's own contract at the script's size, so the move is divided by the
    contracts the row trades, a tenth of it is kept, and the micro's commission is charged on both sides
    (the saved micro_commission when none is given) in place of the script's. The trades given here are
    never micro trades already: the store only holds the engine's full-size ones.
    """
    if root not in MICRO:
        return [dict(t) for t in trades]
    if commission is None:
        from futuresfund.micro_account import settings

        commission = settings()["micro_commission"]
    fee = float(commission)
    count = max(1.0, float(contracts or 1.0))
    out = []
    for t in trades:
        cost = float(t["gross"]) - float(t["pnl"])   # the script's commission, both sides, all its contracts
        move = float(t["adverse"]) + cost / 2.0  # the adverse number carries the entry half of the commission
        gross = float(t["gross"]) / count * MICRO_SHARE
        out.append({**t, "pnl": round(gross - 2 * fee, 2), "gross": round(gross, 2),
                    "adverse": round(min(0.0, move / count * MICRO_SHARE) - fee, 2)})
    return out


def _monday(stamp: str) -> str:
    day = date.fromisoformat(stamp[:10])
    return (day - timedelta(days=day.weekday())).isoformat()


def judge(members: list[list[dict]], start: str | None = None, end: str | None = None) -> dict:
    """The blend's trades together, from start to end (exit times, 'YYYY-MM-DD'); by default the span all were tested on."""
    if start is None or end is None:
        firsts = [min(t["in"] for t in m) for m in members if m]
        lasts = [max(t["out"] for t in m) for m in members if m]
        if len(firsts) < len(members):
            return {"weeks": 0, "profit": 0.0, "drawdown": 0.0, "ratio": 0.0, "passes": False}
        start = start or max(firsts)[:10]
        end = end or min(lasts)[:10]
    trades = [t for m in members for t in m if start <= t["out"][:10] <= end and t["in"][:10] >= start]
    by_exit = sorted(range(len(trades)), key=lambda i: (trades[i]["out"], i))
    by_entry = sorted(range(len(trades)), key=lambda i: trades[i]["in"])
    open_loss = 0.0
    banked = peak = 0.0
    drawdown = 0.0
    pointer = 0
    weeks: dict = defaultdict(float)
    days: dict = defaultdict(float)
    for i in by_exit:
        now = trades[i]["out"]
        while pointer < len(by_entry) and trades[by_entry[pointer]]["in"] <= now:
            open_loss += trades[by_entry[pointer]]["adverse"]
            pointer += 1
        # Banked profit with this trade and every trade still open at their worst prices.
        drawdown = max(drawdown, peak - (banked + open_loss))
        open_loss -= trades[i]["adverse"]
        banked += trades[i]["pnl"]
        peak = max(peak, banked)
        weeks[_monday(now)] += trades[i]["pnl"]
        days[now[:10]] += trades[i]["pnl"]
    span = _monday(start), _monday(end)
    all_weeks = []
    week = date.fromisoformat(span[0])
    while week.isoformat() <= span[1]:
        all_weeks.append(week.isoformat())
        week += timedelta(weeks=1)
    values = [weeks.get(w, 0.0) for w in all_weeks]
    traded = [v for v in values if v != 0.0]
    ups = sum(1 for v in values if v > 0)
    ratio = banked / drawdown if drawdown > 0 else (float(banked > 0) * 99.0)
    return {
        "from": start, "through": end, "weeks": len(values), "weeks_up": ups,
        "up_share": round(100.0 * ups / len(values), 1) if values else 0.0,
        "weeks_down": sum(1 for v in traded if v < 0),
        "profit": round(banked, 2), "drawdown": round(drawdown, 2), "ratio": round(ratio, 2),
        "worst_week": round(min(values), 2) if values else 0.0,
        "worst_day": round(min(days.values()), 2) if days else 0.0,
        "trades": len(trades),
        "passes": len(values) >= STEADY_MIN_WEEKS and banked > 0,
    }


def _halves(members: list[list[dict]]) -> tuple[dict, dict] | None:
    whole = judge(members)
    if whole["weeks"] < STEADY_MIN_WEEKS:
        return None
    first, last = date.fromisoformat(whole["from"]), date.fromisoformat(whole["through"])
    middle = (first + (last - first) / 2).isoformat()
    after = (date.fromisoformat(middle) + timedelta(days=1)).isoformat()
    return judge(members, whole["from"], middle), judge(members, after, whole["through"])


def scale(found: dict, budget: float) -> dict:
    """How many micro contracts of each strategy fit the drawdown budget, and what that would have made."""
    drawdown = float(found.get("drawdown") or 0)
    contracts = int(budget // drawdown) if drawdown > 0 else 0
    return {"budget": budget, "contracts": contracts, "profit": round(contracts * float(found.get("profit") or 0), 2),
            "drawdown": round(contracts * drawdown, 2), "worst_week": round(contracts * float(found.get("worst_week") or 0), 2)}


def candidates(rows: list[dict], store: dict, commission: float | None = None) -> tuple[list[tuple[dict, list[dict]]], list[dict]]:
    found, missing = [], []
    for row in rows:
        kept = store.get(row_key(row))
        trades = kept.get("trades") if isinstance(kept, dict) else None
        if trades:
            found.append((row, as_micro(trades, root_of(row), contracts_of(row), commission)))
        else:
            missing.append(_member(row))
    return found, missing


def find(rows: list[dict], store: dict | None = None, top: int = 5, max_size: int = MIX_MAX_SIZE, budget: float = STEADY_BUDGET,
         commission: float | None = None) -> dict:
    """Every blend of the filed strategies at one micro each, ranked by profit / drawdown, with the half-year check.

    commission is a micro's commission a side; the saved micro_commission when none is given.
    """
    store = load_store() if store is None else store
    if commission is None:
        from futuresfund.micro_account import settings

        commission = settings()["micro_commission"]
    pool, missing = candidates(rows, store, commission)
    ranked, singles = [], []
    second_all, picked = [], None
    tried = 0
    for group in _mixes(pool, max_size):
        tried += 1
        members = [pool[i][1] for i in group]
        found = judge(members)
        if not found["passes"]:
            continue
        ranked.append((group, found))
        if len(group) == 1:
            singles.append(found["ratio"])
        halves = _halves(members)
        if halves:
            first, second = halves
            second_all.append((len(group), second["ratio"]))
            if first["profit"] > 0 and (picked is None or (first["ratio"], first["up_share"]) > (picked[1]["ratio"], picked[1]["up_share"])):
                picked = (group, first, second)
    ranked.sort(key=lambda item: (-item[1]["ratio"], -item[1]["up_share"]))

    def shown(group, found):
        return {"members": [_member(pool[i][0]) for i in group], **found, "scaled": scale(found, budget)}

    single_second = [r for size, r in second_all if size == 1]
    blend_second = [r for size, r in second_all if size > 1]
    return {
        "strategies": len(rows),
        "with_trades": len(pool),
        "without_trades": missing,
        "blends_tried": tried,
        "ranked_count": len(ranked),
        "budget": budget,
        "micro_commission": float(commission),
        "top": [shown(group, found) for group, found in ranked[:top]],
        "single_median_ratio": round(median(singles), 2) if singles else None,
        "blend_median_ratio": round(median([f["ratio"] for g, f in ranked if len(g) > 1]), 2) if any(len(g) > 1 for g, _ in ranked) else None,
        "hindsight": {
            "members": [_member(pool[i][0]) for i in picked[0]] if picked else [],
            "picked": picked[1] if picked else None,
            "after": picked[2] if picked else None,
            "single_median_after": round(median(single_second), 2) if single_second else None,
            "blend_median_after": round(median(blend_second), 2) if blend_second else None,
        },
    }


def _money(value) -> str:
    number = float(value or 0)
    return f"-${abs(number):,.0f}" if number < 0 else f"${number:,.0f}"


def _names(members: list[dict]) -> str:
    return " + ".join(f"{str(m['contract']).replace('1!', '')} {m['timeframe']} {str(m['title'] or '').split(' — ')[0]}" for m in members)


def _numbers(found: dict) -> str:
    return (f"profit / drawdown {found['ratio']:g} ({_money(found['profit'])} / {_money(found['drawdown'])}), "
            f"weeks up {found['weeks_up']} of {found['weeks']} ({found['up_share']:g}%), worst week {_money(found['worst_week'])}, "
            f"worst day {_money(found['worst_day'])}")


def lines(found: dict) -> list[str]:
    out = [f"Blends of up to 4 filed strategies, one per market, at one micro contract each and ${float(found.get('micro_commission') or 0):,.2f} a side, "
           "ranked by profit / drawdown (drawdown counts every open trade at its worst price). "
           "A strategy on its own micro chart is counted as it was tested."]
    if found["without_trades"]:
        out.append(f"{len(found['without_trades'])} of {found['strategies']} filed strategies have no trades kept yet and were left out.")
    out.append(f"{found['blends_tried']:,} blends of {found['with_trades']} strategies tried; {found['ranked_count']:,} made money over 26+ weeks. "
               f"Median profit / drawdown: one strategy {found['single_median_ratio']}, a blend {found['blend_median_ratio']}.")
    for number, mix in enumerate(found["top"], start=1):
        sized = mix["scaled"]
        out.append(f"{number}. {_names(mix['members'])}: {_numbers(mix)}."
                   + (f" At {sized['contracts']} micro each (drawdown budget {_money(sized['budget'])}): {_money(sized['profit'])}, "
                      f"drawdown {_money(sized['drawdown'])}, worst week {_money(sized['worst_week'])}." if sized["contracts"] else ""))
    hind = found["hindsight"]
    if hind["picked"]:
        out.append(f"Picked on the first half: {_names(hind['members'])} (profit / drawdown {hind['picked']['ratio']:g}). "
                   f"Second half: {_numbers(hind['after'])}. On the second half an average blend scored {hind['blend_median_after']} "
                   f"and an average single strategy {hind['single_median_after']}.")
    return out


def report(top: int = 5, budget: float = STEADY_BUDGET) -> dict:
    found = find(filed_rows(), load_store(), top, budget=budget)
    return {**found, "measuring": dict(_MEASURING), "lines": lines(found)}


def cached_report(top: int = 5, budget: float = STEADY_BUDGET) -> dict:
    key = (int(top), round(float(budget), 2))
    with _LOCK:
        if _CACHE["payload"] is not None and _CACHE["key"] == key and time.time() - _CACHE["at"] < CACHE_SECONDS and not _MEASURING["running"]:
            return {**_CACHE["payload"], "measuring": dict(_MEASURING)}
    payload = report(top, budget)
    with _LOCK:
        _CACHE.update({"at": time.time(), "key": key, "payload": payload})
    return payload


def measure_missing(limit: int | None = None, redo: bool = False) -> dict:
    """Rerun each filed strategy on the bars it was filed on and keep its trades."""
    from futuresfund.backtrader_engine import _chart_of, script_as_run
    from futuresfund.learn import _with_contract_point
    from futuresfund.library import _measured_script
    from futuresfund.pinets_engine import run_pinets
    from futuresfund.research_bars import research_series
    from futuresfund.strategy import pine_text

    if _MEASURING["running"]:
        return {"started": False, "reason": "already measuring"}
    store = load_store()
    todo = [row for row in filed_rows() if redo or not (store.get(row_key(row)) or {}).get("trades")]
    if limit:
        todo = todo[:limit]
    _MEASURING.update({"running": True, "done": 0, "total": len(todo), "started": time.strftime("%Y-%m-%d %H:%M:%S")})
    frames: dict = {}
    done = []
    try:
        for row in todo:
            root, timeframe = root_of(row), str(row.get("timeframe") or "")
            pine = _measured_script(row.get("source_sha")) or pine_text(str(row.get("file") or ""))
            entry = {"id": row.get("id"), "at": time.strftime("%Y-%m-%d %H:%M:%S")}
            try:
                if not pine:
                    raise ValueError("script not found")
                through = _epoch_of(row.get("tested_through"))
                frame_key = (root, timeframe, bool(through))
                if frame_key not in frames:
                    frames[frame_key] = research_series(root, timeframe, until_hole=not through)
                bars = frames[frame_key]
                if through:
                    bars = [bar for bar in bars if int(bar.get("t") or 0) <= through]
                chart = _chart_of(bars)
                run = chart.bars(chart.first(None))
                params = _with_contract_point(dict(row.get("params") or {}), root)
                trades = [kept for kept in (kept_trade(t, root) for t in run_pinets(script_as_run(pine, params, root), run, timeframe, root)) if kept]
                if not trades:
                    raise ValueError("no trades")
                # Both profits are the chart's own contract: the kept trades are full-size, and a row counted on a
                # micro keeps what it made at full size in "full_size".
                full = row.get("full_size") if isinstance(row.get("full_size"), dict) else {}
                entry.update({"trades": trades, "net_profit": round(sum(t["pnl"] for t in trades), 2), "filed_profit": full.get("net_profit", row.get("net_profit")),
                              "count": len(trades), "filed_trades": row.get("trades")})
            except Exception as error:  # one strategy's failure must not stop the rest
                entry["error"] = str(error)[:300]
            store = load_store()
            store[row_key(row)] = entry
            _write_store(store)
            done.append(entry)
            _MEASURING["done"] += 1
    finally:
        _MEASURING["running"] = False
        with _LOCK:
            _CACHE["payload"] = None
    return {"measured": len(done), "errors": sum(1 for e in done if e.get("error"))}


def measure_in_background() -> dict:
    if _MEASURING["running"]:
        return {"started": False, **_MEASURING}
    threading.Thread(target=measure_missing, daemon=True, name="steady-mix-trades").start()
    return {"started": True}


if __name__ == "__main__":
    print("\n".join(report()["lines"]))

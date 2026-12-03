"""Evaluation blends (owner, 2026-11-16): blends that try to pass a 100k evaluation, +$6,000 in 30 days or less.

The weekly blends are for an account already passed (the 50k live PA account): steady, every 2-week stretch up.
They take too long to pass an evaluation. This table is the other job: reach +$6,000 within 30 calendar days of
any start day without touching the trail, judged on a $3,500 trail and on a tighter $3,000 trail. Nothing in the
weekly blends is removed or changed; this reads the same rerun trades (researchNotes/weekly_blend_trades.json).

1. Screen. Every blend of 1 to 4 instruments, one strategy on each (a micro and its full-size contract are one
   instrument), at one micro each, is scored on its session days: profit for each 21 session days (about 30
   calendar days) over its largest drawdown, closed days. A size scales both, so the ratio says how far a blend
   can be pushed toward +$6,000 before the trail. The best SCREENED go on.
2. Sizes. Each screened blend is sized for each trail: all members step up together one size at a time, then one
   member at a time up or down, keeping the sizes that pass the most 30-day windows (then the furthest toward
   +$6,000 where none pass), inside the 100k account's contract limit (a micro counts a tenth).
3. The windows. Every session day with 30 full days after it is a start. A start passes when the balance reaches
   +$6,000 before it touches the floor: the trail under the highest end-of-day balance, a floor that stops at
   -$500 (the 100k account's rule), with every open trade at its worst price. A start fails when the floor is
   touched first, or runs out of time when 30 days pass without either.
4. Ranked: the most starts passed, then the fewest breached, then the fewest days to +$6,000, then the profit over
   the year at those sizes.
"""

from __future__ import annotations

import heapq
import threading
import time
import traceback
from bisect import bisect_right
from datetime import timedelta
from itertools import combinations, product

from futuresfund import weekly_blend as wb

TARGET = 6000.0                 # dollars to pass the evaluation (owner, 2026-11-16)
DAYS = 30                       # calendar days to reach it
TRAILS = {"3500": 3500.0, "3000": 3000.0}   # the evaluation's trailing drawdown, and the tighter one the owner would like
LOCK_FLOOR = -500.0             # the floor stops rising here, as on the 100k account
ACCOUNT = "100k"                # its contract limit
MIN_MEMBERS = 1
MAX_MEMBERS = 4
MIN_DAYS = 120                  # session days a blend was tested on together
SESSIONS_A_MONTH = 21.0         # session days in 30 calendar days
# The screen keeps SCREEN_SPREAD times the blends it sizes, then sizes the best with no strategy in more than
# SCREEN_MEMBER_CAP of them (owner, 2026-11-20: more strategies in the blends).
SCREEN_SPREAD = 10
SCREEN_MEMBER_CAP = 15
SCREENED = 150                  # blends sized after the screen
SHOWN = 100
FINE_STEPS = 10                 # one-member moves after the all-together climb
REFRESH_SECONDS = 3600          # hourly, with the weekly blends (owner, 2026-12-02)
BOOT_DELAY_SECONDS = 600        # after the Blend researcher's first measuring
RESEARCHER = "Evaluation researcher"

GUIDELINES = [
    "The evaluation goal: +$6,000 within 30 days of the day the account starts, without touching the trail. A $3,500 trail is the rule; a $3,000 trail is better.",
    "Speed matters here, unlike the live accounts: a blend that makes $6,000 in 20 days and sometimes runs out of time beats a steady one that needs 100 days.",
    "Every start day counts: a blend that passes only when started on a lucky day is not ready. Pass the most 30-day windows, then breach the fewest.",
    "The trail is the limit. Size up as far as the trail allows and no further: one bad week early in the window ends the evaluation.",
    "One strategy for each instrument, on 1 to 4 instruments. A micro and its full-size contract are the same instrument.",
    "Every instrument is in contention, full-size and micro, inside the 100k account's contract limit (a micro counts a tenth).",
    "Change input values only. Each script keeps its own exit, and no entry filter is added.",
    "The weekly blends are for the accounts already passed (the 50k live PA account). Nothing here changes them.",
]

_LOCK = threading.Lock()
_STATUS = {"running": False, "step": "", "started": "", "finished": ""}
_SUPERVISED = {"on": False}
_BOARD = {"board": None}


def result_path():
    return wb._notes() / "eval_blends.json"


# --------------------------------------------------------------------------- the screen

def _screen(pool: list[tuple[dict, dict, list[dict]]]) -> dict:
    """Every blend of 1 to 4 instruments at one micro each, scored by profit a month over its largest drawdown."""
    import numpy as np

    days = sorted({wb.session_day(t["out"]) for _c, _e, trades in pool for t in trades})
    if not days:
        return {"top": [], "tried": 0}
    index_of = {d: i for i, d in enumerate(days)}
    width = len(days)
    values = np.full((len(pool), width), np.nan)
    for row, (_cand, entry, trades) in enumerate(pool):
        span = wb._span(entry)
        if span:
            lo = bisect_right(days, span[0] - timedelta(days=1))
            hi = bisect_right(days, span[1])
            values[row, lo:hi] = 0.0
        for t in trades:
            i = index_of[wb.session_day(t["out"])]
            if np.isnan(values[row, i]):
                values[row, i] = 0.0
            values[row, i] += float(t["pnl"])
    groups: dict[str, list[int]] = {}
    for row, (cand, _e, _t) in enumerate(pool):
        groups.setdefault(cand["market"], []).append(row)
    markets = sorted(groups)
    top: list = []
    tried = 0
    for size in range(MIN_MEMBERS, MAX_MEMBERS + 1):
        for chosen in combinations(markets, size):
            widest = max(chosen, key=lambda m: len(groups[m]))
            head = [m for m in chosen if m != widest]
            tail = groups[widest]
            tail_values = values[tail]
            for heads in product(*(groups[m] for m in head)):
                total = values[list(heads)].sum(axis=0) + tail_values if heads else tail_values
                tried += len(tail)
                inside = ~np.isnan(total)
                n = inside.sum(axis=1)
                safe = np.where(inside, total, 0.0)
                cum = np.cumsum(safe, axis=1)
                peak = np.maximum.accumulate(np.maximum(cum, 0.0), axis=1)
                drawdown = np.max(peak - cum, axis=1)
                monthly = cum[:, -1] / np.maximum(n, 1) * SESSIONS_A_MONTH
                score = monthly / np.maximum(drawdown, 50.0)
                for j in np.nonzero((n >= MIN_DAYS) & (monthly > 0))[0]:
                    item = (float(score[j]), tuple(sorted(list(heads) + [tail[int(j)]])))
                    if len(top) < SCREENED * SCREEN_SPREAD:
                        heapq.heappush(top, item)
                    elif item > top[0]:
                        heapq.heapreplace(top, item)
    return {"top": wb.spread(top, SCREENED, SCREEN_MEMBER_CAP), "tried": tried}


# --------------------------------------------------------------------------- the 30-day windows

def windows(blend: wb.Blend) -> list[tuple[int, int, int, int]]:
    """(day index, first exit, end exit, end day index) for every start day with 30 full days after it."""
    if not blend.count:
        return []
    last = blend.days[-1]
    bounds = blend.day_starts + [blend.count]
    out = []
    for k, s0 in enumerate(blend.day_starts):
        limit = blend.days[s0] + timedelta(days=DAYS)
        if limit > last:
            break
        end = bisect_right(blend.days, limit)
        out.append((k, s0, end, bounds.index(end) if end in bounds else len(bounds) - 1))
    return out


def judge(blend: wb.Blend, s, trail: float, spans: list | None = None) -> dict:
    """Every 30-day window at these counts: passed (+$6,000 first), breached (the floor first) or out of time."""
    import numpy as np

    spans = windows(blend) if spans is None else spans
    if not spans:
        return {"starts": 0, "passed": 0, "breached": 0, "out_of_time": 0, "progress": 0.0, "days": []}
    bb = blend.Bb @ s
    after = bb + blend.P @ s
    worst = bb + blend.A @ s
    bounds = np.array(blend.day_starts + [blend.count])
    lengths = np.diff(bounds)
    closes = after[bounds[1:] - 1]
    passed = breached = 0
    progress = 0.0
    taken = []
    for k, s0, end, k_end in spans:
        base = bb[s0]
        low = worst[s0:end] - base
        highs = np.maximum.accumulate(np.maximum(closes[k:k_end] - base, 0.0))
        before = np.concatenate(([0.0], highs[:-1]))
        floor = np.minimum(np.repeat(before, lengths[k:k_end]) - trail, LOCK_FLOOR)
        hit = np.nonzero(low <= floor)[0]
        gained = after[s0:end] - base
        reach = np.nonzero(gained >= TARGET)[0]
        if reach.size and (not hit.size or reach[0] < hit[0]):
            passed += 1
            progress += 1.0
            taken.append((blend.days[s0 + int(reach[0])] - blend.days[s0]).days)
        elif hit.size:
            breached += 1
        else:
            progress += max(0.0, float(gained.max())) / TARGET if gained.size else 0.0
    starts = len(spans)
    return {"starts": starts, "passed": passed, "breached": breached, "out_of_time": starts - passed - breached,
            "progress": progress / starts, "days": taken}


def _score(found: dict) -> tuple:
    starts = max(1, found["starts"])
    return (found["passed"] / starts, -found["breached"] / starts, found["progress"])


def size_for(blend: wb.Blend, ladders: list[list[tuple]], trail: float) -> dict | None:
    """All members up together one size at a time while it helps, then one member at a time up or down."""
    spans = windows(blend)
    if not spans:
        return None
    top = wb.max_contracts(ACCOUNT)
    cache: dict = {}

    def state(steps):
        steps = tuple(steps)
        if steps not in cache:
            if sum(ladders[i][steps[i]][3] for i in range(len(steps))) > top + 1e-9:
                cache[steps] = None
            else:
                s = blend.vector([(ladders[i][steps[i]][1], ladders[i][steps[i]][2]) for i in range(len(steps))])
                found = judge(blend, s, trail, spans)
                cache[steps] = (_score(found), found, s)
        return cache[steps]

    steps = [0] * len(ladders)
    best = state(steps)
    while True:
        up = [min(step + 1, len(ladders[i]) - 1) for i, step in enumerate(steps)]
        if up == steps:
            break
        tried = state(up)
        if tried is None or tried[0] <= best[0]:
            break
        steps, best = up, tried
    for _ in range(FINE_STEPS):
        moves = []
        for i in range(len(steps)):
            for delta in (1, -1):
                at = steps[i] + delta
                if 0 <= at < len(ladders[i]):
                    nxt = list(steps)
                    nxt[i] = at
                    tried = state(nxt)
                    if tried is not None:
                        moves.append((tried[0], nxt, tried))
        if not moves:
            break
        score, nxt, tried = max(moves, key=lambda m: m[0])
        if score <= best[0]:
            break
        steps, best = nxt, tried
    return {"steps": steps, "found": best[1], "vector": best[2]}


def _row(members: list[dict], blend: wb.Blend, sized: dict, ladders: list, trail_name: str, stats_of: dict) -> dict:
    import numpy as np

    found, vec = sized["found"], sized["vector"]
    year = blend.measure(vec)
    taken = sorted(found["days"])
    trades = int(sum(blend.N[c] for c in range(len(vec)) if vec[c] > 0))
    sessions = max(1, len(blend.day_starts))
    starts = max(1, found["starts"])
    return {
        "key": wb.blend_key(members), "trail": trail_name,
        "members": [{**wb._member_row(m, ladders[i][sized["steps"][i]][0]), "role": part}
                    for i, (m, part) in enumerate(zip(members, wb.roles([stats_of.get(m["key"]) for m in members])))],
        "contracts": round(sum(ladders[i][sized["steps"][i]][3] for i in range(len(members))), 1),
        "starts": found["starts"], "passed": found["passed"], "breached": found["breached"], "out_of_time": found["out_of_time"],
        "pass_share": round(100.0 * found["passed"] / starts, 1),
        "breach_share": round(100.0 * found["breached"] / starts, 1),
        "days_typical": float(np.median(taken)) if taken else None, "days_fastest": taken[0] if taken else None,
        "profit": round(year["profit"], 2), "drawdown": round(year["drawdown"], 2), "worst_day": round(year["worst_day"], 2),
        "average_month": round(year["profit"] / sessions * SESSIONS_A_MONTH, 2),
        "trades": trades, "expectancy": round(year["profit"] / trades, 2) if trades else None,
        "from": blend.days[0].isoformat() if blend.days else None,
        "through": blend.days[-1].isoformat() if blend.days else None,
    }


def _rank(row: dict) -> tuple:
    return (-row["pass_share"], row["breach_share"], row["days_typical"] if row["days_typical"] is not None else 999, -row["profit"])


def compute(store: dict | None = None, pool_rows: list[dict] | None = None, limits: dict | None = None) -> dict:
    """The evaluation table from the weekly blends' rerun trades."""
    store = wb.fresh_trades() if store is None else store
    pool_rows = wb.distinct(wb.candidates(store, with_sides=False) if pool_rows is None else pool_rows, store)
    fee = wb._micro_fee(limits)
    skip = set(wb.deleted())
    measured = []
    for cand in pool_rows:
        entry = store.get(cand["key"])
        if not isinstance(entry, dict) or entry.get("error") or not entry.get("trades"):
            continue
        unit = wb._unit(cand, entry, fee)
        if sum(float(t["pnl"]) for t in unit) <= 0:
            continue
        measured.append((cand, entry, unit))
    stats_of = {}
    for cand, entry, _unit in measured:
        try:
            stats_of[cand["key"]] = wb._stats_one(cand, entry, fee)
        except Exception:
            traceback.print_exc()
    screened = _screen(measured)
    trails: dict[str, list[dict]] = {name: [] for name in TRAILS}
    sized = 0
    for _score_value, group in screened["top"]:
        members = [measured[i][0] for i in group]
        if wb.blend_key(members) in skip:
            continue
        member_bases = [wb.bases(measured[i][0], measured[i][1]["trades"], fee) for i in group]
        spans = [wb._span(measured[i][1]) for i in group]
        span = (max(s[0] for s in spans), min(s[1] for s in spans)) if all(spans) else None
        try:
            blend = wb.Blend(members, member_bases, span)
        except Exception:
            traceback.print_exc()
            continue
        ladders = [wb.rungs(m, ACCOUNT) for m in members]
        sized += 1
        for name, trail in TRAILS.items():
            result = size_for(blend, ladders, trail)
            if result is None:
                continue
            trails[name].append(_row(members, blend, result, ladders, name, stats_of))
    summary = {}
    for name, rows in list(trails.items()):
        rows.sort(key=_rank)
        # The same script listed twice (the library and a research note) gives the same blend twice: show it once.
        seen, unique = set(), []
        for row in rows:
            mark = (tuple(sorted((m["title"], m["root"], m["timeframe"], m["size"]) for m in row["members"])), row["passed"], row["profit"])
            if mark not in seen:
                seen.add(mark)
                unique.append(row)
        trails[name] = rows = wb.capped(unique, wb.MEMBER_CAP)
        best = rows[0] if rows else None
        summary[name] = {
            "blends": len(rows), "any_pass": sum(1 for row in rows if row["passed"]),
            "half_pass": sum(1 for row in rows if row["pass_share"] >= 50.0),
            "best_pass_share": best["pass_share"] if best else None,
            "best_days": best["days_typical"] if best else None,
        }
    return {
        "computed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "target": TARGET, "days": DAYS, "trails_rule": {name: trail for name, trail in TRAILS.items()},
        "max_contracts": wb.max_contracts(ACCOUNT), "measured": len(measured), "candidates": len(pool_rows),
        "tried": screened["tried"], "sized": sized,
        "trails": {name: rows[:SHOWN] for name, rows in trails.items()}, "summary": summary,
    }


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


def refresh() -> dict:
    """The Evaluation researcher's run: screen, size for both trails, rank and save."""
    with _LOCK:
        if _STATUS["running"]:
            return {"started": False, "reason": "already running"}
        _STATUS.update({"running": True, "step": "sizing", "started": time.strftime("%Y-%m-%d %H:%M:%S")})
    _set_status("working")
    try:
        _post(f"Screening every blend of 1 to 4 instruments for a 100k evaluation: +{_money(TARGET)} within {DAYS} days, "
              f"on a {_money(TRAILS['3500'])} and a {_money(TRAILS['3000'])} trail.", "log")
        result = compute()
        wb._write(result_path(), result)
        _post(" ".join(lines(result, top=2)))
        return {"started": True, "sized": result["sized"]}
    except Exception as error:
        _post(f"The evaluation blends run stopped: {error}", "error")
        raise
    finally:
        _STATUS.update({"running": False, "step": "", "finished": time.strftime("%Y-%m-%d %H:%M:%S")})
        _set_status("idle")


def _safe_refresh() -> None:
    try:
        refresh()
    except Exception:
        traceback.print_exc()


def refresh_in_background() -> dict:
    if _STATUS["running"]:
        return {"started": False, **dict(_STATUS)}
    threading.Thread(target=_safe_refresh, daemon=True, name="eval-blends").start()
    return {"started": True}


def supervise(board=None) -> None:
    """The Evaluation researcher works on its own: ten minutes after the desk starts, then every two hours."""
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

    threading.Thread(target=loop, daemon=True, name="eval-blends-supervisor").start()


def view() -> dict:
    saved = wb._read(result_path(), {})
    gone = set(wb.deleted())
    if saved.get("trails"):
        saved["trails"] = {name: [row for row in rows if row.get("key") not in gone] for name, rows in saved["trails"].items()}
    return {**saved, "status": dict(_STATUS), "guidelines": GUIDELINES,
            "target": saved.get("target", TARGET), "days": saved.get("days", DAYS)}


# --------------------------------------------------------------------------- words

def _money(value) -> str:
    return wb._money(value)


def lines(found: dict | None = None, top: int = 3) -> list[str]:
    """The evaluation blends in words, for the board and the 5:00pm email."""
    found = view() if found is None else found
    if not found.get("computed_at"):
        return ["Evaluation blends: the first run has not finished yet."]
    out = [
        f"Evaluation blends (computed {found['computed_at']}): {found.get('tried', 0):,} blends of 1 to 4 instruments screened, "
        f"the best {found.get('sized', 0)} sized to reach +{_money(found.get('target', TARGET))} within {found.get('days', DAYS)} days "
        f"of every start day on a 100k evaluation."
    ]
    for name in TRAILS:
        rows = (found.get("trails") or {}).get(name) or []
        summary = (found.get("summary") or {}).get(name) or {}
        if not rows:
            out.append(f"{_money(float(name))} trail: no blend sized yet.")
            continue
        out.append(f"{_money(float(name))} trail: {summary.get('any_pass', 0)} blends passed at least one 30-day window, "
                   f"{summary.get('half_pass', 0)} passed half of them or more.")
        for number, row in enumerate(rows[:top], start=1):
            days = f", typically in {row['days_typical']:g} days (fastest {row['days_fastest']})" if row.get("days_typical") is not None else ""
            out.append(
                f"  {number}. {wb._names(row)}: passed {row['passed']} of {row['starts']} start days ({row['pass_share']:g}%){days}, "
                f"breached {row['breached']}, out of time {row['out_of_time']}; "
                f"{_money(row['profit'])} over the year at these sizes, drawdown {_money(row['drawdown'])}, worst day {_money(row['worst_day'])}."
            )
    return out

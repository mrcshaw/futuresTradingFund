"""The instrument round: which instrument research turns to next (owner's one-shot 2-to-1 plan, 2026-12-18).

Every chartData root is in the round (roster.ENGINE_ROOTS), and every reader sees the same order. An instrument
with no passing strategy (no shelf row and no Not tested row that passes library_ready today) comes before one
that has one. Inside each group the instrument that waited longest since a study or a draft for it last started
comes first: touch writes that stamp to researchNotes/instrument_round.json when a study or a draft starts, and
the file is seeded from the proving ledger's `updated` times when it does not exist yet. Ties go alphabetical with
gold (SEED) first, so gold is first on day one. The strategy writers take next_root (delta_core.next_target
delegates here), which keeps to the instruments a strategy can be filed on; engine 4's spare-chart path and a paused instrument's engines take order(), and
GET /api/instruments shows the round on the library page.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path

from futuresfund.safe_write import write_text

SEED = ("GC",)
# How long the library scan behind has_passing is kept, like delta_core.coverage.
PASSING_SECONDS = 300
# The chart a writer serves breaks a tie between roots nothing else separates, so the 5- and 15-minute
# writers do not both start on the same instrument at the same moment.
CHART_TURN = {"5m": 0, "15m": 1, "1h": 2}
STAMP = "%Y-%m-%d %H:%M:%S"
_LOCK = threading.Lock()
_PASSING: dict = {"at": 0.0, "found": {}}
_PASSING_LOCK = threading.Lock()
# Whether this process has read or written the stamp file: a file seen before that looks missing is read again,
# a file never seen is simply not there yet.
_SEEN: dict = {"path": None}


STAMP_DIR: Path | None = None   # tests point the stamp file at a folder of their own (tests/__init__.py), never the desk's notes
_DESK_NOTES = Path(__file__).resolve().parent / "researchNotes"


def path() -> Path:
    """The stamp file, beside the other research notes (learn.NOTES). A test run that left learn.NOTES at the desk's own
    folder writes under STAMP_DIR instead; a test that pointed learn.NOTES at its own folder is followed there."""
    from futuresfund import learn

    notes = Path(learn.NOTES)
    if STAMP_DIR is not None and notes.resolve() == _DESK_NOTES:
        return Path(STAMP_DIR) / "instrument_round.json"
    return notes / "instrument_round.json"


def _read() -> dict | None:
    """The stamp file, or None when it is not there or cannot be read.

    On the desk's shared folder a file being replaced looks missing for a moment, so a read is tried again.
    """
    file = path()
    for attempt in range(4):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            _SEEN["path"] = str(file)
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            if _SEEN["path"] != str(file):
                return None
        except (OSError, ValueError):
            pass
        time.sleep(0.05)
    return None


def _write(data: dict) -> None:
    file = path()
    file.parent.mkdir(parents=True, exist_ok=True)
    write_text(file, json.dumps(data, indent=1, sort_keys=True), swap_only=True)
    _SEEN["path"] = str(file)


def _seed() -> dict:
    """Stamps from the proving ledger: each root's newest `updated`, so the round starts from what research did
    before the file existed. Empty when the ledger is empty, and then every root ties and SEED goes first."""
    try:
        from futuresfund import proving

        ledger = proving._load()
    except Exception:
        return {}
    out: dict = {}
    for row in ledger.values():
        if not isinstance(row, dict):
            continue
        root = str(row.get("root") or "").strip().upper()
        when = str(row.get("updated") or "")
        if root and when and when > str((out.get(root) or {}).get("last_started") or ""):
            out[root] = {"last_started": when, "last_by": "proving ledger", "count": 0}
    return out


def stamps() -> dict:
    """{ROOT: {last_started, last_by, count}}. Read from the file; seeded in memory from the proving ledger when the
    file is not there yet (touch writes it the first time a study or draft starts)."""
    with _LOCK:
        data = _read()
    return data if data is not None else _seed()


def touch(root: str, by: str = "") -> dict:
    """Stamp that a study or a draft for this instrument starts now. `by` says who: "engine 6", "writer 5m".

    Written under a lock, whole file at a time, so the chart engines can stamp at once.
    """
    key = str(root or "").strip().upper()
    if not key:
        return {}
    with _LOCK:
        data = _read()
        if data is None:
            data = _seed()
        entry = dict(data.get(key) or {})
        entry.update({"last_started": time.strftime(STAMP), "last_by": str(by or ""), "count": int(entry.get("count") or 0) + 1})
        data[key] = entry
        try:
            _write(data)
        except OSError:
            pass
    return entry


# --------------------------------------------------------------------------- what the library holds per instrument

def root_of_row(row: dict) -> str:
    """The research root a library row belongs to: its contract's root (library._RESEARCH_ROOT, then contracts.root_of),
    else the instrument it names. Blank when neither is known."""
    from futuresfund import library

    contract = str(row.get("contract") or "").strip()
    root = library._RESEARCH_ROOT.get(contract)
    if root:
        return root
    if contract:
        try:
            from futuresfund.contracts import root_of

            return root_of(contract)
        except ValueError:
            pass
    return str(row.get("instrument") or "").strip().upper()


def _number(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("-inf")


def _rank(row: dict) -> tuple:
    """The owner's order for the best row: the higher win rate, then more trades, then the profit."""
    return (_number(row.get("win_rate")), _number(row.get("trades")), _number(row.get("net_profit")))


def _scan() -> dict:
    """The two stored tables as they are on disk (library._load_index_rows, library._load_untested): plain reads, so
    the round, which engine 4 asks on every pass, never rewrites a library file the way a page read's merge can."""
    from futuresfund import library

    found: dict = {}
    for row in list(library._load_index_rows()) + list(library._load_untested() or []):
        if not isinstance(row, dict) or not row.get("id"):
            continue
        root = root_of_row(row)
        if not root:
            continue
        slot = found.setdefault(root, {"passing": [], "rows": []})
        slot["rows"].append(row)
        try:
            if library.library_ready(row):
                slot["passing"].append(row)
        except Exception:
            continue
    return found


def summary(fresh: bool = False) -> dict:
    """{ROOT: {"passing": [rows that pass library_ready today], "rows": [every row]}} over the shelf and the Not tested
    list, kept PASSING_SECONDS. has_passing and the instruments table read it."""
    with _PASSING_LOCK:
        if not fresh and _PASSING["at"] and time.monotonic() - _PASSING["at"] < PASSING_SECONDS:
            return _PASSING["found"]
    found = _scan()
    with _PASSING_LOCK:
        _PASSING["at"] = time.monotonic()
        _PASSING["found"] = found
    return found


def has_passing(root: str) -> bool:
    """True when the instrument has a shelf row or a Not tested row that passes the acceptance today."""
    return bool((summary().get(str(root or "").upper()) or {}).get("passing"))


# --------------------------------------------------------------------------- the order

def _key(root: str, passing: dict, stamped: dict) -> tuple:
    """No passing strategy first; a SEED root (gold, the owner's starting point) leads until the round itself has
    started it once (a stamp seeded from the proving ledger does not count); then the oldest stamp (never stamped
    first), then the name."""
    entry = stamped.get(root) or {}
    has_passing = bool(passing.get(root, {}).get("passing"))
    untouched = not int(entry.get("count") or 0)
    return (1 if has_passing else 0, 0 if root in SEED and untouched else 1, str(entry.get("last_started") or ""), 0 if root in SEED else 1, root)


def order(roots, timeframe: str | None = None, missing_first: bool = True) -> list[str]:
    """The instruments in the round's order. Reads the library and the stamps, writes nothing.

    With a timeframe, the roots nothing separates at the front (same group, same stamp) are rotated by the chart's
    CHART_TURN, so two writers starting at the same moment take different instruments. missing_first=False leaves out
    the first rule, that an instrument without a passing strategy goes ahead of one that has one.
    """
    listed = [str(root or "").strip().upper() for root in roots if str(root or "").strip()]
    if not listed:
        return []
    passing = summary() if missing_first else {}
    stamped = stamps()
    ordered = sorted(dict.fromkeys(listed), key=lambda root: _key(root, passing, stamped))
    turn = CHART_TURN.get(str(timeframe or ""), 0)
    if turn and len(ordered) > 1:
        # Nothing separates roots with the same pass state and the same stamp; the seed's place in that group only
        # says who the first writer takes, the next writer takes the next name.
        def group(root: str) -> tuple:
            key = _key(root, passing, stamped)
            return (key[0], key[2])   # the pass state and the stamp; the seed ranks (key[1], key[3]) only order inside the group

        head = group(ordered[0])
        tied = [root for root in ordered if group(root) == head]
        if len(tied) > 1:
            pick = tied[turn % len(tied)]
            ordered.remove(pick)
            ordered.insert(0, pick)
    return ordered


def next_root(timeframe: str | None = None, stamp: bool = True, by: str = "") -> str:
    """The instrument a strategy writer starts a draft for: the one that waited longest among those a strategy can be
    filed on (older_years.can_file: NQ, ES and gold on 2026-12-25; 56 of 77 drafts were for others and could never pass).

    An instrument that already has a passing strategy takes its turn like the rest here: with three of them, holding it
    back would mean it never gets a new script. The pick is stamped as that draft's start (touch), so the next writer
    moves on. When none can be filed, the round's own order decides; ES when nothing is in research.
    """
    from futuresfund import learn, older_years

    roots = [str(root).upper() for root in learn.research_instruments()]
    if not roots:
        return "ES"
    fileable = [root for root in roots if older_years.can_file(root, timeframe or "5m")]
    root = order(fileable or roots, timeframe, missing_first=not fileable)[0]
    if stamp:
        touch(root, by or (f"writer {timeframe}" if timeframe else "writer"))
    return root


# --------------------------------------------------------------------------- the instruments table

def _days_since(stamp: str) -> float | None:
    try:
        when = datetime.strptime(str(stamp or "")[:19], STAMP)
    except ValueError:
        return None
    return round(max(0.0, (datetime.now() - when).total_seconds() / 86400.0), 1)


def status() -> list[dict]:
    """One row per root in roster.ENGINE_ROOTS for the Instruments table on the library page.

    has_passing and the best row (the passing rows first, else any row: win rate, then trades) from the library,
    last_remeasured and under_bar_now (how many of its rows the weekly re-measure found under the bar) from
    library_week, last_touched and waiting_days from the stamps, in_round when the root has a chart folder and is
    not paused, and `next`, its place in the round (1 is next), for the roots in research.
    """
    from futuresfund import learn
    from futuresfund.roster import ENGINE_ROOTS

    try:
        from futuresfund.library_week import year_results

        year = year_results()
    except Exception:
        year = {}
    found = summary()
    stamped = stamps()
    in_round = [str(root).upper() for root in learn.research_instruments()]
    ordered = order(in_round) if in_round else []
    rows = []
    for root in ENGINE_ROOTS:
        slot = found.get(root) or {"passing": [], "rows": []}
        pool = slot["passing"] or slot["rows"]
        best = max(pool, key=_rank) if pool else None
        checks = [year.get(f"{row.get('id')}|{row.get('contract')}") or {} for row in slot["rows"]]
        checked = [str(item.get("checked_at") or "") for item in checks if item.get("checked_at")]
        entry = stamped.get(root) or {}
        rows.append({
            "root": root,
            "has_passing": bool(slot["passing"]),
            "rows": len(slot["rows"]),
            "best_id": (best or {}).get("id"),
            "best_title": (best or {}).get("title"),
            "best_contract": (best or {}).get("contract"),
            "best_timeframe": (best or {}).get("timeframe"),
            "best_win_rate": (best or {}).get("win_rate"),
            "best_trades": (best or {}).get("trades"),
            "best_passes": bool(best) and bool(slot["passing"]),
            "last_remeasured": max(checked) if checked else "",
            "under_bar_now": sum(1 for item in checks if item.get("passed") is False),
            "last_touched": str(entry.get("last_started") or ""),
            "last_by": str(entry.get("last_by") or ""),
            "waiting_days": _days_since(entry.get("last_started")) if entry.get("last_started") else None,
            "in_round": root in in_round,
            "next": ordered.index(root) + 1 if root in ordered else None,
        })
    return rows


try:
    from fastapi import APIRouter

    router = APIRouter()

    @router.get("/api/instruments")
    def instruments_view():
        """The Instruments table: one row per root in ENGINE_ROOTS (status)."""
        return status()
except ImportError:  # the desk always has FastAPI; a bare test environment may not
    router = None

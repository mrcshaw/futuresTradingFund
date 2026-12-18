"""PineTS studies grouped by the contract that made the money.

A script keeps one row per contract and timeframe (owner, 2026-11-12): a run that passes acceptance beats
one that fails, then the higher profit / drawdown (micro_account.ratio_of) wins. Lists are ordered by that
ratio, highest first. A run on a full-size chart (ES, NQ, YM, GC) is filed under that chart's contract and
names the micro its trades are counted on ("trades_on"); its dollars are for one micro, and its size is solved.
A row stored in full-size dollars before that date stays as it is on disk: every read shows and judges it
through micro_account.view, which re-prices it on the micro and solves its size.
Whether a result passes is objective.acceptance_misses, for this shelf and the waiting list alike.
The most profitable shelf shows a run only after it is profitable on the full
five-year dataset: profit over $20,000, no single trade loses more than $750,
and one version of each strategy name on each contract and timeframe. A one-year
research run stays on the waiting list until that longer test. A two-year table
is a later shelf and is not this one.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path

_STAND_INS = {"donchian", "ema_cross", "rsi_revert", "vwap_side", "bollinger", "macd", "poc_pullback", "supertrend"}
# Library rows measured on an older engine are measured again when this changes.
LIBRARY_ENGINE = "pinets-1"
OBJECTIVE_TAG = "micro-ratio"   # how the shelf is folded and sorted; see objective.py (objective.stamp adds the headquarters figures)
_RESEARCH_ROOT = {"ES1!": "ES", "NQ1!": "NQ", "MNQ1!": "MNQ", "MES1!": "MES", "GC1!": "GC", "M2K1!": "M2K", "YM1!": "YM",
                  "SI1!": "SI", "CL1!": "CL", "HG1!": "HG", "MBT1!": "MBT",
                  "PA1!": "PA", "PL1!": "PL",
                  # Back in the round since 2026-12-18 (roster.ENGINE_ROOTS): their rows are labelled and measured like the rest.
                  "NG1!": "NG", "LE1!": "LE", "GF1!": "GF"}
_NOTES = Path(__file__).resolve().parent / "researchNotes"
_CACHE: dict = {"stamp": None, "rows": [], "index_mtime": None}
_INDEX_LOCK = threading.Lock()

# Checked before the ES default. A study that names no contract was run on the ES chart.
_NAMED = (
    ("MNQ1!", "Micro Nasdaq", ("mnq",)),
    ("MES1!", "Micro S&P", ("mes",)),
    ("M2K1!", "Micro Russell", ("m2k",)),
    ("YM1!", "Dow", ("ym",)),
    ("GC1!", "Gold", ("gold", "mgc", "gc", "qo")),
    ("NQ1!", "Nasdaq", ("nq", "nasdaq")),
    ("CL1!", "Crude", ("crude", "cl")),
    ("SI1!", "Silver", ("silver", "si")),
    ("HG1!", "Copper", ("copper", "hg", "mhg")),
    ("MBT1!", "Micro bitcoin", ("bitcoin", "btc", "mbt")),
    ("PA1!", "Palladium", ("palladium",)),
    ("PL1!", "Platinum", ("platinum",)),
    ("NG1!", "Natural gas", ("ng", "natgas", "natural gas")),
    # Feeder before live: "cattle" alone is the live cattle market, so a feeder title has to be read first.
    ("GF1!", "Feeder cattle", ("gf", "feeder", "feeder cattle")),
    ("LE1!", "Live cattle", ("le", "cattle", "live cattle")),
    ("ES1!", "ES", ("es",)),
)
_DEFAULT = ("ES1!", "ES")


def _with_point_value(source: str, point: float) -> str:
    """Dollar stops use this contract's point value. Nasdaq is 20, not the 50 written for ES.

    Every contract is rewritten, ES too: a script written for MNQ says 2, and ES is 50.
    """
    return re.sub(
        r"((?:pv|point_value|pointvalue)\s*=\s*input\.float\(\s*)[-0-9.]+",
        lambda match: f"{match.group(1)}{point:g}",
        source or "",
        flags=re.IGNORECASE,
    )


def for_contract(source: str, instrument: str | None) -> str:
    """The script with the point value of the contract it is opened for. Gold is 100, MNQ is 2, MES is 5."""
    from futuresfund.contracts import POINT_VALUE, root_of

    try:
        root = root_of(str(instrument or "ES"))
    except ValueError:
        root = "ES"
    return _with_point_value(source, float(POINT_VALUE.get(root, 50)))


def contract_of(title: str, filename: str = "", explicit: str | None = None) -> tuple[str, str]:
    """Return the contract symbol and the shelf name."""
    if explicit:
        text = str(explicit).strip()
        folded = text.upper()
        if folded.startswith("QO") or folded.startswith("MGC") or folded.startswith("GC") or folded == "GOLD":
            return "GC1!", "Gold"
        for symbol, label, _words in _NAMED:
            if folded.startswith(symbol[:2]) or text.lower() == label.lower():
                return symbol, label
        return text, text
    blob = f"{title} {filename}".lower()
    for symbol, label, words in _NAMED:
        if any(re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", blob) for word in words):
            return symbol, label
    return _DEFAULT


def versions_filed(script: str, contract: str | None, timeframe: str) -> list[dict]:
    """Rows of this name already on this contract and timeframe, on either library list, as they are shown today (shown_row)."""
    family = strategy_family({"script": script})
    if not family:
        return []
    found = []
    for row in list(_rows()) + list(_untested_rows()):
        if strategy_family(row) != family:
            continue
        if contract and str(row.get("contract") or "") != str(contract):
            continue
        if str(row.get("timeframe") or "") != str(timeframe or ""):
            continue
        found.append(row)
    limits = _limits()
    return [shown_row(row, limits) for row in found]


def shelf_for(script: str, contract: str | None = None) -> list[dict]:
    """Rows of this script actually on the shelf, as they are shown today. The library is the fact, not the test that just finished."""
    wanted = str(script or "").strip()
    if not wanted:
        return []
    found = []
    for row in _rows():
        name = str(row.get("script") or row.get("title") or "")
        if name != wanted and not name.startswith(wanted + " —"):
            continue
        if contract and row.get("contract") != contract:
            continue
        found.append(row)
    limits = _limits()
    return [shown_row(row, limits) for row in found]


def search_library(contract: str | None = None, query: str = "") -> dict:
    """Profitable studies for one contract shelf. Gold stays separate from ES."""
    chosen = str(contract or "ES1!").strip()
    needle = str(query or "").strip().lower()
    limits = _limits()
    recent = recent_results()
    return {
        "contract": chosen,
        "contracts": _shelves(),
        "strategies": [_with_recent(shown_row(row, limits), recent) for row in _matching(_rows(), chosen, needle)],
        "untested": [_with_recent(row, recent) for row in _matching(_with_verdict(_untested_rows(), limits), chosen, needle)],
    }


# ===== Recent market check (owner, 2026-12-16) =====
# "in recent market conditions these are terrible ... add that as a step in the research flow": a library row is
# filed from a one-year search that ended on its tuning date, and nothing measured it again after that. Every
# day the desk runs each library strategy, with its filed inputs and no search, over the last 30 and 90 days
# (the proving stages' windows) and records the result beside the row. Nothing leaves the shelf for it: the
# row is labelled Holding up, Slipping or Failing, so the owner sees which ones still work before using one.
RECENT_DAYS = (30, 90)


def _recent_path() -> Path:
    return _NOTES / "library_recent.json"


def recent_results() -> dict:
    """{id|contract: {"checked_at", "verdict", "30": {...}, "90": {...}}}; empty before the first check."""
    try:
        data = json.loads(_recent_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def recent_verdict(windows: dict) -> str:
    """Holding up: both windows made money. Slipping: the 90 days did, the last 30 did not. Failing: the 90 days lost."""
    month = (windows.get("30") or {}).get("net_profit")
    quarter = (windows.get("90") or {}).get("net_profit")
    if month is None or quarter is None:
        return "Not measured"
    if float(quarter) <= 0:
        return "Failing"
    if float(month) <= 0:
        return "Slipping"
    return "Holding up"


def _with_recent(row: dict, recent: dict) -> dict:
    """The row with its recent check (`recent`) and the weekly newest-year re-measure (`year_now`, library_week)
    attached for the page. A row neither has measured is returned as it is."""
    key = f"{row.get('id')}|{row.get('contract')}"
    found = recent.get(key)
    out = dict(row, recent=found) if found else row
    try:
        from futuresfund.library_week import year_results

        year = year_results().get(key)
    except Exception:
        year = None
    return dict(out, year_now=year) if year else out


def recheck_recent(slot: int = 3, cancel=None) -> dict:
    """Measure every library strategy on the last 30 and 90 days with its filed inputs and record the verdicts."""
    from futuresfund.backtrader_engine import run_script
    from futuresfund.objective import stage_sessions
    from futuresfund.research_bars import research_series

    shelves = [item.get("contract") for item in _shelves()]
    rows: dict[str, dict] = {}
    for contract in shelves:
        found = search_library(contract, "")
        for row in found["strategies"] + found["untested"]:
            rows.setdefault(f"{row.get('id')}|{row.get('contract')}", row)
    frames: dict[tuple, list] = {}
    results = recent_results()
    counts = {"Holding up": 0, "Slipping": 0, "Failing": 0, "Not measured": 0}
    for key, row in rows.items():
        if cancel is not None and cancel.is_set():
            break
        contract = str(row.get("contract") or "")
        root = _RESEARCH_ROOT.get(contract)
        if not root and contract:
            # A contract this table does not name (a chart folder added later): the desk's own roots know it.
            from futuresfund.contracts import root_of as contract_root

            try:
                root = contract_root(contract)
            except ValueError:
                root = None
        timeframe = str(row.get("timeframe") or "")
        script = library_script(str(row.get("id") or ""), contract) if root else None
        if not script or timeframe not in {"2m", "5m", "15m", "1h"}:
            continue
        if (root, timeframe) not in frames:
            frames[(root, timeframe)] = research_series(root, timeframe, until_hole=True)
        windows = {}
        for days in RECENT_DAYS:
            measured = run_script(script["pine"], frames[(root, timeframe)], timeframe, None, cancel, root,
                                  f"Recent {days} days {row.get('title')}", slot, sessions=int(stage_sessions(days))) or {}
            if measured.get("error") or measured.get("fatal") or measured.get("blocked") or measured.get("net_profit") is None:
                continue
            # The dollars the library table shows: full-size when the trades were counted on a micro.
            full = (measured.get("full_size") or {}) if measured.get("trades_on") else {}
            windows[str(days)] = {
                "net_profit": full.get("net_profit", measured.get("net_profit")),
                "max_drawdown": full.get("max_drawdown", measured.get("max_drawdown")),
                **{field: measured.get(field) for field in ("trades", "win_rate", "profit_factor", "tested_from")},
            }
        verdict = recent_verdict(windows)
        counts[verdict] += 1
        results[key] = {"checked_at": _filed_at(), "verdict": verdict, **windows}
        path = _recent_path()
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(results, indent=1), encoding="utf-8")
        temp.replace(path)
    return counts


def _limits() -> dict | None:
    """The acceptance and sizing numbers saved now, read once for a whole list. None when the book cannot be read."""
    try:
        from futuresfund.book import strategy_acceptance

        return strategy_acceptance()
    except Exception:
        return None


def shown_row(row: dict, limits: dict | None = None) -> dict:
    """A stored row as the page and the desks see it today. The stored row is not changed.

    It is micro_account.view(row): a row filed in full-size dollars is re-priced on the micro and sized.
    net_profit and max_drawdown stay in the row's own dollars (one micro on a full-size chart). "sized"
    holds the profit and drawdown at the solved size, "size" names that size ("3 MES", or "" on the row's
    own contract) and "months" is micro_account.months_to_pass.
    """
    from futuresfund import micro_account

    seen = micro_account.view(row, limits)
    if seen.get("net_profit") is not None and not isinstance(seen.get("sized"), dict):
        # A row on its own contract: its account dollars are its own.
        at = micro_account.sized(seen, limits)
        seen["sized"] = {"net_profit": at["net_profit"], "max_drawdown": at["max_drawdown"]}
    seen["months"] = micro_account.months_to_pass(seen, seen.get("days"), limits)
    seen["size"] = micro_account.size_text(seen, limits)
    return seen


def _ratio(row: dict, limits: dict | None = None) -> float:
    """The number rows are ordered and compared by, as the row is judged today: the profit (owner,
    2026-11-12: the most profitable run is the best), or profit / drawdown while results are counted on
    the micro (micro_account.COUNT_ON_MICRO). A row with no result sorts last."""
    from futuresfund import micro_account

    key = "ratio" if micro_account.COUNT_ON_MICRO else "net_profit"
    ratio = micro_account.view(row, limits).get(key) if isinstance(row, dict) else None
    try:
        return float(ratio)
    except (TypeError, ValueError):
        return float("-inf")


def _by_ratio(rows: list[dict]) -> list[dict]:
    """The rows ordered by profit, highest first (profit / drawdown while results are counted on the micro)."""
    limits = _limits()
    return sorted(rows, key=lambda item: _ratio(item, limits), reverse=True)


def _with_verdict(rows: list[dict], limits: dict | None = None) -> list[dict]:
    """Each row as it is shown today, with what it fails. A row filed before the one check stays on the list."""
    from futuresfund.objective import acceptance_summary

    shown = []
    for row in rows:
        seen = shown_row(row, limits)
        seen["fails"] = "" if row.get("kind") == "Added" else acceptance_summary(seen)
        shown.append(seen)
    return shown


def _matching(rows: list[dict], chosen: str, needle: str) -> list[dict]:
    if chosen.lower() not in {"", "all"}:
        rows = [row for row in rows if row.get("contract") == chosen or str(row.get("contract_label") or "").lower() == chosen.lower()]
    if needle:
        rows = [row for row in rows if needle in str(row.get("title") or "").lower() or needle in str(row.get("timeframe") or "").lower()]
    return rows


def measured_on_full_dataset(row: dict | None) -> bool:
    """True after a five-year measurement. A hand-added script has not been measured."""
    if not isinstance(row, dict) or row.get("kind") == "Added":
        return False
    return not measured_on_one_year(row)


def record_profitable(entry: dict) -> bool:
    """File this run on the most profitable shelf only after a profitable five-year test.

    A one-year result stays on the waiting list. One strategy name keeps its most
    profitable five-year version on that contract and timeframe.
    """
    if not measured_on_full_dataset(entry) or not _has_script(entry):
        return False
    if not str(entry.get("added_at") or "").strip():
        entry["added_at"] = _filed_at()
    with _INDEX_LOCK:
        rows = _load_index_rows()
        script = str(entry.get("script") or entry.get("title") or "")
        contract = entry.get("contract")
        timeframe = str(entry.get("timeframe") or "")
        kept = [
            row for row in rows
            if not (
                row.get("contract") == contract
                and str(row.get("script") or row.get("title") or "") == script
                and str(row.get("timeframe") or "") == timeframe
            )
        ]
        group = [
            row for row in rows
            if row.get("contract") == contract
            and str(row.get("script") or row.get("title") or "") == script
            and str(row.get("timeframe") or "") == timeframe
        ]
        folded = _library_rows([dict(row) for row in group] + [dict(entry)])
        shown = shelf_rows(kept + folded)
        _CACHE["rows"] = shown
        _write_index(shown)
        return any(row.get("id") == entry.get("id") and row.get("primary") for row in shown)


def record_full_test(strategy_id: str, periods: dict, contract: str | None = None) -> dict:
    """Write the owner's full-data test (full_data_test) on the waiting row and, when every period passed, move it to the shelf.

    The periods are kept on the row as `periods`, beside the filing year's figures, which stay the headline;
    `full_tested_at` says when. A row whose periods all passed is filed through record_profitable with
    full_dataset True and window "full dataset" and leaves the Not tested list; _merge_untested does not bring
    it back, because a full-dataset row is not measured_on_one_year. A row that failed a period stays on the
    list with its periods, so the owner sees how close it came. Returns {"stored", "filed", "detail"}.
    """
    passed = bool(periods) and all(isinstance(item, dict) and item.get("passed") for item in periods.values())

    def same(row: dict) -> bool:
        return row.get("id") == strategy_id and (not contract or row.get("contract") == contract)

    with _INDEX_LOCK:
        rows = _load_untested()
        if rows is None:
            return {"stored": False, "filed": False, "detail": "The Not tested list could not be read, so nothing was written."}
        row = next((item for item in rows if same(item)), None)
        if row is None:
            return {"stored": False, "filed": False, "detail": "The row is not on the Not tested list."}
        row["periods"] = periods
        row["full_tested_at"] = _filed_at()
        _write_untested(rows)
        entry = dict(row, full_dataset=True, window="full dataset")
    if not passed:
        failed = [name for name, item in periods.items() if not (isinstance(item, dict) and item.get("passed"))]
        return {"stored": True, "filed": False, "detail": f"Failed {', '.join(failed)}; the row stays on the Not tested list."}
    # record_profitable takes the lock itself, and the shelf judges the filing year's figures (library_ready).
    if not record_profitable(entry):
        return {"stored": True, "filed": False,
                "detail": "Every period passed, but the shelf did not take the row: its filing year does not pass today's acceptance or a better version of the same name holds the slot."}
    with _INDEX_LOCK:
        rows = _load_untested()
        if rows is not None:
            _write_untested([item for item in rows if not same(item)])
    return {"stored": True, "filed": True, "detail": "Every period passed; the row is on the library shelf, measured on the full data set."}


def measured_on_one_year(row: dict | None) -> bool:
    """True when this result has not been run on the five-year download.

    Research uses the last 260 sessions. A stored span of about five years, or an
    explicit full-dataset mark, has already left that window.
    """
    if not isinstance(row, dict):
        return False
    if row.get("full_dataset") is True:
        return False
    window = str(row.get("window") or "").strip().lower()
    if window in {"full", "five years", "five year", "full dataset"}:
        return False
    if row.get("kind") == "Added":
        return True
    from futuresfund.objective import RESEARCH_SESSIONS

    try:
        days = float(row["days"]) if row.get("days") is not None else None
    except (TypeError, ValueError, KeyError):
        days = None
    if days is not None and days >= RESEARCH_SESSIONS * 4:
        return False
    return True


def _stamp_untested(entry: dict) -> dict:
    """Mark a copy as waiting for the five-year test. The shelf row is left as it was.

    Every other key stays as it was filed, the micro keys (micro_account.ROW_KEYS) included: a row is
    never stored with re-priced numbers.
    """
    from futuresfund.objective import profit_to_drawdown

    stored = dict(entry)
    stored["full_dataset"] = False
    stored["window"] = "one year"
    ratio = profit_to_drawdown(stored)
    if ratio is None or ratio == float("inf"):
        stored["profit_to_drawdown"] = None
    else:
        stored["profit_to_drawdown"] = round(float(ratio), 3)
    if stored.get("kind") != "Added":
        stored["kind"] = "Not tested on the full dataset"
    stored["primary"] = True
    if not str(stored.get("added_at") or "").strip():
        stored["added_at"] = _filed_at()
    return stored


def _untested_token(row: dict) -> tuple:
    """What makes a stored row the same stored row: its result, the contract its trades are counted on and its ratio included."""
    return (
        row.get("id"),
        row.get("contract"),
        row.get("timeframe"),
        row.get("net_profit"),
        row.get("trades"),
        row.get("kind"),
        row.get("full_dataset"),
        row.get("window"),
        row.get("added_at"),
        row.get("max_drawdown"),
        row.get("trades_on"),
        row.get("ratio"),
    )


def _accepted_untested(row: dict) -> bool:
    """A new one-year run passes acceptance right now."""
    if row.get("kind") == "Added":
        return measured_on_one_year(row)
    return measured_on_one_year(row) and library_ready(row)


def waiting_rows(rows: list[dict]) -> list[dict]:
    """Rows on the Not tested list, once each, ordered by profit / drawdown, highest first.

    One version of a strategy is kept on a contract and timeframe, the best (owner, 2026-12-15: "the
    strategy library is full of strategies that have the same values but inch up the take profit to make
    more on the same strategy then file it as a new strategy, make it so the best is kept"). Best is
    _pick_best's: a run that passes acceptance beats one that does not, then the higher _ratio. A row is
    not taken off when the acceptance numbers or the research rules change, or when its script file
    moves. A strategy added by hand always stays. The same id twice keeps the later copy. Callers
    archive what this leaves out (_archive_dropped), so no row vanishes.
    """
    once: dict = {}
    for row in rows:
        once[row.get("id") or id(row)] = dict(row)
    added = [row for row in once.values() if row.get("kind") == "Added"]
    found = [row for row in once.values() if row.get("kind") != "Added"]
    return _by_ratio(_pick_best(found) + added)


def _merge_untested(untested: list[dict], shelf: list[dict]) -> list[dict]:
    """One-year runs join the waiting list. The same name and chart keeps its best run (_pick_best).

    Rows already stored stay when the acceptance numbers change. A shelf row joins only
    when it clears the numbers saved now.
    """
    waiting = [_stamp_untested(row) for row in untested]
    for row in shelf:
        if _accepted_untested(row):
            waiting.append(_stamp_untested(row))
    return waiting_rows(waiting)


def record_untested(entry: dict) -> bool:
    """File a one-year run that has not been tested on the five-year download.

    It is filed when it passes acceptance. A repeat of the same result is not filed
    again, and neither is a run no better (profit / drawdown) than a passing one already
    filed for the same name, contract and timeframe. A better run takes that one's place,
    and the one it replaces goes to the deleted archive (owner, 2026-12-15).

    A run from a re-opened search (library_week: the old row's values fell under the bar on the newest
    year) keeps the old row and is filed beside it: `reopened_from` names the old row's id and is part of
    the slot key (_shelf_key), so neither row takes the other's place.
    """
    if not measured_on_one_year(entry):
        return False
    stored = _stamp_untested(entry)
    reopened = str(stored.get("reopened_from") or _reopened_from(stored) or "")
    if reopened:
        stored["reopened_from"] = reopened
    if not _has_script(stored):
        return False
    if not _accepted_untested(stored):
        return False
    with _INDEX_LOCK:
        rows = _load_untested()
        if rows is None:
            return False
        previous = next((row for row in rows if row.get("id") == stored.get("id")), None)
        if previous is not None and _untested_token(previous) == _untested_token(stored):
            return False
        # A run no better than a passing one already filed for this name, contract and chart is not added.
        limits = _limits()
        if any(
            row.get("id") != stored.get("id") and _shelf_key(row) == _shelf_key(stored)
            and library_ready(row) and _ratio(row, limits) >= _ratio(stored, limits)
            for row in rows
        ):
            return False
        # A better one takes the place of the versions of the same name on this contract and chart.
        shown = waiting_rows([row for row in rows if row.get("id") != stored.get("id")] + [stored])
        _archive_dropped([row for row in rows if row.get("id") != stored.get("id")], shown, _LOST_SLOT)
        _write_untested(shown)
        return True


def _dollars(value) -> str:
    number = float(value or 0)
    return f"-${abs(number):,.0f}" if number < 0 else f"${number:,.0f}"


def run_notes(row: dict | None, root: str = "", timeframe: str = "", limits: dict | None = None) -> str:
    """The comment lines at the very top of a script that is handed out (owner, 2026-11-12).

    The script is the one for the chart its signals come from, at the size it was measured. The lines say
    which chart to run it on, which contract and how many of it to place the orders on, and what the
    TradingView Strategy Tester shows for it on that chart, so the owner can confirm it. They are plain
    Pine comments above the version line, so the script stays legal Pine. '' for a row with no result.
    """
    if not isinstance(row, dict) or row.get("net_profit") is None:
        return ""
    try:
        return _run_lines(row, root, timeframe, limits)
    except (TypeError, ValueError, KeyError):
        # A row with a number that cannot be read is handed out without the lines, never held back.
        return ""


def _run_lines(row: dict, root: str, timeframe: str, limits: dict | None) -> str:
    from futuresfund import micro_account

    known = dict(row)
    if root and not (known.get("signals_on") or known.get("instrument") or known.get("contract")):
        known["instrument"] = root
    seen = micro_account.view(known, limits)
    chart = micro_account.root_name(root or seen.get("signals_on") or seen.get("instrument") or seen.get("contract") or "")
    if not chart:
        return ""
    where = f"{chart} {str(timeframe or seen.get('timeframe') or '').strip()}".strip()
    at = micro_account.sized(seen, limits)
    made = f"{_dollars(at['net_profit'])} profit and {_dollars(at['max_drawdown'])} drawdown"
    if not seen.get("trades_on"):
        return (
            f"// Run this script on the {where} chart and place the orders on {chart}, at the size the script trades.\n"
            f"// At that size the backtest shows {made}.\n"
        )
    size = micro_account.size_text(seen, limits)
    risk = f" At {size} one losing trade is set to cost {_dollars(at['risk'])}." if at["risk"] is not None else ""
    ratio = f", profit / drawdown {seen['ratio']:g}" if seen.get("ratio") is not None else ""
    lines = [
        f"// Run this script on the {where} chart: the signals come from that chart.",
        f"// Place the orders on {size} (micros), not on {chart}.{risk}",
        f"// At {size} the backtest shows {made}{ratio}.",
    ]
    full = seen.get("full_size") if isinstance(seen.get("full_size"), dict) else {}
    if full.get("net_profit") is not None:
        count = float(seen.get("unit_contracts") or 1)
        lines.append(
            f"// To confirm it: on the {where} chart the TradingView Strategy Tester shows this script, at {count:g} {chart} "
            f"contract{'' if count == 1 else 's'}, with {_dollars(full['net_profit'])} profit and {_dollars(full.get('max_drawdown'))} drawdown."
        )
    if seen.get("repriced"):
        lines.append("// This result was filed in full-size dollars. Its micro figures are worked out from its totals.")
    return "\n".join(lines) + "\n"


def library_script(strategy_id: str, contract: str | None = None) -> dict | None:
    """Open the Pine file for a library row without reading the research notes.

    The script is the one for the chart the row was measured on, with the row's inputs and that
    chart's point value. run_notes puts where to run it and what to trade at its top.
    """
    row = _cached_row(strategy_id, contract)
    filename = str((row or {}).get("file") or _pine_name(strategy_id))
    from futuresfund.contracts import POINT_VALUE, root_of
    from futuresfund.strategy import _apply_inputs, pine_text

    # The exact script this row's numbers came from. The file can have been rewritten since.
    pine = _measured_script((row or {}).get("source_sha")) or pine_text(filename)
    params = (row or {}).get("params") if isinstance((row or {}).get("params"), dict) else {}
    if pine and params:
        params = _dollars_as_percent(pine, params)
        try:
            pine = _apply_inputs(pine, params)
        except (TypeError, ValueError, re.error):
            pass
    if not pine:
        return None
    contract_name = str((row or {}).get("contract") or contract or "ES1!")
    root = _RESEARCH_ROOT.get(contract_name)
    if not root:
        try:
            root = root_of(contract_name)
        except ValueError:
            root = "ES"
    pine = _with_point_value(pine, float(POINT_VALUE.get(root, 50)))
    title = str((row or {}).get("title") or _strategy_title(pine) or filename)
    from futuresfund.entry_filters import remove_entry_filters

    from futuresfund.pine_version5 import as_version_5

    # The script as written with its values set: no desk entry filters and no notes added on top (owner, 2026-11-12).
    # A version 6 script is handed out as version 5 (owner, 2026-12-14), converted so that it divides as it did.
    return {"id": strategy_id, "title": title, "pine": as_version_5(remove_entry_filters(pine))}


def _measured_script(name) -> str:
    if not name:
        return ""
    try:
        return (_NOTES / "script_versions" / f"{name}.pine").read_text(encoding="utf-8")
    except OSError:
        return ""


def _dollars_as_percent(source: str, params: dict) -> dict:
    """A row filed while the stop and target were dollar inputs, opened on a script that now
    takes them as a percent of the account. The copy keeps the stop and target that were tested.
    """
    match = re.search(r"\binitial_capital\s*=\s*(\d+(?:\.\d+)?)", source or "")
    capital = float(match.group(1)) if match else 50000.0
    converted = dict(params)
    for dollars, percent in (("stop_dollars", "stop_pct"), ("tp_dollars", "tp_pct")):
        if dollars not in params or percent in params or capital <= 0:
            continue
        if re.search(rf"\b{dollars}\s*=\s*input\.", source or "") or not re.search(rf"\b{percent}\s*=\s*input\.", source or ""):
            continue
        try:
            converted[percent] = round(float(params[dollars]) / capital * 100.0, 4)
        except (TypeError, ValueError):
            continue
    return converted


def _cached_row(strategy_id: str, contract: str | None) -> dict | None:
    with _INDEX_LOCK:
        index = _index_path()
        if index.is_file() and (_CACHE.get("index_mtime") != index.stat().st_mtime_ns or _CACHE.get("index_path") != str(index)):
            _CACHE["rows"] = _load_index_rows()
            _CACHE["index_mtime"] = index.stat().st_mtime_ns
            _CACHE["index_path"] = str(index)
        matches = [item for item in (_CACHE.get("rows") or []) if item.get("id") == strategy_id]
    found = next((item for item in matches if item.get("contract") == contract), None) if contract else (matches[0] if matches else None)
    if found is not None:
        return found
    extras = [item for item in _load_untested() if item.get("id") == strategy_id]
    if contract:
        return next((item for item in extras if item.get("contract") == contract), None)
    return extras[0] if extras else None


def _pine_name(strategy_id: str) -> str:
    if "-" in strategy_id:
        head, tail = strategy_id.rsplit("-", 1)
        if len(tail) == 12 and all(char in "0123456789abcdef" for char in tail):
            return f"{head}.pine"
    return strategy_id if str(strategy_id).endswith(".pine") else f"{strategy_id}.pine"


def _strategy_title(source: str) -> str:
    match = re.search(r'strategy\s*\(\s*"([^"]+)"', source or "")
    return match.group(1).strip() if match else ""


def agent_catalog(limit: int = 12) -> str:
    """A short list the desks can read before they invent a result. Dollars are at each row's solved size, named beside them."""
    lines = [
        "Strategy library. Each script keeps its best run by profit / drawdown on each contract and chart. "
        "A script runs on the full-size chart and its orders are placed on micros; the profit and drawdown are at the size named beside them."
    ]
    limits = _limits()
    grouped: dict[str, list[dict]] = {}
    for row in _rows():
        grouped.setdefault(row["contract_label"], []).append(shown_row(row, limits))

    def line(row: dict) -> str:
        at = row.get("sized") if isinstance(row.get("sized"), dict) else {}
        size = f" at {row['size']}" if row.get("size") else ""
        ratio = f", profit / drawdown {row['ratio']:g}" if row.get("ratio") is not None else ""
        return (
            f"- {row['title']}: {row['timeframe']}, profit {at.get('net_profit')}, "
            f"drawdown {at.get('max_drawdown')}{size}{ratio}, trades {row['trades']}"
        )

    for label in ("ES", "Gold", "Nasdaq", "Dow"):
        shelf = grouped.get(label) or []
        if not shelf:
            lines.append(f"{label}: none yet.")
            continue
        lines.append(f"{label}:")
        for row in shelf[:limit]:
            lines.append(line(row) + (", target met" if row.get("target_met") else ""))
    for label, shelf in grouped.items():
        if label in {"ES", "Gold", "Nasdaq", "Dow"}:
            continue
        lines.append(f"{label}:")
        for row in shelf[:limit]:
            lines.append(line(row))
    return "\n".join(lines)


def _filed_at() -> str:
    from datetime import datetime

    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _shelves() -> list[dict]:
    """The contract shelves with their counts: the four charts research studies, then any other contract a row is filed on."""
    counts: dict[str, dict] = {
        "ES1!": {"contract": "ES1!", "label": "ES", "count": 0, "untested": 0},
        "GC1!": {"contract": "GC1!", "label": "Gold", "count": 0, "untested": 0},
        "NQ1!": {"contract": "NQ1!", "label": "Nasdaq", "count": 0, "untested": 0},
        "YM1!": {"contract": "YM1!", "label": "Dow", "count": 0, "untested": 0},
    }
    for row in _rows():
        slot = counts.setdefault(
            row["contract"],
            {"contract": row["contract"], "label": row.get("contract_label") or row["contract"], "count": 0, "untested": 0},
        )
        slot["count"] += 1
    for row in _untested_rows():
        contract = str(row.get("contract") or "")
        if not contract:
            continue
        slot = counts.setdefault(
            contract,
            {"contract": contract, "label": row.get("contract_label") or contract, "count": 0, "untested": 0},
        )
        slot["untested"] = int(slot.get("untested") or 0) + 1
    ordered = [counts.pop(name) for name in ("ES1!", "GC1!", "NQ1!", "YM1!")]
    ordered.extend(counts.values())
    return ordered


def _index_path() -> Path:
    return _NOTES / "library_index.json"


def _untested_path() -> Path:
    return _NOTES / "untested_library.json"


def _load_untested() -> list[dict] | None:
    """The stored one-year list. None means the file is there but could not be read, so callers must not replace it."""
    path = _untested_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    rows = data.get("rows") if isinstance(data, dict) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _write_untested(rows: list[dict]) -> None:
    _NOTES.mkdir(parents=True, exist_ok=True)
    _untested_path().write_text(
        json.dumps({"full_dataset": False, "window": "one year", "rows": rows}, indent=2, default=str),
        encoding="utf-8",
    )


def _has_script(row: dict) -> bool:
    """A table row stays while its script can be read: the saved version it ran, or its Pine file.

    A script set aside during a rerun leaves its folder, and that must not take a strategy off the library.
    """
    from futuresfund.strategy import pine_text

    if _measured_script(row.get("source_sha")):
        return True
    filename = str(row.get("file") or "").strip()
    if filename and pine_text(filename):
        return True
    strategy_id = str(row.get("id") or "").strip()
    return bool(strategy_id and pine_text(_pine_name(strategy_id)))


def _only_backed(rows: list[dict]) -> list[dict]:
    return [row for row in rows if _has_script(row)]


def _untested_rows() -> list[dict]:
    """One-year shelf runs, plus everything already waiting, until the five-year test.

    A version left out because a better one of the same name is on the list goes to the deleted
    archive (waiting_rows); nothing else is taken off here.
    """
    with _INDEX_LOCK:
        current = _load_untested()
        if current is None:
            return []
        merged = _merge_untested(current, _load_index_rows())
        if [_untested_token(row) for row in current] != [_untested_token(row) for row in merged]:
            _archive_dropped(current, merged, _LOST_SLOT)
            _write_untested(merged)
        return [dict(row) for row in merged]


def _notes_stamp() -> tuple:
    if not _NOTES.is_dir():
        return tuple()
    return tuple(sorted((path.name, path.stat().st_mtime_ns) for path in _NOTES.glob("*.json")))


def _rows() -> list[dict]:
    """Library rows. The saved index is small. A missing index is built from the notes once."""
    with _INDEX_LOCK:
        index = _index_path()
        if index.is_file():
            mtime = index.stat().st_mtime_ns
            if _CACHE.get("index_mtime") == mtime and _CACHE.get("rows") and _CACHE.get("index_path") == str(index):
                return [dict(row) for row in _CACHE["rows"]]
            loaded = _load_index_rows()
            rows = _only_backed(loaded)
            if len(rows) != len(loaded):
                _write_index(rows)
            _CACHE["rows"] = rows
            _CACHE["index_mtime"] = mtime
            _CACHE["index_path"] = str(index)
            return [dict(row) for row in rows]
        rows = _only_backed(_scan_notes())
        _CACHE["rows"] = rows
        _write_index(rows)
        return [dict(row) for row in rows]


def _load_index_rows() -> list[dict]:
    try:
        data = json.loads(_index_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = data.get("rows") if isinstance(data, dict) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def index_engine() -> str:
    """The engine the saved library rows were measured on."""
    try:
        data = json.loads(_index_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return str(data.get("engine") or "") if isinstance(data, dict) else ""


def _write_index(rows: list[dict], engine: str | None = None) -> None:
    _NOTES.mkdir(parents=True, exist_ok=True)
    path = _index_path()
    from futuresfund.objective import stamp as objective_stamp

    stamp = engine if engine is not None else index_engine()
    path.write_text(
        json.dumps({"engine": stamp, "objective": objective_stamp(), "rows": rows}, indent=2, default=str),
        encoding="utf-8",
    )
    _CACHE["index_mtime"] = path.stat().st_mtime_ns
    _CACHE["index_path"] = str(path)
    _CACHE["rows"] = rows


def index_objective() -> str:
    """The objective the saved library rows were folded under."""
    try:
        data = json.loads(_index_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return str(data.get("objective") or "") if isinstance(data, dict) else ""


def refold_if_needed() -> bool:
    """Fold the shelf again from the notes when it was built under an older objective.

    The run the objective picks can be a different attempt from the one the old shelf kept, so the notes
    are read again. The engine stamp is cleared so the rows are measured again on engine 4 before they
    are trusted.
    """
    from futuresfund.objective import stamp

    with _INDEX_LOCK:
        if not _index_path().is_file() or index_objective() == stamp():
            return False
    rows = _scan_notes()
    with _INDEX_LOCK:
        existing = _load_index_rows()
        _write_index(shelf_rows(list(rows) + existing), engine="")
    return True


def recheck_library(slot: int = 3) -> dict:
    """Measure every library row again on this engine, over the Strategy Tester range.

    A row that no longer makes money leaves the shelf. Runs on engine 4 when the desk is up.
    """
    from futuresfund.backtrader_engine import run_script
    from futuresfund.learn import _with_contract_point
    from futuresfund.micro_account import ROW_KEYS
    from futuresfund.research_bars import research_series
    from futuresfund.strategy import pine_text

    with _INDEX_LOCK:
        rows = _load_index_rows()
    frames: dict[tuple, list] = {}
    kept = []
    dropped = []
    tested_from = ""
    for row in rows:
        # A hand-added row stays as it is, and so does a row the owner's full-data test moved here (full_dataset True,
        # record_full_test): its only copy is on the shelf, so dropping it would delete it (nothing is deleted).
        if row.get("kind") == "Added" or row.get("full_dataset") is True:
            kept.append(row)
            continue
        root = _RESEARCH_ROOT.get(str(row.get("contract") or ""), "ES")
        timeframe = str(row.get("timeframe") or "")
        pine = pine_text(str(row.get("file") or _pine_name(str(row.get("id") or ""))))
        if not pine or timeframe not in {"2m", "5m", "15m", "1h"}:
            dropped.append(row)
            continue
        key = (root, timeframe)
        if key not in frames:
            frames[key] = research_series(root, timeframe, until_hole=True)
        params = _with_contract_point(dict(row.get("params") or {}), root)
        label = str(row.get("script") or row.get("title") or "script")
        measured = run_script(pine, frames[key], timeframe, params, None, root, label, slot) or {}
        if measured.get("error") or measured.get("fatal") or measured.get("blocked") or measured.get("net_profit") is None:
            dropped.append(row)
            continue
        tested_from = measured.get("tested_from") or tested_from
        updated = dict(row)
        # The micro keys come with the dollars: a re-measured row on a full-size chart is in one-micro dollars.
        for field in (
            "net_profit", "max_drawdown", "trades", "win_rate", "profit_factor", "profit_ratio",
            "sharpe", "biggest_winner", "biggest_loser", "held_loser", "stop_dollars", "tested_from", "days", "trades_per_day",
            "weekly", *ROW_KEYS,
        ):
            updated[field] = measured.get(field)
        if library_ready(updated):
            kept.append(updated)
        else:
            dropped.append(updated)
    shown = shelf_rows(_library_rows(kept))
    with _INDEX_LOCK:
        _write_index(shown, engine=LIBRARY_ENGINE)
    return {"kept": len(shown), "dropped": len(dropped), "tested_from": tested_from}


def _scan_notes() -> list[dict]:
    collected: dict[str, dict] = {}
    seen = 0
    if _NOTES.is_dir():
        for path in _NOTES.glob("*.json"):
            if path.name in {"library_index.json", "strategy_cards.json", "creation_sources.json", "risk_suggestions.json"}:
                continue
            for row in _entries(path):
                collected[row["id"]] = row
                seen += 1
                if seen % 400 == 0:
                    time.sleep(0)
    return shelf_rows(_library_rows(list(collected.values())))


def _library_rows(rows: list[dict]) -> list[dict]:
    """One row per script on a contract and timeframe.

    A run that fails acceptance stays off the shelf. Among the runs that pass, the
    highest profit / drawdown is kept, and the shelf is ordered by it.
    """
    from futuresfund.objective import pace

    limits = _limits()
    groups: dict[tuple[str, str, str], list[dict]] = {}
    added = []
    for row in rows:
        if row.get("kind") == "Added":
            added.append(dict(row))
            continue
        script = str(row.get("script") or row.get("title") or "")
        groups.setdefault((str(row.get("contract") or ""), str(row.get("timeframe") or ""), script), []).append(row)
    shown = []
    for items in groups.values():
        profitable = []
        for item in items:
            try:
                profit = float(item.get("net_profit"))
            except (TypeError, ValueError):
                continue
            if library_ready(item):
                profitable.append(item)
        if not profitable:
            continue
        richest = max(profitable, key=lambda item: _ratio(item, limits))
        row = dict(richest)
        row["primary"] = True
        row["target_met"] = True
        row["kind"] = "Most profitable"
        if row.get("trades_per_day") is None:
            row["trades_per_day"] = pace(richest)
        shown.append(row)
    shown.extend(added)
    return _by_ratio(shown)


SHELF_PROFIT = 20_000.0
LIBRARY_MIN_TRADES = 100


def library_ready(row: dict | None) -> bool:
    """Whether this result passes, judged as it is shown today (micro_account.view). The check itself is objective.acceptance_misses."""
    from futuresfund import micro_account
    from futuresfund.objective import passes_acceptance

    return passes_acceptance(micro_account.view(row))


def strategy_family(row: dict) -> str:
    """The strategy name without the version, so v4 and v11 count as one strategy."""
    name = str(row.get("script") or row.get("title") or "")
    name = re.split(r"\s+[—–]\s+", name, maxsplit=1)[0]
    name = name.lower()
    name = re.sub(r"^engine4[_\s-]*", "", name)
    name = re.sub(r"(?:[_\s-]*v\d+)\b", "", name)
    return re.sub(r"[^a-z0-9]+", "", name)


def _in_year_band(row: dict) -> bool:
    """True when the run has 130 to 600 trades a year. A row with no span is not rejected here."""
    from futuresfund.objective import in_trade_band, trades_per_year

    yearly = trades_per_year(row)
    if yearly is None:
        return True
    return in_trade_band(yearly)


# The old risk bands of a strategy's slot. The slot no longer reads them (owner, 2026-11-12): the size is
# solved for every result, so a name keeps one row on a contract and timeframe. Nothing calls risk_slot.
RISK_SLOTS = (500.0, 1000.0)


def risk_slot(row: dict) -> str:
    """The risk band a row is filed under: 'steady', 'up to $1,000', 'over $1,000', or 'no stop'."""
    from futuresfund.objective import trade_risk

    try:
        risk = trade_risk(row)
    except Exception:
        risk = None
    if risk is None:
        return "no stop"
    if risk <= RISK_SLOTS[0]:
        return "steady"
    if risk <= RISK_SLOTS[1]:
        return "up to $1,000"
    return "over $1,000"


def _shelf_key(row: dict) -> tuple[str, str, str, str]:
    """One slot per strategy name on a contract and timeframe. A row a re-opened search filed (reopened_from, the old
    row's id) has its own slot beside the old row's, so the two stay side by side."""
    return (strategy_family(row), str(row.get("contract") or ""), str(row.get("timeframe") or ""), str(row.get("reopened_from") or ""))


def _reopened_from(row: dict) -> str:
    """The old row's id when this row's script is a re-opened copy (library_week writes the note); blank otherwise."""
    try:
        from futuresfund.library_week import reopened_from

        return reopened_from(str(row.get("file") or ""))
    except Exception:
        return ""


def shelf_rows(rows: list[dict]) -> list[dict]:
    """Rows worth showing: the ones that pass acceptance, the best version of each name, ordered by profit / drawdown.

    The same name on another contract or timeframe stays. A strategy added by hand stays
    on the shelf even before it has a measured profit.
    """
    added = [dict(row) for row in rows if row.get("kind") == "Added"]
    rich = []
    for row in rows:
        if row.get("kind") == "Added":
            continue
        try:
            profit = float(row.get("net_profit"))
        except (TypeError, ValueError):
            continue
        if library_ready(row):
            rich.append(row)
    return _by_ratio(_pick_best(rich) + added)


def _pick_best(rows: list[dict]) -> list[dict]:
    """One row per strategy name, contract and timeframe. A run that passes beats one that fails, then the higher profit / drawdown."""
    limits = _limits()
    best: dict[tuple, dict] = {}
    for row in rows:
        key = _shelf_key(row)
        current = best.get(key)
        if current is None:
            best[key] = row
            continue
        passes, current_passes = library_ready(row), library_ready(current)
        if passes != current_passes:
            if passes:
                best[key] = row
            continue
        if _ratio(row, limits) > _ratio(current, limits):
            best[key] = row
    return list(best.values())


_ADDED_DIR = Path(__file__).resolve().parent / "learnedStrategies"


def _added_slug(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(title or "").lower()).strip("_")
    return (slug or "strategy")[:48]


def add_strategy(title: str, contract: str, pine: str, timeframe: str = "") -> dict:
    """File a script on the shelf. It stays until someone deletes it."""
    name = str(title or "").strip()
    source = str(pine or "").strip()
    if not name:
        raise ValueError("The strategy needs a name.")
    if "strategy(" not in source:
        raise ValueError("The script needs a strategy() line.")
    symbol, label = contract_of(name, "", contract or "ES1!")
    slug = _added_slug(name)
    digest = hashlib.sha1(f"{name}|{symbol}|{source}".encode()).hexdigest()[:12]
    filename = f"added_{slug}_{digest[:8]}.pine"
    _ADDED_DIR.mkdir(parents=True, exist_ok=True)
    path = _ADDED_DIR / filename
    path.write_text(source if source.endswith("\n") else source + "\n", encoding="utf-8")
    row = {
        "id": f"added_{slug}-{digest}",
        "title": name,
        "script": name,
        "file": filename,
        "contract": symbol,
        "contract_label": label,
        "timeframe": str(timeframe or "").strip(),
        "net_profit": None,
        "max_drawdown": None,
        "trades": None,
        "kind": "Added",
        "primary": True,
        "added_at": _filed_at(),
    }
    with _INDEX_LOCK:
        others = [item for item in _load_index_rows() if item.get("id") != row["id"]]
        _write_index(shelf_rows(others + [row]))
    record_untested(row)
    return row


def remove_strategy(strategy_id: str, contract: str | None = None) -> bool:
    """Take one strategy off the shelf and off the one-year list."""
    wanted = str(strategy_id or "").strip()
    if not wanted:
        return False

    def matches(row: dict) -> bool:
        if row.get("id") != wanted:
            return False
        return not contract or row.get("contract") == contract

    with _INDEX_LOCK:
        rows = _load_index_rows()
        removed = [row for row in rows if matches(row)]
        kept = [row for row in rows if not matches(row)]
        untested = _load_untested() or []
        removed_untested = [row for row in untested if matches(row)]
        kept_untested = [row for row in untested if not matches(row)]
        if not removed and not removed_untested:
            return False
        # A deleted row is archived first, so a delete made by mistake can be restored.
        _archive_deleted(removed, removed_untested)
        if removed:
            _write_index(kept)
        if removed_untested:
            _write_untested(kept_untested)
    for row in removed:
        if row.get("kind") != "Added":
            continue
        filename = str(row.get("file") or "")
        if not filename.startswith("added_") or not filename.endswith(".pine"):
            continue
        # A hand-added script moves to the archive folder instead of being erased.
        try:
            source = _ADDED_DIR / filename
            if source.is_file():
                _deleted_scripts_dir().mkdir(parents=True, exist_ok=True)
                source.replace(_deleted_scripts_dir() / filename)
        except OSError:
            pass
    return True


def _deleted_path() -> Path:
    return _NOTES / "deleted_library.json"


def _deleted_scripts_dir() -> Path:
    return _NOTES / "deleted_scripts"


def deleted_rows() -> list[dict]:
    """Rows taken off the library page, newest last. Each keeps the table it came from."""
    path = _deleted_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = data.get("rows") if isinstance(data, dict) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _archive_deleted(shelf: list[dict], untested: list[dict], reason: str = "") -> None:
    stamp = _filed_at()
    why = {"reason": reason} if reason else {}
    archived = deleted_rows()
    archived += [{"table": "shelf", "deleted_at": stamp, **why, "row": dict(row)} for row in shelf]
    archived += [{"table": "untested", "deleted_at": stamp, **why, "row": dict(row)} for row in untested]
    _NOTES.mkdir(parents=True, exist_ok=True)
    _deleted_path().write_text(json.dumps({"rows": archived}, indent=2, default=str), encoding="utf-8")


_LOST_SLOT = "A better run of the same name took its place on this contract and timeframe."


def _archive_dropped(before: list[dict], after: list[dict], reason: str) -> None:
    """Rows a merge takes off the Not tested list go to the deleted archive, with the reason, so none vanishes."""
    kept = {(row.get("id"), row.get("contract")) for row in after}
    lost = [row for row in before if (row.get("id"), row.get("contract")) not in kept]
    if lost:
        _archive_deleted([], lost, reason)


def restore_strategy(strategy_id: str, contract: str | None = None) -> bool:
    """Put the most recent deletion of a strategy back on the tables it was taken from."""
    wanted = str(strategy_id or "").strip()
    with _INDEX_LOCK:
        archived = deleted_rows()
        picked = [
            item for item in archived
            if isinstance(item.get("row"), dict) and item["row"].get("id") == wanted
            and (not contract or item["row"].get("contract") == contract)
        ]
        if not picked:
            return False
        latest = max(str(item.get("deleted_at") or "") for item in picked)
        picked = [item for item in picked if str(item.get("deleted_at") or "") == latest]
        for item in picked:
            row = item["row"]
            filename = str(row.get("file") or "")
            moved = _deleted_scripts_dir() / filename
            if row.get("kind") == "Added" and filename and moved.is_file():
                _ADDED_DIR.mkdir(parents=True, exist_ok=True)
                moved.replace(_ADDED_DIR / filename)
        shelf = [item["row"] for item in picked if item.get("table") == "shelf"]
        untested = [item["row"] for item in picked if item.get("table") == "untested"]
        if shelf:
            ids = {(row.get("id"), row.get("contract")) for row in shelf}
            others = [row for row in _load_index_rows() if (row.get("id"), row.get("contract")) not in ids]
            _write_index(shelf_rows(others + shelf))
        if untested:
            current = _load_untested()
            if current is None:
                return False
            ids = {(row.get("id"), row.get("contract")) for row in untested}
            _write_untested([row for row in current if (row.get("id"), row.get("contract")) not in ids] + untested)
        _deleted_path().write_text(
            json.dumps({"rows": [item for item in archived if item not in picked]}, indent=2, default=str), encoding="utf-8"
        )
        _CACHE.clear()
    return True


def _entries(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, dict):
        return []
    found: dict[str, dict] = {}

    def consider(record, contract: str | None) -> None:
        if not isinstance(record, dict):
            return
        marked = dict(record)
        if contract and not marked.get("contract"):
            marked["contract"] = contract
        row = _measured_row(data, marked, path)
        if row is None:
            return
        row["script"] = row["title"]
        params = record.get("params") if isinstance(record.get("params"), dict) else {}
        row["params"] = params
        change = str(record.get("change") or "").strip()
        if change and change not in {"Original", "Starting settings"} and not change.startswith("Starting measurement"):
            row["title"] = f"{row['title']} — {change}"
        fingerprint = json.dumps(
            [row["contract"], row["timeframe"], params, row["net_profit"], row["trades"]],
            sort_keys=True,
            default=str,
        )
        row["id"] = f"{path.stem}-{hashlib.sha1(fingerprint.encode()).hexdigest()[:12]}"
        found[row["id"]] = row

    def trials_of(record, contract: str | None) -> None:
        if not isinstance(record, dict):
            return
        consider(record.get("best"), contract)
        for name in ("trials", "profitable"):
            rows = record.get(name)
            if isinstance(rows, list):
                for item in rows:
                    consider(item, contract)
        charts = record.get("charts")
        if isinstance(charts, dict):
            for chart in charts.values():
                trials_of(chart, contract)

    instruments = data.get("instruments")
    if isinstance(instruments, dict):
        for name, record in instruments.items():
            hint = f"{str(name).upper()}1!"
            if isinstance(record, dict) and isinstance(record.get("best"), dict) and record["best"].get("contract"):
                hint = str(record["best"]["contract"])
            trials_of(record, hint)
    consider(data.get("best"), data.get("contract"))
    if isinstance(data.get("trials"), list):
        for item in data["trials"]:
            consider(item, data.get("contract"))
    return list(found.values())


def _row(path: Path) -> dict | None:
    found = _entries(path)
    return found[0] if found else None


def _measured_row(data: dict, best: dict, path: Path) -> dict | None:
    runner = str(best.get("runner") or "")
    engine = str(best.get("engine") or runner)
    if runner in _STAND_INS or engine in _STAND_INS:
        return None
    if engine != "backtrader" and runner != "backtrader":
        return None
    note = str(best.get("note") or "")
    if "price rule" in note or "not substituted" in note or "cannot enter" in note:
        return None
    measured = _best_run(best)
    if measured is None or measured["net_profit"] <= 0 or measured["trades"] < 1:
        return None
    title = str(data.get("title") or "").strip()
    if not title or title.lower().startswith("untitled"):
        title = path.stem.replace("_", " ")
    symbol, label = contract_of(title, path.name, data.get("contract") or best.get("contract"))
    win = measured.get("win_rate")
    return {
        "id": path.stem,
        "title": title,
        "file": str(data.get("file") or ""),
        "contract": symbol,
        "contract_label": label,
        "timeframe": measured["timeframe"],
        "net_profit": measured["net_profit"],
        "max_drawdown": measured["max_drawdown"],
        "trades": measured["trades"],
        "win_rate": None if win is None else round(float(win), 2),
        "days": measured.get("days"),
        "trades_per_day": measured.get("trades_per_day"),
        "sharpe": measured.get("sharpe"),
        "profit_factor": best.get("profit_factor"),
        "profit_ratio": measured.get("profit_ratio") if measured.get("profit_ratio") is not None else best.get("profit_ratio"),
        "biggest_winner": measured.get("biggest_winner"),
        "biggest_loser": measured.get("biggest_loser"),
        "held_loser": measured.get("held_loser"),
        "stop_dollars": measured.get("stop_dollars"),
    }


def _best_run(best: dict) -> dict | None:
    frames = [frame for frame in best.get("frames") or [] if isinstance(frame, dict) and frame.get("net_profit") is not None]
    source = best
    if frames:
        source = max(frames, key=lambda frame: float(frame.get("net_profit") or -10**12))
    try:
        profit = float(source.get("net_profit"))
        drawdown = float(source.get("max_drawdown") or 0)
        trades = int(source.get("trades") or 0)
    except (TypeError, ValueError):
        return None
    win = best.get("win_rate") if str(source.get("timeframe") or "") == str(best.get("timeframe") or "") else source.get("win_rate")
    return {
        "timeframe": str(source.get("timeframe") or best.get("timeframe") or ""),
        "net_profit": profit,
        "max_drawdown": drawdown,
        "trades": trades,
        "win_rate": win,
        "days": source.get("days", best.get("days")),
        "trades_per_day": source.get("trades_per_day", best.get("trades_per_day")),
        "sharpe": source.get("sharpe", best.get("sharpe")),
        "profit_ratio": source.get("profit_ratio", best.get("profit_ratio")),
        "biggest_winner": source.get("biggest_winner", best.get("biggest_winner")),
        "biggest_loser": source.get("biggest_loser", best.get("biggest_loser")),
        "held_loser": source.get("held_loser", best.get("held_loser")),
        "stop_dollars": source.get("stop_dollars", best.get("stop_dollars")),
    }


def _fold(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


_NOTE_SKIP = {
    "library_index.json",
    "strategy_cards.json",
    "creation_sources.json",
    "risk_suggestions.json",
    "untested_library.json",
}


def _note_trials(data: dict) -> list[dict]:
    instruments = data.get("instruments")
    found: list[dict] = []
    if isinstance(instruments, dict) and instruments:
        for record in instruments.values():
            if not isinstance(record, dict):
                continue
            charts = record.get("charts")
            if isinstance(charts, dict) and charts:
                for chart in charts.values():
                    trials = chart.get("trials") if isinstance(chart, dict) else None
                    if isinstance(trials, list):
                        found.extend(item for item in trials if isinstance(item, dict))
                continue
            trials = record.get("trials")
            if isinstance(trials, list):
                found.extend(item for item in trials if isinstance(item, dict))
        if found:
            return found
    trials = data.get("trials")
    return [item for item in trials if isinstance(item, dict)] if isinstance(trials, list) else []


def _passed_entry(data: dict, path: Path, row: dict) -> dict | None:
    """A PineTS run that clears the acceptance boxes and can be filed."""
    if str(row.get("engine") or row.get("runner") or "") != "pinets":
        return None
    if row.get("error") or row.get("fatal"):
        return None
    from futuresfund.objective import consistent_spans, too_many_to_save

    if too_many_to_save(row) or not library_ready(row):
        return None
    filename = str(data.get("file") or f"{path.stem}.pine")
    created = Path(__file__).resolve().parent / "createdStrategies" / filename
    if created.is_file() and not consistent_spans(row.get("spans")):
        return None
    try:
        profit = float(row.get("net_profit"))
    except (TypeError, ValueError):
        return None
    title = str(data.get("title") or path.stem)
    change = str(row.get("change") or "").strip()
    shown = title
    if change and change not in {"Original", "Starting settings"} and not change.startswith("Starting measurement"):
        shown = f"{title} — {change}"
    instrument = str(row.get("instrument") or "ES").upper()
    explicit = str(row.get("contract") or ("GC1!" if instrument in {"QO", "GC", "MGC"} else f"{instrument}1!"))
    symbol, label = contract_of(title, path.name, explicit)
    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    fingerprint = json.dumps(
        [symbol, row.get("timeframe"), params, profit, int(row.get("trades") or 0)],
        sort_keys=True,
        default=str,
    )
    entry = {
        "id": f"{path.stem}-{hashlib.sha1(fingerprint.encode()).hexdigest()[:12]}",
        "title": shown,
        "script": title,
        "file": filename,
        "contract": symbol,
        "contract_label": label,
        "timeframe": row.get("timeframe") or "",
        "net_profit": profit,
        "max_drawdown": row.get("max_drawdown"),
        "trades": int(row.get("trades") or 0),
        "win_rate": row.get("win_rate"),
        "sharpe": row.get("sharpe"),
        "profit_factor": row.get("profit_factor"),
        "profit_ratio": row.get("profit_ratio"),
        "biggest_winner": row.get("biggest_winner"),
        "biggest_loser": row.get("biggest_loser"),
        "held_loser": row.get("held_loser"),
        "stop_dollars": row.get("stop_dollars"),
        "days": row.get("days"),
        "trades_per_day": row.get("trades_per_day"),
        "params": params,
        "source_sha": row.get("source_sha"),
        "engine": "pinets",
        "runner": "pinets",
    }
    from futuresfund.micro_account import ROW_KEYS

    # The contract the trades are counted on, the size and the ratio travel with the dollars, and so do the weeks.
    entry.update({key: row[key] for key in ("weekly", *ROW_KEYS) if row.get(key) is not None})
    # So do the shape of the trades and the data holes (owner, 2026-12-18), when the run measured them.
    entry.update({key: row[key] for key in ("shape", "holes") if row.get(key)})
    if not _has_script(entry) or not measured_on_one_year(entry):
        return None
    return entry


def recover_passed() -> dict:
    """Add PineTS runs that clear the acceptance boxes and were left off the waiting list.

    The most profitable list stays for a five-year test. One name keeps its passing
    run with the highest profit / drawdown on each contract and timeframe.
    """
    existing = _load_untested()
    if existing is None:
        return {"filed": [], "kept": 0}
    limits = _limits()
    found: dict[tuple, dict] = {}
    if _NOTES.is_dir():
        for path in _NOTES.glob("*.json"):
            if path.name in _NOTE_SKIP:
                continue
            try:
                if path.stat().st_size > 8_000_000:
                    continue
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            for row in _note_trials(data):
                entry = _passed_entry(data, path, row)
                if entry is None:
                    continue
                key = _shelf_key(entry)
                current = found.get(key)
                if current is None or _ratio(entry, limits) > _ratio(current, limits):
                    found[key] = entry
    shown = waiting_rows(list(existing) + list(found.values()))
    with _INDEX_LOCK:
        _archive_dropped(list(existing), shown, _LOST_SLOT)
        _write_untested(shown)
    kept_ids = {row.get("id") for row in shown}
    added = [row for row in found.values() if row.get("id") in kept_ids]
    return {
        "filed": [
            {
                "title": row.get("title"),
                "contract": row.get("contract"),
                "timeframe": row.get("timeframe"),
                "net_profit": row.get("net_profit"),
            }
            for row in _by_ratio(added)
        ],
        "kept": len(shown),
    }

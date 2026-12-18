"""Make the engine goldens: one fixed window of NQ 5-minute bars and both engines' trade lists on it.

tests/test_engine_golden.py replays the owner's five NQ scripts (the ones behind tests/tv_cases/tradingview_lists)
on the bars stored in tests/tv_cases/engine_golden through PineTS (pinets_engine.run_pinets) and through the desk's
own runtime (pine_runtime.run_pine), and asks each engine for exactly the trades stored here. This file makes those
stores. It runs in two stages, because the bars live in the MAIN checkout's data (the Databento download, the
TradingView exports and the alert candles under the real home folder) while the engines under test are the ones of
the checkout being worked on.

Stage 1, the bars. Run it from the checkout being worked on, with the main checkout's code on PYTHONPATH so that its
research_series sees the main data. HOME and USERPROFILE stay at the real profile (the test package moves them; this
stage must not), and python -P keeps this file's folder off sys.path:

    cd C:/develop/Python_practice/futuresTradingFund/.claude/worktrees/objective-rosalind-c630cc
    PYTHONPATH=C:/develop/Python_practice/futuresTradingFund FUTURES_MAIL_OFF=1 FUTURES_OLLAMA_URL=http://127.0.0.1:9 \
      FUTURES_PINETS_SERVER=0 C:/develop/Python_practice/futuresTradingFund/.venv-speech/Scripts/python -P \
      tests/make_engine_golden.py bars

The window is 2026-08-11 18:00 to 2026-10-30 17:00 New York, 58 Globex sessions: every bar is a TradingView export
bar or a Databento bar, none is Yahoo-filled, and no day session is missing. The stage refuses to write the file
otherwise. It reads research_bars.full_series (the uncut series) where the checkout on PYTHONPATH has it, else
research_series (uncut itself before the quarantine), and the fixture's made_from says which.

Stage 2, the goldens. Run it from the checkout being worked on with its own code on PYTHONPATH, so its engines and
its pinets_run.mjs are the ones measured (PineTS itself is reached through the .tools junction):

    PYTHONPATH=. FUTURES_MAIL_OFF=1 FUTURES_OLLAMA_URL=http://127.0.0.1:9 FUTURES_PINETS_SERVER=0 \
      C:/develop/Python_practice/futuresTradingFund/.venv-speech/Scripts/python -P tests/make_engine_golden.py golden

    --engine runtime            only the runtime's goldens (after a change to pine_runtime or tv_broker)
    --engine pinets             only PineTS's goldens (after a change to pinets_run.mjs)
    --case final_5m             one case, repeatable (the names are in CASES below)

A script the runtime refuses (PineUnsupported: stop entries, until the broker takes them) gets a golden with
"trades": null and the refusal under "unsupported"; the test skips it until the runtime runs it. Regenerate only
when a change to an engine is intended, and read the diff of the golden files trade by trade before committing it:
a golden that moved without an intended change is a regression, not a new truth. The two engines' goldens must hold
the same trades for every case; the stage prints where they disagree, and the test fails on it.

Every file's made_from names the commit of the checkout that made it only when the files behind it (the engines,
their broker and helpers, this maker; for the bars, research_bars) are committed as they are; otherwise it says
"uncommitted work on <commit>", so a reader never checks out a commit whose code did not make the file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from bisect import bisect_left
from collections import Counter
from datetime import datetime, time as clock, timedelta
from pathlib import Path
from typing import NamedTuple
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
HERE = Path(__file__).resolve().parent
REPO = HERE.parent
FOLDER = HERE / "tv_cases" / "engine_golden"
LISTS = HERE / "tv_cases" / "tradingview_lists"
ROOT_SYMBOL = "NQ"
TIMEFRAME = "5m"
WIDTH = 300
WINDOW = ("2026-08-11 18:00", "2026-10-30 17:00")
# The Globex sessions the window holds: the 35 and 21 of the two TradingView exports plus 2026-09-30 and 2026-10-01
# from Databento. The test asserts the fixture's count against it.
SESSIONS = 58
BARS_NAME = "nq_5m_2026-08-11_to_2026-10-30.json"
# The files behind each stage's output, relative to the checkout. A made_from names the checkout's commit only while
# every one of them is committed as it is; otherwise it says "uncommitted work on <commit>".
ENGINE_FILES = {
    "pinets": ("futuresfund/pinets_engine.py", "futuresfund/pinets_run.mjs", "futuresfund/contracts.py", "tests/make_engine_golden.py"),
    "runtime": ("futuresfund/pine_runtime.py", "futuresfund/tv_broker.py", "futuresfund/pine_lib.py", "futuresfund/contracts.py",
                "futuresfund/backtrader_engine.py", "tests/make_engine_golden.py"),
}
BARS_FILES = ("futuresfund/research_bars.py", "futuresfund/charts.py", "futuresfund/chart_feed.py", "futuresfund/csv_bars.py",
              "futuresfund/historical_bars.py", "futuresfund/yahoo_bars.py", "futuresfund/contracts.py", "tests/make_engine_golden.py")
# The engines start cold on the window's first bar while TradingView's lists come from a run that started a year
# earlier, so the first sessions can differ while the scripts' state (day ranges, the losing-streak pause) catches
# up. The TradingView comparison starts after this many Globex sessions.
MARGIN_SESSIONS = 25
# A day session (09:30 to 16:00 New York) with this many minutes of bars missing is a hole in the data.
HOLE_MINUTES = 30
DAY_OPEN, DAY_CLOSE, REOPEN = clock(9, 30), clock(16, 0), clock(18, 0)
ENGINES = ("pinets", "runtime")
TRADE_KEYS = ("entry_time", "side", "entry_price", "exit_time", "exit_price", "pnl")


class Case(NamedTuple):
    name: str
    script: str
    tradingview: str


CASES = (
    Case("final_5m", "strategy_picks/NQ/Final NQ Open ROC+Band Re-entry Any Chart bar-close guard 5m.pine",
         "final_nq_open_roc_band_reentry_5m.json"),
    # The owner ran the 1-minute evening script on the 5-minute chart; the case does the same.
    Case("evening_2to1_5m", "strategy_picks/NQ/NQ Evening Pull to the Day High-Low 2 to 1 1m.pine",
         "nq_evening_pull_2to1_5m.json"),
    Case("evening_1to1_5m", "strategy_picks/NQ/NQ Evening Pull to the Day High-Low 5m.pine",
         "nq_evening_pull_1to1_5m.json"),
    Case("final_plus_evening_combined_5m", "strategy_picks/NQ/Final NQ Open + Evening Pull 2 to 1 Combined 5m.pine",
         "final_plus_evening_combined_5m.json"),
    Case("broad_plus_evening_combined_5m", "strategy_picks/NQ/Broad market NQ Open + Evening Pull 2 to 1 Combined 5m.pine",
         "broad_market_plus_evening_combined_5m.json"),
)


def epoch_of(text: str) -> int:
    return int(datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=NY).timestamp())


def stamp(epoch: int) -> str:
    return datetime.fromtimestamp(int(epoch), NY).strftime("%Y-%m-%d %H:%M")


def session_date(epoch: int) -> str:
    """The Globex session a bar belongs to, named by the New York date it closes on (18:00 opens the next day)."""
    return (datetime.fromtimestamp(int(epoch), NY) + timedelta(hours=6)).strftime("%Y-%m-%d")


def day_session_holes(epochs, start: int, end: int, width: int = WIDTH) -> tuple[list[dict], list[dict]]:
    """Day sessions inside [start, end) with HOLE_MINUTES or more of bars missing, and the exchange closures.

    A missing stretch that runs to 16:00 with the next bar at that day's 18:00 open is an early close (Labor Day),
    as research_bars reads such a stretch, and a weekday with no bars at all before an 18:00 open is a closed day.
    Those are returned as closures. Two closed weekdays in a row are a hole: the exchange never shuts two days running.
    """
    stamps = sorted({int(epoch) for epoch in epochs})
    have = set(stamps)
    holes, closures = [], []
    day = datetime.fromtimestamp(start, NY).date()
    last = datetime.fromtimestamp(end - 1, NY).date()
    closed_before = False
    while day <= last:
        if day.weekday() < 5:
            open_ = int(datetime.combine(day, DAY_OPEN, tzinfo=NY).timestamp())
            close = int(datetime.combine(day, DAY_CLOSE, tzinfo=NY).timestamp())
            reopen = int(datetime.combine(day, REOPEN, tzinfo=NY).timestamp())
            if start <= open_ and close <= end:
                missing = [slot for slot in range(open_, close, width) if slot not in have]
                closed_day = len(missing) == (close - open_) // width
                for first, after in _stretches(missing, width):
                    if after - first < HOLE_MINUTES * 60:
                        continue
                    following = bisect_left(stamps, after)
                    next_bar = stamps[following] if following < len(stamps) else None
                    item = {"date": day.isoformat(), "from": stamp(first), "to": stamp(after), "minutes": (after - first) // 60}
                    if after == close and next_bar == reopen and not (closed_day and closed_before):
                        closures.append(item)
                    else:
                        holes.append(item)
                closed_before = closed_day
            else:
                closed_before = False
        day += timedelta(days=1)
    return holes, closures


def _stretches(missing: list[int], width: int) -> list[tuple[int, int]]:
    """Consecutive missing slots as (first slot, the slot after the last)."""
    found: list[list[int]] = []
    for slot in missing:
        if found and found[-1][1] == slot:
            found[-1][1] = slot + width
        else:
            found.append([slot, slot + width])
    return [(first, after) for first, after in found]


def make_bars(folder: Path = FOLDER, root: str = ROOT_SYMBOL, timeframe: str = TIMEFRAME, window: tuple[str, str] = WINDOW) -> dict:
    """Stage 1: the window's bars from the research series of the checkout on PYTHONPATH, checked and written."""
    import futuresfund
    from futuresfund import research_bars

    code_root = Path(futuresfund.__file__).resolve().parent.parent
    series_name, series = bars_series(research_bars)
    print(f"bars from research_bars.{series_name} of {code_root}")
    start, end = epoch_of(window[0]), epoch_of(window[1])
    rows = [row for row in series(root, timeframe, include_live=True) if start <= int(row["t"]) < end]
    if not rows:
        raise SystemExit(f"research_bars.{series_name} has no bars in the window; is PYTHONPATH the checkout with the data?")
    epochs = [int(row["t"]) for row in rows]
    if any(later <= earlier for earlier, later in zip(epochs, epochs[1:])):
        raise SystemExit("the research series is not strictly ordered in the window")
    sources = Counter(str(row.get("source") or "") for row in rows)
    if sources.get("yahoo"):
        raise SystemExit(f"{sources['yahoo']} bars in the window are Yahoo-filled; the fixture must hold the desk's own bars only")
    holes, closures = day_session_holes(epochs, start, end, research_bars._WIDTH.get(timeframe, WIDTH))
    if holes:
        raise SystemExit("day sessions are missing inside the window: " + json.dumps(holes))
    stretches: list[list] = []
    for row in rows:
        source = str(row.get("source") or "")
        if stretches and stretches[-1][0] == source:
            stretches[-1][2] = stamp(row["t"])
        else:
            stretches.append([source, stamp(row["t"]), stamp(row["t"])])
    fixture = {
        "root": root,
        "timeframe": timeframe,
        "from": window[0],
        "to": window[1],
        "first_bar": stamp(epochs[0]),
        "last_bar": stamp(epochs[-1]),
        "bars_count": len(rows),
        "sessions": len({session_date(epoch) for epoch in epochs}),
        "sources": dict(sorted(sources.items())),
        "stretches": stretches,
        "closures": closures,
        "day_session_holes": 0,
        "made": datetime.now(NY).strftime("%Y-%m-%d %H:%M"),
        "made_from": {
            "checkout": str(code_root),
            "commit": _commit(code_root, BARS_FILES),
            "series": f"research_bars.{series_name}",
            "files": _source_files(research_bars, root, timeframe, code_root),
        },
        "bars": [[int(row["t"]), float(row["o"]), float(row["h"]), float(row["l"]), float(row["c"]), _volume(row.get("v"))] for row in rows],
    }
    folder.mkdir(parents=True, exist_ok=True)
    (folder / BARS_NAME).write_text(_text(fixture) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(rows)} bars, {fixture['sessions']} sessions, {fixture['first_bar']} to {fixture['last_bar']}, sources {fixture['sources']}")
    for source, first, last in stretches:
        print(f"  {source}: {first} to {last}")
    for item in closures:
        print(f"  closure {item['date']}: {item['from']} to {item['to']}")
    print(f"written {folder / BARS_NAME}")
    return fixture


def _volume(value) -> float | int:
    number = float(value or 0)
    return int(number) if number.is_integer() else number


def _source_files(research_bars, root: str, timeframe: str, code_root: Path) -> list[list]:
    """The data files the series was built from, as research_bars names them, relative to the checkout.

    The Databento outright files are left out: the one-minute cache built from them stands for them.
    """
    sources = getattr(research_bars, "_sources", None)
    if sources is None:
        return []
    found = []
    for path, mtime_ns, size in sources(root, timeframe):
        if Path(path).name.startswith("glbx-mdp3-"):
            continue
        try:
            name = Path(path).resolve().relative_to(code_root).as_posix()
        except ValueError:
            name = Path(path).as_posix()
        found.append([name, size, datetime.fromtimestamp(mtime_ns / 1e9, NY).strftime("%Y-%m-%d %H:%M")])
    return found


def bars_series(research_bars) -> tuple[str, object]:
    """The uncut read of the checkout on PYTHONPATH: full_series where it exists, else research_series.

    The spec names the main checkout's full_series. A checkout from before the quarantine has only research_series,
    uncut there; once the quarantine cuts research_series to RESEARCH_DAYS, only full_series can rebuild an older
    window. The name goes into the fixture's made_from.
    """
    series = getattr(research_bars, "full_series", None)
    if callable(series):
        return "full_series", series
    return "research_series", research_bars.research_series


def _commit(folder: Path, paths: tuple[str, ...] = ()) -> str:
    """The checkout's short commit, or "uncommitted work on <commit>" while any of paths differs from it.

    A file's provenance must name code that made it. With the engines changed and uncommitted, the bare commit
    would send a reader to code that gives other trades (or refuses the script). Untracked files count as
    uncommitted; a path the checkout does not have is ignored, as git status ignores it. Outside a checkout, or
    without git, the commit is "".
    """
    git = ["git", "-C", str(folder)]
    try:
        head = subprocess.run([*git, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=20)
        if head.returncode != 0:
            return ""
        commit = head.stdout.strip()
        if not paths:
            return commit
        status = subprocess.run([*git, "status", "--porcelain", "--", *paths], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return ""
    return f"uncommitted work on {commit}" if status.stdout.strip() else commit


def load_bars(folder: Path = FOLDER) -> tuple[dict, list]:
    """The fixture and its bars as engine Bars."""
    from futuresfund.backtrader_engine import Bar

    path = folder / BARS_NAME
    if not path.is_file():
        raise SystemExit(f"{path} is missing: run the bars stage first (see the top of this file)")
    fixture = json.loads(path.read_text(encoding="utf-8"))
    return fixture, [Bar(*row) for row in fixture["bars"]]


def bars_sha1(fixture: dict) -> str:
    """The bars' identity, independent of the file's whitespace and line endings."""
    return hashlib.sha1(json.dumps(fixture["bars"], separators=(",", ":")).encode("utf-8")).hexdigest()


def compare_from(fixture: dict) -> str:
    """The first bar after MARGIN_SESSIONS Globex sessions, where the TradingView comparison starts."""
    epochs = [row[0] for row in fixture["bars"]]
    dates = sorted({session_date(epoch) for epoch in epochs})
    if len(dates) <= MARGIN_SESSIONS:
        raise SystemExit(f"the fixture has only {len(dates)} sessions, not more than the {MARGIN_SESSIONS} of the margin")
    target = dates[MARGIN_SESSIONS]
    return stamp(next(epoch for epoch in epochs if session_date(epoch) == target))


def normal(trades) -> list[dict]:
    """A trade list as the goldens store it: the six keys both engines share, prices to the cent, times to the minute."""
    return [
        {
            "entry_time": str(trade["entry_time"])[:16],
            "side": str(trade["side"]),
            "entry_price": round(float(trade["entry_price"]), 2),
            "exit_time": str(trade["exit_time"])[:16],
            "exit_price": round(float(trade["exit_price"]), 2),
            "pnl": round(float(trade["pnl"]), 2),
        }
        for trade in trades or []
    ]


def tradingview_rows(path: Path) -> list[dict]:
    """One owner list from tests/tv_cases/tradingview_lists in the goldens' shape."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return normal(data["rows"])


def tradingview_match(trades: list[dict], rows: list[dict], since: str, until: str) -> dict:
    """The engine's trades against TradingView's between since and until (entry times, both inclusive).

    A trade matches when all six keys agree: the same entry minute, side, entry price, exit minute, exit price and
    dollars. TradingView's trades that close after the window are left out, because the engine's bars end there.
    """
    def inside(trade):
        return since <= trade["entry_time"] <= until and trade["exit_time"] <= until

    theirs = [trade for trade in rows if inside(trade)]
    ours = [trade for trade in trades if inside(trade)]
    key = lambda trade: tuple(trade[name] for name in TRADE_KEYS)  # noqa: E731
    their_keys, our_keys = Counter(map(key, theirs)), Counter(map(key, ours))
    both = their_keys & our_keys
    return {
        "tradingview_trades": len(theirs),
        "engine_trades": len(ours),
        "matched": sum(both.values()),
        "tv_only": sum((their_keys - our_keys).values()),
        "engine_only": sum((our_keys - their_keys).values()),
        "tv_only_trades": [dict(zip(TRADE_KEYS, item)) for item in (their_keys - our_keys).elements()],
        "engine_only_trades": [dict(zip(TRADE_KEYS, item)) for item in (our_keys - their_keys).elements()],
    }


def run_engine(engine: str, source: str, bars: list, root: str, timeframe: str) -> tuple[list[dict] | None, str | None]:
    """One engine's trades on the bars as the goldens store them, or None with the runtime's refusal."""
    if engine == "pinets":
        from futuresfund.pinets_engine import run_pinets

        return normal(run_pinets(source, bars, timeframe, root)), None
    from futuresfund.pine_runtime import PineUnsupported, run_pine

    try:
        return normal(run_pine(source, bars, {}, root=root, timeframe=timeframe)), None
    except PineUnsupported as exc:
        return None, str(exc)


def desk_version() -> int | None:
    """The DESK_VERSION of the PineTS patches in this checkout's pinets_run.mjs."""
    from futuresfund.pinets_engine import RUNNER

    found = re.search(r"const DESK_VERSION = (\d+);", RUNNER.read_text(encoding="utf-8"))
    return int(found.group(1)) if found else None


def golden_path(folder: Path, name: str, engine: str) -> Path:
    return folder / f"{name}.{engine}.json"


def golden_disagreements(folder: Path = FOLDER, names=()) -> list[str]:
    """Where the two engines' goldens in folder hold different trades, one line a case; empty when they agree.

    Each engine is pinned to its own golden and the TradingView comparison starts after the margin, so a one-sided
    regeneration after an engine change could move a pre-margin trade without any test noticing. The engines must
    take the same trades (entry minute, side, entry price, exit minute, exit price, pnl to the cent) on the same bars;
    a case whose golden has no trades for one engine (the runtime refused it) is left out.
    """
    found = []
    for case in CASES:
        if names and case.name not in names:
            continue
        goldens = {}
        for engine in ENGINES:
            path = golden_path(folder, case.name, engine)
            if path.is_file():
                goldens[engine] = json.loads(path.read_text(encoding="utf-8"))
        if len(goldens) < len(ENGINES) or any(golden["trades"] is None for golden in goldens.values()):
            continue
        lists = [golden["trades"] for golden in goldens.values()]
        if all(trades == lists[0] for trades in lists[1:]):
            continue
        first, second = (goldens[engine]["trades"] for engine in ENGINES[:2])
        index = next((k for k, (one, other) in enumerate(zip(first, second)) if one != other), min(len(first), len(second)))
        found.append(
            f"{case.name}: {ENGINES[0]} holds {len(first)} trades, {ENGINES[1]} {len(second)}; first difference at trade "
            f"{index + 1}: {ENGINES[0]} {first[index] if index < len(first) else None}, "
            f"{ENGINES[1]} {second[index] if index < len(second) else None}"
        )
    return found


def make_golden(folder: Path = FOLDER, engines=ENGINES, names=()) -> None:
    """Stage 2: each case through each engine on the fixture bars, with the TradingView comparison counts."""
    fixture, bars = load_bars(folder)
    since, until = compare_from(fixture), fixture["last_bar"]
    identity = bars_sha1(fixture)
    print(f"{len(bars)} bars {fixture['first_bar']} to {until}; TradingView compared from {since} ({MARGIN_SESSIONS} sessions in)")
    for case in CASES:
        if names and case.name not in names:
            continue
        source = (REPO / case.script).read_text(encoding="utf-8")
        rows = tradingview_rows(LISTS / case.tradingview)
        for engine in engines:
            started = time.time()
            trades, unsupported = run_engine(engine, source, bars, fixture["root"], fixture["timeframe"])
            seconds = round(time.time() - started, 1)
            golden = {
                "case": case.name,
                "engine": engine,
                "script": case.script,
                "script_sha1": hashlib.sha1(source.encode("utf-8")).hexdigest(),
                "root": fixture["root"],
                "timeframe": fixture["timeframe"],
                "bars": BARS_NAME,
                "bars_sha1": identity,
                "desk_version": desk_version() if engine == "pinets" else None,
                "made": datetime.now(NY).strftime("%Y-%m-%d %H:%M"),
                "made_from": {"checkout": str(REPO), "commit": _commit(REPO, ENGINE_FILES[engine])},
                "unsupported": unsupported,
                "trades": trades,
                "tradingview": None if trades is None else {
                    "list": f"tradingview_lists/{case.tradingview}",
                    "margin_sessions": MARGIN_SESSIONS,
                    "compare_from": since,
                    "compare_to": until,
                    **tradingview_match(trades, rows, since, until),
                },
            }
            golden_path(folder, case.name, engine).write_text(_text(golden) + "\n", encoding="utf-8", newline="\n")
            if trades is None:
                print(f"{case.name} {engine}: not run, {unsupported}")
            else:
                match = golden["tradingview"]
                print(f"{case.name} {engine}: {len(trades)} trades in {seconds}s; TradingView from {since}: "
                      f"{match['matched']} matched, {match['tv_only']} TradingView only, {match['engine_only']} engine only")
    disagreements = golden_disagreements(folder, names)
    for line in disagreements:
        print(f"the engines disagree, {line}")
    if not disagreements:
        print("the two engines' goldens hold the same trades")


def _text(value, indent: int = 0) -> str:
    """JSON with one dict key a line and one trade or bar a line, so a diff of a golden reads trade by trade."""
    pad = " " * (indent + 2)
    if isinstance(value, dict):
        if not value:
            return "{}"
        parts = [f"{pad}{json.dumps(key)}: {_text(item, indent + 2)}" for key, item in value.items()]
        return "{\n" + ",\n".join(parts) + "\n" + " " * indent + "}"
    if isinstance(value, list) and value and all(isinstance(item, (dict, list)) for item in value):
        return "[\n" + ",\n".join(pad + json.dumps(item) for item in value) + "\n" + " " * indent + "]"
    return json.dumps(value)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    stages = parser.add_subparsers(dest="stage", required=True)
    stages.add_parser("bars", help="stage 1: write the fixture bars from the research series of the checkout on PYTHONPATH")
    golden = stages.add_parser("golden", help="stage 2: run the cases through the engines of the checkout on PYTHONPATH")
    golden.add_argument("--engine", choices=ENGINES, action="append", help="only this engine (default: both)")
    golden.add_argument("--case", choices=[case.name for case in CASES], action="append", help="only this case (default: all)")
    args = parser.parse_args(argv)
    if args.stage == "bars":
        make_bars()
    else:
        make_golden(engines=tuple(args.engine or ENGINES), names=tuple(args.case or ()))
    return 0


if __name__ == "__main__":
    sys.exit(main())

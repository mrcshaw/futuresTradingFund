"""The strategy creation team.

The team is trained on strategies this desk has already backtested. It is not trained on
the scripts it wrote. Each chart has its own strategy developer, and those developers are
the only ones who write a new Pine script. Every new script is written into the desk's
template: since 2026-12-25 two to four setups in one script (setup_template, whose
fill_prompt is the live developer prompt), before that one signal in two windows, an
opening-range strategy and, first, a delta volume breakout (delta_core.py);
prompt_for below is the old whole-script prompt, kept for its tests. It waits in draftStrategies while
engine 4 develops it on the last year of that instrument's chart. It enters
createdStrategies only after one run clears the acceptance; a draft that never does is kept
in unprovenStrategies and is not tested again. Engine 4 does not file a result. The
chart engines file a one-year result on the Not tested on the full dataset list when it
clears the same acceptance as that list. A script is written for the full-size chart (ES,
GC, NQ, YM; 5-minute or 15-minute); its trades are counted on the micro at the solved size
(micro_account.py), and results are ranked by profit / drawdown.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from futuresfund import atr_exits
from futuresfund.learn import LEARNED, LEARNING, NOTES

CREATED = LEARNING.parent / "createdStrategies"
DRAFTS = LEARNING.parent / "draftStrategies"
UNPROVEN = LEARNING.parent / "unprovenStrategies"

CARD_KEEPER = "Card keeper"
STRATEGY_DEVELOPER = "Strategy developer"
SCRIPT_CHECKER = "Script checker"
CREATION_TESTER = "Creation tester"
LESSON_WRITER = "Lesson writer"
# The creation engine's slot: engine 4 (roster.CREATION_ENGINE_ID), between GC 5m (3) and GC 15m (5).
from futuresfund.roster import CREATION_ENGINE_ID as _CREATION_ID  # noqa: E402
from futuresfund.safe_write import write_text

CREATION_ENGINE = _CREATION_ID - 1
# Different results engine 4 gets on one draft. Its own number, so a longer year search on the charts
# (learn.ATTEMPT_LIMIT) does not make each draft take longer. Read when a draft starts.
CREATION_ATTEMPTS = 100
CREATION_CHART = "5m"
QUEUE_PATH = NOTES / "creation_queue.json"
TARGETS_PATH = NOTES / "creation_targets.json"   # the instrument and chart each draft was written for
REVISIONS_PATH = NOTES / "creation_revisions.json"   # drafts the loss review sends back to their developer, once each
_LIBRARY_SEEN: set[str] = set()
CONFIRM_CHARTS = ("15m",)
MAX_SENT_BACK = 3
# Drafts waiting or being tested before the writers stop. They start again only when every one is tested (owner,
# 2026-12-24: 2,037 had piled up; "don't allow the drafts to accumulate ... bring them to zero then start again").
QUEUE_LIMIT = 10
_create_lock = threading.Lock()
_drain_lock = threading.Lock()
_draining = False
CARDS_PATH = NOTES / "strategy_cards.json"
LESSONS_PATH = NOTES / "creation_lessons.json"
SEEN_PATH = NOTES / "creation_sources.json"
_CREATED = "created_"
_lessons_lock = threading.Lock()


# Cards: every measured change from the studies.


def build_cards(learning: Path | None = None, notes: Path | None = None, learned: Path | None = None) -> list[dict]:
    """One card per studied Pine file, from the learning folder and the learned folder.

    A card carries the measured one-variable changes, steadier first, and the best result.
    Cards are ordered by the research objective in objective.py.
    """
    folders = [learning or LEARNING]
    if learned is not None:
        folders.append(learned)
    elif learning is None:
        folders.append(LEARNED)
    store = notes or NOTES
    from futuresfund.exemplars import studies

    quality = {row["id"]: row for row in studies(store)}
    cards = []
    seen = set()
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.pine")):
            if not path.is_file() or path.name.startswith(_CREATED) or path.name in seen:
                continue
            seen.add(path.name)
            record = _note_for(store, path)
            study = quality.get(path.stem.replace(" ", "_")) or {}
            cards.append({
                "file": path.name,
                "title": record.get("title") or path.stem,
                "folder": folder.name,
                "best": _best_line(record),
                "quality": {
                    "safe_green": study.get("safe_green", 0),
                    "tested": study.get("tested", 0),
                    "efficiency": study.get("efficiency", 0),
                },
                "changes": _changes(record),
            })
    cards.sort(key=_card_rank, reverse=True)
    return cards


def measured_cards(cards: list[dict]) -> list[dict]:
    """Cards that already have a tested change."""
    return [card for card in cards if card.get("changes")]


def saved_cards(path: Path | None = None) -> list[dict]:
    """Cards already on disk. The write loop does not rescan every research note to rebuild them."""
    target = path or CARDS_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = data.get("cards") if isinstance(data, dict) else data
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def write_cards(cards: list[dict], path: Path | None = None) -> Path:
    target = path or CARDS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    write_text(target, json.dumps({"cards": cards}, indent=2))
    return target


def _card_rank(card: dict) -> tuple:
    """Cards from the studies that rank highest under the research objective (profit / drawdown) come first, then the steadier study."""
    from futuresfund.objective import research_rank

    quality = card.get("quality") or {}
    best = card.get("best") or {}
    return research_rank(best) + (int(quality.get("safe_green") or 0), float(quality.get("efficiency") or 0))


def _best_line(record: dict) -> dict:
    """The best result of a study, with the keys that say what its dollars are counted on."""
    from futuresfund.micro_account import ROW_KEYS

    best = record.get("best") if isinstance(record.get("best"), dict) else {}
    line = {
        "net_profit": best.get("net_profit"),
        "max_drawdown": best.get("max_drawdown"),
        "trades": best.get("trades"),
        "timeframe": best.get("timeframe"),
        "contract": best.get("contract"),
    }
    for key in ("instrument", "stop_dollars", *ROW_KEYS):
        if best.get(key) is not None:
            line[key] = best[key]
    return line


def _result_words(row: dict | None) -> str:
    """A result's dollars in words, at the size the account trades it: 'profit 3600.0 and drawdown 900.0 at 3 MES'.

    A result on its own contract (a micro chart, or a root with no micro) reads as it stands.
    """
    from futuresfund.micro_account import size_text, sized, view

    shown = view(row if isinstance(row, dict) else {})
    size = size_text(shown)
    if not size:
        return f"profit {shown.get('net_profit')}, drawdown {shown.get('max_drawdown')}"
    at = sized(shown)
    return f"profit {at['net_profit']} and drawdown {at['max_drawdown']} at {size}"


# The script checker.


def extract_pine(text: str) -> str:
    """The Pine script inside a model reply. The version line stays first."""
    body = text or ""
    fenced = re.findall(r"```(?:pine|pinescript)?\s*([\s\S]*?)```", body, flags=re.IGNORECASE)
    for block in fenced:
        if "//@version" in block or "strategy(" in block:
            body = block
            break
    start = body.find("//@version")
    if start < 0:
        start = body.find("strategy(")
    if start < 0:
        return ""
    return body[start:].strip()


def repair_pine(source: str) -> str:
    """Correct the writing mistakes this desk repeats before a script is saved.

    maxmax is the parameter maxval. ta.valuewhen takes a condition, then the
    value, then which occurrence. An assignment inside that call is not a condition.
    A script that can enter also flats at 16:45 New York. An exit set with ATR is converted to the
    dollar stop (convert_atr_exit), so a rewrite that brings one in is converted, not refused.
    """
    text = source or ""
    text = re.sub(r"\bmaxmax\b", "maxval", text)
    text = re.sub(r"\bminmin\b", "minval", text)
    text = re.sub(
        r"ta\.valuewhen\(\s*([A-Za-z_]\w*)\s*=\s*\1\s*,",
        r"ta.valuewhen(not na(\1),",
        text,
    )
    converted, _note = convert_atr_exit(ensure_session(text))
    return ensure_risk_management(converted)


# The session every script is saved with. Hour and minute inputs, 18:00 to 16:00 New York.
# No weekday suffix. 12345 on a time() session was Sunday through Thursday, which shut Friday.
SESSION_INPUTS = "\n".join([
    "// ===== SESSION =====",
    'use_session   = input.bool(true, "Use Session Filter")',
    'sess_start_hr = input.int(18, "Session Start Hour (ET)")',
    'sess_start_mn = input.int(0,  "Session Start Minute")',
    'sess_end_hr   = input.int(16,  "Session End Hour (ET)")',
    'sess_end_mn   = input.int(0,  "Session End Minute")',
])
SESSION_LOGIC = "\n".join([
    "sess_bar_hr = hour(time, \"America/New_York\")",
    "sess_bar_mn = minute(time, \"America/New_York\")",
    "sess_bar_t = sess_bar_hr * 100 + sess_bar_mn",
    "sess_clock_start = sess_start_hr * 100 + sess_start_mn",
    "sess_clock_end = sess_end_hr * 100 + sess_end_mn",
    "in_session = not use_session or (sess_clock_start > sess_clock_end ? (sess_bar_t >= sess_clock_start or sess_bar_t < sess_clock_end) : (sess_bar_t >= sess_clock_start and sess_bar_t < sess_clock_end))",
    "if not in_session",
    '    strategy.close_all(comment="Session")',
])
_FUTURES_GATE = re.compile(
    r"^[ \t]*(?:bool[ \t]+)?(?P<name>[A-Za-z_]\w*)[ \t]*=[ \t]*not[ \t]+na[ \t]*\([ \t]*time[ \t]*\((?P<body>[^)\n]*)\)[ \t]*\)[ \t]*(?://[^\n]*)?\r?\n?",
    re.M,
)
_IN_SESSION_DEF = re.compile(r"(?m)^[ \t]*(?:bool[ \t]+)?in_session[ \t]*=")


def _futures_window(body: str) -> bool:
    """The overnight flatten written as a time() session, including the weekday suffix."""
    compact = re.sub(r"\s+", "", body or "")
    return "1800-1645" in compact or "1800-1600" in compact


def _strip_futures_gates(source: str) -> tuple[str, list[str]]:
    """Remove time() flatten lines. The names come back so their uses can move onto in_session."""
    names = []

    def repl(match):
        if not _futures_window(match.group("body")):
            return match.group(0)
        names.append(match.group("name"))
        return ""

    text = _FUTURES_GATE.sub(repl, source or "")
    text = re.sub(
        r"\s*(?:and|or)\s+not\s+na\s*\(\s*time\s*\([^)\n]*(?:1800-1645|1800-1600)[^)\n]*\)\s*\)",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"not\s+na\s*\(\s*time\s*\([^)\n]*(?:1800-1645|1800-1600)[^)\n]*\)\s*\)\s*(?:and|or)\s+",
        "",
        text,
        flags=re.I,
    )
    for name in names:
        text = _drop_session_block(text, name)
    return text, names


def _drop_session_block(source: str, name: str) -> str:
    """Remove the old flatten if, including every line indented under it."""
    lines = source.splitlines(keepends=True)
    kept = []
    index = 0
    header = re.compile(rf"^[ \t]*if[ \t]+not[ \t]+{re.escape(name)}[ \t]*$")
    while index < len(lines):
        row = lines[index]
        if header.match(row.rstrip("\r\n")):
            indent = len(row) - len(row.lstrip(" "))
            index += 1
            while index < len(lines):
                nxt = lines[index]
                if not nxt.strip():
                    index += 1
                    continue
                if len(nxt) - len(nxt.lstrip(" ")) > indent:
                    index += 1
                    continue
                break
            continue
        kept.append(row)
        index += 1
    return "".join(kept)


def _rename_session_flags(source: str, names: list[str]) -> str:
    text = source
    for name in names:
        if name == "in_session":
            continue
        text = re.sub(rf"\b{re.escape(name)}\b", "in_session", text)
    return text


def _insert_session_block(source: str) -> str:
    """Add the standard inputs and the in_session test when the script does not already have them."""
    text = source or ""
    has_inputs = "sess_start_hr" in text
    has_flag = _IN_SESSION_DEF.search(text) is not None
    if has_inputs and has_flag:
        return text
    if has_flag and not has_inputs:
        return text
    parts = []
    if not has_inputs:
        parts.append(SESSION_INPUTS)
    if not has_flag:
        parts.append(SESSION_LOGIC)
    elif "session_ended" not in text and not re.search(r"(?m)^[ \t]*if[ \t]+not[ \t]+in_session\b", text):
        parts.append('if not in_session\n    strategy.close_all(comment="Session")')
    if not parts:
        return text
    return _insert_after_risk_or_strategy(text, "\n".join(parts))


def _insert_after_risk_or_strategy(source: str, block: str) -> str:
    marker = "trail_min_dollars"
    index = source.find(marker)
    if index >= 0:
        newline = source.find("\n", index)
        if newline >= 0:
            return source[: newline + 1] + "\n" + block + "\n" + source[newline + 1 :]
    return _insert_after_strategy(source, block)


def ensure_session(source: str) -> str:
    """Use the standard session inputs. A time() session with a weekday suffix is removed."""
    text = source or ""
    if "strategy.entry" not in text and "strategy.order" not in text:
        return text.replace("1800-1645:12345", "1800-1645").replace("1800-1600:12345", "1800-1600")
    stripped, names = _strip_futures_gates(text)
    renamed = _rename_session_flags(stripped, names)
    inserted = _insert_session_block(renamed)
    if names or inserted != renamed:
        inserted = _guard_entries(inserted)
    if not inserted.endswith("\n"):
        inserted += "\n"
    return inserted.replace("1800-1645:12345", "1800-1645").replace("1800-1600:12345", "1800-1600")


def _insert_after_strategy(source: str, line: str) -> str:
    start = source.find("strategy(")
    if start < 0:
        return line + "\n" + source
    depth = 0
    seen = False
    for index in range(start, len(source)):
        char = source[index]
        if char == "(":
            depth += 1
            seen = True
        elif char == ")":
            depth -= 1
            if seen and depth == 0:
                newline = source.find("\n", index)
                if newline < 0:
                    return source + "\n" + line + "\n"
                return source[: newline + 1] + line + "\n" + source[newline + 1 :]
    return source + "\n" + line + "\n"


def _inside_session(rows: list[str], row: str) -> bool:
    """True when an ancestor if already requires in_session. The close block is not that ancestor."""
    indent = len(row) - len(row.lstrip(" "))
    for prev in reversed(rows):
        if not prev.strip():
            continue
        prev_indent = len(prev) - len(prev.lstrip(" "))
        if prev_indent >= indent:
            continue
        text = prev.strip()
        if text.startswith("if ") and re.search(r"\bin_session\b", text) and not re.search(r"\bnot\s+in_session\b", text):
            return True
        indent = prev_indent
    return False


def _guard_entries(source: str) -> str:
    """An entry does not open outside the session inputs."""
    rows = source.splitlines()
    out = []
    for row in rows:
        stripped = row.lstrip(" ")
        if stripped.startswith("strategy.entry(") and not _inside_session(out, row):
            indent = row[: len(row) - len(stripped)]
            out.append(f"{indent}if in_session")
            out.append(f"{indent}    {stripped}")
        else:
            out.append(row)
    return "\n".join(out) + ("\n" if source.endswith("\n") else "")


def _point_literal(point: float) -> str:
    number = float(point)
    if number.is_integer():
        return str(int(number))
    return str(number)


def risk_block(point: float = 50) -> str:
    """The shared risk block. Stops are whole dollars on the chart the script runs on. The default point value is ES, $50.

    The stop and the take profit open at risk_style.RISK_DEFAULTS ($2,000 and $4,000 on the full-size
    chart) and the stop may go up to risk_style.STOP_CAP ($3,000).
    """
    from futuresfund.risk_style import LIVE_OPENING, RISK_DEFAULTS, is_live, stop_cap

    STOP_CAP = stop_cap()
    if is_live():
        RISK_DEFAULTS = {"stop_dollars": LIVE_OPENING[0], "tp_dollars": LIVE_OPENING[1]}
    shown = _point_literal(point)
    return "\n".join([
        "// ===== RISK =====",
        f'pv                = input.float({shown}, "Point Value ($)")',
        f'stop_dollars      = input.int({int(RISK_DEFAULTS["stop_dollars"])}, "Stop ($)", minval=10, maxval={int(STOP_CAP)})',
        f'tp_dollars        = input.int({int(RISK_DEFAULTS["tp_dollars"])}, "Take Profit ($)", minval=10)',
        'use_trail         = input.bool(false, "Enable Trailing Stop")',
        'trail_pct         = input.float(50, "Trail keep (%)", minval=0, maxval=100)',
        'trail_step_amt    = input.int(500, "Trail: Tighten every ($)", minval=0, maxval=2000)',
        'trail_step_pct    = input.float(50, "Trail step (%)", minval=0, maxval=100)',
        'trail_min_dollars = input.int(1000, "Trail: Min Profit ($)", minval=0, maxval=2000)',
        "long_stop = strategy.position_size > 0 ? strategy.position_avg_price - stop_dollars / pv : close - stop_dollars / pv",
        "long_limit = close + tp_dollars / pv",
        "short_stop = strategy.position_size < 0 ? strategy.position_avg_price + stop_dollars / pv : close + stop_dollars / pv",
        "short_limit = close - tp_dollars / pv",
        "if strategy.position_size != 0 and not na(stop_dollars)",
        "    if strategy.openprofit <= -stop_dollars",
        '        strategy.close_all(comment="Open P&L > SL Risk")',
    ])


# The block every new script is saved with, and every backtest writes into the file first.
RISK_BLOCK = risk_block()


def _declaration_line(name: str) -> str:
    """An input for a name the script uses and never declares."""
    from futuresfund.risk_style import RISK_DEFAULTS

    value = RISK_DEFAULTS.get(name, 0)
    if isinstance(value, bool):
        return f'{name} = input.bool({str(value).lower()}, "{name}")'
    number = float(value)
    shown = str(int(number)) if number.is_integer() else str(number)
    return f'{name} = input.float({shown}, "{name}")'


def _insert_declaration(source: str, line: str) -> str:
    rows = source.splitlines()
    insert_at = 0
    for index, row in enumerate(rows):
        if "Open P&L > SL Risk" in row or "Dollar stop" in row:
            insert_at = index + 1
            break
    else:
        for index, row in enumerate(rows):
            if "strategy(" in row:
                insert_at = index + 1
                if ")" not in row:
                    for follow in range(index, min(index + 12, len(rows))):
                        if ")" in rows[follow]:
                            insert_at = follow + 1
                            break
                break
    rows.insert(insert_at, line)
    text = "\n".join(rows)
    return text + ("\n" if source.endswith("\n") else "")


def _replace_math_call(source: str, fn: str) -> str:
    """math.min(a, b) becomes the smaller of the two. math.max becomes the larger."""
    needle = f"math.{fn}("
    op = "<" if fn == "min" else ">"
    out = []
    cursor = 0
    while True:
        found = source.find(needle, cursor)
        if found < 0:
            out.append(source[cursor:])
            break
        out.append(source[cursor:found])
        depth = 1
        start = found + len(needle)
        arg_at = start
        args = []
        index = start
        while index < len(source) and depth:
            char = source[index]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    args.append(source[arg_at:index].strip())
            elif char == "," and depth == 1:
                args.append(source[arg_at:index].strip())
                arg_at = index + 1
            index += 1
        if depth == 0 and len(args) == 2:
            left, right = args
            out.append(f"({left} {op} {right} ? {left} : {right})")
            cursor = index
        else:
            out.append(source[found:index])
            cursor = index
    return "".join(out)


def compile_error(source: str) -> str:
    """The desk compiler's reason, or blank when the script compiles."""
    from futuresfund.pine_check import tv_problems
    from futuresfund.pine_runtime import PineUnsupported, compile_pine

    refused = tv_problems(source or "")
    if refused:
        return " ".join(refused[:6])
    try:
        compile_pine(source or "")
    except PineUnsupported as exc:
        return str(exc)
    return ""


def engine_problem(source: str, root: str = "ES", timeframe: str = "5m") -> str:
    """Why PineTS stops this script on the last few hundred bars, or blank. A failure of the engine itself is not the script's."""
    from futuresfund.backtrader_engine import _bars_from
    from futuresfund.pinets_engine import PineTSError, PineTSScriptError, run_pinets
    from futuresfund.research_bars import research_series

    bars = _bars_from(research_series(root, timeframe, include_live=False)[-DRY_RUN_BARS:])
    if not bars:
        return ""
    try:
        run_pinets(prepare_backtest(source, root), bars, timeframe, root)
    except PineTSScriptError as exc:
        return f"The engine stopped it on a dry run: {exc}"
    except PineTSError:
        return ""
    return ""


def repair_for_pine(source: str) -> tuple[str, list[str]]:
    """Declare a missing name, and replace math.min or math.max when the compiler rejects it.

    The script stays Pine. A name such as trail_pct is an input. math.min(a, b)
    becomes a < b ? a : b when math.min itself does not compile.
    """
    text = source or ""
    notes = []
    seen = set()
    for _ in range(12):
        error = compile_error(text)
        if not error:
            return text, notes
        missing = re.search(r"Unknown name (\w+)|Undeclared identifier \"(\w+)\"", error)
        if missing:
            name = missing.group(1) or missing.group(2)
            if name in seen or re.search(rf"(?m)^[^\n]*\b{name}\s*=(?!=)", text):
                return text, notes
            seen.add(name)
            text = _insert_declaration(text, _declaration_line(name))
            notes.append(f"Declared {name}.")
            continue
        rejected = re.search(r"math\.(min|max) is not supported", error)
        if rejected:
            fn = rejected.group(1)
            rewritten = _replace_math_call(text, fn)
            if rewritten == text or fn in seen:
                return text, notes
            seen.add(fn)
            text = rewritten
            compare = "the smaller value" if fn == "min" else "the larger value"
            notes.append(f"Replaced math.{fn} with {compare}.")
            continue
        return text, notes
    return text, notes


def repair_with_developer(board, developer: str, source: str, error: str) -> str:
    """One thinking pass. The chart developer declares the missing name or replaces the math call."""
    if board is None or not source or not error:
        return ""
    reply = _ask(
        board,
        developer,
        "Repairing the script so it can compile",
        "The script did not compile, so the backtest has not started.\n"
        f"{error}\n"
        "Declare every name that is used and not declared. trail_pct and trail_step_pct are inputs.\n"
        "If a default is outside minval or maxval, put that default inside the range.\n"
        "If math.min does not compile, write the smaller of the two values as a < b ? a : b.\n"
        "If math.max does not compile, write the larger value as a > b ? a : b.\n"
        "If a call cannot be used in local scope, move it and what it reads to the left margin.\n"
        "Keep every other line of the script. Reply with the whole Pine script only.\n\n"
        f"The script:\n{source}",
    )
    if board.cancel.is_set() or str(reply).startswith("The meeting model could not answer"):
        return ""
    candidate = extract_pine(reply)
    if not candidate:
        return ""
    fixed, _notes = repair_for_pine(candidate)
    from futuresfund.pine_check import rewrite_problem

    return fixed if not compile_error(fixed) and not rewrite_problem(source, fixed) else ""
_RISK_ASSIGN = re.compile(
    r"^(?:[\w.]+\s+)*(?:pv|stop_pct|tp_pct|stop_cash|tp_cash|stop_dollars|tp_dollars|use_trail|trail_pct|"
    r"trail_step_amt|trail_step_pct|trail_step_acct|trail_min_dollars|trail_min_pct)\s*=(?!=)"
)
_CAPITAL = re.compile(r"\binitial_capital\s*=\s*\d+(?:\.\d+)?")
_RISK_LINES = {
    "if stop_cash > 0",
    "stop_dollars := stop_cash",
    "if tp_cash > 0",
    "tp_dollars := tp_cash",
    "if strategy.position_size != 0 and strategy.openprofit <= -stop_dollars",
    "if strategy.position_size != 0 and not na(stop_dollars)",
    "if strategy.openprofit <= -stop_dollars",
    'strategy.close_all(comment="Dollar stop")',
    'strategy.close_all(comment="Open P&L > SL Risk")',
}
_PERCENT_ASSIGN = re.compile(
    r"^(?:[\w.]+\s+)*(?:stop_pct|tp_pct|stop_cash|tp_cash|trail_step_acct|trail_min_pct)\s*=(?!=)"
)
_PERCENT_FORMULA = re.compile(
    r"^(?:stop_dollars|tp_dollars|trail_step_amt|trail_min_dollars)\s*=\s*strategy\.initial_capital\b"
)
_DOLLAR_STOP_INPUT = re.compile(r"\bstop_dollars\s*=\s*input\.(?:int|float)\s*\(")
_OPEN_LOSS = re.compile(r"strategy\.openprofit\s*(?:<=|<)\s*-\s*stop_dollars")
_EXIT_PRICE = re.compile(r"^(?:long_stop|long_limit|short_stop|short_limit)\s*=")
_PV_INPUT = re.compile(r"(pv\s*=\s*input\.float\(\s*)[\d.]+")
# The minval on the dollar stop and take profit. Above $50 it would push a micro search back up.
_EXIT_MINVAL = re.compile(r"^(\s*(?:stop_dollars|tp_dollars)\s*=\s*input\.(?:int|float)\s*\([^\n]*?\bminval\s*=\s*)(\d+(?:\.\d+)?)", re.MULTILINE)
_ATR_CONVERTED = "// ===== DOLLAR STOP: the desk converted the ATR exit to this stop ====="


def atr_exit(source: str) -> str:
    """What sets this script's exit with ATR, or blank.

    Only ATR that feeds a strategy.exit stop, take profit, or trail counts. A signal that reads ATR,
    such as a SuperTrend band or a Keltner channel, is not an ATR exit. A script is never refused
    for it: convert_atr_exit swaps the distance for the dollar stop before every backtest.
    """
    found = atr_exits.sites(source or "")
    if not found:
        return ""
    where = "; ".join(atr_exits.shown(site) for site in found[:3])
    return (
        f"The exit is set with ATR ({where}). "
        "The desk converts it to a dollar stop that always holds before the backtest. Only the distance changes."
    )


def convert_atr_exit(source: str, point_value: float | None = None, *, root: str | None = None) -> tuple[str, str]:
    """The script with its ATR exit distance replaced by the desk's dollar stop, and a note on what changed.

    stop_dist = atr * stop_mult becomes stop_dollars / pv, an ATR take profit becomes tp_dollars / pv,
    and a target that is a ratio of the stop (sl_dist * tp_sl_ratio) stays. The script's own exit
    stays as written: its break-even, its trail, and exits it sends again. pv, stop_dollars, and, when
    a target uses it, tp_dollars are declared above their first use, with the desk's opening values
    for this contract ($2,000 and $2,500 on a full-size chart, or $50 and $100 on a micro chart), and the open-loss backstop closes
    the trade at the stop. Multiplier inputs, the ATR length, and ta.atr go only when nothing else
    reads them. A script with no ATR exit comes back unchanged with a blank note, so running it twice
    changes nothing.
    """
    text = source or ""
    if "strategy.exit" not in text or not atr_exits.mentions_atr(text):
        return text, ""
    from futuresfund.research_rules import opening_target, stop_ladder

    point = float(point_value) if point_value else 50.0
    return _convert_atr_cached(text, point, int(stop_ladder(root)[0]), int(opening_target(root)))


@lru_cache(maxsize=64)
def _convert_atr_cached(text: str, point: float, stop_default: int, target_default: int) -> tuple[str, str]:
    body, done, gone = atr_exits.convert_sites(text)
    if not done:
        return text, ""
    body, removed, fixed = atr_exits.drop_dead(body, gone)
    targets = any(site["role"] == "target" for site in done)
    body = _declare_dollar_exit(body, point, stop_default, target_default, targets or not _own_stop_exit(body))
    if text.endswith("\n") and not body.endswith("\n"):
        body += "\n"
    return body, _conversion_note(body, removed, fixed, targets)


def _own_stop_exit(text: str) -> bool:
    """A strategy.exit stop is one price the script works out itself, such as stop=current_stop."""
    for match in re.finditer(r"strategy\.exit\s*\(([^\n]*)", text or ""):
        found = _EXIT_STOP_ARG.search(match.group(1))
        if found and found.group(1) not in _DESK_STOPS:
            return True
    return False


def _declared_at(lines: list[str], name: str) -> tuple[int, bool] | None:
    """The line that first declares name, and whether it sits at the left margin."""
    pattern = re.compile(rf"^([ \t]*)(?:(?:var|varip)[ \t]+)?(?:(?:const|simple|series|int|float)[ \t]+)*{name}[ \t]*=(?!=)")
    for index, line in enumerate(lines):
        found = pattern.match(line)
        if found:
            return index, not found.group(1)
    return None


def _first_read(lines: list[str], name: str) -> int | None:
    pattern = re.compile(rf"(?<![\w.]){name}\b(?![ \t]*=(?!=))(?![ \t]*:=)")
    for index, line in enumerate(lines):
        if pattern.search(atr_exits.plain_code(line)):
            return index
    return None


def _declare_dollar_exit(text: str, point: float, stop_default: int, target_default: int, needs_target: bool) -> str:
    """pv, stop_dollars, tp_dollars, and the open-loss backstop, above the first line that reads them."""
    from futuresfund.risk_style import stop_cap

    STOP_CAP = stop_cap()
    lines = text.split("\n")
    block: list[str] = []
    wanted = [
        ("pv", f'pv = input.float({_point_literal(point)}, "Point Value ($)")'),
        ("stop_dollars", f'stop_dollars = input.int({stop_default}, "Stop ($)", minval=10, maxval={int(STOP_CAP)}, step=10)'),
    ]
    if needs_target:
        wanted.append(("tp_dollars", f'tp_dollars = input.int({target_default}, "Take Profit ($)", minval=10, step=10)'))
    stop_in_block = False
    moved: set[int] = set()
    for name, line in wanted:
        found = _declared_at(lines, name)
        if found is None:
            block.append(line)
            stop_in_block = stop_in_block or name == "stop_dollars"
            continue
        index, top = found
        use = _first_read(lines, name)
        single = atr_exits.depth_change(lines[index]) == 0
        if top and single and use is not None and use < index:
            # Declared below the line that reads it: Pine would stop on an undeclared name, so it moves up.
            block.append(lines[index].strip())
            moved.add(index)
            stop_in_block = stop_in_block or name == "stop_dollars"
    body = "\n".join(line for index, line in enumerate(lines) if index not in moved)
    if _OPEN_LOSS.search(body) is None:
        if stop_in_block:
            block.extend(_OPEN_LOSS_BLOCK.splitlines())
        else:
            rows = atr_exits.Script(body).assigns.get("stop_dollars") or []
            top = next((row for row in rows if not row["lead"][:1].isspace()), None)
            if top is not None:
                kept = body.split("\n")
                kept[top["end"] + 1:top["end"] + 1] = _OPEN_LOSS_BLOCK.splitlines()
                body = "\n".join(kept)
    if not block:
        return body
    return _insert_after_strategy(body, "\n".join([_ATR_CONVERTED, *block]))


def _declared_number(text: str, name: str) -> float | None:
    found = re.search(rf"(?m)^[ \t]*(?:(?:int|float)[ \t]+)?{name}[ \t]*=[ \t]*input(?:\.(?:int|float))?[ \t]*\([ \t]*(-?\d+(?:\.\d+)?)", text or "")
    return float(found.group(1)) if found else None


def _name_list(names: list[str]) -> str:
    shown = list(dict.fromkeys(names))
    if len(shown) == 1:
        return shown[0]
    if len(shown) == 2:
        return f"{shown[0]} and {shown[1]}"
    return ", ".join(shown[:-1]) + f", and {shown[-1]}"


def _conversion_note(body: str, removed: list[str], fixed: list[str], targets: bool) -> str:
    stop = _declared_number(body, "stop_dollars")
    target = _declared_number(body, "tp_dollars") if targets else None
    first = "Converted the ATR exit to " + (f"a ${stop:,.0f} stop" if stop is not None else "the script's own dollar stop") + " that always holds"
    if targets:
        first += f", and the ATR take profit to ${target:,.0f}" if target is not None else ", and the ATR take profit to tp_dollars"
    sentences = [first + ".", "A fill past the stop on a gap or thin volume is accepted."]
    if _own_stop_exit(body):
        sentences.append("The script keeps its own exit. Only the distance changed.")
    if removed:
        sentences.append(f"Removed {_name_list(removed)}, which nothing reads now.")
    if fixed:
        sentences.append(
            f"{_name_list(fixed)} {'is' if len(fixed) == 1 else 'are'} no longer an input, "
            f"so the search does not move {'it' if len(fixed) == 1 else 'them'} as a dollar stop."
        )
    return " ".join(sentences)


# The stop holds at the entry price for the whole trade. The take profit stays on the last close on purpose:
# a script that resends its exit every bar moves the target ahead of price, and that lets a winner run.
_EXIT_PRICE_LINES = (
    ("long_stop", "long_stop = strategy.position_size > 0 ? strategy.position_avg_price - stop_dollars / pv : close - stop_dollars / pv"),
    ("long_limit", "long_limit = close + tp_dollars / pv"),
    ("short_stop", "short_stop = strategy.position_size < 0 ? strategy.position_avg_price + stop_dollars / pv : close + stop_dollars / pv"),
    ("short_limit", "short_limit = close - tp_dollars / pv"),
)
_OPEN_LOSS_BLOCK = "\n".join([
    "if strategy.position_size != 0 and not na(stop_dollars)",
    "    if strategy.openprofit <= -stop_dollars",
    '        strategy.close_all(comment="Open P&L > SL Risk")',
])


def _missing_exit_prices(source: str) -> str:
    """The four exit prices, when this script does not already name them."""
    text = source or ""
    return "\n".join(formula for name, formula in _EXIT_PRICE_LINES if not re.search(rf"(?m)^\s*{name}\s*=", text))


def _insert_after_risk_inputs(source: str, block: str) -> str:
    """Place an exit line after pv and the dollar inputs, so Pine has already named them."""
    lines = (source or "").splitlines()
    pattern = re.compile(r"^\s*(?:pv|stop_dollars|tp_dollars|long_stop|long_limit|short_stop|short_limit)\s*=")
    last = -1
    for index, line in enumerate(lines):
        if pattern.match(line):
            last = index
    if last < 0:
        return _insert_after_strategy(source, block)
    lines[last + 1:last + 1] = block.splitlines()
    body = "\n".join(lines)
    if (source or "").endswith("\n"):
        body += "\n"
    return body


def _ensure_exit_prices(source: str) -> str:
    """Every script names the four dollar prices. An existing stop_dollars input stays."""
    lines = (source or "").splitlines()
    missing = []
    for name, formula in _EXIT_PRICE_LINES:
        pattern = re.compile(rf"^(\s*){name}\s*=")
        found = False
        for index, line in enumerate(lines):
            match = pattern.match(line)
            if match is None:
                continue
            found = True
            replacement = f"{match.group(1)}{formula}"
            if lines[index] != replacement:
                lines[index] = replacement
            break
        if not found:
            missing.append(formula)
    body = "\n".join(lines)
    if (source or "").endswith("\n"):
        body += "\n"
    if missing:
        body = _insert_after_risk_inputs(body, "\n".join(missing))
    return body


def _ensure_open_loss(source: str) -> str:
    """The open loss closes the trade once. A second copy is not added."""
    if _OPEN_LOSS.search(source or ""):
        return source
    return _insert_after_risk_inputs(source, _OPEN_LOSS_BLOCK)


def _exit_side(call: str) -> str:
    named = re.search(r'from_entry\s*=\s*"([^"]*)"', call)
    quotes = re.findall(r'"([^"]*)"', call)
    label = named.group(1) if named else (quotes[1] if len(quotes) > 1 else "")
    if re.search(r"short", label, re.IGNORECASE):
        return "short"
    if re.search(r"long", label, re.IGNORECASE):
        return "long"
    if re.search(r"strategy\.short|\bshort\b", call, re.IGNORECASE):
        return "short"
    return "long"


def _split_exit_args(args: str) -> list[str]:
    parts = []
    buf = []
    depth = 0
    quote = ""
    for char in args:
        if quote:
            buf.append(char)
            if char == quote:
                quote = ""
            continue
        if char in ('"', "'"):
            quote = char
            buf.append(char)
            continue
        if char == "(":
            depth += 1
        elif char == ")" and depth:
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
            continue
        buf.append(char)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _rewrite_one_exit(call: str) -> str:
    open_paren = call.find("(")
    side = _exit_side(call)
    stop_name = "short_stop" if side == "short" else "long_stop"
    limit_name = "short_limit" if side == "short" else "long_limit"
    rebuilt = []
    saw_stop = False
    saw_limit = False
    for part in _split_exit_args(call[open_paren + 1:-1]):
        kind = re.match(r"^(stop|limit|loss|profit)\s*=", part)
        if kind is None:
            rebuilt.append(part)
            continue
        if kind.group(1) in ("stop", "loss") and not saw_stop:
            rebuilt.append(f"stop={stop_name}")
            saw_stop = True
        elif kind.group(1) in ("limit", "profit") and not saw_limit:
            rebuilt.append(f"limit={limit_name}")
            saw_limit = True
    if not saw_stop:
        rebuilt.append(f"stop={stop_name}")
    if not saw_limit:
        rebuilt.append(f"limit={limit_name}")
    return call[: open_paren + 1] + ", ".join(rebuilt) + ")"


def _wire_exit_calls(source: str) -> str:
    """Point every strategy.exit stop and limit at the dollar prices."""
    text = source or ""
    out = []
    cursor = 0
    token = "strategy.exit"
    while True:
        start = text.find(token, cursor)
        if start < 0:
            out.append(text[cursor:])
            break
        line_start = text.rfind("\n", 0, start) + 1
        if text[line_start:start].strip().startswith("//"):
            out.append(text[cursor:start + len(token)])
            cursor = start + len(token)
            continue
        paren = text.find("(", start)
        if paren < 0:
            out.append(text[cursor:])
            break
        depth = 0
        end = None
        for index in range(paren, len(text)):
            if text[index] == "(":
                depth += 1
            elif text[index] == ")":
                depth -= 1
                if depth == 0:
                    end = index
                    break
        if end is None:
            out.append(text[cursor:])
            break
        out.append(text[cursor:start])
        out.append(_rewrite_one_exit(text[start:end + 1]))
        cursor = end + 1
    return "".join(out)


def _exit_prices_below_inputs(source: str) -> str:
    """The four dollar prices read pv and the dollar inputs, so they stay below those lines.

    Written above them, TradingView and PineTS both stop on an undeclared stop_dollars.
    """
    lines = (source or "").splitlines()
    inputs = [i for i, line in enumerate(lines) if re.match(r"(?:[\w.]+\s+)*(?:pv|stop_dollars|tp_dollars)\s*=(?!=)", line)]
    prices = [i for i, line in enumerate(lines) if _EXIT_PRICE.match(line)]
    if not inputs or not prices or min(prices) > max(inputs):
        return source
    last = max(inputs)
    moved = [lines[i] for i in prices]
    kept = [line for i, line in enumerate(lines[: last + 1]) if i not in prices]
    after = [line for i, line in enumerate(lines[last + 1 :], start=last + 1) if i not in prices]
    body = "\n".join([*kept, *moved, *after])
    return body + "\n" if (source or "").endswith("\n") else body


def _exit_on_entry_bar(source: str) -> str:
    """Send the exit on the bar that enters, so the first bar of a trade is not left without its stop.

    It uses the same exit id the script already sends later, so that call replaces this one. An exit
    only inside the trailing block is left alone: with the trail off it never runs, and sending it here
    would set a take profit the script does not have.
    """
    text = source or ""
    lines = text.splitlines()
    exits: dict[str, str] = {}
    for index, line in enumerate(lines):
        found = re.search(r'strategy\.exit\(\s*"([^"]+)"\s*,\s*(?:from_entry\s*=\s*)?"([^"]+)"', line)
        if found is None:
            continue
        indent = len(line) - len(line.lstrip())
        trail_only = False
        for above in reversed(lines[:index]):
            if not above.strip():
                continue
            depth = len(above) - len(above.lstrip())
            if depth < indent:
                indent = depth
                trail_only = trail_only or "use_trail" in above
            if indent == 0:
                break
        if not trail_only:
            exits.setdefault(found.group(2), found.group(1))
    out: list[str] = []
    for index, line in enumerate(lines):
        out.append(line)
        entry = re.match(r'^(\s*)strategy\.entry\(\s*"([^"]+)"[^\n]*\)\s*$', line)
        if entry is None or entry.group(2) not in exits:
            continue
        ahead = next((item for item in lines[index + 1:] if item.strip() and not item.strip().startswith("//")), "")
        if ahead.strip().startswith("strategy.exit") and f'"{entry.group(2)}"' in ahead:
            continue
        out.append(f'{entry.group(1)}strategy.exit("{exits[entry.group(2)]}", "{entry.group(2)}", stop=na, limit=na)')
    body = "\n".join(out)
    return body + "\n" if text.endswith("\n") else body


def _apply_shared_exit(source: str) -> str:
    """The dollar prices, the open-loss close, and strategy.exit all use the same exit."""
    return _wire_exit_calls(_exit_on_entry_bar(_ensure_open_loss(_exit_prices_below_inputs(_ensure_exit_prices(source)))))


def open_exit_floor(source: str) -> str:
    """Lower the minval on stop_dollars and tp_dollars to $10, so a micro contract can start at its $10 stop."""
    from futuresfund.research_rules import SCRIPT_MINVAL

    def lower(match: re.Match) -> str:
        if float(match.group(2)) <= SCRIPT_MINVAL:
            return match.group(0)
        return f"{match.group(1)}{SCRIPT_MINVAL}"

    return _EXIT_MINVAL.sub(lower, source or "")


def _similar_risk(source: str) -> bool:
    """The script already stops out on whole dollars when the open loss reaches stop_dollars."""
    text = source or ""
    return _DOLLAR_STOP_INPUT.search(text) is not None and _OPEN_LOSS.search(text) is not None


def _open_loss_line(stripped: str) -> bool:
    if stripped in _RISK_LINES:
        return True
    if "strategy.openprofit" in stripped and "stop_dollars" in stripped:
        return True
    return 'comment="Open P&L > SL Risk"' in stripped or "comment='Open P&L > SL Risk'" in stripped


def _set_point(source: str, point: float) -> str:
    """Write this contract's point value into the pv input that is already there."""
    shown = _point_literal(point)
    if _PV_INPUT.search(source):
        return _PV_INPUT.sub(rf"\g<1>{shown}", source, count=1)
    return _insert_after_strategy(source, f'pv = input.float({shown}, "Point Value ($)")')


def _without_percent_risk(source: str) -> str:
    """Drop account-percent stops. A whole-dollar stop that is already in the script stays."""
    kept = []
    for line in source.splitlines():
        stripped = line.strip()
        if _PERCENT_ASSIGN.match(stripped) or _PERCENT_FORMULA.match(stripped):
            continue
        if stripped in {"if stop_cash > 0", "stop_dollars := stop_cash", "if tp_cash > 0", "tp_dollars := tp_cash"}:
            continue
        kept.append(line)
    body = "\n".join(kept)
    if source.endswith("\n"):
        body += "\n"
    return body


# A stop that is one named price the script works out, such as stop=current_stop. stop=close - stop_dollars / pv is not one.
_EXIT_STOP_ARG = re.compile(r"\bstop\s*=\s*([A-Za-z_][\w.]*)\s*(?:,|\)|$)")
_DESK_STOPS = {"long_stop", "short_stop", "na"}


def own_exit(source: str) -> bool:
    """The script runs its own exit on its stop_dollars input: a break-even, a reduced-risk window, or a reversal stop.

    stop_dollars is an input the script reads, and a strategy.exit stop is a price the script works out
    itself, not the desk's long_stop or short_stop. That exit is the one the script was proven with, so
    it is kept as written.
    """
    text = source or ""
    if _DOLLAR_STOP_INPUT.search(text) is None:
        return False
    used = any(
        "stop_dollars" in line and not _DOLLAR_STOP_INPUT.search(line) and not line.strip().startswith("//")
        and not _OPEN_LOSS.search(line)
        for line in text.splitlines()
    )
    if not used:
        return False
    for match in re.finditer(r"strategy\.exit\s*\(([^\n]*)", text):
        found = _EXIT_STOP_ARG.search(match.group(1))
        if found and found.group(1) not in _DESK_STOPS:
            return True
    return False


def _keep_own_exit(text: str, point: float | None) -> str:
    """The script's own exit stays. Only the point value, the account size, and the open-loss backstop are written."""
    body = _CAPITAL.sub("initial_capital=50000", text, count=1)
    if point is not None:
        body = _set_point(body, point)
    body = open_exit_floor(body)
    if _OPEN_LOSS.search(body):
        return body
    lines = body.splitlines()
    at = next((index for index, line in enumerate(lines) if _DOLLAR_STOP_INPUT.search(line) and not line[:1].isspace()), None)
    if at is None:
        return _ensure_open_loss(body)
    lines[at + 1:at + 1] = _OPEN_LOSS_BLOCK.splitlines()
    out = "\n".join(lines)
    return out + "\n" if body.endswith("\n") else out


def ensure_risk_management(source: str, point: float | None = None) -> str:
    """Put the shared dollar exit on every script that does not run its own.

    point is the contract dollars per point. A script that already has a dollar
    stop keeps that stop and take profit. A script whose strategy.exit uses its
    own stop price (a break-even, a reduced-risk window) keeps that exit as
    written, with only the open-loss backstop added. Otherwise percent inputs are
    removed and every strategy.exit stop and limit uses the dollar prices.
    """
    text = source or ""
    if "strategy(" not in text:
        return text
    if own_exit(text):
        return _keep_own_exit(text, point)
    if _similar_risk(text):
        body = _without_percent_risk(text)
        body = _CAPITAL.sub("initial_capital=50000", body, count=1)
        if point is not None:
            body = _set_point(body, point)
        return _apply_shared_exit(open_exit_floor(body))
    kept = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped in {"// ===== RISK Management=====", "// ===== RISK ====="}:
            continue
        if "Point Value for" in line or "Defaulting to NQ" in line:
            continue
        if _RISK_ASSIGN.match(stripped) or _open_loss_line(stripped) or _EXIT_PRICE.match(stripped):
            continue
        kept.append(line)
    body = "\n".join(kept)
    if text.endswith("\n"):
        body += "\n"
    body = _CAPITAL.sub("initial_capital=50000", body, count=1)
    block = risk_block() if point is None else risk_block(point)
    return _apply_shared_exit(_insert_after_strategy(body, block))


# The desk's trading costs (owner, 2026-11-09): $5.50 a contract a side and one tick of slippage,
# as the desk's own scripts declare them. A script that declares no costs is charged these, so its
# backtest compares like for like with the rest.
STANDARD_COMMISSION = 5.5
STANDARD_SLIPPAGE = 1
_COMMISSION_VALUE = re.compile(r"\bcommission_value\s*=")
_COMMISSION_NUMBER = re.compile(r"\bcommission_value\s*=\s*([0-9]*\.?[0-9]+)")
_COMMISSION_TYPE = re.compile(r"\bcommission_type\s*=\s*([\w.]+)")
_SLIPPAGE = re.compile(r"\bslippage\s*=")


def _strategy_call(source: str) -> tuple[int, int] | None:
    """Where the strategy() declaration's arguments start and end, skipping commented lines."""
    for found in re.finditer(r"(?<![\w.])strategy\s*\(", source):
        line_start = source.rfind("\n", 0, found.start()) + 1
        if source[line_start:found.start()].lstrip().startswith("//"):
            continue
        open_at = source.index("(", found.start())
        depth = 0
        for index in range(open_at, len(source)):
            char = source[index]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    return open_at + 1, index
        return None
    return None


def stock_costs(root: str) -> tuple[str, float] | None:
    """What a share pays a side: the commission type and its value, or None for a futures root.

    A share pays no contract commission. What it does pay is the SEC's Section 31 fee on the sell leg, a rate on
    the dollars sold, so the cost follows the price and is charged as a percentage rather than as cash a contract
    (contracts.SHARE_FEE_PERCENT, half the rate on each leg so a round trip pays it once). A broker that charges
    dollars a share instead is set in contracts.SHARE_FEE, and then that is charged as cash a share.
    """
    from futuresfund.contracts import SHARE_FEE, SHARE_FEE_PERCENT, is_stock

    if not is_stock(root):
        return None
    if SHARE_FEE > 0:
        return ("strategy.commission.cash_per_contract", float(SHARE_FEE))
    return ("strategy.commission.percent", float(SHARE_FEE_PERCENT))


def ensure_costs(source: str, root: str = "") -> str:
    """The script with the desk's commission and slippage when its strategy() declares none.

    Costs the script sets stay as written. Only the declaration changes: entries and exits do not.
    A share pays a share's costs, not a contract's (stock_costs): a cent of slippage from its tick size
    rather than a futures quarter, and the sell-leg fee as a percentage of what it sold for.
    """
    text = source or ""
    span = _strategy_call(text)
    if span is None:
        return text
    start, end = span
    call = text[start:end]
    shares = stock_costs(root)
    kind_wanted = shares[0] if shares else "strategy.commission.cash_per_contract"
    value_wanted = shares[1] if shares else STANDARD_COMMISSION
    additions = []
    if shares:
        # A commission in dollars a contract is not a wrong figure on a share, it is the wrong kind of figure:
        # a script written for NQ charges $5.50 a contract, which on one QQQ share is more than the trade. Both
        # the kind and the figure are replaced. A script that already charges a percentage keeps what it wrote.
        kind = _COMMISSION_TYPE.search(call)
        if kind is not None and kind.group(1) == "strategy.commission.cash_per_contract":
            call = call[: kind.start(1)] + kind_wanted + call[kind.end(1):]
            number = _COMMISSION_NUMBER.search(call)
            if number is not None:
                call = call[: number.start(1)] + f"{value_wanted:.5f}" + call[number.end(1):]
    if not _COMMISSION_VALUE.search(call):
        kind = _COMMISSION_TYPE.search(call)
        if kind is None:
            additions.append(f"commission_type={kind_wanted}")
        elif kind.group(1) != kind_wanted:
            call = call[: kind.start(1)] + kind_wanted + call[kind.end(1):]
        additions.append(f"commission_value={value_wanted:.5f}" if shares else f"commission_value={value_wanted:.2f}")
    if not _SLIPPAGE.search(call):
        additions.append(f"slippage={STANDARD_SLIPPAGE}")
    if not additions and call == text[start:end]:
        return text
    body = call.rstrip()
    joined = ", ".join(additions)
    if additions:
        body = f"{body}, {joined}" if body.strip() else joined
    return text[:start] + body + call[len(call.rstrip()):] + text[end:]


def prepare_backtest(source: str, root: str) -> str:
    """The script the engine runs: standard session, an ATR exit converted to the dollar stop, and this contract's point value.

    Every path goes through here: the chart study's copy, script_as_run on every attempt, the
    engine_problem dry run, and engine 4's drafts. A script that declares no commission or
    slippage pays the desk's standard costs.
    """
    from futuresfund.risk_style import point_value

    try:
        point = point_value(root)
    except ValueError:
        point = 50.0
    # Every script the desk runs is Pine version 5 (owner, 2026-12-14: "for the scripts that have version=6 replace
    # with version=5"). A version 6 script is converted so that it divides as it did; one that cannot be is left.
    from futuresfund.pine_version5 import as_version_5

    converted, _note = convert_atr_exit(ensure_session(ensure_costs(as_version_5(source), root)), point, root=root)
    prepared = ensure_risk_management(converted, point)
    fixed, _notes = repair_for_pine(prepared)
    # The dollar stops' maxval is fitted to the cap (strategy.fit_stop_maxval: lowered to it, or raised from the desk's old
    # $700), so no run copy carries a stop above $1,000 on one full-size contract ($100 on a micro).
    from futuresfund.strategy import fit_stop_maxval

    fixed = fit_stop_maxval(fixed, root)
    # The contract count is an input. On a full-size chart counted on its micro it stays at what the script
    # wrote (contract_size.contract_limit): the size is solved in micros, not searched.
    from futuresfund.contract_size import promote_contracts

    sized = promote_contracts(fixed, root)
    # No desk entry filters (owner, 2026-11-12): scripts did better without them, and a copy that has them loses them.
    from futuresfund.entry_filters import remove_entry_filters

    return add_daily_close(no_every_tick(remove_entry_filters(sized)))


# Signals on the bar close only (owner, 2026-11-19). calc_on_every_tick=true re-runs a script on every live tick
# and rolls its var state back before each one, so a cooldown or a confirmation count set inside the bar is
# forgotten on the next tick: a GC 15 min script flipped long/short over and over inside one bar until
# TradingView stopped it for too many alerts, and a trade was lost. Backtests never see ticks, so this only
# makes live trading match the backtest. Stops and targets are real orders and still fill inside the bar.
_EVERY_TICK = re.compile(r"(?i)\bcalc_on_every_tick\s*=\s*true\b")


def no_every_tick(source: str) -> str:
    """The script with calc_on_every_tick set to false."""
    return _EVERY_TICK.sub("calc_on_every_tick=false", source or "")


# The futures day ends at 17:00 New York and the market opens again at 18:00. The desk is flat from 16:00
# (owner, 2026-11-12), whatever session the script sets for itself: a session of its own that runs past
# 16:00 could open a trade at 16:30 and hold it through the close. Written last, so it overrides any
# entry the script placed on the same bar.
DAILY_CLOSE_MARKER = "// ===== DESK DAILY CLOSE: flat from 16:00 to 18:00 New York ====="
DAILY_CLOSE = "\n".join([
    DAILY_CLOSE_MARKER,
    'desk_close_t = hour(time_close, "America/New_York") * 100 + minute(time_close, "America/New_York")',
    "desk_closed = desk_close_t >= 1600 and desk_close_t < 1800",
    "if desk_closed",
    "    strategy.cancel_all()",
    "    if strategy.position_size != 0",
    '        strategy.close_all(comment="Desk close 16:00", immediately=true)',
])


# A window script (creation_template, 2026-12-18) names its own close as the input flat_at, 16:00 to 16:55 HHMM: the
# desk flattens it from that time to 18:00 instead of the fixed 16:00 (the owner's 18 December decision), so a
# Flat by later than 16:00 can be measured. Every other script keeps the 16:00 close above.
WINDOW_CLOSE_MARKER = "// ===== DESK DAILY CLOSE: flat from the script's Flat by time (flat_at) to 18:00 New York ====="
WINDOW_CLOSE = "\n".join([
    WINDOW_CLOSE_MARKER,
    'desk_close_t = hour(time_close, "America/New_York") * 100 + minute(time_close, "America/New_York")',
    "desk_closed = desk_close_t >= flat_at and desk_close_t < 1800",
    "if desk_closed",
    "    strategy.cancel_all()",
    "    if strategy.position_size != 0",
    '        strategy.close_all(comment="Desk close (Flat by)", immediately=true)',
])
_DESK_CLOSE_PREFIX = "// ===== DESK DAILY CLOSE:"
_FLAT_AT_INPUT = re.compile(r"(?m)^[ \t]*flat_at[ \t]*=[ \t]*input(?:\.int)?[ \t]*\(")


def has_flat_at(source: str) -> bool:
    """Whether a script declares the window template's Flat by input, flat_at."""
    return _FLAT_AT_INPUT.search(source or "") is not None


def add_daily_close(source: str) -> str:
    """Append the desk's daily close to a strategy script once: from flat_at for a script that declares it, else from
    16:00. A script with no orders is left as it is."""
    text = source or ""
    if _DESK_CLOSE_PREFIX in text or ("strategy.entry" not in text and "strategy.order" not in text):
        return text
    block = WINDOW_CLOSE if has_flat_at(text) else DAILY_CLOSE
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.rstrip() + newline + block.replace("\n", newline) + newline


# The desk's own trade limits, written only into a script that went over the trade cap.
TRADE_LIMITS_MARKER = "// ===== DESK TRADE LIMITS ====="
TRADE_LIMIT_INPUTS = ("desk_daily_loss", "desk_daily_profit", "desk_max_trades_day", "desk_cooldown_bars")
_OWN_COOLDOWN = re.compile(r"(?im)^[ \t]*(?:[\w.]+[ \t]+)*(?!desk_)(\w*cool_?down\w*)[ \t]*=[ \t]*input(?:\.int|\.float)?[ \t]*\(")
_DESK_LOCK_GUARD = "if not desk_locked"


def own_cooldown(source: str) -> str:
    """The name of the script's own cooldown input, or ""."""
    found = _OWN_COOLDOWN.search(source or "")
    return found.group(1) if found else ""


def trade_limits_block(cooldown: bool = True) -> str:
    """The desk trade limits: a daily loss limit, a daily profit limit, most trades a day, and a cooldown.

    0 turns each limit off. The day starts at 6 pm New York, like a futures session (objective._SESSION_SHIFT).
    The day's result is the change in strategy.netprofit + strategy.openprofit since the day started, so no
    loop reads the closed trades. A loss or profit limit closes the open trade and stops entries for the rest
    of that day; most trades a day and the cooldown only stop new entries. strategy.risk.* is not used: PineTS
    does not run it the way TradingView does.
    """
    lines = [
        TRADE_LIMITS_MARKER,
        "// The desk added these limits to cut the trade count. 0 turns a limit off. The day starts at 6 pm New York.",
        'desk_daily_loss = input.int(0, "Desk Daily Loss Limit ($)", minval=0, maxval=20000, step=50)',
        'desk_daily_profit = input.int(0, "Desk Daily Profit Limit ($)", minval=0, maxval=50000, step=50)',
        'desk_max_trades_day = input.int(0, "Desk Max Trades a Day", minval=0, maxval=100, step=1)',
    ]
    if cooldown:
        lines.append('desk_cooldown_bars = input.int(0, "Desk Cooldown (bars)", minval=0, maxval=1000, step=1)')
    lines += [
        "desk_shifted = time + 21600000",
        'desk_session_day = year(desk_shifted, "America/New_York") * 10000 + month(desk_shifted, "America/New_York") * 100 + dayofmonth(desk_shifted, "America/New_York")',
        "var int desk_day = 0",
        "var float desk_day_start = 0.0",
        "var int desk_day_entries = 0",
        "var int desk_seen_entries = 0",
        "var int desk_last_entry = -1000000",
        "var bool desk_halted = false",
        "desk_entries_now = strategy.closedtrades + strategy.opentrades",
        "if desk_entries_now > desk_seen_entries",
        "    desk_last_entry := bar_index",
        "    desk_seen_entries := desk_entries_now",
        "if desk_session_day != desk_day",
        "    desk_day := desk_session_day",
        "    desk_day_start := strategy.netprofit + strategy.openprofit",
        "    desk_day_entries := desk_entries_now",
        "    desk_halted := false",
        "desk_day_pnl = strategy.netprofit + strategy.openprofit - desk_day_start",
        "if (desk_daily_loss > 0 and desk_day_pnl <= -desk_daily_loss) or (desk_daily_profit > 0 and desk_day_pnl >= desk_daily_profit)",
        "    desk_halted := true",
        "desk_day_full = desk_max_trades_day > 0 and desk_entries_now - desk_day_entries >= desk_max_trades_day",
        "desk_cooling = desk_cooldown_bars > 0 and bar_index - desk_last_entry < desk_cooldown_bars" if cooldown else "desk_cooling = false",
        "desk_locked = desk_halted or desk_day_full or desk_cooling",
        "if desk_halted and strategy.position_size != 0",
        '    strategy.close_all(comment="Daily Limit")',
        "// ===== END DESK TRADE LIMITS =====",
    ]
    return "\n".join(lines)


def _inside_desk_guard(rows: list[str], row: str) -> bool:
    indent = len(row) - len(row.lstrip(" "))
    for prev in reversed(rows):
        if not prev.strip():
            continue
        prev_indent = len(prev) - len(prev.lstrip(" "))
        if prev_indent >= indent:
            continue
        if prev.strip() == _DESK_LOCK_GUARD:
            return True
        indent = prev_indent
    return False


def _guard_desk_entries(source: str) -> str:
    """Every strategy.entry( waits while a desk limit is hit. A call that spans lines moves with its first line."""
    rows = source.splitlines()
    out: list[str] = []
    depth = 0
    for row in rows:
        if depth > 0:
            out.append("    " + row if row.strip() else row)
            depth += row.count("(") - row.count(")")
            continue
        stripped = row.lstrip(" ")
        if stripped.startswith("strategy.entry(") and not _inside_desk_guard(out, row):
            indent = row[: len(row) - len(stripped)]
            out.append(f"{indent}{_DESK_LOCK_GUARD}")
            out.append(f"{indent}    {stripped}")
            code = stripped.split("//", 1)[0]
            depth = max(0, code.count("(") - code.count(")"))
        else:
            out.append(row)
    return "\n".join(out) + ("\n" if source.endswith("\n") else "")


def has_trade_limits(source: str) -> bool:
    return TRADE_LIMITS_MARKER in (source or "")


def ensure_trade_limits(source: str) -> str:
    """Write the desk trade limits into a script that went over the trade cap. Idempotent.

    The inputs start at 0 (off), so the script runs as before until the trade cut sets them. The desk
    cooldown input is added only when the script has no cooldown input of its own. Every
    strategy.entry( is gated with `not desk_locked`, like _guard_entries does for the session.
    """
    text = source or ""
    if "strategy(" not in text or has_trade_limits(text):
        return text
    block = trade_limits_block(cooldown=not own_cooldown(text))
    # Right after strategy(), so desk_locked exists before any entry reads it.
    guarded = _guard_desk_entries(_insert_after_strategy(text, block))
    return guarded if guarded.endswith("\n") else guarded + "\n"


def widen_maxval(source: str, name: str, value: float) -> str:
    """Raise one input's maxval to at least value, in the copy the engine runs, so a cut can go past it."""
    pattern = re.compile(
        rf"(?m)^([ \t]*(?:[\w.]+[ \t]+)*{re.escape(name)}[ \t]*=[ \t]*input(?:\.int|\.float)?[ \t]*\([^\n]*?\bmaxval[ \t]*=[ \t]*)(\d+(?:\.\d+)?)"
    )
    found = pattern.search(source or "")
    if not found:
        return source
    try:
        current = float(found.group(2))
    except ValueError:
        return source
    if current >= float(value):
        return source
    wider = max(float(value), current * 2)
    number = str(int(wider)) if "." not in found.group(2) and float(wider).is_integer() else f"{wider:g}"
    return source[: found.start(2)] + number + source[found.end(2):]


def _closes_before_1645(source: str) -> bool:
    """The script flats every position when the session ends."""
    text = source or ""
    if "strategy.close_all" not in text:
        return False
    if "sess_end_hr" in text or "session_ended" in text:
        return True
    return "1800-1645" in text or "1800-1600" in text


def has_stop(source: str) -> bool:
    """A protective stop the engine runs: strategy.exit with a stop or loss price."""
    for match in re.finditer(r"strategy\.exit\s*\(([^\n]*)", source or ""):
        arguments = match.group(1)
        if re.search(r"\b(stop|loss)\s*=", arguments):
            return True
    return False


def _second_stop_problems(source: str) -> list[str]:
    """The window template's second stop, w2_stop_dollars, under the rules research_rules.risk_problems holds stop_dollars
    to: the default inside its own minval, at least one tick on the chart it is checked on, and never above the ceiling
    ($1,000 on one full-size contract, $100 on a micro chart). A script without the input has no problem here."""
    from futuresfund.contracts import TICK_SIZE
    from futuresfund.creation_focus import stop_ceiling
    from futuresfund.research_rules import MICRO_SCALE, _chart_root, _float_inputs, _point_value, is_micro

    inputs = _float_inputs(source or "")
    found = inputs.get("w2_stop_dollars")
    if found is None:
        return []
    default, low, _high = found
    problems = []
    if low is not None and default + 1e-9 < float(low):
        problems.append(f"w2_stop_dollars is {default}, below its own minimum of {low}. The default has to sit inside minval and maxval.")
    point = _point_value(inputs)
    if point is not None:
        tick_dollars = point * TICK_SIZE.get(_chart_root.get() or "", 0.25) * (MICRO_SCALE if is_micro() else 1.0)
        if default + 1e-9 < tick_dollars:
            problems.append(
                f"w2_stop_dollars is ${default}, smaller than one tick (${tick_dollars:g} at this point value). Each stop has to be at least one tick."
            )
    ceiling = stop_ceiling()
    if default > ceiling + 1e-9:
        problems.append(f"w2_stop_dollars is ${default:g}, above the ${ceiling:g} ceiling on one contract of this chart.")
    return problems


def pine_problems(source: str) -> list[str]:
    """What is missing before a new script can reach the engine. The engine has to be able to run every line."""
    text = source or ""
    problems = []
    if "//@version" not in text:
        problems.append("The version line is missing.")
    if "strategy(" not in text:
        problems.append("strategy() is missing.")
    if "strategy.entry" not in text and "strategy.order" not in text:
        problems.append("An entry is missing.")
    if "strategy.close" not in text and "strategy.exit" not in text:
        problems.append("An exit is missing.")
    if "strategy.entry" in text and not _closes_before_1645(text):
        problems.append(
            "The trade is not closed at the session end. Close the open trade with strategy.close_all when in_session is false."
        )
    if "strategy.entry" in text and not has_stop(text):
        problems.append("A protective stop is missing. Every entry needs strategy.exit with stop= or loss= so the drawdown is capped.")
    # An ATR exit is not a problem here: prepare_backtest and repair_pine convert it to the dollar stop.
    if re.search(r"\bmaxmax\b", text):
        problems.append("An input uses maxmax. The parameter name is maxval.")
    if re.search(r"\bminmin\b", text):
        problems.append("An input uses minmin. The parameter name is minval.")
    from futuresfund.research_rules import risk_problems

    problems.extend(risk_problems(text))
    problems.extend(_second_stop_problems(text))
    if re.search(r"ta\.valuewhen\(\s*[A-Za-z_]\w*\s*=", text):
        problems.append(
            "ta.valuewhen was given an assignment. The first argument is a condition, such as not na(pivot_high), then the price, then the occurrence."
        )
    from futuresfund.pine_check import tv_problems

    problems.extend(tv_problems(text))
    if not problems:
        from futuresfund.pine_runtime import PineUnsupported, compile_pine

        try:
            compile_pine(text)
        except PineUnsupported as exc:
            problems.append(f"The engine cannot run it: {exc}")
    return problems


DRY_RUN_BARS = 600


def runtime_problems(source: str, bars: list[dict], timeframe: str = CREATION_CHART) -> list[str]:
    """Run the script once on the last few hundred real bars, on engine 4, so a line that fails while running is caught before the attempts.

    Compiling catches an unsupported function. It does not catch a session input compared with a number, or a stop
    built from a value that is not a price. Those stop the engine on the first bar with no result at all.
    """
    if not source or len(bars or []) < 50:
        return []
    compared = _string_compared(source)
    if compared:
        # TradingView refuses this line. PineTS reads it as false on every bar, so the dry run alone shows no error.
        return [
            f"A dry run cannot start it: {compared} is a string and is compared with <, >, <=, or >=. "
            "Pine compares a string only with == or !=. A session is in_session = not na(time(timeframe.period, session))."
        ]
    from futuresfund.backtrader_engine import run_script

    try:
        measured = run_script(source, list(bars[-DRY_RUN_BARS:]), timeframe, None, threading.Event(), "ES", "script check", CREATION_ENGINE) or {}
    except Exception as exc:  # the checker reports, it does not crash the round
        return [f"The engine stopped it on a dry run: {exc}"]
    if measured.get("fatal") or measured.get("error"):
        return [f"The engine stopped it on a dry run of {len(bars[-DRY_RUN_BARS:])} bars: {measured.get('error') or 'no result'}"]
    return []


_STRING_NAME = re.compile(r"(?m)^\s*(?:(?:var|varip|simple|const|string)\s+)*(\w+)\s*=\s*(?:input\.(?:session|string)\s*\(|\")")


def _string_compared(source: str) -> str:
    """The first string variable, such as an input.session, that the script orders with <, >, <=, or >=."""
    text = source or ""
    for name in dict.fromkeys(_STRING_NAME.findall(text)):
        if re.search(rf"(?:[<>]=?\s*\b{name}\b(?!\s*\()|\b{name}\b\s*[<>]=?(?!=))", text):
            return name
    return ""


def baseline_ready(rows: list[dict]) -> bool:
    """A first pass is usable when one chart produces a trade list and none fail to compile."""
    if not rows:
        return False
    if any(row.get("fatal") or row.get("error") for row in rows):
        return False
    return any(int(row.get("trades") or 0) >= 1 for row in rows)


def script_name(title: str, folder: Path | None = None) -> str:
    """A new file name that does not replace a script already in the folder, or in any creation folder when none is named."""
    slug = re.sub(r"[^a-z0-9]+", "_", (title or "strategy").lower()).strip("_")[:40] or "strategy"
    folders = [folder] if folder is not None else [DRAFTS, CREATED, UNPROVEN, LEARNING]
    name = f"{_CREATED}{slug}.pine"
    stem = f"{_CREATED}{slug}"
    number = 2
    while any((place / name).exists() for place in folders):
        name = f"{stem}_{number}.pine"
        number += 1
    return name


# The prompt the strategy developer writes from.


def team_wrote(name: str) -> bool:
    """True when this file is one the creation team wrote: a draft, a created script, or an unproven one."""
    filename = Path(str(name or "")).name
    if not filename:
        return False
    if filename.startswith(_CREATED):
        return True
    stem = Path(filename).stem
    return any((folder / f"{_CREATED}{stem}.pine").is_file() or (folder / filename).is_file() for folder in (CREATED, DRAFTS, UNPROVEN))


def new_library_lines() -> tuple[str, list[str]]:
    """Backtested strategies this team has not yet used. Their own created scripts are left out."""
    from futuresfund.library import _load_untested, _rows

    fresh = []
    seen = set()
    for row in list(_rows()) + list(_load_untested()):
        ident = str(row.get("id") or "")
        if not ident or ident in _LIBRARY_SEEN or ident in seen:
            continue
        if team_wrote(str(row.get("file") or "")) or team_wrote(str(row.get("script") or "")):
            continue
        seen.add(ident)
        fresh.append(row)
    if not fresh:
        return "", []
    lines = [
        "New strategies in the library. Each result is shown at its solved size, the micros its orders are placed on. "
        "Learn from these results, then write a different strategy from scratch:"
    ]
    for row in fresh[:6]:
        lines.append(
            f"- {row.get('title')}: {_result_words(row)}, "
            f"trades {row.get('trades')} on {row.get('timeframe')}"
        )
    return "\n".join(lines), [str(row.get("id")) for row in fresh if row.get("id")]


def _root_name(label: str) -> str:
    """The root the writer is allowed to use. The shelf still calls GC gold."""
    return {"Gold": "GC", "GOLD": "GC"}.get(label, label)


def backtested_catalog(limit: int = 5) -> str:
    """Successful backtests for the writers. Scripts this team created are left out."""
    from futuresfund.library import _rows

    lines = [
        "Strategy library. Each script keeps its run with the highest profit / drawdown, shown at its solved size. "
        "A script this creation team wrote is not listed."
    ]
    grouped: dict[str, list[dict]] = {}
    for row in _rows():
        if team_wrote(str(row.get("file") or "")) or team_wrote(str(row.get("script") or "")):
            continue
        grouped.setdefault(str(row.get("contract_label") or ""), []).append(row)
    studied = ("ES", "Gold", "Nasdaq", "Dow")
    for label in studied:
        shelf = grouped.get(label) or []
        shown = _root_name(label)
        if not shelf:
            lines.append(f"{shown}: none yet.")
            continue
        lines.append(f"{shown}:")
        for row in shelf[:limit]:
            lines.append(f"- {row.get('title')}: {row.get('timeframe')}, {_result_words(row)}, trades {row.get('trades')}")
    for label, shelf in grouped.items():
        if label in studied:
            continue
        lines.append(f"{_root_name(label)}:")
        for row in shelf[:limit]:
            lines.append(f"- {row.get('title')}: {row.get('timeframe')}, {_result_words(row)}, trades {row.get('trades')}")
    return "\n".join(lines)


def mark_library(ids: list[str]) -> None:
    """Those library rows have been shown to the writer. Later rows are the next lesson."""
    _LIBRARY_SEEN.update(str(item) for item in ids if item)


def _input_effect_lines() -> list[str]:
    """What the inputs of delta volume breakout scripts did when research moved them."""
    try:
        from futuresfund.input_effects import desk_lines

        found = desk_lines(core_only=True)
    except Exception:
        return []
    if not found:
        return []
    return ["Keep the inputs that move results, and leave out the ones that never changed one. " + " ".join(found)]


def _stop_points(dollars: float, point_value: float) -> str:
    """Whole points when a stop is at least one point; silver, crude and gas move in fractions of one."""
    points = float(dollars) / float(point_value)
    return f"{int(points)}" if points >= 1 else f"{points:.3f}".rstrip("0").rstrip(".")


def _trend_line(target: str | None) -> str:
    """One line for a target that is trending now (owner, 2026-12-03: research the markets that are trending)."""
    if not target:
        return ""
    try:
        from futuresfund.trend_blend import sides_in_use

        side = sides_in_use().get(str(target).upper())
    except Exception:
        return ""
    if side not in ("long", "short"):
        return ""
    way = "down" if side == "short" else "up"
    return (f"{target} is trending {way} now, and the trend blends trade only its {side}s while the trend lasts. "
            f"Write the entries so the {side}s pay in a market moving {way}; the desk side switch sets the side.")


def prompt_for(cards: list[dict], lessons: list[dict] | None = None, *, brief_limit: int = 5200, chart: str | None = None, library_note: str = "", target: str | None = None) -> str:
    """Ask for one new script, written from scratch from successful backtests.

    The creation team learns from strategies that already passed a backtest. It does not
    learn from the scripts it wrote. Engine 4 develops the new script.
    """
    from futuresfund.delta_core import CORE_TEXT, coverage_lines, has_core
    from futuresfund.exemplars import brief
    from futuresfund.golden import creation_brief as golden_creation_brief, results_line
    from futuresfund.contracts import POINT_VALUE
    from futuresfund.indicators import creation_context
    from futuresfund.micro_account import MICRO_OF, settings
    from futuresfund.objective import TRADE_SAVE_MAX, acceptance_line, account_line, drawdown_share_text
    from futuresfund.research_rules import LOOKBACK_RULE, MICRO_ROOTS, STOP_LADDER, dollar_list
    from futuresfund.risk_style import RISK_DEFAULTS, STOP_CAP
    from futuresfund.roster import CHART_DESKS, ENGINE_ROOTS, _and

    # The numbers the developers are told are read here, so a saved change is in the next prompt.
    sizing = settings()
    signal = str(target or "ES").upper()
    micro = MICRO_OF.get(signal, "its micro")
    micros = ", ".join(f"{MICRO_OF[root]} for {root}" for root in ENGINE_ROOTS if root in MICRO_OF)
    roots = ", ".join(ENGINE_ROOTS[:-1]) + f", and {ENGINE_ROOTS[-1]}"
    chart_names = _and([desk["label"] for desk in CHART_DESKS])
    stop_default, target_default, stop_cap = int(RISK_DEFAULTS["stop_dollars"]), int(RISK_DEFAULTS["tp_dollars"]), int(STOP_CAP)

    opening = (
        f"Write one new Pine v5 strategy from scratch for the {chart} chart. "
        "Do not copy a script already on file. Engine 4, the creation engine, develops it. "
        if chart else
        "Write one new Pine v5 strategy from scratch for this futures desk. "
        "Do not copy a script already on file. Engine 4, the creation engine, develops it. "
    )
    lines = [
        opening + "Learn from the successful backtested strategies below. Do not learn from a script this creation team wrote, and do not copy one. "
        "A backtest is filed on the Not tested on the full dataset list when it clears this bar. "
        f"{acceptance_line()} "
        f"This script runs on the full-size {signal} chart, where its signals are written, and its trades are counted on {micro} "
        f"at ${sizing['micro_commission']:g} a side ({micros}). Write it for one contract on the full-size chart. "
        f"The desk then solves the size: the most micros that keep the risk on one trade at or under ${sizing['risk_cap']:,.0f} "
        f"and the drawdown at or under ${sizing['max_fall']:,.0f}, never more than {sizing['max_micros']}. "
        "A script is not better for trading more contracts. Results are ranked by profit / drawdown, highest first. "
        f"A run with more than {TRADE_SAVE_MAX} trades is never filed. The desk then cuts its trades with daily loss and profit limits, "
        "a longer cooldown and most trades a day, so write an entry that trades a few times a day at most. "
        "A created script has to be profitable on the last 7 days, the last 30 days, the last 90 days, and the last 365 days. Write toward that bar. "
        f"Engine 4 develops the new script on the last year of the {target or 'ES'} {chart or '5-minute'} chart. "
        "It waits in draftStrategies and enters createdStrategies only after one run clears that bar. "
        "A script that never clears it is kept in unprovenStrategies and is not tested again.",
        "",
        f"Core, and it is not optional: the script is a delta volume breakout. It keeps {CORE_TEXT}. "
        "Write the volume profile with array.new_float rows and for loops, the way the golden strategy below does. "
        "Change what sits around that core to make it pay on this instrument and chart: the profile lookback and rows, "
        "the delta threshold, the trend filter, the entry confirmation, the cooldown, the session, a skip window, the reversal trade, and the exits. "
        "A script without that core is sent back.",
        "",
        (
            f"Instrument: write this script for {target} on the {chart or '5-minute'} chart. "
            f"{target} has no delta volume breakout result yet that clears the acceptance. "
            f"The desk needs one on each of {roots}, on at least one of the {chart_names} charts. "
            f"{results_line()} Those golden figures are for one full-size contract; one micro makes a tenth of them. "
            f"Aim for a profit / drawdown like that on {target}."
        ) if target else results_line(),
        *[line for line in (_trend_line(target),) if line],
        "Delta volume breakout results that clear the acceptance, by instrument: " + " ".join(coverage_lines()),
        *_input_effect_lines(),
        "",
        golden_creation_brief(),
        "",
        brief(brief_limit),
        "",
        "Strategy library (scripts already filed, by the chart their signals run on):",
        backtested_catalog(5),
        "",
        creation_context(1800),
        "",
    ]
    if library_note:
        lines.append(library_note)
        lines.append("")
    ready = [card for card in measured_cards(cards) if not team_wrote(str(card.get("file") or ""))]
    # The measured changes of delta volume breakout scripts come first, because the new script is one.
    ready.sort(key=lambda card: not _card_has_core(card))
    if ready:
        lines.append(
            "Cards: measured one-variable changes from the studies, the highest profit / drawdown first. "
            "Each result is shown at its solved size. Steadier means the result moved toward the goal on the scale, a higher profit / drawdown."
        )
        for card in ready[:4]:
            best = card.get("best") or {}
            head = f"Card: {card['title']} ({card['file']})"
            if best.get("net_profit") is not None:
                head += f" best {_result_words(best)}, trades {best.get('trades')}"
            lines.append(head)
            for change in card["changes"][:3]:
                lines.append(f"- {change['change']}: {_result_words(change)}, trades {change['trades']}. {change['impact']}")
        lines.append("")

    lines.extend([
        "Guideline 1, and it is not optional: the session is the standard inputs, start 18:00 and end 16:00 New York. "
        "Enter only while in_session. When in_session is false, strategy.close_all(comment=\"Session\"). "
        "Do not write time() with a weekday suffix. 12345 is not seconds and it shuts Friday. "
        "The researcher may change that window from the measured result. Do not move that close to add trades. "
        f"{account_line()} Do not write a script whose drawdown goes past {drawdown_share_text()}.",
        LOOKBACK_RULE,
        "Rules for the script:",
        "1. Line 1 is //@version=5. Line 2 is a comment: // Built from: <the lesson or card the new idea came from>, <the indicators used>. The body is a new strategy, not a copy.",
        "2. strategy(\"<a new title>\", overlay=true, default_qty_type=strategy.fixed, default_qty_value=1, initial_capital=50000).",
        "3. Every value that can be tuned is an input.int or input.float with minval and maxval: lengths, stop, target, cooldown, session. The parameter is maxval. Never write maxmax or minmin. "
        "A stop is at least one tick and its default sits inside minval and maxval. On NQ one point is $20, so one tick is $5. "
        f"The default stop on one full-size contract is at most ${stop_cap:,} on the chart, which is ${stop_cap / 10:,.0f} on one micro. "
        + " ".join(f"On {root} that is at most {_stop_points(stop_cap, POINT_VALUE[root])} points." for root in ENGINE_ROOTS if root not in MICRO_ROOTS) + " "
        + "On the micro charts (" + ", ".join(root for root in ENGINE_ROOTS if root in MICRO_ROOTS) + ") every stop and take profit dollar is a tenth of the full-size one, "
        f"so the stop is at most ${stop_cap / 10:,.0f}: "
        + " ".join(f"on {root} {_stop_points(stop_cap / 10, POINT_VALUE[root])} points." for root in ENGINE_ROOTS if root in MICRO_ROOTS) + " "
        f"The instrument roots are {roots}. "
        + " ".join(f"{root} is ${POINT_VALUE[root]:g} a point." for root in ENGINE_ROOTS) + " Gold is GC. GOLD is not a root. "
        f"The search may move that stop. On the full-size chart it measures stops of {dollar_list(STOP_LADDER)}. "
        "The stop never goes above $1,000 on any chart, crude included; the take profit is 2, 2.5 or 3 times the stop. "
        "The take profit is points times the point value, larger than the stop, and a distance one session can reach before the trade is closed at the session end. "
        "Do not write a stop of a fraction of a cent or a take profit of many hundreds of points on one contract.",
        "4. Every entry has strategy.exit(\"...\", from_entry=\"...\", stop=<price>, limit=<price>). "
        "Fixed prices only: no trail_ arguments, no limit or stop price on strategy.entry, no pyramiding. "
        "After strategy(), write this block and use it for every stop and limit. "
        "Every script uses this exit, including a script that is already being researched. "
        "If the script already has stop_dollars as input.int and closes when strategy.openprofit is at or below minus stop_dollars, do not write this block again. "
        "The stop and the take profit are whole dollars, input.int, not a percent of the account. "
        "// ===== RISK ===== "
        "pv = input.float(50, \"Point Value ($)\"). "
        "On ES the point value is 50. On NQ it is 20. On GC it is 100. On YM it is 5. The engine writes that value into pv before the backtest. "
        "The script always uses the full-size point value. The desk counts the trades on the micro after the run. "
        f"stop_dollars = input.int({stop_default}, \"Stop ($)\", minval=10, maxval={stop_cap}). "
        f"tp_dollars = input.int({target_default}, \"Take Profit ($)\", minval=10). "
        "use_trail = input.bool(false, \"Enable Trailing Stop\"). "
        "trail_step_amt = input.int(500, \"Trail: Tighten every ($)\"). "
        "trail_min_dollars = input.int(1000, \"Trail: Min Profit ($)\"). "
        "Write these prices and use them on strategy.exit: "
        "long_stop = strategy.position_size > 0 ? strategy.position_avg_price - stop_dollars / pv : close - stop_dollars / pv. long_limit = close + tp_dollars / pv. "
        "short_stop = strategy.position_size < 0 ? strategy.position_avg_price + stop_dollars / pv : close + stop_dollars / pv. short_limit = close - tp_dollars / pv. "
        "The stop holds at the entry price for the whole trade, so it never moves away from a losing trade. "
        "The take profit stays on the last close on purpose, so a winner can run. Do not lock it to the entry price. "
        "A created script that shows no profit after 20 attempts is scrapped, and a new script is written. "
        "Do not put a created script in the learning folder until one run clears the acceptance. "
        f"The stop is not larger than ${stop_cap:,} on the full-size chart. The take profit is no larger than an average session moves on the chart. use_trail stays false. "
        "Write the stop and the take profit in dollars. Do not set the exit with atr_len, stop_mult, tp_mult, atr_mult_sl, or atr_mult_tp, and do not write atr * stop_mult as the stop. "
        "An exit like that is converted to the dollar stop before the backtest: the ATR distance becomes stop_dollars / pv and the multiplier is removed, because changing a multiplier does not keep the loss inside the dollar stop. "
        "On every bar, if strategy.position_size is not zero and stop_dollars is not na and strategy.openprofit is at or below minus stop_dollars, strategy.close_all(comment=\"Open P&L > SL Risk\"). "
        f"On the full-size chart every dollar stop starts at ${STOP_LADDER[0]:,.0f}. The search measures stops of {dollar_list(STOP_LADDER)}, "
        "and the take profit on steps up to $10,000. The take profit stays inside how far an average session moves, so the trade finishes in the session. "
        f"On one micro those stops are {dollar_list([rung / 10 for rung in STOP_LADDER])}, plus the commission. "
        "The stop is checked on every price of the bar. A fill past the stop on a gap or thin volume is accepted. "
        f"Do not write a script that takes more than {TRADE_SAVE_MAX} trades a year; the desk would have to cut its trades with daily limits and a longer cooldown. "
        "The script has to show a profit on the last 7 days, the last 30 days, the last 90 days, and the last 365 days.",
        "5. An entry needs at least two agreeing conditions: a trend or structure filter and a trigger, built from the indicator library.",
        "6. Only the built-in indicators listed above, plain if/else, and the array rows and for loops of the volume profile; no request.security, tables, plots, or alerts. "
        "ta.valuewhen takes a condition, then the series, then the occurrence: ta.valuewhen(not na(pivot_high), high, 1). "
        "Never write ta.valuewhen(pivot_high = pivot_high, high, 1). A named argument cannot be followed by a bare argument.",
        "7. The session from guideline 1 is required on every script. A cooldown in bars may be added as well, so the script does not trade every bar. "
        "Write this block and use in_session on every entry. "
        "// ===== SESSION ===== "
        "use_session = input.bool(true, \"Use Session Filter\"). "
        "sess_start_hr = input.int(18, \"Session Start Hour (ET)\"). "
        "sess_start_mn = input.int(0, \"Session Start Minute\"). "
        "sess_end_hr = input.int(16, \"Session End Hour (ET)\"). "
        "sess_end_mn = input.int(0, \"Session End Minute\"). "
        "in_session is true from the start hour and minute until the end hour and minute, New York, including when the end is the next day. "
        "Enter only while in_session. When in_session is false, strategy.close_all(comment=\"Session\"). "
        "Do not write a time() session and do not add a weekday suffix. Friday is included. "
        "The researcher may change that window from the measured result. Do not move that close to add trades. "
        "How to change a finished script is in researchNotes/how_to_research.md. Read that script before changing it. "
        "A cooldown is written with bar_index and a var int that stores the bar of the last entry. "
        "Do not use input.time, input.session, ta.barssince on the session, or compare time with a string.",
        "8. Under 80 lines. Reply with the script only, inside one ```pine block.",
    ])
    return "\n".join(lines).strip()


# Lessons: every created script and how it did.


def creation_lessons(limit: int = 6) -> list[dict]:
    rows = _read_lessons()
    return rows[-limit:] if limit else rows


def _lesson_size(row: dict | None) -> dict:
    """What a lesson keeps beside a result counted on a micro: the solved size and the dollars at that size."""
    from futuresfund.micro_account import size_text, sized, view

    shown = view(row if isinstance(row, dict) else {})
    size = size_text(shown)
    if not size:
        return {}
    at = sized(shown)
    return {"size": size, "sized": {"net_profit": at["net_profit"], "max_drawdown": at["max_drawdown"]}}


def lesson_text(item: dict) -> str:
    chart = f"the {item['timeframe']} {item['instrument']} chart" if item.get("instrument") and item.get("timeframe") else "the 5-minute ES chart"
    sized = item.get("sized") if isinstance(item.get("sized"), dict) else {}
    if item.get("size") and sized.get("net_profit") is not None:
        money = f"profit {sized.get('net_profit')} and drawdown {sized.get('max_drawdown')} at {item['size']}"
    else:
        money = f"profit {item.get('net_profit')}, drawdown {item.get('max_drawdown')}"
    result = (
        f"{money}, trades {item.get('trades')} on {chart}"
        if item.get("net_profit") is not None else "no result"
    )
    verdict = item.get("verdict") or ("met the target" if item.get("accepted") else "did not meet the target")
    text = f"{item.get('title') or item.get('name')}: {result}; {verdict}."
    if item.get("built_from"):
        text += f" Built from: {item['built_from']}."
    if item.get("indicators"):
        text += " Indicators: " + ", ".join(item["indicators"][:5]) + "."
    return text


def record_lesson(entry: dict, path: Path | None = None) -> None:
    target = path or LESSONS_PATH
    with _lessons_lock:
        rows = _read_lessons(target)
        rows.append(entry)
        target.parent.mkdir(parents=True, exist_ok=True)
        # A dict, not a bare list: every reader of researchNotes/*.json expects a dict at the top.
        write_text(target, json.dumps({"kind": "creation_lessons", "lessons": rows[-200:]}, indent=1, default=str))


def _read_lessons(path: Path | None = None) -> list[dict]:
    target = path or LESSONS_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = data.get("lessons") if isinstance(data, dict) else data
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def built_from(source: str) -> str:
    match = re.search(r"//\s*Built from:\s*(.+)", source or "")
    return match.group(1).strip()[:200] if match else ""


# The round: write, check, test, confirm, promote, record.


def finished_chart_studies(learning: Path | None = None, notes: Path | None = None) -> list[str]:
    """Scripts whose 5-minute, 15-minute and 1-hour studies (learn.RESEARCH_CHARTS) are finished on one instrument."""
    from futuresfund.learn import RESEARCH_CHARTS, _chart_finished, research_instruments

    folder = learning or LEARNING
    store = notes or NOTES
    found = []
    if not folder.is_dir():
        return found
    for path in sorted(folder.glob("*.pine")):
        if not path.is_file() or path.name.startswith(_CREATED):
            continue
        record = _note_for(store, path)
        for root in research_instruments():
            if all(_chart_finished(record, root, timeframe) for timeframe in RESEARCH_CHARTS):
                found.append(path.name)
                break
    return found


def finished_on_chart(timeframe: str, learning: Path | None = None, notes: Path | None = None) -> list[str]:
    """Scripts that have finished this one chart on at least one instrument."""
    from futuresfund.learn import _chart_finished, research_instruments

    folder = learning or LEARNING
    store = notes or NOTES
    found = []
    if not folder.is_dir():
        return found
    for path in sorted(folder.glob("*.pine")):
        if not path.is_file() or path.name.startswith(_CREATED):
            continue
        record = _note_for(store, path)
        if any(_chart_finished(record, root, timeframe) for root in research_instruments()):
            found.append(path.name)
    return found


def _read_queue(path: Path | None = None) -> list[str]:
    target = path or QUEUE_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = data.get("scripts") if isinstance(data, dict) else data
    return [str(row) for row in rows if str(row).strip()] if isinstance(rows, list) else []


def enqueue_script(name: str, path: Path | None = None, target: dict | None = None, front: bool = False) -> None:
    """Engine 4 develops this file next. Writers do not wait for that backtest. target is the instrument and chart it was written for.

    front puts it ahead of the drafts already waiting: a revision answers a question engine 4 just raised."""
    queue_file = path or QUEUE_PATH
    with _create_lock:
        rows = _read_queue(queue_file)
        if front:
            rows.insert(0, name)
        else:
            rows.append(name)
        queue_file.parent.mkdir(parents=True, exist_ok=True)
        write_text(queue_file, json.dumps({"kind": "creation_queue", "scripts": rows}, indent=1))
        if target:
            kept = _read_targets()
            kept[name] = {"root": str(target.get("root") or "ES").upper(), "timeframe": str(target.get("timeframe") or CREATION_CHART)}
            if target.get("revision_of"):
                kept[name]["revision_of"] = str(target["revision_of"])
            TARGETS_PATH.parent.mkdir(parents=True, exist_ok=True)
            write_text(TARGETS_PATH, json.dumps(kept, indent=1))


def _read_targets() -> dict:
    try:
        data = json.loads(TARGETS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def target_for(name: str) -> tuple[str, str]:
    """The instrument and chart a draft was written for. A script queued before targets is ES on the 5-minute chart.

    A draft queued for a chart or an instrument the desk does not study (the 2-minute chart, a micro
    chart) is developed on the 5-minute chart, or on ES.
    """
    row = _read_targets().get(name) or {}
    timeframe = str(row.get("timeframe") or CREATION_CHART)
    from futuresfund.learn import RESEARCH_CHARTS
    from futuresfund.roster import ENGINE_ROOTS

    if timeframe not in RESEARCH_CHARTS:
        timeframe = CREATION_CHART
    root = str(row.get("root") or "ES").upper()
    return (root if root in ENGINE_ROOTS else "ES"), timeframe


# ----- the loss review (owner, 2026-12-07): where a draft's losses sit, and one revision that answers it

def is_revision(name: str) -> bool:
    return bool((_read_targets().get(name) or {}).get("revision_of"))


def _read_revisions() -> list[dict]:
    try:
        data = json.loads(REVISIONS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = data.get("revisions") if isinstance(data, dict) else data
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def request_revision(name: str, root: str, timeframe: str, review: list[str], result: str, fill: str) -> bool:
    """Send a tested draft back to its chart's developer with the lines of its review. A revision is never revised again."""
    if not review or not fill or is_revision(name):
        return False
    with _create_lock:
        rows = [row for row in _read_revisions() if row.get("name") != name]
        rows.append({"name": name, "root": str(root).upper(), "timeframe": timeframe, "result": result,
                     "findings": review, "fill": fill, "time": _now()})
        REVISIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
        write_text(REVISIONS_PATH, json.dumps({"kind": "creation_revisions", "revisions": rows[-50:]}, indent=1))
    return True


def take_revision(timeframe: str) -> dict | None:
    """The oldest draft waiting to be revised on this chart."""
    with _create_lock:
        rows = _read_revisions()
        for index, row in enumerate(rows):
            if str(row.get("timeframe")) == str(timeframe):
                rows.pop(index)
                write_text(REVISIONS_PATH, json.dumps({"kind": "creation_revisions", "revisions": rows}, indent=1))
                return row
    return None


def review_lessons(root: str, timeframe: str, limit: int = 3) -> list[dict]:
    """The newest creation lessons for this instrument and chart that carry a loss review."""
    rows = [row for row in _read_lessons() if row.get("review") and str(row.get("timeframe")) == str(timeframe)]
    same = [row for row in rows if str(row.get("instrument") or "").upper() == str(root).upper()]
    return (same or rows)[-limit:]


def _review_draft(board, name: str, root: str, timeframe: str, label: str, trials, source: str, passed: bool = False) -> tuple[list[str], bool]:
    """Say what the draft's best run lacked, post it, and send a draft that can be answered back for one revision.

    First too few trades and the setups that lost (loss_review.setup_lines), then the market states its losses sit in, as
    long as a guard for one leaves enough trades. Returns the lines and whether a revision was asked for. A draft goes back
    when its best run made money, or would have without its losing setups or without the first state's trades. A draft that
    cleared the acceptance (passed) keeps its review and is not sent back.
    """
    from futuresfund import creation_template, loss_review
    from futuresfund.objective import research_rank, stage_bars

    rows = [row for row in trials or () if isinstance(row, dict) and (row.get("states") or row.get("setups"))]
    if not rows:
        return [], False
    best = max(rows, key=research_rank)
    need, trades, setups = int(stage_bars(None)["min_trades"]), int(best.get("trades") or 0), best.get("setups") or {}
    found = loss_review.affordable(loss_review.findings(best.get("states"), timeframe), need)
    shown = (loss_review.setup_lines(setups, trades, need) + loss_review.lines(found))[:3]
    if not shown:
        return [], False
    board.post(LESSON_WRITER, f"Review of {name} on the {root} {label} chart. " + " ".join(shown), kind="report", channel=LESSON_WRITER)
    try:
        profit = float(best.get("net_profit") or 0)
    except (TypeError, ValueError):
        profit = 0.0
    could = sum(cell[0] for cell in setups.values() if cell[0] > 0) if len(setups) > 1 else 0.0
    if passed or max(profit, could, found[0]["without"] if found else 0.0) <= 0:
        return shown, False
    result = (f"${profit:,.0f} profit, ${float(best.get('max_drawdown') or 0):,.0f} drawdown, {trades} trades, "
              f"{best.get('win_rate')}% won on the last year of the {root} {label} chart. It did not clear the acceptance.")
    if setups:
        result += " By setup: " + "; ".join(f"{key} ${cell[0]:,.0f} in {cell[1]} trades" for key, cell in setups.items()) + "."
    asked = request_revision(name, root, timeframe, shown, result, creation_template.fill_of(source))
    if asked:
        board.post(
            LESSON_WRITER,
            f"{name} goes back to the {label} strategy developer once, with this review. Engine 4 tests the revision next.",
            kind="log",
            channel=LESSON_WRITER,
        )
    return shown, asked


def drafts_waiting() -> int:
    """Drafts not finished yet: the ones queued and the ones an engine is testing now."""
    from futuresfund.learn import _developing_now

    return len(_read_queue()) + len(_developing_now())


def writers_may_write() -> bool:
    """False from the moment QUEUE_LIMIT drafts are unfinished until none is left. Every writer reads the same answer."""
    global _draining
    waiting = drafts_waiting()
    with _drain_lock:
        if waiting >= QUEUE_LIMIT:
            _draining = True
        elif waiting == 0:
            _draining = False
        return not _draining


def recover_drafts() -> list[str]:
    """Queue every draft in the folder that the queue does not hold, ahead of the others.

    A draft leaves the queue when its test starts, so one being tested when the desk stopped was lost (39 were, by
    2026-12-24). Called once when research starts, before any engine or writer runs.
    """
    if not DRAFTS.is_dir():
        return []
    queued = set(_read_queue())
    lost = sorted(path.name for path in DRAFTS.iterdir() if path.is_file() and path.suffix == ".pine" and path.name not in queued)
    for name in reversed(lost):
        enqueue_script(name, front=True)
    return lost


def _put_back(name: str) -> None:
    """A draft whose test was cut off by a stop goes back to the front of the queue."""
    if (DRAFTS / name).is_file() and name not in _read_queue():
        enqueue_script(name, front=True)


def take_queued_script(path: Path | None = None) -> str:
    """The oldest script waiting for engine 4. Empty when the writers have not finished one yet."""
    target = path or QUEUE_PATH
    with _create_lock:
        rows = _read_queue(target)
        if not rows:
            return ""
        name = rows.pop(0)
        target.parent.mkdir(parents=True, exist_ok=True)
        write_text(target, json.dumps({"kind": "creation_queue", "scripts": rows}, indent=1))
        return name


def run_chart_creation(board, pause, desk: dict) -> None:
    """Write new scripts from scratch the whole time research is running."""
    from futuresfund import older_years
    from futuresfund.learn import _sleep, _wait

    developer = desk["strategy_developer"]
    label = desk["label"]
    rejects = 0
    announced = False
    while not board.cancel.is_set():
        if not _wait(board, pause):
            return
        if board.holding_new_scripts():
            if not announced:
                board.post(
                    developer,
                    f"The {label} strategy developer is not writing a new strategy. "
                    "Each chart finishes the learning folder, then studies createdStrategies.",
                    kind="log",
                    channel=developer,
                )
                announced = True
            board.set_activity(developer, f"Not writing a new {label} strategy.")
            if not _sleep(board, pause, 5):
                return
            continue
        revise = take_revision(str(desk.get("timeframe") or CREATION_CHART))
        if revise and not older_years.can_file(revise["root"], str(desk.get("timeframe") or CREATION_CHART)):
            continue   # nothing on this instrument can be filed yet, so the draft is not worth another test
        if revise:
            # The review sent a tested draft back: its developer answers it, and engine 4 tests the draft next.
            board.set_status(developer, "working")
            board.set_task(developer, f"Revising {revise['name']} after its review", working=True)
            board.post(
                developer,
                f"Revising {revise['name']} for {revise['root']}: " + " ".join((revise.get("findings") or [])[:1]),
                kind="log",
                channel=developer,
            )
            outcome = handoff(board, [], "a review", desk, target=revise["root"], revise=revise)
            if board.cancel.is_set() or outcome == "stopped":
                return
            continue
        if not writers_may_write():
            # Writing more only lengthens the wait (owner, 2026-12-07: 2,179 drafts were queued and none had been
            # tested in days), so the writers wait until the engines have tested every one.
            waiting = drafts_waiting()
            if not announced:
                board.post(
                    developer,
                    f"{waiting:,} drafts are not tested yet, so the {label} strategy developer stops writing until "
                    "every one is.",
                    kind="log",
                    channel=developer,
                )
                announced = True
            board.set_activity(developer, f"Waiting: {waiting:,} drafts are still to be tested.")
            if not _sleep(board, pause, 15):
                return
            continue
        announced = False
        board.set_status(developer, "working")
        board.set_task(developer, f"Writing a new {label} strategy from the library's best strategies", working=True)
        ready = [card for card in measured_cards(saved_cards()) if not team_wrote(str(card.get("file") or ""))]
        library_note, library_ids = new_library_lines()
        source_name = "the successful backtests" if library_note else "the library's best strategies"
        board.post(
            developer,
            f"Writing a new {label} strategy from {source_name}. Engine 4 will develop it.",
            kind="log",
            channel=developer,
        )
        outcome = handoff(board, ready, source_name, desk, library_note=library_note)
        mark_library(library_ids)
        if board.cancel.is_set() or outcome == "stopped":
            return
        if outcome == "sent_back":
            rejects += 1
            if rejects >= MAX_SENT_BACK:
                board.post(
                    SCRIPT_CHECKER,
                    f"The script for the {label} chart was sent back {MAX_SENT_BACK} times. The {label} strategy developer will try a different script.",
                    kind="report",
                    channel=SCRIPT_CHECKER,
                )
                rejects = 0
                if not _sleep(board, pause, 60):
                    return
            continue
        rejects = 0
        if not _sleep(board, pause, 1):
            return


WRITE_ROUNDS = 3


def _trial(board, source: str, root: str, timeframe: str, fill: str) -> tuple[list[str], list[str]]:
    """One run of a new script on the last year, as written (setup_template.trial_problems). Nothing to say when the chart
    has no bars here or the engine could not take the run: engine 4 tests the draft either way."""
    from futuresfund import setup_template
    from futuresfund.backtrader_engine import run_script
    from futuresfund.research_bars import research_series

    try:
        bars = research_series(root, timeframe)
        if len(bars or []) < 50:
            return [], []
        measured = run_script(prepare_backtest(source, root), bars, timeframe, None, board.cancel, root, "new script check") or {}
    except Exception:   # the trial is extra: a draft is never lost to it
        return [], []
    if measured.get("stopped") or measured.get("blocked"):
        return [], []
    return setup_template.trial_problems(measured, fill)


def handoff(board, cards: list[dict], source_name: str, desk: dict, library_note: str = "", target: str | None = None,
            revise: dict | None = None) -> str:
    """Write one script of several setups (setup_template, 2026-12-25) for one instrument and queue it for engine 4.

    The chart engines study it only after one of engine 4's runs clears the acceptance. With revise (a draft the
    review sent back), the developer answers the review in that draft's own part and the revision goes to the
    front of engine 4's queue.
    """
    from futuresfund.creation_focus import has_core
    from futuresfund.instrument_round import next_root, touch
    from futuresfund.learn import file_indicators, pine_facts

    developer = desk["strategy_developer"]
    label = desk["label"]
    timeframe = str(desk.get("timeframe") or CREATION_CHART)
    # The instrument round picks the root (instrument_round, 2026-12-18). The stamp that a draft started for it is
    # written where the draft is queued below, so a reply sent back or a stopped desk does not count as a turn.
    root = (target or next_root(timeframe, stamp=False)).upper()
    # The developer fills in the desk's template from the strategy library's scripts (owner, 2026-12-04):
    # the version line, strategy(), the stop, the session, and the entries and exits are the desk's.
    # A reply that cannot be used, or a setup that hardly trades on the last year, goes back with the reason, WRITE_ROUNDS
    # replies in all.
    from futuresfund import setup_template
    from futuresfund.research_rules import chart_root

    example = None if revise else setup_template.library_example(root)
    kinds = None if revise else setup_template.next_kinds(root)
    reviews = [] if revise else review_lessons(root, timeframe)
    problems_text, previous, atr_note, source, problems = "", "", "", "", []
    usable = ""   # a script that runs, kept while its writer looks again at a setup that hardly traded
    for _round in range(WRITE_ROUNDS):
        reply = _ask(
            board,
            developer,
            (f"Revising {revise['name']} for {root} on the {label} chart after its review" if revise else
             f"Writing {setup_template.LABEL} for {root} on the {label} chart")
            + (f" (try {_round + 1})" if problems_text else ""),
            setup_template.fill_prompt(root, label, kinds=kinds, example=example, problems=problems_text, previous=previous,
                                       reviews=reviews, revise=revise),
        )
        if board.cancel.is_set():
            return "stopped"
        built = setup_template.build(reply, root, label)
        previous = built["fill"]
        problems = list(built["problems"])
        source = ""
        if not problems:
            with chart_root(root):
                _converted, atr_note = convert_atr_exit(built["source"])
                source = repair_pine(built["source"])
                # Checked on the chart it is written for: a micro's $10 stop is one micro's tick, not the full size's.
                problems = pine_problems(source)
            if not problems and not has_core(source):
                # The template writes the windows and the orders, so a built script lacks them only when the fill broke it.
                problems = ["The desk's windows or orders are missing from the built script. Reply with YOUR PART only: the setups, "
                            "without any of the template's lines."]
        again: list[str] = []
        if not problems:
            problems, again = _trial(board, source, root, timeframe, built["fill"])
        if board.cancel.is_set():
            return "stopped"
        if not problems:
            usable = source
            if not again:
                break
        problems_text = " ".join(problems or again)
    if usable:
        source, problems = usable, []
    title = _title_from(source) if source else "No script"
    if problems:
        board.post(
            SCRIPT_CHECKER,
            f"The script for the {label} chart was sent back. " + " ".join(problems),
            kind="report",
            channel=SCRIPT_CHECKER,
        )
        record_lesson({
            "time": _now(),
            "name": "",
            "title": title,
            "built_from": built_from(source),
            "indicators": [],
            "net_profit": None,
            "max_drawdown": None,
            "trades": None,
            "accepted": False,
            "verdict": f"sent back by the script checker before engine 4 could develop it: " + " ".join(problems),
        })
        return "sent_back"
    board.post(
        SCRIPT_CHECKER,
        f"The script for the {label} chart has a version line, an entry, an exit, and a protective stop. Engine 4 will develop it."
        + (f" It set its exit with ATR. {atr_note}" if atr_note else ""),
        kind="log",
        channel=SCRIPT_CHECKER,
    )
    name = _store_created(title, source)
    enqueue_script(name, target={"root": root, "timeframe": timeframe, "revision_of": (revise or {}).get("name") or ""},
                   front=bool(revise))
    # The draft is queued: the round stamps that a draft for this instrument started, so the next writer moves on.
    try:
        touch(root, f"writer {timeframe}")
    except Exception:
        pass
    facts = pine_facts(source) if source else {}
    from futuresfund.exemplars import indicator_names

    used = indicator_names(source)
    file_indicators(board, name, source, developer)
    verdict = (
        (f"Queued {name} for engine 4, next in line. It is {revise['name']} revised after its review. " if revise else
         f"Queued {name} for engine 4. ") +
        f"The {label} strategy developer wrote it for {root} and saved it in draftStrategies. "
        f"Engine 4 develops it on the last year of the {root} {label} chart. "
        "It enters createdStrategies only after one run clears the acceptance. Then the chart engines test it on every instrument."
    )
    record_lesson({
        "time": _now(),
        "name": name,
        "title": title or facts.get("title") or name,
        "built_from": built_from(source),
        "indicators": used,
        "net_profit": None,
        "max_drawdown": None,
        "trades": None,
        "accepted": False,
        "promoted": "",
        "verdict": verdict,
    })
    board.post(LESSON_WRITER, f"Recorded {name}. {verdict}", kind="report", channel=LESSON_WRITER)
    board.set_status(developer, "working")
    return "queued"


def run_creation(board, pause) -> None:
    """Run one strategy developer for each chart. A chart does not wait on the other."""
    from futuresfund.roster import creation_desks

    threads = []
    for desk in creation_desks():
        thread = threading.Thread(
            target=run_chart_creation,
            args=(board, pause, desk),
            daemon=True,
            name=desk["strategy_developer"],
        )
        threads.append(thread)
        thread.start()
    for thread in threads:
        thread.join()


def develop_one(board, pause, slot: int = CREATION_ENGINE) -> str:
    """Develop the next queued script on this engine: engine 4, or a chart engine, which takes a draft before any other
    script. Its backtests get the next free worker. The chart engines file a result that clears the library acceptance."""
    name = take_queued_script()
    if not name:
        if slot == CREATION_ENGINE:
            board.set_task(CREATION_TESTER, "Waiting for the next script to develop on engine 4", working=True)
        return "waiting"
    from futuresfund.engine_workers import put_first
    from futuresfund.learn import clear_developing, mark_developing

    mark_developing(name)
    put_first(slot)
    try:
        outcome = _develop_queued(board, pause, name, slot)
        if outcome == "stopped" or board.cancel.is_set():
            _put_back(name)
        return outcome
    finally:
        put_first(slot, False)
        clear_developing(name)


def _develop_queued(board, pause, name: str, slot: int = CREATION_ENGINE) -> str:
    """Develop one draft on the last year of the instrument and chart it was written for.

    The caller keeps the charts off this file until this returns. A draft with one run that
    clears the acceptance moves into createdStrategies, where the chart engines study it on
    every instrument and file it. A draft without one moves to unprovenStrategies and is
    not tested again.
    """
    from futuresfund.backtrader_engine import finish_study
    from futuresfund.exemplars import indicator_names
    from futuresfund.learn import (
        ACCOUNT_SIZE,
        _engine_execute,
        _in_drafts,
        _load_frames,
        _pine_params,
        _search,
        _with_contract_point,
        pine_facts,
        promote_fixed_exits,
        promote_fixed_pivots,
        set_unproven,
    )
    from futuresfund.objective import acceptance_reason, passes_acceptance, research_rank, size_line
    from futuresfund.roster import chart_desk

    path = _draft_path(name)
    if not path.is_file():
        return "missing"
    root, timeframe = target_for(name)
    label = chart_desk(timeframe)["label"]
    source = path.read_text(encoding="utf-8", errors="replace")
    prepared = promote_fixed_pivots(promote_fixed_exits(source))
    promoted = prepare_backtest(prepared, root)
    if promoted != source:
        write_text(path, promoted)
        if promote_fixed_pivots(source) != source:
            board.post(
                CREATION_TESTER,
                f"{name} had a fixed pivot length. It is an input now, so the search can measure it.",
                kind="log",
                channel=CREATION_TESTER,
            )
        if promoted != prepared:
            from futuresfund.risk_style import point_value as contract_point

            _converted, atr_note = convert_atr_exit(prepared, contract_point(root), root=root)
            board.post(
                CREATION_TESTER,
                f"{name} set its exit with ATR. {atr_note}"
                if atr_note
                else f"{name} now uses the shared risk block: a dollar stop, a dollar take profit, and the trail off.",
                kind="log",
                channel=CREATION_TESTER,
            )
        source = promoted
    facts = pine_facts(source) if source else {"title": path.stem, "inputs": [], "named": {}}
    frames = _load_frames(root)
    board.set_status(CREATION_TESTER, "working")
    board.set_task(CREATION_TESTER, f"Developing {name} on the {root} {label} chart on engine {slot + 1}", working=True)
    board.post(
        CREATION_TESTER,
        f"Engine {slot + 1} is developing {name} on the last year of the {root} {label} chart. It stays in {path.parent.name} "
        "until one run clears the acceptance. Then it moves to createdStrategies and the chart engines test it on every instrument.",
        kind="report",
        channel=CREATION_TESTER,
    )
    execute = _engine_execute(source, frames, facts, board, root, CREATION_TESTER, timeframe, slot)
    try:
        trials = _search(
            _with_contract_point(_pine_params(facts), root),
            execute,
            ACCOUNT_SIZE,
            # A draft keeps its own attempt count, so the longer chart year search does not slow engine 4.
            CREATION_ATTEMPTS,
            board,
            path,
            pause,
            facts,
            extras=False,
            developer=CREATION_TESTER,
            researcher=STRATEGY_DEVELOPER,
            accept=passes_acceptance,
            slot=slot,
        )
    finally:
        finish_study(slot)
    stopped = _compile_stop(board, trials, path, source, slot)
    if stopped:
        return stopped
    if board.cancel.is_set():
        return "stopped"
    if getattr(trials, "flat_stop", False):
        return "cannot_run"
    lesson = {
        "time": _now(),
        "name": name,
        "title": facts.get("title") or name,
        "built_from": built_from(source),
        "indicators": indicator_names(source),
        "instrument": root,
        "timeframe": timeframe,
        "net_profit": None,
        "max_drawdown": None,
        "trades": None,
        "accepted": False,
        "promoted": "",
    }
    # The loss review: where the best run's losses sit. It is kept on the lesson, the next drafts on this chart read
    # it, and a draft it can answer goes back to its developer once.
    review, _asked = _review_draft(board, name, root, timeframe, label, trials, source,
                                   passed=any(passes_acceptance(row) for row in trials or ()))
    if review:
        lesson["review"] = review
    if getattr(trials, "scrapped", False):
        note = (trials[-1].get("note") if trials else "") or f"{name} was scrapped after 20 attempts with no profit."
        record_lesson({**lesson, "verdict": note})
        return "scrapped"
    # Engine 4's runs leave the chart, so a chart engine still studies this instrument and chart and can file it.
    _set_chart_record_aside(path, root, timeframe)
    if getattr(trials, "over_trades", ""):
        # The trade cut did not get this draft under the trade cap. A draft is not a question for the owner:
        # it is kept in unprovenStrategies and the creation team writes a new script.
        verdict = f"{trials.over_trades.split(' What should the desk do?')[0]} It was kept in unprovenStrategies."
        if _in_drafts(path) or path.parent == CREATED:
            set_unproven(path, verdict)
        record_lesson({**lesson, "verdict": verdict, "promoted": "unprovenStrategies"})
        board.post(CREATION_TESTER, f"{name}: {verdict}", kind="report", channel=CREATION_TESTER)
        return "unproven"
    if getattr(trials, "skipped", False):
        verdict = f"{name} was skipped on engine {slot + 1} before a run cleared the acceptance. It was kept in unprovenStrategies."
        if _in_drafts(path):
            set_unproven(path, verdict)
        record_lesson({**lesson, "verdict": verdict})
        board.post(CREATION_TESTER, f"{name} was skipped. Taking the next script.", kind="log", channel=CREATION_TESTER)
        return "skipped"
    proved = next((row for row in trials if passes_acceptance(row)), None)
    if proved:
        moved = _promote_draft(path)
        verdict = (
            f"{size_line(proved)} {proved.get('trades')} trades, "
            f"profit factor {proved.get('profit_factor')} on the last year of the {root} {label} chart. "
            f"That run cleared the acceptance, so {moved.name} moved into createdStrategies. "
            "The chart engines test it on every instrument and file a one-year result that clears the library acceptance."
        )
        record_lesson({
            **lesson,
            "net_profit": proved.get("net_profit"),
            "max_drawdown": proved.get("max_drawdown"),
            "trades": proved.get("trades"),
            **_lesson_size(proved),
            "accepted": True,
            "promoted": "createdStrategies",
            "verdict": verdict,
        })
        from futuresfund.delta_core import coverage

        coverage(fresh=True)
    else:
        # The run with the highest profit / drawdown is the one the lesson records.
        best = max(trials, key=research_rank, default={}) if trials else {}
        reason = acceptance_reason(best) if best else "It did not finish a run."
        verdict = (
            (trials[-1].get("note") if trials else "")
            or f"No run cleared the acceptance on the last year of the {root} {label} chart. {reason} "
            f"{name} was kept in unprovenStrategies and is not tested again."
        )
        if _in_drafts(path) or path.parent == CREATED:
            set_unproven(path, verdict + ("\n\nLoss review:\n" + "\n".join(f"- {line}" for line in review) if review else ""))
        record_lesson({
            **lesson,
            "net_profit": best.get("net_profit") if best else None,
            "max_drawdown": best.get("max_drawdown") if best else None,
            "trades": best.get("trades") if best else None,
            **_lesson_size(best),
            "promoted": "unprovenStrategies",
            "verdict": verdict,
        })
    board.post(LESSON_WRITER, f"Recorded {name}. {verdict}", kind="report", channel=LESSON_WRITER)
    board.post(CREATION_TESTER, f"{name}: {verdict}", kind="report", channel=CREATION_TESTER)
    return "studied" if proved else "unproven"


def _compile_stop(board, trials, path: Path, source: str, slot: int = CREATION_ENGINE) -> str | None:
    """A compile failure goes to the developer. An engine fault goes to the systems administrator."""
    if not trials:
        return None
    last = trials[-1]
    if last.get("compile"):
        from futuresfund.learn import start_compile_repair

        start_compile_repair(
            board,
            path,
            CREATION_TESTER,
            CREATION_CHART,
            source,
            str(last.get("error") or "The script did not compile."),
            CREATION_ENGINE,
            CREATION_TESTER,
        )
        return "repairing"
    if last.get("engine_fault"):
        from futuresfund.learn import _tell_administrator

        _tell_administrator(board, slot, path, str(last.get("error") or "The backtest did not finish."))
        return "engine"
    return None


def run_creation_engine(board, pause) -> None:
    """Keep engine 4 developing new scripts whenever research is running. With none queued it waits for the next one: the
    learning folder's scripts are the chart engines' work, and they run on what the new scripts leave free (owner,
    2026-12-24). While new scripts are held, or after a Restart, it studies the learning folder."""
    from futuresfund.backtrader_engine import clear_restart, clear_skip, restarted
    from futuresfund.learn import _repair_jobs, _sleep, _wait, engine4_should_study_learning, study_learning_on_engine_4

    announced = False
    waiting_repair = False

    def _after(outcome) -> None:
        nonlocal waiting_repair
        if outcome == "repairing":
            waiting_repair = True
            return
        # A draft a chart engine sent for a repair comes back through engine 4 too.
        if not waiting_repair and not _repair_jobs(CREATION_TESTER, CREATION_ENGINE):
            return
        from futuresfund.learn import pickup_validated

        follow = pickup_validated(board, CREATION_TESTER, {}, pause, CREATION_ENGINE)
        waiting_repair = follow == "pending" or follow == "repairing"

    while not board.cancel.is_set():
        if not _wait(board, pause):
            return
        if engine4_should_study_learning() or restarted(CREATION_ENGINE):
            announced = False
            clear_restart(CREATION_ENGINE)
            clear_skip(CREATION_ENGINE)
            outcome = study_learning_on_engine_4(board, pause)
            _after(outcome)
            if outcome == "none" and not _sleep(board, pause, 5):
                return
            continue
        if board.holding_new_scripts():
            outcome = study_learning_on_engine_4(board, pause)
            _after(outcome)
            if outcome == "none":
                if not announced:
                    board.post(
                        CREATION_TESTER,
                        "Engine 4 is not developing a new script. The learning folder has nothing waiting on a chart.",
                        kind="log",
                        channel=CREATION_TESTER,
                    )
                    announced = True
                board.set_task(CREATION_TESTER, "Not developing a new script.", working=False)
                if not _sleep(board, pause, 5):
                    return
            else:
                announced = False
            continue
        announced = False
        outcome = develop_one(board, pause)
        _after(outcome)
        if outcome == "stopped" or board.cancel.is_set():
            return
        if outcome == "waiting" and not _sleep(board, pause, 5):
            return


def confirm(source: str, frames: dict, facts: dict, board, params: dict) -> list[dict]:
    """Run the accepted settings once on each of the other ES charts, on engine 4."""
    from futuresfund.learn import _engine_execute

    rows = []
    for timeframe in CONFIRM_CHARTS:
        if board is not None and board.cancel.is_set():
            break
        execute = _engine_execute(source, frames, facts, board, "ES", CREATION_TESTER, timeframe, CREATION_ENGINE, full=True)
        measured = execute(dict(params)) or {}
        measured["timeframe"] = timeframe
        rows.append(measured)
    return rows


def _chart_inside(row: dict) -> bool:
    """The promotion gate: the chart ran, and its max drawdown stayed inside the pro account rule."""
    from futuresfund.exemplars import account_size
    from futuresfund.objective import year_allowance

    if not isinstance(row, dict) or row.get("error") or row.get("fatal") or row.get("blocked") or row.get("breached"):
        return False
    try:
        drawdown = float(row.get("max_drawdown") or 0)
        profit = float(row.get("net_profit"))
    except (TypeError, ValueError):
        return False
    return drawdown <= year_allowance(profit, account_size())


def _chart_green(row: dict) -> bool:
    """Reported next to a confirmation, not the gate: profitable, keeps more than it gives back, inside the trailing limit."""
    from futuresfund.exemplars import CHART_TRADES, trailing_limit

    if not isinstance(row, dict) or row.get("error") or row.get("fatal"):
        return False
    try:
        profit = float(row.get("net_profit"))
        drawdown = float(row.get("max_drawdown") or 0)
        trades = int(row.get("trades") or 0)
    except (TypeError, ValueError):
        return False
    return profit > 0 and profit > drawdown and drawdown <= trailing_limit() and trades >= CHART_TRADES


def promote(board, name: str, source: str, params: dict, folder: Path | None = None) -> str:
    """Write the accepted settings onto the created script. It stays in createdStrategies."""
    from futuresfund.strategy import _apply_inputs

    folder = folder or CREATED
    folder.mkdir(parents=True, exist_ok=True)
    tuned = source
    if params:
        try:
            tuned = _apply_inputs(source, params)
        except (TypeError, ValueError, re.error):
            tuned = source
    filename = Path(name).name
    if not filename.startswith(_CREATED):
        filename = f"{_CREATED}{Path(filename).stem}.pine"
    target = folder / filename
    write_text(target, tuned if tuned.endswith("\n") else tuned + "\n")
    if board is not None:
        from futuresfund.roster import CHART_DESKS

        for desk in CHART_DESKS:
            board.post(
                desk["developer"],
                f"{CREATION_TESTER} kept {target.name} in createdStrategies with the accepted settings. A chart studies it after that chart finishes the learning folder.",
                kind="log",
                channel=desk["developer"],
            )
        board.post(
            "Trading Analyst",
            f"{target.name} stayed in createdStrategies after engine 4 hit the profit target on the full five-year download and the drawdown stayed inside the cap. "
            "A chart studies it after that chart finishes the learning folder. It reaches the strategy library only after they finish it.",
            kind="report",
            channel="Trading Analyst",
        )
    return target.name


def _verdict(best: dict, accepted: bool, confirmations: list[dict], green: int, promoted: str, attempts: int) -> str:
    from futuresfund.exemplars import drawdown_cap_text, profit_target
    from futuresfund.objective import trades_per_week

    if not best:
        return f"Engine 4 recorded no result in {attempts} attempts."
    if best.get("error") or best.get("fatal"):
        return f"The engine stopped it after {attempts} attempts on the 5-minute ES chart: {best.get('error') or 'no result'} It stays in createdStrategies."
    rate = trades_per_week(best)
    pace_note = f", {rate:g} trades a week" if rate is not None else ""
    head = f"Profit {best.get('net_profit')}, drawdown {best.get('max_drawdown')}, trades {best.get('trades')}{pace_note} after {attempts} attempts on the 5-minute ES chart."
    if not accepted:
        return (
            f"{head} It did not meet the target (profit ${profit_target():,.0f} without crossing {drawdown_cap_text()} in drawdown). "
            "It stays in createdStrategies."
        )
    charts = "; ".join(
        f"{row.get('timeframe')} profit {row.get('net_profit')}, drawdown {row.get('max_drawdown')}, trades {row.get('trades')}"
        for row in confirmations
    )
    if promoted:
        return (
            f"{head} Met the target. Confirmation: {charts}. The drawdown stayed inside {drawdown_cap_text()} on every ES chart "
            f"(green on {green} of 3). Engine 4 measured the full five-year download. It stays in createdStrategies as {promoted}. "
            "The chart engines file a one-year result on the Not tested on the full dataset list when it clears the library acceptance."
        )
    return (
        f"{head} Met the target on the 5-minute chart, but the drawdown went past {drawdown_cap_text()} on another chart ({charts}). "
        f"Green on {green} of 3. It stays in createdStrategies."
    )


def _row_is_profitable(row: dict) -> bool:
    from futuresfund.learn import _row_profitable

    return _row_profitable(row)


def _next_source() -> str | None:
    seen = _seen_sources()
    for name in finished_chart_studies():
        if name not in seen:
            return name
    return None


def _seen_sources() -> set[str]:
    if not SEEN_PATH.is_file():
        return set()
    try:
        data = json.loads(SEEN_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    found = data.get("seen") if isinstance(data, dict) else None
    return {str(item) for item in found} if isinstance(found, list) else set()


def _remember_source(name: str) -> None:
    seen = _seen_sources()
    seen.add(name)
    NOTES.mkdir(parents=True, exist_ok=True)
    write_text(SEEN_PATH, json.dumps({"seen": sorted(seen)}, indent=2))


def _store_created(title: str, source: str) -> str:
    """Save a new script in draftStrategies. It moves to createdStrategies only after one run clears the acceptance."""
    DRAFTS.mkdir(parents=True, exist_ok=True)
    name = script_name(title)
    text = source if source.endswith("\n") else source + "\n"
    write_text(DRAFTS / name, text)
    return name


def _card_has_core(card: dict) -> bool:
    from futuresfund.delta_core import is_core_file
    from futuresfund.strategy import pine_text

    name = str(card.get("file") or "")
    for folder in (LEARNING, LEARNED):
        if (folder / name).is_file():
            return is_core_file(folder / name)
    from futuresfund.delta_core import has_core

    return has_core(pine_text(name)) if name else False


def _draft_path(name: str) -> Path:
    """Where a queued script is: draftStrategies, or createdStrategies for one queued before drafts."""
    for folder in (DRAFTS, CREATED):
        if (folder / name).is_file():
            return folder / name
    return DRAFTS / name


def _set_chart_record_aside(path: Path, root: str, timeframe: str) -> None:
    """Engine 4's runs move to notes["creation"], so the chart engines still study that chart and can file it."""
    from futuresfund import learn
    from futuresfund.learn import _notes_lock, _read_notes

    with _notes_lock:
        notes = _read_notes(path)
        instruments = notes.get("instruments") if isinstance(notes.get("instruments"), dict) else {}
        record = instruments.get(root) if isinstance(instruments.get(root), dict) else {}
        charts = record.get("charts") if isinstance(record.get("charts"), dict) else {}
        chart = charts.pop(timeframe, None)
        if not isinstance(chart, dict):
            return
        record["charts"] = charts
        record["trials"] = [row for row in (record.get("trials") or []) if isinstance(row, dict) and row.get("timeframe") != timeframe]
        if not charts:
            instruments.pop(root, None)
        notes["instruments"] = instruments
        notes["creation"] = {"root": root, "timeframe": timeframe, "trials": chart.get("trials") or [], "best": chart.get("best") or {}}
        notes["trials"] = [row for row in (notes.get("trials") or []) if not (isinstance(row, dict) and row.get("instrument") == root and row.get("timeframe") == timeframe)]
        learn.NOTES.mkdir(parents=True, exist_ok=True)
        write_text(learn.NOTES / f"{path.stem.replace(' ', '_')}.json", json.dumps(notes, default=str))


def _promote_draft(path: Path) -> Path:
    """A draft whose run cleared the acceptance moves into createdStrategies, where the chart engines study it."""
    import shutil

    if path.parent == CREATED:
        return path
    CREATED.mkdir(parents=True, exist_ok=True)
    target = CREATED / path.name
    if target.exists():
        target = CREATED / f"{path.stem}_{int(datetime.now().timestamp())}{path.suffix}"
    shutil.move(str(path), str(target))
    return target


def _note_for(store: Path, path: Path) -> dict:
    file = store / f"{path.stem.replace(' ', '_')}.json"
    if not file.is_file():
        return {}
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


CARD_CHANGES = 12


def _changes(record: dict) -> list[dict]:
    """The measured changes worth reading: enough trades to mean something, steadiest first."""
    from futuresfund.exemplars import CHART_TRADES
    from futuresfund.micro_account import ROW_KEYS

    rows = []
    seen = set()
    for trial in _trials(record):
        change = str(trial.get("change") or "").strip()
        if not change or change in {"Original", "Starting settings", "Same settings"} or change in seen:
            continue
        if trial.get("error") or trial.get("fatal") or trial.get("net_profit") is None:
            continue
        try:
            trades = int(trial.get("trades") or 0)
        except (TypeError, ValueError):
            trades = 0
        if trades < CHART_TRADES:
            continue
        from futuresfund.objective import trade_loss_ok

        try:
            profit = float(trial.get("net_profit"))
        except (TypeError, ValueError):
            continue
        if profit <= 0 or not trade_loss_ok(trial):
            continue
        seen.add(change)
        row = {
            "change": change,
            "impact": str(trial.get("impact") or "").strip(),
            "net_profit": trial.get("net_profit"),
            "max_drawdown": trial.get("max_drawdown"),
            "trades": trades,
        }
        # What the dollars are counted on, so the card can show the result at its solved size.
        for key in ("instrument", "stop_dollars", *ROW_KEYS):
            if trial.get(key) is not None:
                row[key] = trial[key]
        rows.append(row)
    rows.sort(key=_change_rank, reverse=True)
    return rows[:CARD_CHANGES]


def _change_rank(change: dict) -> tuple:
    """Changes that made the book steadier and profitable first, then the research objective (profit / drawdown)."""
    from futuresfund.objective import research_rank

    try:
        profit = float(change.get("net_profit") or 0)
    except (TypeError, ValueError):
        profit = 0.0
    return ("steadier" in str(change.get("impact") or "") and profit > 0,) + research_rank(change)


def _trials(record: dict) -> list[dict]:
    """Every measured run in a study's notes. A run that does not name its chart gets the instrument it is filed under,
    so it is judged and shown on that chart's micro."""
    found = []
    instruments = record.get("instruments") if isinstance(record.get("instruments"), dict) else {}
    for root, item in instruments.items():
        if not isinstance(item, dict):
            continue

        def named(row: dict) -> dict:
            return row if row.get("instrument") else {**row, "instrument": str(root).upper()}

        charts = item.get("charts") if isinstance(item.get("charts"), dict) else {}
        if charts:
            for chart in charts.values():
                if isinstance(chart, dict):
                    found.extend(named(row) for row in chart.get("trials") or [] if isinstance(row, dict))
        else:
            found.extend(named(row) for row in item.get("trials") or [] if isinstance(row, dict))
    if not found:
        found.extend(row for row in record.get("trials") or [] if isinstance(row, dict))
    return found


def _ask(board, agent: str, activity: str, prompt: str) -> str:
    """The developer writes from the prompt alone, on this developer's own thread."""
    from futuresfund.llm import complete, use_agent

    if board is not None:
        board.log(agent, activity)
    with use_agent(agent):
        reply = complete(prompt, agent, fresh=True)
    return reply or ""


def _title_from(source: str) -> str:
    match = re.search(r'strategy\s*\(\s*"([^"]+)"', source or "")
    if match:
        return match.group(1)
    return "strategy"


def _now() -> str:
    return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %I:%M %p ET")

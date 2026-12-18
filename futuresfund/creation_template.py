"""The template every created strategy is written into (owner, 2026-12-04; the two-window shape, 2026-12-18).

The desk writes the parts that must always be there: the version line, strategy(), the trading windows, the
dollar bracket with its stop ceiling, the session, the window clock, and the entries with their exits, the retry
and the flat time. The strategy developer fills in only the inputs and the signal logic, taken from the
strategies in the strategy library, and ends with two booleans, long_signal and short_signal. The desk's names
are reserved, so the filled part cannot declare them a second time, and a reply without code is asked for again
once with the reason.

Two shapes come out of template(): the two-window skeleton the developers fill (windows=True, used by build and
fill_prompt), and the plain signals shape with the shared risk block, kept for the confluence checklists
(confluence_signals), which trade any bar of the session.

Before this, the developers wrote whole scripts: of 200 tries on Dec 3-4, 170 came back without a script
and the other 30 failed the script checker, mostly on names the desk adds (pv, stop_dollars) declared again.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from futuresfund.strategy_team import NOTES, SESSION_INPUTS, SESSION_LOGIC, risk_block

FILL_START = "// ===== STRATEGY DEVELOPER: INPUTS AND SIGNALS ====="
FILL_END = "// ===== ENTRIES AND EXITS (desk) ====="
# The plain shape: Long/Short entries on the signals with the shared risk block's exits (the confluence checklists).
ENTRIES = "\n".join([
    FILL_END,
    "if strategy.position_size == 0 and in_session",
    "    if long_signal",
    '        strategy.entry("Long", strategy.long)',
    '        strategy.exit("XL", "Long", stop=long_stop, limit=long_limit)',
    "    else if short_signal",
    '        strategy.entry("Short", strategy.short)',
    '        strategy.exit("XS", "Short", stop=short_stop, limit=short_limit)',
])

# ----- The two-window skeleton (docs/one_shot_2to1_implementation_spec.md, sections 1.1 and 6) -----
# The window inputs. A time is one HHMM integer (930 is 09:30), so the search moves it as one key. The defaults are
# written per instrument from the volume clock (window_defaults).
_WINDOW_INPUTS = "\n".join([
    "// ===== WINDOWS (desk): one or two trading windows a day; a time is HHMM New York, 930 is 09:30 =====",
    'w1_start = input.int({w1_start}, "Window 1 start (HHMM, New York)", minval=0, maxval=2359, step=5)',
    'w1_minutes = input.int({w1_minutes}, "Window 1 length (minutes)", minval=5, maxval=720, step=15)',
    'w2_start = input.int({w2_start}, "Window 2 start (HHMM, New York)", minval=0, maxval=2359, step=5)',
    'w2_minutes = input.int({w2_minutes}, "Window 2 length (minutes, 0 = no window 2)", minval=0, maxval=900, step=15)',
    'flat_at = input.int({flat_at}, "Flat by (HHMM): a day trade is closed by this time", minval={flat_min}, maxval={flat_max}, step=5)',
])
# Flat by sits in the last hour before the 17:00 close on a Globex market (spec 1.1); a market with one day session
# (contracts.DAY_SESSION, cattle) is flat by its session end instead, and its bounds are the last hour before it.
FLAT_BOUNDS = (1600, 1655)
# The bracket: a stop in dollars for each window, never above the ceiling, and the target as a multiple of the stop.
_WINDOW_RISK = "\n".join([
    "// ===== RISK (desk): a dollar bracket in each window; the stop is never above ${ceiling} on this contract =====",
    'pv = input.float({point}, "Point Value ($)")',
    'stop_dollars = input.int({stop}, "Stop ($), window 1", minval=10, maxval={ceiling}, step={step})',
    'w2_stop_dollars = input.int({stop}, "Stop ($), window 2", minval=10, maxval={ceiling}, step={step})',
    'target_mult = input.float(2.0, "Target multiple (target = this many times the stop)", minval=2.0, maxval=3.0, step=0.5)',
])
# A window script's session runs to the 17:00 close: the flat time is flat_at, not the session end.
WINDOW_SESSION_INPUTS = re.sub(r"(sess_end_hr\s*=\s*input\.int\()16\b", r"\g<1>17", SESSION_INPUTS, count=1)
# The clock the entries read. It sits before the developer's part, so a signal may read the window too.
WINDOW_CLOCK = "\n".join([
    "// ===== THE WINDOW CLOCK (desk): YOUR PART may read w1_in, w2_in, in_window, w1_from and w2_from, and set why_no_trade =====",
    'int ny_minute = hour(time, "America/New_York") * 60 + minute(time, "America/New_York")',
    'int ny_close_minute = hour(time_close, "America/New_York") * 60 + minute(time_close, "America/New_York")',
    'int ny_date = year(time, "America/New_York") * 10000 + month(time, "America/New_York") * 100 + dayofmonth(time, "America/New_York")',
    "int w1_from = math.floor(w1_start / 100) * 60 + w1_start % 100",
    "int w2_from = math.floor(w2_start / 100) * 60 + w2_start % 100",
    "int flat_from = math.floor(flat_at / 100) * 60 + flat_at % 100",
    "bool w1_in = (ny_minute - w1_from + 1440) % 1440 < w1_minutes",
    "bool w2_in = w2_minutes > 0 and (ny_minute - w2_from + 1440) % 1440 < w2_minutes",
    "bool in_window = w1_in or w2_in",
    "// The trading day starts at 09:30 New York; a bar before 09:30 belongs to the evening of the day before. The week's",
    "// first bar, Sunday evening, starts one too, so Friday's entries do not count against it.",
    "bool day_split_bar = ny_minute >= 570 and (nz(ny_minute[1], 1440) < 570 or ny_date != nz(ny_date[1], 0))",
    'bool week_open_bar = dayofweek(time, "America/New_York") == dayofweek.sunday and ny_minute >= 1080 and ny_date != nz(ny_date[1], 0)',
    "bool new_trading_day = day_split_bar or week_open_bar",
    '// Why a window took no trade, for the chart label: YOUR PART may set why_no_trade := "..." when its signal stays quiet.',
    "// It is cleared when a window opens, and nowhere else, so a window's reason is still there when it ends.",
    'var string why_no_trade = ""',
    "if (w1_in and not w1_in[1]) or (w2_in and not w2_in[1])",
    '    why_no_trade := ""',
])


def _window_orders(window: str, first: str, retry: str) -> list[str]:
    """The entry and its bracket for one window: the first entry or the retry, long or short, with literal order ids
    (W1, W1R, XW1, XW1R and the same for window 2), so every reader of the script sees the ids as written."""
    flag = f"retry{window[-1]}"
    lines = [
        f"    bool {flag} = {window}_entries == 1",
        f"    {window}_entries += 1",
        "    day_entries += 1",
    ]
    branches = (
        (f"    if long_signal and {flag}", retry, "long"),
        ("    else if long_signal", first, "long"),
        (f"    else if {flag}", retry, "short"),
        ("    else", first, "short"),
    )
    for head, order, side in branches:
        lines += [
            head,
            f'        strategy.entry("{order}", strategy.{side})',
            f'        strategy.exit("X{order}", "{order}", stop={window}_{side}_stop, limit={window}_{side}_target, '
            'comment_profit="Target", comment_loss="Stop")',
        ]
    return lines


def _empty_window_label(window: str) -> list[str]:
    """The label on the bar after a window's last when the window took no trade. It reads the reason as it stood at
    the end of the window's last bar (why_no_trade[1]), so a window opening on this same bar cannot clear it first."""
    return [
        f"if not {window}_in and {window}_in[1] and {window}_entries == 0",
        f'    label.new(bar_index, high, "No trade in window {window[-1]}: " + (why_no_trade[1] == "" ? "no signal" : why_no_trade[1]), '
        "style=label.style_label_down, color=color.new(color.gray, 20), textcolor=color.white, size=size.small)",
    ]


def _flat_rule(day_end: int | None) -> list[str]:
    """When the skeleton is flat: from flat_at to 18:00 New York on a Globex market, and on a market with one day session
    (cattle) from its session end too, so nothing is held across sessions whatever flat_at says."""
    rule = "ny_close_minute >= flat_from and ny_close_minute < 1080"
    if day_end is None:
        return ["// Flat from flat_at to 18:00 New York (the futures day ends at 17:00).", f"bool flat_now = {rule}"]
    return [
        f"// Flat from flat_at to 18:00 New York, and from the day session's end at {day_end // 60:02d}:{day_end % 60:02d}: this",
        "// market trades one day session, so a trade is never held to the next one.",
        f"bool flat_now = ({rule}) or ny_close_minute >= {day_end}",
    ]


def _window_entries(day_end: int | None = None) -> str:
    """The skeleton's entries, exits, resets and labels; day_end is the day session's end in minutes for a market that
    trades one (contracts.DAY_SESSION), None for a Globex market."""
    return "\n".join([
        FILL_END,
        "// One entry and one retry only after a stop in each window, never more than three entries a trading day, never two",
        "// trades at once. A window's counters reset on its first bar, so a window that crosses 09:30 is one window; the",
        "// day's count resets when the trading day starts at 09:30.",
        "var int w1_entries = 0",
        "var int w2_entries = 0",
        "var int day_entries = 0",
        "var bool w1_lost = false",
        "var bool w2_lost = false",
        "var int closed_seen = 0",
        "// A window that took no trade is labelled on the bar after its last, before anything on this bar resets a count.",
        *_empty_window_label("w1"),
        *_empty_window_label("w2"),
        "if w1_in and not w1_in[1]",
        "    w1_entries := 0",
        "    w1_lost := false",
        "if w2_in and not w2_in[1]",
        "    w2_entries := 0",
        "    w2_lost := false",
        "if new_trading_day",
        "    day_entries := 0",
        "// A trade that closed since the last bar: the retry follows only a loss of the window's first trade.",
        "if strategy.closedtrades > closed_seen",
        "    string last_id = strategy.closedtrades.entry_id(strategy.closedtrades - 1)",
        "    bool last_lost = strategy.closedtrades.profit(strategy.closedtrades - 1) < 0",
        '    if last_id == "W1"',
        "        w1_lost := last_lost",
        '    if last_id == "W2"',
        "        w2_lost := last_lost",
        "    closed_seen := strategy.closedtrades",
        'string open_id = strategy.opentrades > 0 ? strategy.opentrades.entry_id(strategy.opentrades - 1) : ""',
        'bool w2_trade_open = open_id == "W2" or open_id == "W2R"',
        *_flat_rule(day_end),
        "bool day_split = new_trading_day or (ny_minute < 570 and ny_close_minute >= 570)",
        "// The bracket: the window's stop in dollars and the target target_mult times the stop, both fixed when the order is placed.",
        "float w1_long_stop = close - stop_dollars / pv",
        "float w1_long_target = close + target_mult * stop_dollars / pv",
        "float w1_short_stop = close + stop_dollars / pv",
        "float w1_short_target = close - target_mult * stop_dollars / pv",
        "float w2_long_stop = close - w2_stop_dollars / pv",
        "float w2_long_target = close + target_mult * w2_stop_dollars / pv",
        "float w2_short_stop = close + w2_stop_dollars / pv",
        "float w2_short_target = close - target_mult * w2_stop_dollars / pv",
        "bool can_enter = strategy.position_size == 0 and in_session and not flat_now and day_entries < 3 and barstate.isconfirmed "
        "and (long_signal or short_signal)",
        "if can_enter and w1_in and (w1_entries == 0 or (w1_entries == 1 and w1_lost))",
        *_window_orders("w1", "W1", "W1R"),
        "else if can_enter and w2_in and (w2_entries == 0 or (w2_entries == 1 and w2_lost))",
        *_window_orders("w2", "W2", "W2R"),
        "// A signal in a window that has not traded yet while a trade is still open: the label says so, not \"no signal\".",
        "if strategy.position_size != 0 and (long_signal or short_signal) and ((w1_in and w1_entries == 0) or (w2_in and w2_entries == 0))",
        '    why_no_trade := "a trade was open"',
        "if strategy.position_size != 0 and flat_now",
        '    strategy.close_all(comment="Flat by")',
        "// Nothing is carried into the trading day: a trade still open at 09:30 is out on the bar before it, and an evening",
        "// trade still open when window 1 opens is out on window 1's first bar.",
        "if strategy.position_size != 0 and day_split",
        '    strategy.close_all(comment="Out before the day session")',
        "if strategy.position_size != 0 and w2_trade_open and w1_in and not w1_in[1]",
        '    strategy.close_all(comment="Out before window 1")',
        "// The desk's backstop: a trade this far against its entry at a bar's close is closed, whatever its stop order did.",
        "float open_stop = w2_trade_open ? w2_stop_dollars : stop_dollars",
        "if strategy.position_size != 0 and not na(stop_dollars)",
        "    if strategy.openprofit <= -stop_dollars and strategy.openprofit <= -open_stop",
        '        strategy.close_all(comment="Open P&L > SL Risk")',
    ])


# The Globex shape of the entries block; template() writes the day-session shape for cattle (_window_entries_for).
WINDOW_ENTRIES = _window_entries()
# The generic window defaults (spec 1.1); window_defaults(root) moves them onto the instrument's volume clock.
WINDOW_DEFAULTS = {"w1_start": 930, "w1_minutes": 60, "w2_start": 1800, "w2_minutes": 360, "flat_at": 1600}

# Names the template declares, in either shape. The filled part reads them and never declares them again.
RESERVED = (
    "pv", "stop_dollars", "tp_dollars", "use_trail", "trail_pct", "trail_step_amt", "trail_step_pct",
    "trail_min_dollars", "long_stop", "long_limit", "short_stop", "short_limit",
    "use_session", "sess_start_hr", "sess_start_mn", "sess_end_hr", "sess_end_mn",
    "sess_bar_hr", "sess_bar_mn", "sess_bar_t", "sess_clock_start", "sess_clock_end", "in_session",
    "w1_start", "w1_minutes", "w2_start", "w2_minutes", "flat_at", "w2_stop_dollars", "target_mult",
    "ny_minute", "ny_close_minute", "ny_date", "w1_from", "w2_from", "flat_from", "w1_in", "w2_in", "in_window",
    "day_split_bar", "week_open_bar", "new_trading_day", "why_no_trade", "w1_entries", "w2_entries", "day_entries",
    "w1_lost", "w2_lost", "closed_seen",
    "open_id", "w2_trade_open", "flat_now", "day_split", "w1_long_stop", "w1_long_target", "w1_short_stop",
    "w1_short_target", "w2_long_stop", "w2_long_target", "w2_short_stop", "w2_short_target", "can_enter", "open_stop",
    "trade_contracts",
)
SIGNALS = ("long_signal", "short_signal")
EXAMPLE_CHARS = 3800
EXAMPLES = 2
FILL_LINES = 120
_DECLARED = re.compile(r"^(?:var\s+|varip\s+)?(?:(?:float|int|bool|string|color|series|simple|const)\s+)?([A-Za-z_]\w*)\s*=(?!=)")
_NOISE = re.compile(
    r"^\s*(?:plot\w*|label\.|line\.|box\.|table\.|alert\w*|bgcolor|fill|barcolor|hline|linefill\.)\b|"
    r"^\s*(?:var\s+)?(?:label|line|box|table|linefill)\s+\w+\s*=",
)
_STRATEGY_CALL = re.compile(r"\bstrategy\.(?:entry|exit|close|close_all|order|cancel|cancel_all)\s*\(")
_EVENING_HEADER = re.compile(r"(?m)^// =+ THE EVENING\b.*$")


def library_dir() -> Path:
    return NOTES


def _library_rows() -> list[dict]:
    try:
        data = json.loads((library_dir() / "untested_library.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = data.get("rows") if isinstance(data, dict) else data
    return [row for row in rows or [] if isinstance(row, dict) and row.get("file")]


def _script_path(name: str) -> Path | None:
    from futuresfund import learn

    for folder in (learn.LEARNED, learn.LEARNING):
        path = folder / name
        if path.is_file():
            return path
    return None


def _ratio(row: dict) -> float:
    try:
        return float(row.get("profit_to_drawdown") or 0)
    except (TypeError, ValueError):
        return 0.0


def _root(row: dict) -> str:
    return str(row.get("contract") or "").upper().replace("1!", "")


def condensed(source: str, limit: int = EXAMPLE_CHARS) -> str:
    """A library script's inputs and signal logic: drawings, the desk's blocks and its orders left out."""
    kept = []
    skip_block = False
    depth = 0
    for line in (source or "").splitlines():
        stripped = line.strip()
        if depth > 0:
            depth += line.count("(") - line.count(")")
            continue
        if stripped.startswith(("strategy(", "indicator(")):
            depth = line.count("(") - line.count(")")
            continue
        if not stripped or stripped.startswith("//@version"):
            continue
        if stripped.startswith("// ====="):
            title = stripped.upper()
            skip_block = any(word in title for word in ("RISK", "SESSION", "DESK", "PLOT", "TRAIL", "BREAKEVEN", "VISUAL", "DOLLAR STOP"))
            continue
        if stripped.startswith("//"):
            continue
        if skip_block and not _DECLARED.match(stripped) and not line.startswith((" ", "\t")):
            skip_block = False
        if skip_block:
            continue
        if stripped.startswith(("strategy(", "indicator(")) or _NOISE.search(line) or _STRATEGY_CALL.search(line):
            continue
        match = _DECLARED.match(stripped)
        if match and match.group(1) in RESERVED:
            continue
        kept.append(line.rstrip())
    text = "\n".join(kept)
    if len(text) > limit:
        text = text[:limit].rsplit("\n", 1)[0] + "\n// ... (cut)"
    return text


def owner_example(source: str, limit: int | None = None) -> str:
    """The owner's example cut for the prompt. The combined script shows both of its halves, the day and the evening,
    each at half the budget, so the developers see a window-1 and a window-2 signal; a script with one half is cut once."""
    from futuresfund.creation_focus import OWNER_EXAMPLE_CHARS

    budget = OWNER_EXAMPLE_CHARS if limit is None else int(limit)
    text = source or ""
    found = _EVENING_HEADER.search(text)
    if not found:
        return condensed(text, budget)
    joiner = "\n// ... the evening half of the script ...\n"
    # Each half's cut marker and the joiner stay inside the budget.
    half = (budget - len(joiner) - 2 * len("\n// ... (cut)")) // 2
    return condensed(text[:found.start()], half) + joiner + condensed(text[found.start():], half)


def library_examples(root: str, *, count: int = EXAMPLES) -> list[dict]:
    """The best library strategies to learn from: the owner's example first, then one of the developers' focus
    (creation_focus.is_focus_file), then the best for this instrument."""
    from futuresfund.creation_focus import is_focus_file

    rows = sorted(_library_rows(), key=_ratio, reverse=True)
    picked: list[dict] = []
    seen: set[str] = set()

    def take(row: dict, need_core: bool) -> bool:
        name = str(row["file"])
        if name in seen:
            return False
        path = _script_path(name)
        if path is None:
            return False
        text = path.read_text(encoding="utf-8", errors="replace")
        if need_core and not is_focus_file(name, text):
            return False
        seen.add(name)
        picked.append({"file": name, "root": _root(row), "timeframe": row.get("timeframe"),
                       "net_profit": row.get("net_profit"), "win_rate": row.get("win_rate"),
                       "profit_factor": row.get("profit_factor"), "source": condensed(text)})
        return True

    target = str(root or "").upper()
    # The owner's own script comes first: it is the starting point, not a library result.
    from futuresfund.creation_focus import EXAMPLE_FILE
    from futuresfund.learn import LEARNING

    owners = LEARNING / EXAMPLE_FILE
    if owners.is_file():
        seen.add(EXAMPLE_FILE)
        picked.append({"file": EXAMPLE_FILE, "root": "NQ", "timeframe": "5m", "net_profit": None, "win_rate": None,
                       "profit_factor": None, "source": owner_example(owners.read_text(encoding="utf-8", errors="replace"))})
    for need_core, same_root in ((True, True), (True, False)):
        if any(take(row, need_core) for row in rows if not same_root or _root(row) == target):
            break
    for same_root in (True, False):
        for row in rows:
            if len(picked) >= count:
                return picked
            if not same_root or _root(row) == target:
                take(row, False)
    return picked[:count]


def fill_of(source: str) -> str:
    """The developer's part of a script built on the template: what sits between the two desk markers."""
    text = source or ""
    start = text.find(FILL_START)
    end = text.find(FILL_END)
    if start < 0 or end <= start:
        return ""
    return text[start + len(FILL_START):end].strip()


def review_lines(reviews: list[dict] | None, timeframe: str = "5m") -> list[str]:
    """The questions a researcher asks before writing an entry, and what the last drafts on this chart answered.

    The owner, 2026-12-07, on three longs stopped in a row: "the market may be trending up on the larger timeframe but
    this trend is not very strong in this moment how can we mitigate this issue. these are the types of questions the
    strategy creation researcher should be asking itself and trying to resolve."
    """
    from futuresfund import loss_review

    lines = [
        "",
        "Before you write the signals, ask where this entry will lose, and build the answer in as an input the search "
        "can tune or switch off:",
    ]
    lines += [f"- {question}" for question in loss_review.checklist(timeframe)]
    shown = [row for row in reviews or () if row.get("review")][-3:]
    if shown:
        lines += ["", "What the last drafts on this chart showed when engine 4 tested them. Answer these in the new script:"]
        for row in shown:
            lines.append(f"- {row.get('title') or row.get('name')}:")
            lines += [f"  - {line}" for line in row["review"][:2]]
    return lines


def hhmm_text(clock: int) -> str:
    """An HHMM integer as a clock: 930 is 09:30."""
    value = int(clock)
    return f"{value // 100:02d}:{value % 100:02d}"


def day_session_end(root: str | None) -> int | None:
    """The end of the day session in minutes of the New York day for a market that trades one (contracts.DAY_SESSION,
    cattle: 14:05), None for a Globex market."""
    from futuresfund.contracts import DAY_SESSION

    found = DAY_SESSION.get(str(root or "").upper())
    return int(found[1]) if found else None


def flat_bounds(root: str | None) -> tuple[int, int]:
    """The flat_at input's (minval, maxval) as HHMM: 16:00 to 16:55 on a Globex market, the last hour before the
    session end on a market with one day session (cattle: 13:10 to 14:05)."""
    end = day_session_end(root)
    if end is None:
        return FLAT_BOUNDS
    return (hhmm_of(end - 55), hhmm_of(end))


def hhmm_of(minutes: int) -> int:
    """Minutes of the day as an HHMM integer: 845 is 1405."""
    return (int(minutes) // 60) * 100 + int(minutes) % 60


def window_defaults(root: str) -> dict:
    """The windows a new script for this instrument starts with.

    Window 1 opens on the instrument's busiest day hour from the volume clock (09:30 when the clock has not been
    measured) for 60 minutes; window 2 is the evening open, 18:00 for six hours, and off (0 minutes) for an
    instrument whose clock shows no evening volume, such as cattle. Flat by 16:00, or by the session end on a market
    that trades one day session (cattle: 14:05).
    """
    out = dict(WINDOW_DEFAULTS)
    end = day_session_end(root)
    if end is not None:
        out["flat_at"] = hhmm_of(end)
    try:
        from futuresfund import volume_clock

        entry = volume_clock.stored().get(str(root or "").upper()) or {}
        spans = volume_clock.hours(root, evening=False) if entry.get("busiest") else []
    except Exception:
        return out
    # The busiest hour that starts in the day (04:00 to 17:00 New York): the evening open is window 2's.
    day_spans = [(start, end) for start, end in spans if 4 * 60 <= start < 17 * 60]
    if day_spans:
        start = int(day_spans[0][0])
        start -= start % 5
        out["w1_start"] = (start // 60) * 100 + start % 60
    if entry.get("busiest") and float(entry.get("evening_share") or 0) <= 0:
        out["w2_minutes"] = 0
    return out


def window_text(defaults: dict) -> str:
    """One sentence saying where a script's windows sit, for the prompt."""
    second = (f"window 2 from {hhmm_text(defaults['w2_start'])} for {defaults['w2_minutes']} minutes"
              if defaults.get("w2_minutes") else "no window 2 (its length is 0; the search may open one)")
    return (f"window 1 from {hhmm_text(defaults['w1_start'])} for {defaults['w1_minutes']} minutes, {second}, "
            f"flat by {hhmm_text(defaults['flat_at'])}")


def _clock_lines(root: str) -> list[str]:
    """The instrument's volume clock and the windows the template gives this script."""
    from futuresfund import volume_clock

    try:
        busy = volume_clock.text(root)
    except Exception:
        busy = f"{str(root).upper()}: the volume clock could not be read."
    defaults = window_defaults(root)
    return [
        f"Where {str(root).upper()} is busy: {busy}",
        f"The template's windows for this script: {window_text(defaults)}. The search moves the windows inside the busy "
        "hours, so write a signal that reads the window it is in (w1_in, w2_in, in_window, and w1_from or w2_from as "
        "minutes of the New York day) rather than a fixed clock time, and set why_no_trade := \"...\" when your signal "
        "stays quiet in a window, so the chart says why.",
    ]


def fill_prompt(root: str, chart: str, *, examples: list[dict] | None = None, problems: str = "", previous: str = "",
                reviews: list[dict] | None = None, revise: dict | None = None, timeframe: str = "5m") -> str:
    """Ask for the inputs and signal logic only. The desk's template holds everything else.

    reviews are the creation lessons that carry a loss review for this chart. revise is one draft engine 4 tested
    that made money but lost in a state the review found: the developer adds the guard to that draft's own part.
    """
    from futuresfund.creation_focus import CORE_NAMES, CORE_TEXT, GOAL, GUIDE, LABEL, chance_line, next_family, stop_ceiling
    from futuresfund.strategy_team import _trend_line

    examples = library_examples(root) if examples is None else examples
    # The cap in this chart's own dollars: $1,000 on a full-size contract, $100 on a micro, as the template below writes it.
    desk_wrote = (
        "The desk already wrote the version line, strategy(), the two trading windows, the 2-to-1 bracket with the stop "
        f"capped at ${stop_ceiling(root):,.0f}, the retry after a stop, the session, the flat time, and the entries and exits. "
        "You write only the part marked YOUR PART: the inputs and the signal logic."
    )
    if revise:
        lines = [
            f"Revise YOUR PART of the draft below for {root} on the {chart} chart. Engine 4 tested it: {revise.get('result')}",
            "Its losses sit in the states below. Add the guard for the first one as inputs with minval and maxval, so the "
            "search can tune it or switch it off. Keep the rest of the signal logic as it is, and keep every input name.",
        ]
        lines += [f"- {line}" for line in (revise.get("findings") or [])[:2]]
        lines += [desk_wrote, f"The strategy keeps {CORE_TEXT}. {CORE_NAMES}"]
        lines += _clock_lines(root)
        if not previous:
            previous_part = str(revise.get("fill") or "")
            if previous_part:
                lines += ["", "The draft's YOUR PART as engine 4 tested it:", "```pine", previous_part, "```"]
    else:
        lines = [
            f"Fill in the template below with {LABEL} for {root} on the {chart} chart.",
            desk_wrote,
            f"The strategy keeps {CORE_TEXT}. {CORE_NAMES}",
        ]
        lines += _clock_lines(root)
        lines += [
            GUIDE,
            GOAL,
            chance_line(),
            "This time write this kind of strategy, a different idea from the scripts before it: " + next_family(root),
            "Learn from the strategy library scripts below, which already made money on a year of data. "
            "Take what works in them (their filters, confirmations and thresholds) and combine it into a new strategy. Do not copy one whole.",
        ]
    trend = _trend_line(root)
    if trend:
        lines.append(trend)
    if not revise:
        lines += review_lines(reviews, timeframe)
    lines += [
        "",
        "Rules for YOUR PART:",
        "1. End with two booleans: long_signal and short_signal. The desk enters on them and sets the exits.",
        "2. Every tunable value is input.int or input.float with minval and maxval. A time is one input.int written as HHMM "
        "(930 is 09:30, 1800 is 18:00) with minval and maxval, so the search can move it.",
        "3. Do not declare these names; the template already does: " + ", ".join(RESERVED) + ".",
        "4. Do not write //@version, strategy(), strategy.entry, strategy.exit, strategy.close, or strategy.close_all.",
        "5. A signal needs at least two agreeing conditions, such as a level break and a confirmation. The desk takes one "
        "entry per window and one retry only after a stop, never more than three a day, with the target at least twice "
        "the stop: your signal is true on the bar to enter and false otherwise, and it may read w1_in, w2_in and in_window.",
        "6. Only Pine v5 built-ins (ta., math., array.), if/else and for loops. No request.security, plots, labels, tables or "
        "alerts, and no var inside a function (the desk's runtime refuses it).",
        f"7. Under {FILL_LINES} lines. Declare every name before it is used.",
        "",
        "Reply with Title: <a new title> on the first line, Built from: <the library scripts you used> on the second, "
        "then YOUR PART only, inside one ```pine block.",
        "",
        "The template:",
        "```pine",
        template("<title>", "<library scripts used>", "<YOUR PART>", root=root, windows=True),
        "```",
    ]
    if problems:
        lines += ["", "Your last answer was sent back: " + problems,
                  "Fix only what is wrong and reply with the whole YOUR PART again."]
        if previous:
            lines += ["Your last YOUR PART:", "```pine", previous, "```"]
    for number, example in enumerate(examples, 1):
        result = ""
        if example.get("net_profit") is not None:
            result = (f" It made ${float(example['net_profit']):,.0f} in a year on {example.get('root')} {example.get('timeframe')}, "
                      f"win rate {example.get('win_rate')}%, profit factor {example.get('profit_factor')}.")
        lines += ["", f"Library script {number}: {example['file']}.{result}", "```pine", example["source"], "```"]
    return "\n".join(lines).strip()


def template(title: str, built_from: str, fill: str, *, root: str = "ES", windows: bool = False) -> str:
    """The whole script: the desk's fixed parts around the developer's inputs and signals.

    windows=True writes the two-window skeleton the strategy developers fill (build and fill_prompt use it). The
    default is the plain signals shape with the shared risk block, which the confluence checklists are written on.
    """
    from futuresfund.contracts import POINT_VALUE

    root = str(root or "ES").upper()
    point = POINT_VALUE.get(root, 50)
    safe_title = str(title or "Created strategy").replace('"', "'").strip()[:90]
    built = " ".join(str(built_from or "the strategy library").split())[:200]
    head = [
        "//@version=5",
        f"// Built from: {built}",
        f'strategy("{safe_title}", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, '
        "default_qty_value=1, pyramiding=0, process_orders_on_close=true, calc_on_every_tick=false)",
    ]
    if windows:
        return "\n".join(head + [
            _window_inputs_for(root),
            _window_risk_for(root, point),
            WINDOW_SESSION_INPUTS,
            SESSION_LOGIC,
            WINDOW_CLOCK,
            FILL_START,
            str(fill or "").rstrip(),
            _window_entries_for(root),
            "",
        ])
    return "\n".join(head + [
        _risk_for(root, point),
        SESSION_INPUTS,
        SESSION_LOGIC,
        FILL_START,
        str(fill or "").rstrip(),
        ENTRIES,
        "",
    ])


def _window_inputs_for(root: str) -> str:
    """The window inputs with this instrument's defaults from the volume clock and its Flat by bounds."""
    low, high = flat_bounds(root)
    return _WINDOW_INPUTS.format(**window_defaults(root), flat_min=low, flat_max=high)


def _window_entries_for(root: str) -> str:
    """The entries block for this instrument: flat at the session end too on a market with one day session."""
    return _window_entries(day_session_end(root))


def _window_risk_for(root: str, point: float) -> str:
    """The window bracket for this contract: a $500 stop under the $1,000 ceiling, a tenth of both on a micro chart."""
    from futuresfund.creation_focus import stop_ceiling
    from futuresfund.research_rules import is_micro
    from futuresfund.strategy_team import _point_literal

    ceiling = int(stop_ceiling(root))
    micro = is_micro(root)
    return _WINDOW_RISK.format(point=_point_literal(point), stop=50 if micro else 500, ceiling=ceiling, step=5 if micro else 10)


def _risk_for(root: str, point: float) -> str:
    """The desk's shared risk block with this contract's opening stop and take profit ($50 and $100 on a micro chart)."""
    from futuresfund.research_rules import chart_root, opening_target, stop_ladder

    block = risk_block(point)
    try:
        with chart_root(root):
            stop, target = int(stop_ladder(root)[0]), int(opening_target(root))
    except Exception:
        return block
    block = re.sub(r'(stop_dollars\s*=\s*input\.int\()\d+', rf"\g<1>{stop}", block, count=1)
    return re.sub(r'(tp_dollars\s*=\s*input\.int\()\d+', rf"\g<1>{target}", block, count=1)


def parse_reply(reply: str) -> tuple[str, str, str]:
    """(title, built from, the filled part) from a developer's reply."""
    text = reply or ""
    title = re.search(r"(?im)^\s*\**title\**\s*:\s*(.+)$", text)
    built = re.search(r"(?im)^\s*\**built from\**\s*:\s*(.+)$", text)
    blocks = re.findall(r"```(?:pine|pinescript)?[ \t]*\n?([\s\S]*?)```", text, flags=re.IGNORECASE)
    body = max(blocks, key=len) if blocks else ""
    if not body and re.search(r"\blong_signal\s*=", text):
        body = text
    return (title.group(1).strip().strip('"*') if title else "",
            built.group(1).strip() if built else "",
            body.strip())


def clean_fill(fill: str) -> tuple[str, list[str]]:
    """The filled part without what the template already holds. Returns the part and what was taken out."""
    kept, dropped = [], []
    lines = (fill or "").splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if stripped.startswith("//@version"):
            dropped.append("the version line")
            index += 1
            continue
        if re.match(r"(?:strategy|indicator)\s*\(", stripped):
            depth = stripped.count("(") - stripped.count(")")
            index += 1
            while depth > 0 and index < len(lines):
                depth += lines[index].count("(") - lines[index].count(")")
                index += 1
            dropped.append("strategy()")
            continue
        match = _DECLARED.match(stripped)
        if match and match.group(1) in RESERVED and not line.startswith((" ", "\t")):
            dropped.append(match.group(1))
            index += 1
            continue
        kept.append(line.rstrip())
        index += 1
    return "\n".join(kept).strip(), dropped


def fill_problems(fill: str) -> list[str]:
    """Why a filled part cannot go into the template."""
    problems = []
    if not (fill or "").strip():
        return ["There was no code in the reply. Reply with YOUR PART inside one ```pine block."]
    declared = {m.group(1) for m in (_DECLARED.match(line.strip()) for line in fill.splitlines()) if m}
    for name in SIGNALS:
        if name not in declared:
            problems.append(f"{name} is not declared. End YOUR PART with {name} = <condition>.")
    if _STRATEGY_CALL.search(fill):
        problems.append("YOUR PART places or closes orders. Leave strategy.entry, strategy.exit and strategy.close to the template.")
    if len(fill.splitlines()) > FILL_LINES * 2:
        problems.append(f"YOUR PART is {len(fill.splitlines())} lines. Keep it under {FILL_LINES}.")
    return problems


def build(reply: str, root: str, chart: str) -> dict:
    """The script from one reply, or the problems to send back."""
    title, built, raw = parse_reply(reply)
    fill, dropped = clean_fill(raw)
    problems = fill_problems(fill)
    title = title or f"{root} {chart} Window Strategy"
    source = template(title, built, fill, root=root, windows=True) if not problems else ""
    return {"title": title, "built_from": built, "fill": fill, "dropped": dropped, "problems": problems, "source": source}

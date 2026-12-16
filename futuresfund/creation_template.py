"""The template every created strategy is written into (owner, 2026-12-04).

The desk writes the parts that must always be there: the version line, strategy(), the dollar stop and
take profit, the open-loss close, the session, and the entries with their exits. The strategy developer
fills in only the inputs and the signal logic, taken from the strategies in the strategy library, and
ends with two booleans, long_signal and short_signal. The desk's names are reserved, so the filled part
cannot declare them a second time, and a reply without code is asked for again once with the reason.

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
# Names the template declares. The filled part reads them and never declares them again.
RESERVED = (
    "pv", "stop_dollars", "tp_dollars", "use_trail", "trail_pct", "trail_step_amt", "trail_step_pct",
    "trail_min_dollars", "long_stop", "long_limit", "short_stop", "short_limit",
    "use_session", "sess_start_hr", "sess_start_mn", "sess_end_hr", "sess_end_mn",
    "sess_bar_hr", "sess_bar_mn", "sess_bar_t", "sess_clock_start", "sess_clock_end", "in_session",
)
SIGNALS = ("long_signal", "short_signal")
# delta_core.has_core finds the core by these names. Qwen4's first fill (Dec 4) built a real profile as
# prof_lookback and prof_rows and was sent back as not a delta volume breakout.
CORE_NAMES = ("Use these names so the desk recognises the core: the inputs profile_lookback, profile_rows and delta_min, "
              "the row arrays vol_up and vol_dn, and the POC delta poc_delta.")
EXAMPLE_CHARS = 3800
EXAMPLES = 2
FILL_LINES = 120
_DECLARED = re.compile(r"^(?:var\s+|varip\s+)?(?:(?:float|int|bool|string|color|series|simple|const)\s+)?([A-Za-z_]\w*)\s*=(?!=)")
_NOISE = re.compile(
    r"^\s*(?:plot\w*|label\.|line\.|box\.|table\.|alert\w*|bgcolor|fill|barcolor|hline|linefill\.)\b|"
    r"^\s*(?:var\s+)?(?:label|line|box|table|linefill)\s+\w+\s*=",
)
_STRATEGY_CALL = re.compile(r"\bstrategy\.(?:entry|exit|close|close_all|order|cancel|cancel_all)\s*\(")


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


def library_examples(root: str, *, count: int = EXAMPLES) -> list[dict]:
    """The best library strategies to learn from: one of the developers' focus first (creation_focus, an opening-range
    strategy), then the best for this instrument."""
    from futuresfund.creation_focus import has_core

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
        if need_core and not has_core(text):
            return False
        seen.add(name)
        picked.append({"file": name, "root": _root(row), "timeframe": row.get("timeframe"),
                       "net_profit": row.get("net_profit"), "win_rate": row.get("win_rate"),
                       "profit_factor": row.get("profit_factor"), "source": condensed(text)})
        return True

    target = str(root or "").upper()
    # The owner's own opening-range strategy comes first: it is the starting point, not a library result.
    from futuresfund.creation_focus import EXAMPLE_FILE
    from futuresfund.learn import LEARNING

    owners = LEARNING / EXAMPLE_FILE
    if owners.is_file():
        seen.add(EXAMPLE_FILE)
        picked.append({"file": EXAMPLE_FILE, "root": "NQ", "timeframe": "5m", "net_profit": None, "win_rate": None,
                       "profit_factor": None, "source": condensed(owners.read_text(encoding="utf-8", errors="replace"))})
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


def fill_prompt(root: str, chart: str, *, examples: list[dict] | None = None, problems: str = "", previous: str = "",
                reviews: list[dict] | None = None, revise: dict | None = None, timeframe: str = "5m") -> str:
    """Ask for the inputs and signal logic only. The desk's template holds everything else.

    reviews are the creation lessons that carry a loss review for this chart. revise is one draft engine 4 tested
    that made money but lost in a state the review found: the developer adds the guard to that draft's own part.
    """
    from futuresfund.creation_focus import CORE_NAMES, CORE_TEXT, GOAL, GUIDE, LABEL, next_family
    from futuresfund.strategy_team import _trend_line

    examples = library_examples(root) if examples is None else examples
    if revise:
        lines = [
            f"Revise YOUR PART of the draft below for {root} on the {chart} chart. Engine 4 tested it: {revise.get('result')}",
            "Its losses sit in the states below. Add the guard for the first one as inputs with minval and maxval, so the "
            "search can tune it or switch it off. Keep the rest of the signal logic as it is, and keep every input name.",
        ]
        lines += [f"- {line}" for line in (revise.get("findings") or [])[:2]]
        lines += [
            "The desk already wrote the version line, strategy(), the dollar stop and take profit, the session, and the entries "
            "and exits. You write only the part marked YOUR PART: the inputs and the signal logic.",
            f"The strategy keeps {CORE_TEXT}. {CORE_NAMES}",
        ]
        if not previous:
            previous_part = str(revise.get("fill") or "")
            if previous_part:
                lines += ["", "The draft's YOUR PART as engine 4 tested it:", "```pine", previous_part, "```"]
    else:
        lines = [
            f"Fill in the template below with {LABEL} for {root} on the {chart} chart.",
            "The desk already wrote the version line, strategy(), the dollar stop and take profit, the session, and the entries "
            "and exits. You write only the part marked YOUR PART: the inputs and the signal logic.",
            f"The strategy keeps {CORE_TEXT}. {CORE_NAMES}",
            GUIDE,
            GOAL,
            "This time write this kind of opening strategy, a different idea from the scripts before it: " + next_family(),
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
        "2. Every tunable value is input.int or input.float with minval and maxval.",
        "3. Do not declare these names; the template already does: " + ", ".join(RESERVED) + ".",
        "4. Do not write //@version, strategy(), strategy.entry, strategy.exit, strategy.close, or strategy.close_all.",
        "5. A signal needs at least two agreeing conditions, such as the range break and a confirmation. "
        "One trade a day at most, inside the opening window.",
        "6. Only Pine v5 built-ins (ta., math., array.), if/else and for loops. No request.security, plots, labels, tables or alerts.",
        f"7. Under {FILL_LINES} lines. Declare every name before it is used.",
        "",
        "Reply with Title: <a new title> on the first line, Built from: <the library scripts you used> on the second, "
        "then YOUR PART only, inside one ```pine block.",
        "",
        "The template:",
        "```pine",
        template("<title>", "<library scripts used>", "<YOUR PART>", root=root),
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


def template(title: str, built_from: str, fill: str, *, root: str = "ES") -> str:
    """The whole script: the desk's fixed parts around the developer's inputs and signals."""
    from futuresfund.contracts import POINT_VALUE

    root = str(root or "ES").upper()
    point = POINT_VALUE.get(root, 50)
    risk = _risk_for(root, point)
    safe_title = str(title or "Created strategy").replace('"', "'").strip()[:90]
    built = " ".join(str(built_from or "the strategy library").split())[:200]
    return "\n".join([
        "//@version=5",
        f"// Built from: {built}",
        f'strategy("{safe_title}", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, '
        "default_qty_value=1, pyramiding=0, process_orders_on_close=true, calc_on_every_tick=false)",
        risk,
        SESSION_INPUTS,
        SESSION_LOGIC,
        FILL_START,
        str(fill or "").rstrip(),
        ENTRIES,
        "",
    ])


def _risk_for(root: str, point: float) -> str:
    """The desk's risk block with this contract's opening stop and take profit ($50 and $100 on a micro chart)."""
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
    title = title or f"{root} {chart} Delta Volume Breakout"
    source = template(title, built, fill, root=root) if not problems else ""
    return {"title": title, "built_from": built, "fill": fill, "dropped": dropped, "problems": problems, "source": source}

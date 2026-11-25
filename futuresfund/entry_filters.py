"""Desk entry filters: on/off switches the researchers may turn on, each with values they may change.

The owner asked for these on 2026-11-08 after the trade study of 53,655 strategy trades: entries
taken with momentum in the trade's direction, away from 08:00-09:30 New York, won more often in both
halves of the year. A filter only blocks a new entry. It never opens a trade, and the script's own
exits stay as written.

Every switch is off by default, so a script with all of them off trades exactly as written. The
prepared copy of a script (strategy_team.prepare_backtest) gets the inputs and a guard on each
strategy.entry call. A script whose entries cannot be guarded is left as written.

The wait switch (owner, 2026-11-09) does not block anything: it moves each entry flt_wait_bars candles
later, in the signal's own direction, for a better price. In the study of 32,924 delta volume signals,
waiting one or two candles and then following the signal raised full-size profit and lowered drawdown in
both halves of the year, while choosing the direction from those candles lost money. The script's own
exit orders stay as they were placed on the signal bar. An entry inside a function only gets the guard.

Removed again (owner, 2026-11-12): scripts did better without them. prepare_backtest no longer adds them,
and remove_entry_filters takes them out of a copy that already has them (a run copy kept before that day),
so the prepared copy and every script that is handed out is the script as written with its values set.
"""

from __future__ import annotations

import re

GROUP = "Desk entry filters"
LONG_OK = "flt_long_ok"
SHORT_OK = "flt_short_ok"
MARK = "// Desk entry filters."

# The time windows are New York time, by the entry's fill (the signal bar's close). Each end is an hour
# and a minute input: the search clamps a name ending _hr to 0-23 and one ending _mn to 0-59.
_HOUR = "minval=0, maxval=23"
_MINUTE = "minval=0, maxval=59"

# (switch, what it does, [(value name, default, Pine input, extra arguments)])
FILTERS = [
    ("flt_rsi_on", "Filter: RSI past a level in the trade's direction", [
        ("flt_rsi_len", 14, "int", "minval=2, maxval=100"),
        ("flt_rsi_level", 70, "int", "minval=50, maxval=95"),
    ]),
    ("flt_bb_on", "Filter: close beyond the Bollinger band in the trade's direction", [
        ("flt_bb_len", 20, "int", "minval=5, maxval=200"),
        ("flt_bb_mult", 2.0, "float", "minval=0.5, maxval=4.0, step=0.1"),
    ]),
    ("flt_ema_on", "Filter: close stretched past the EMA by ATR in the trade's direction", [
        ("flt_ema_len", 9, "int", "minval=2, maxval=100"),
        ("flt_ema_atr", 2.0, "float", "minval=0.25, maxval=6.0, step=0.25"),
    ]),
    ("flt_pull_on", "Filter: RSI(14) in a pullback band (longs low, shorts the mirror)", [
        ("flt_pull_low", 30, "int", "minval=5, maxval=60"),
        ("flt_pull_high", 40, "int", "minval=10, maxval=70"),
    ]),
    ("flt_macd_on", "Filter: MACD histogram moving against the trade on the signal bar", []),
    ("flt_trend_on", "Filter: close on the trade's side of the trend EMA", [
        ("flt_trend_len", 200, "int", "minval=20, maxval=400"),
    ]),
    ("flt_bar_on", "Filter: signal bar closed against the trade", [
        ("flt_bar_level", 0.5, "float", "minval=0.1, maxval=1.0, step=0.1"),
    ]),
    ("flt_skip_on", "Filter: no entries in a New York time window", [
        ("flt_skip_from_hr", 8, "int", _HOUR),
        ("flt_skip_from_mn", 0, "int", _MINUTE),
        ("flt_skip_to_hr", 9, "int", _HOUR),
        ("flt_skip_to_mn", 30, "int", _MINUTE),
    ]),
    ("flt_only_on", "Filter: entries only in a New York time window", [
        ("flt_only_from_hr", 8, "int", _HOUR),
        ("flt_only_from_mn", 0, "int", _MINUTE),
        ("flt_only_to_hr", 9, "int", _HOUR),
        ("flt_only_to_mn", 0, "int", _MINUTE),
    ]),
    ("flt_wait_on", "Wait candles after the signal, then enter the signal's direction", [
        ("flt_wait_bars", 1, "int", "minval=1, maxval=5"),
    ]),
]

SWITCHES = [switch for switch, _label, _values in FILTERS]
VALUES = {name: switch for switch, _label, values in FILTERS for name, *_rest in values}
NAMES = set(SWITCHES) | set(VALUES)

_ENTRY = re.compile(r"^([ \t]*)strategy\.entry[ \t]*\(")
_DECLARATION = re.compile(r"(?m)^[ \t]*strategy[ \t]*\(")
_CONTRACTS = re.compile(r"(?m)^[ \t]*trade_contracts[ \t]*=.*$")


def is_filter_input(name: str) -> bool:
    return name in NAMES


def hidden(name: str, params: dict | None) -> bool:
    """A filter value the search leaves alone, because its switch is off."""
    switch = VALUES.get(name)
    return switch is not None and not bool((params or {}).get(switch))


def _input_line(name: str, default, kind: str, extra: str | None, title: str) -> str:
    value = f"{float(default):.2f}".rstrip("0").rstrip(".") if kind == "float" else str(default)
    if kind == "float" and "." not in value:
        value += ".0"
    return f'{name} = input.{kind}({value}, "{title}", {extra}, group="{GROUP}")'


_TITLES = {
    "flt_rsi_len": "RSI length",
    "flt_rsi_level": "RSI level (shorts use 100 minus it)",
    "flt_bb_len": "Bollinger length",
    "flt_bb_mult": "Bollinger width (standard deviations)",
    "flt_ema_len": "EMA length",
    "flt_ema_atr": "ATR(14) multiples past the EMA",
    "flt_pull_low": "Pullback RSI low (shorts use 100 minus it)",
    "flt_pull_high": "Pullback RSI high (shorts use 100 minus it)",
    "flt_trend_len": "Trend EMA length",
    "flt_bar_level": "How far against the trade the bar closed (0 middle, 1 at the end)",
    "flt_skip_from_hr": "Skip from hour (New York)",
    "flt_skip_from_mn": "Skip from minute",
    "flt_skip_to_hr": "Skip until hour (New York)",
    "flt_skip_to_mn": "Skip until minute",
    "flt_only_from_hr": "Only from hour (New York)",
    "flt_only_from_mn": "Only from minute",
    "flt_only_to_hr": "Only until hour (New York)",
    "flt_only_to_mn": "Only until minute",
    "flt_wait_bars": "Candles to wait after the signal",
}


def block(newline: str = "\n") -> str:
    """The inputs and the two guards, in Pine."""
    lines = [MARK + " Each is off until a researcher turns it on. All off trades exactly as written."]
    for switch, label, values in FILTERS:
        lines.append(f'{switch} = input.bool(false, "{label}", group="{GROUP}")')
        for name, default, kind, extra in values:
            lines.append(_input_line(name, default, kind, extra, _TITLES[name]))
    lines += [
        "flt_rsi = ta.rsi(close, flt_rsi_len)",
        "flt_pull_rsi = ta.rsi(close, 14)",
        "flt_bb_basis = ta.sma(close, flt_bb_len)",
        "flt_bb_dev = flt_bb_mult * ta.stdev(close, flt_bb_len)",
        "flt_ema = ta.ema(close, flt_ema_len)",
        "flt_atr = ta.atr(14)",
        "flt_macd_line = ta.ema(close, 12) - ta.ema(close, 26)",
        "flt_hist = flt_macd_line - ta.ema(flt_macd_line, 9)",
        "flt_trend = ta.ema(close, flt_trend_len)",
        "flt_range = high - low",
        "flt_clv = flt_range > 0 ? ((close - low) - (high - close)) / flt_range : 0.0",
        'flt_ny = hour(time_close, "America/New_York") * 60 + minute(time_close, "America/New_York")',
        "flt_skip_from = flt_skip_from_hr * 60 + flt_skip_from_mn",
        "flt_skip_to = flt_skip_to_hr * 60 + flt_skip_to_mn",
        "flt_only_from = flt_only_from_hr * 60 + flt_only_from_mn",
        "flt_only_to = flt_only_to_hr * 60 + flt_only_to_mn",
        "flt_in_skip = flt_skip_from <= flt_skip_to ? (flt_ny >= flt_skip_from and flt_ny < flt_skip_to) : (flt_ny >= flt_skip_from or flt_ny < flt_skip_to)",
        "flt_in_only = flt_only_from <= flt_only_to ? (flt_ny >= flt_only_from and flt_ny < flt_only_to) : (flt_ny >= flt_only_from or flt_ny < flt_only_to)",
        "flt_time_ok = (not flt_skip_on or not flt_in_skip) and (not flt_only_on or flt_in_only)",
        "// The entry the wait switch holds: its id, its direction (1 long, -1 short, 0 none) and its signal bar.",
        'var string flt_wait_id = ""',
        "var int flt_wait_dir = 0",
        "var int flt_wait_bar = 0",
        f"{LONG_OK} = flt_time_ok and (not flt_rsi_on or flt_rsi > flt_rsi_level) and (not flt_bb_on or close > flt_bb_basis + flt_bb_dev)"
        " and (not flt_ema_on or close - flt_ema > flt_ema_atr * flt_atr) and (not flt_pull_on or (flt_pull_rsi >= flt_pull_low and flt_pull_rsi <= flt_pull_high))"
        " and (not flt_macd_on or flt_hist < flt_hist[1]) and (not flt_trend_on or close > flt_trend) and (not flt_bar_on or flt_clv <= -flt_bar_level)",
        f"{SHORT_OK} = flt_time_ok and (not flt_rsi_on or flt_rsi < 100 - flt_rsi_level) and (not flt_bb_on or close < flt_bb_basis - flt_bb_dev)"
        " and (not flt_ema_on or flt_ema - close > flt_ema_atr * flt_atr) and (not flt_pull_on or (flt_pull_rsi <= 100 - flt_pull_low and flt_pull_rsi >= 100 - flt_pull_high))"
        " and (not flt_macd_on or flt_hist > flt_hist[1]) and (not flt_trend_on or close < flt_trend) and (not flt_bar_on or flt_clv >= flt_bar_level)",
    ]
    return newline.join(lines) + newline


def _call_end(text: str, start: int) -> int | None:
    """The index just past the closing parenthesis of the call that opens at start."""
    depth = 0
    quote = ""
    index = start
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote or char == "\n":
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "/" and text.startswith("//", index):
            newline = text.find("\n", index)
            index = len(text) if newline < 0 else newline
            continue
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return None


def _arguments(inner: str) -> list[str]:
    parts, depth, quote, current = [], 0, "", []
    for char in inner:
        if quote:
            current.append(char)
            if char == quote:
                quote = ""
            continue
        if char in "\"'":
            quote = char
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    if current:
        parts.append("".join(current).strip())
    return parts


def _entry_parts(call: str) -> tuple[str, str] | None:
    """The id and the direction arguments of a strategy.entry call."""
    inner = call[call.index("(") + 1:call.rindex(")")]
    args = _arguments(" ".join(inner.split()))
    named = {}
    for arg in args:
        found = re.match(r"^(\w+)\s*=(?!=)\s*(.+)$", arg)
        if found:
            named[found.group(1)] = found.group(2).strip()
    positional = [arg for arg in args if not re.match(r"^\w+\s*=(?!=)", arg)]
    entry_id = named.get("id") or (positional[0] if positional else None)
    direction = named.get("direction") or (positional[1] if len(positional) > 1 else None)
    if not entry_id or not direction:
        return None
    return entry_id.strip(), direction.strip()


def _guard(call: str) -> str | None:
    """The condition that lets this entry through, from its direction argument."""
    parts = _entry_parts(call)
    if parts is None:
        return None
    direction = parts[1]
    if direction == "strategy.long":
        return LONG_OK
    if direction == "strategy.short":
        return SHORT_OK
    return f"(({direction}) == strategy.long ? {LONG_OK} : {SHORT_OK})"


def _side(direction: str) -> str:
    if direction == "strategy.long":
        return "1"
    if direction == "strategy.short":
        return "-1"
    return f"(({direction}) == strategy.long ? 1 : -1)"


_FUNCTION_HEAD = re.compile(r"^[ \t]*[A-Za-z_]\w*[ \t]*\([^)]*\)[ \t]*=>[ \t]*$")


def _in_function(before: str, indent: str) -> bool:
    """True when a line after this text, at this indent, is inside a function's body."""
    level = len(indent.expandtabs(4))
    if level == 0:
        return False
    for line in reversed(before.splitlines()):
        if not line.strip() or line.lstrip().startswith("//"):
            continue
        lead = line[: len(line) - len(line.lstrip())]
        width = len(lead.expandtabs(4))
        if width < level:
            if _FUNCTION_HEAD.match(line):
                return True
            level = width
            if level == 0:
                return False
    return False


def guard_entries(text: str) -> tuple[str, int]:
    """Put each strategy.entry statement under the filter guard. Returns the text and how many were guarded."""
    newline = "\r\n" if "\r\n" in text else "\n"
    out: list[str] = []
    guarded = 0
    index = 0
    while index < len(text):
        line_end = text.find("\n", index)
        line_end = len(text) if line_end < 0 else line_end + 1
        line = text[index:line_end]
        found = _ENTRY.match(line)
        if found is None:
            out.append(line)
            index = line_end
            continue
        start = index + found.end() - 1
        end = _call_end(text, start)
        guard = _guard(text[start - len("strategy.entry"):end]) if end is not None else None
        if guard is None:
            out.append(line)
            index = line_end
            continue
        statement_end = text.find("\n", end)
        statement_end = len(text) if statement_end < 0 else statement_end + 1
        statement = text[index:statement_end]
        indent = found.group(1)
        step = "	" if "	" in indent else "    "
        if _in_function(text[:index], indent):
            body = "".join(
                (step + piece if piece.strip() else piece)
                for piece in statement.splitlines(keepends=True)
            )
            if not body.endswith("\n"):
                body += newline
            out.append(f"{indent}if {guard}{newline}{body}")
        else:
            # The wait switch holds the entry; with it off the entry runs as written.
            entry_id, direction = _entry_parts(text[start - len("strategy.entry"):end])
            inner = indent + step
            body = "".join(
                (step + step + piece if piece.strip() else piece)
                for piece in statement.splitlines(keepends=True)
            )
            if not body.endswith("\n"):
                body += newline
            out.append(
                f"{indent}if {guard}{newline}"
                f"{inner}if flt_wait_on{newline}"
                # A repeat of the signal while it waits keeps the first signal's count.
                f"{inner}{step}if flt_wait_dir != {_side(direction)}{newline}"
                f"{inner}{step}{step}flt_wait_id := {entry_id}{newline}"
                f"{inner}{step}{step}flt_wait_dir := {_side(direction)}{newline}"
                f"{inner}{step}{step}flt_wait_bar := bar_index{newline}"
                f"{inner}else{newline}{body}"
            )
        guarded += 1
        index = statement_end
    return "".join(out), guarded


_GUARD_LINE = re.compile(r"^([ \t]*)if[ \t]+(flt_long_ok|flt_short_ok|\(\(.*\)[ \t]*==[ \t]*strategy\.long[ \t]*\?[ \t]*flt_long_ok[ \t]*:[ \t]*flt_short_ok\))[ \t]*$")


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]


def remove_entry_filters(text: str) -> str:
    """The script without the desk entry filters: their inputs, the wait release, and the guard around each
    entry. Every switch was off by default, so a copy with all of them off trades the same without them.
    A script that never had them comes back as it is."""
    if not text or (MARK not in text and LONG_OK not in text):
        return text
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        # The inputs and helper lines, from the marker to the short guard's definition.
        if stripped.startswith(MARK):
            while index < len(lines) and not lines[index].strip().startswith(SHORT_OK + " ="):
                index += 1
            index += 1
            continue
        # The wait release at the end of the script.
        if stripped.startswith("// Desk entry filters: the entry the wait switch held"):
            index += 1
            while index < len(lines) and (lines[index].startswith(" ") or lines[index].startswith("\t") or lines[index].strip().startswith("if flt_wait_on and flt_wait_dir")):
                if not lines[index].strip():
                    break
                index += 1
            continue
        guard = _GUARD_LINE.match(line)
        if guard and index + 1 < len(lines):
            indent = guard.group(1)
            following = lines[index + 1]
            step = _indent(following)[len(indent):] or "    "
            if following.strip() == "if flt_wait_on":
                # if guard / if flt_wait_on / if flt_wait_dir ... (3 lines) / else / the entry, two steps in.
                cursor = index + 2
                while cursor < len(lines) and lines[cursor].strip() != "else":
                    cursor += 1
                cursor += 1
                deeper = indent + step + step
            else:
                cursor = index + 1
                deeper = indent + step
            while cursor < len(lines) and lines[cursor].strip() and lines[cursor].startswith(deeper):
                out.append(indent + lines[cursor][len(deeper):])
                cursor += 1
            index = cursor
            continue
        out.append(line)
        index += 1
    return newline.join(out)


def add_entry_filters(text: str) -> str:
    """The prepared copy with the desk entry filters. Already filtered, or no guardable entry, leaves it as it is."""
    if not text or LONG_OK + " =" in text:
        return text
    found = _DECLARATION.search(text)
    if found is None:
        return text
    guarded_text, guarded = guard_entries(text)
    if not guarded:
        return text
    newline = "\r\n" if "\r\n" in text else "\n"
    contracts = _CONTRACTS.search(guarded_text)
    if contracts is not None:
        anchor = contracts.end()
    else:
        end = _call_end(guarded_text, guarded_text.index("(", found.start()))
        if end is None:
            return text
        anchor = guarded_text.find("\n", end)
        anchor = len(guarded_text) if anchor < 0 else anchor
    anchor = guarded_text.find("\n", anchor)
    anchor = len(guarded_text) if anchor < 0 else anchor + 1
    lead = "" if guarded_text[anchor - 1:anchor] == "\n" else newline
    tail = guarded_text[anchor:]
    if not tail.endswith("\n"):
        tail += newline
    release = newline.join([
        "// Desk entry filters: the entry the wait switch held, flt_wait_bars candles after its signal, in the signal's direction.",
        "if flt_wait_on and flt_wait_dir != 0 and bar_index - flt_wait_bar >= flt_wait_bars",
        "    if strategy.position_size * flt_wait_dir <= 0",
        "        strategy.entry(flt_wait_id, flt_wait_dir > 0 ? strategy.long : strategy.short)",
        "    flt_wait_dir := 0",
    ]) + newline
    return guarded_text[:anchor] + lead + block(newline) + tail + release

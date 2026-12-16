"""Signals for the Confluence checklist (owner, 2026-12-14): a strategy's own entries turned into one number a bar,
and the checklist script that trades when several strategies agree. Pine text only: no engine and no files.

The owner asked the desk to "combine the signals of strategies to try to get a confluence for an entry. try various
numbers of signals agreeing to obtain the best entry for a trade that has a 100% win rate as its goal or at least
80%", as "a new feature in the application as well, so we can have ongoing research for strategies that have a
confluence checklist where multiple signals agree on a trade."

A member is one strategy version as the desk runs it (weekly_blend.run_text). member_block carries its code into a
checklist script unchanged, apart from a mechanical conversion: every name it declares gets a prefix (m1_, m2_ ...),
its settings become fixed values, its drawings and its exits are taken out, and each strategy.entry becomes
"cf1_sig := 1" (long) or "cf1_sig := -1" (short). The member runs as if it never holds a trade: every strategy.*
value it reads is the value a script with no trades has. So a signal depends on the bars alone, and one run of
probe_script gives it for every bar. checklist_script puts two to four members into the desk's created-strategy
template (creation_template) and enters when enough of them agree; the template's own dollar stop, target, session
close and daily close are the only exits.

Pine version 5 divides two whole-number constants without the remainder (5 / 2 is 2) and keeps the remainder when
one of them is a setting. So a decimal setting is written as a decimal (100 becomes 100.0) and a whole-number
setting as nz(47): Pine does not treat a function's answer as a constant, and the member's arithmetic stays as it
was. Version 6 divides and reads and/or differently, so a version 6 strategy is refused.

What a signal does not prove. It is not the member's backtest: a member that enters only when flat now also
signals while its own trade would be open, a wait counted from its last exit never applies (there is no exit), and
an entry armed by its last losing trade never fires. The conversion checks only the text. Whether TradingView and
the desk's engine accept the result, and agree on it, is checked where the script is run: pine_check.tv_problems,
the probe run, and TradingView itself.
"""

from __future__ import annotations

import re

# The hidden plots the engine reads back, by title (pinets_engine.run_pinets_plots).
PLOT_SIGNAL = "Signal {n}"
PLOT_LONGS, PLOT_SHORTS = "Agree long", "Agree short"

# A member of another Pine version cannot be carried into a version 5 script: whole numbers divide differently
# and and/or stop early in version 6.
PINE_VERSION = 5
# A checklist holds two to four members (owner: "various numbers of signals agreeing").
MOST_MEMBERS = 4
# The longest a signal may stay good, in bars: the checklist's "Bars a signal stays good" input ends here.
LONGEST_WINDOW = 50
# A member's name in an input title is cut here so the settings window stays readable.
NAME_CHARS = 60
# TradingView cuts a longer strategy title, and creation_template cuts at the same length.
TITLE_CHARS = 90
# A member's "bars since its signal" starts here, so it agrees with nothing until it has given a first signal.
NO_SIGNAL_YET = 1000000
# A break in the bars longer than this ends every signal's stay (confluence_search.BREAK_SECONDS is the same line).
BREAK_MINUTES = 30

# Words Pine reads by itself: its keywords, its types, and the variables and functions that need no prefix. A member
# that declares one of these as a script-wide name is refused, because the member's prefix on it would also land on
# Pine's own uses. Inside a function such a name stays as written: the function's own scope keeps it apart.
_PINE_WORDS = frozenset((
    "and", "or", "not", "if", "else", "for", "while", "switch", "to", "by", "in", "var", "varip", "type", "method",
    "import", "export", "true", "false", "na", "break", "continue", "series", "simple", "const", "enum", "int",
    "float", "bool", "string", "color", "line", "label", "box", "table", "linefill", "polyline", "array", "matrix",
    "map", "open", "high", "low", "close", "volume", "time", "time_close", "time_tradingday", "timenow", "bar_index",
    "last_bar_index", "last_bar_time", "hl2", "hlc3", "hlcc4", "ohlc4", "ask", "bid", "year", "month", "weekofyear",
    "dayofmonth", "dayofweek", "hour", "minute", "second", "nz", "fixnan", "timestamp", "alert", "alertcondition",
    "barcolor", "bgcolor", "fill", "hline", "indicator", "input", "library", "max_bars_back", "plot", "plotarrow",
    "plotbar", "plotcandle", "plotchar", "plotshape", "strategy",
))
# Pine's groups of names, always read with a dot (size.small, session.ismarket). A member's variable of the same
# name is only ever read without a dot, so it takes the prefix there and the dotted uses stay Pine's.
_PINE_GROUPS = frozenset((
    "adjustment", "backadjustment", "barmerge", "barstate", "chart", "currency", "display", "dividends", "earnings",
    "extend", "font", "format", "location", "log", "math", "order", "position", "request", "runtime", "scale",
    "session", "settlement_as_close", "shape", "size", "splits", "str", "syminfo", "ta", "text", "ticker",
    "timeframe", "xloc", "yloc",
))
# The type words of the objects a script draws. A variable of one of these types only holds a drawing.
_DRAWN_TYPES = ("table", "label", "box", "line", "linefill", "polyline")
# Calls that only draw or alert. A statement that is one of these calls is taken out.
_DRAW_CALLS = frozenset((
    "plot", "plotshape", "plotchar", "plotarrow", "plotcandle", "plotbar", "bgcolor", "barcolor", "fill", "hline",
    "alertcondition", "alert",
))
# A statement that starts with one of these draws on the chart or writes to the log, and is taken out too.
_DRAW_SPACES = ("table.", "label.", "box.", "line.", "linefill.", "polyline.", "log.")
# Calls that make a drawing. A variable declared with one keeps its name and becomes an empty drawing (na).
_DRAW_MAKERS = frozenset(f"{word}.{verb}" for word in _DRAWN_TYPES for verb in ("new", "copy"))
# Calls that change a list. A drawing statement that holds one stays as written, so the list keeps its length:
# nine library scripts trim a list of boxes with box.delete(array.shift(boxes)).
_LIST_CHANGES = frozenset(("push", "pop", "shift", "unshift", "insert", "remove", "clear", "set", "fill", "put"))
# Order calls other than strategy.entry. The checklist has its own exits, so a member's are taken out.
_ORDER_CALLS = frozenset(("strategy.exit", "strategy.close", "strategy.close_all", "strategy.cancel", "strategy.cancel_all"))
# What each strategy.* value reads for a script that never trades: flat, no entry price, no profit, no trades.
_READS = {
    "strategy.position_size": "pos", "strategy.position_avg_price": "avg", "strategy.openprofit": "zero",
    "strategy.netprofit": "zero", "strategy.opentrades": "cnt", "strategy.closedtrades": "cnt",
}
# The same for the values read with brackets: no closed trade means no profit, and no exit bar or time (na).
_READ_CALLS = {
    "strategy.closedtrades.profit": "nap", "strategy.closedtrades.exit_bar_index": "nai",
    "strategy.closedtrades.exit_time": "nai",
}
# The declarations of those values, in the order they are written at the top of a member's block.
_HELPERS = (("sig", "int {name} = 0"), ("pos", "float {name} = 0.0"), ("avg", "float {name} = na"),
            ("zero", "float {name} = 0.0"), ("cnt", "int {name} = 0"), ("nai", "int {name} = na"),
            ("nap", "float {name} = na"))
# Calls that turn a division's answer back into a whole number, so its remainder is not used.
_WHOLE_AGAIN = frozenset(("int", "math.floor", "math.ceil", "math.round"))
_SETS = frozenset((":=", "+=", "-=", "*=", "/=", "%="))
_UNEVEN = ("The script divides {top} by {bottom}, two whole numbers one of which is a setting, and hands the answer with "
           "its remainder to a ta.* function. TradingView takes whole-number lengths only, so the desk's engine and "
           "TradingView would not run the same script.")
# Every strategy.* name the conversion knows what to do with. Any other name refuses the script.
_KNOWN_STRATEGY = frozenset(_READS) | frozenset(_READ_CALLS) | _ORDER_CALLS | frozenset((
    "strategy.entry", "strategy.long", "strategy.short", "strategy.fixed", "strategy.commission.cash_per_contract",
    "strategy.direction.long", "strategy.direction.short", "strategy.direction.all",
))

# The //@version=5 line. It is a comment to Pine's reader, so it is read here before the comments are dropped.
_VERSION = re.compile(r"(?m)^[ \t]*//[ \t]*@version[ \t]*=[ \t]*(\d+)")
# One piece of a script. A comment and a string come first, so a // inside quotes stays text and a quote inside a
# comment stays a comment; the last choice takes any single character, so no character of the script is lost.
_TOKEN = re.compile(
    r"""(?P<comment>//[^\r\n]*)
      | (?P<string>"(?:\\[^\r\n]|[^"\\\r\n])*"?|'(?:\\[^\r\n]|[^'\\\r\n])*'?)
      | (?P<color>\#[0-9A-Fa-f]+)
      | (?P<number>(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)
      | (?P<name>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)
      | (?P<newline>\r\n|\n|\r)
      | (?P<space>[ \t]+)
      | (?P<op>:=|==|!=|<=|>=|=>|\+=|-=|\*=|/=|%=|.)""",
    re.X | re.S,
)
# A setting's default written as a whole number (47, -3) or as any number (1.5, .5, 1e3): they are fixed differently.
_WHOLE_NUMBER = re.compile(r"-?[ \t]*[0-9]+")
_DECIMAL_NUMBER = re.compile(r"-?[ \t]*(?:[0-9]+\.[0-9]*|\.[0-9]+|[0-9]+)(?:[eE][+-]?[0-9]+)?")


class ConversionError(ValueError):
    """The script cannot be a checklist member. The message says why in plain words."""


def pine_version(text: str) -> int | None:
    """The number on the script's //@version line, or None when it has none."""
    found = _VERSION.search(text or "")
    return int(found.group(1)) if found else None


def tokens(text: str) -> list[tuple[str, str]]:
    """The script as (kind, piece) pairs that join back to the same text, character for character.

    Kinds: comment (// to the end of the line), string, color (#hex), number, name (an identifier with its dots, such
    as ta.sma or strategy.closedtrades.profit), op (:= == != <= >= => += -= *= /= %= or one character), space and
    newline.
    """
    return [(found.lastgroup, found.group()) for found in _TOKEN.finditer(text or "")]


# --------------------------------------------------------------------------- reading the pieces

def _text(found: list[tuple[str, str]]) -> str:
    return "".join(piece for _kind, piece in found)


def _code(found: list[tuple[str, str]]) -> list[int]:
    """Where the pieces that are not white space sit."""
    return [index for index, (kind, _piece) in enumerate(found) if kind not in ("space", "newline")]


def _after(found: list[tuple[str, str]], at: int | None) -> int | None:
    """Where the next piece after `at` that is not white space sits."""
    if at is None:
        return None
    for index in range(at + 1, len(found)):
        if found[index][0] not in ("space", "newline"):
            return index
    return None


def _before(found: list[tuple[str, str]], at: int) -> int | None:
    for index in range(at - 1, -1, -1):
        if found[index][0] not in ("space", "newline"):
            return index
    return None


def _closing(found: list[tuple[str, str]], at: int | None) -> int | None:
    """Where the bracket opened at `at` closes."""
    if at is None:
        return None
    depth = 0
    for index in range(at, len(found)):
        kind, piece = found[index]
        if kind != "op":
            continue
        if piece in ("(", "["):
            depth += 1
        elif piece in (")", "]"):
            depth -= 1
            if depth == 0:
                return index
    return None


def _is(found: list[tuple[str, str]], at: int | None, piece: str) -> bool:
    return at is not None and found[at] == ("op", piece)


def _flat(found: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The pieces on one line: each line break with its indentation becomes one space, and the ends are trimmed."""
    out: list[tuple[str, str]] = []
    for kind, piece in found:
        if kind in ("space", "newline"):
            if out and out[-1][0] != "space":
                out.append(("space", " "))
        else:
            out.append((kind, piece))
    while out and out[-1][0] == "space":
        out.pop()
    return out


def _arguments(found: list[tuple[str, str]], opened: int, closed: int, generics: bool = False) -> list[list[tuple[str, str]]]:
    """The arguments between two brackets, split at the commas that belong to those brackets.

    With generics, a comma inside array<...>, matrix<...> or map<...> does not split: a function's parameter list
    may name such a type.
    """
    out: list[list[tuple[str, str]]] = [[]]
    depth = angle = 0
    for index in range(opened + 1, closed):
        kind, piece = found[index]
        if kind == "op":
            if piece in ("(", "["):
                depth += 1
            elif piece in (")", "]"):
                depth -= 1
            elif generics and piece == "<" and (angle or _list_type_before(found, index)):
                angle += 1
            elif generics and piece == ">" and angle:
                angle -= 1
            elif piece == "," and depth == 0 and angle == 0:
                out.append([])
                continue
        out[-1].append((kind, piece))
    return [piece for piece in out if _code(piece)]


def _list_type_before(found: list[tuple[str, str]], at: int) -> bool:
    before = _before(found, at)
    return before is not None and found[before] in (("name", "array"), ("name", "matrix"), ("name", "map"))


def _named(argument: list[tuple[str, str]]) -> tuple[str, list[tuple[str, str]]]:
    """(name, value) of a named argument; ("", the argument) when it has no name."""
    code = _code(argument)
    if len(code) >= 2 and argument[code[0]][0] == "name" and argument[code[1]] == ("op", "="):
        return argument[code[0]][1], argument[code[1] + 1:]
    return "", argument


def _call(found: list[tuple[str, str]]) -> tuple[str, int, int] | None:
    """(name, opening bracket, closing bracket) when the whole statement is one call with nothing after it."""
    code = _code(found)
    if len(code) < 3 or found[code[0]][0] != "name" or not _is(found, code[1], "("):
        return None
    closed = _closing(found, code[1])
    return (found[code[0]][1], code[1], closed) if closed == code[-1] else None


def _assigned(found: list[tuple[str, str]]) -> tuple[int, str] | None:
    """(where, "=" or ":=") for the first = or := outside brackets: the statement declares or changes a variable."""
    depth = 0
    for index, (kind, piece) in enumerate(found):
        if kind != "op":
            continue
        if piece in ("(", "["):
            depth += 1
        elif piece in (")", "]"):
            depth -= 1
        elif depth == 0 and piece in ("=", ":="):
            return index, piece
        elif depth == 0 and piece == "=>":
            return None
    return None


# --------------------------------------------------------------------------- statements and what they declare

def _statements(found: list[tuple[str, str]]) -> list[dict]:
    """The script's statements in order, without comments and blank lines: [{"indent", "tokens"}].

    A line starts a statement exactly when it is outside brackets and its indentation is a multiple of four spaces
    (checked on all 41,821 code lines of the library, 2026-12-14). Any other line continues the statement above and
    keeps its own indentation in that statement's tokens.
    """
    out: list[dict] = []
    depth = 0
    lines: list[list[tuple[str, str]]] = [[]]
    for kind, piece in found:
        if kind == "newline":
            lines.append([])
        elif kind != "comment":
            lines[-1].append((kind, piece))
    for line in lines:
        while line and line[-1][0] == "space":
            line.pop()
        if not line:
            continue
        lead = line[0][1] if line[0][0] == "space" else ""
        indent = len(lead.expandtabs(4))
        body = line[1:] if lead else line
        if out and (depth > 0 or indent % 4):
            out[-1]["tokens"] += [("newline", "\n")] + line
        else:
            out.append({"indent": indent, "tokens": body})
        for token_kind, piece in body:
            if token_kind == "op" and piece in ("(", "["):
                depth += 1
            elif token_kind == "op" and piece in (")", "]"):
                depth = max(0, depth - 1)
    return out


def _parents(statements: list[dict]) -> list[int | None]:
    """For each statement, the statement whose block it sits in (None at the top level)."""
    out: list[int | None] = []
    open_blocks: list[int] = []
    for index, statement in enumerate(statements):
        while open_blocks and statements[open_blocks[-1]]["indent"] >= statement["indent"]:
            open_blocks.pop()
        out.append(open_blocks[-1] if open_blocks else None)
        open_blocks.append(index)
    return out


def _function(statement: dict) -> tuple[str, int, int] | None:
    """(name, opening bracket, closing bracket) of a function definition: name(parameters) => at the top level."""
    found = statement["tokens"]
    code = _code(found)
    if statement["indent"] or len(code) < 4 or found[code[0]][0] != "name" or not _is(found, code[1], "("):
        return None
    name = found[code[0]][1]
    closed = _closing(found, code[1])
    if "." in name or name in ("if", "for", "while", "switch") or not _is(found, _after(found, closed), "=>"):
        return None
    return name, code[1], closed


def _last_name(found: list[tuple[str, str]]) -> int | None:
    """Where the last plain name sits: in "var float x" or "array<float> x" that is the variable declared."""
    for index in range(len(found) - 1, -1, -1):
        kind, piece = found[index]
        if kind in ("space", "newline"):
            continue
        return index if kind == "name" and "." not in piece else None
    return None


def _parameters(found: list[tuple[str, str]], opened: int, closed: int) -> list[str]:
    out = []
    for argument in _arguments(found, opened, closed, generics=True):
        equals = _assigned(argument)
        at = _last_name(argument[:equals[0]] if equals else argument)
        if at is not None:
            out.append(argument[at][1])
    return out


def _declares(statement: dict) -> list[tuple[str, bool]]:
    """(name, local) for each name the statement declares: a variable, the names of a tuple, a loop's variables, a
    type, or a function and its parameters. local is True for a parameter, which only its own function can see."""
    found = statement["tokens"]
    code = _code(found)
    first = found[code[0]]
    function = _function(statement)
    if function:
        name, opened, closed = function
        return [(name, False)] + [(parameter, True) for parameter in _parameters(found, opened, closed)]
    if first == ("name", "type"):
        return [(found[code[1]][1], False)] if len(code) > 1 and found[code[1]][0] == "name" else []
    if first == ("name", "for"):
        out = []
        for index in code[1:]:
            kind, piece = found[index]
            if (kind, piece) in (("op", "="), ("name", "in")):
                break
            if kind == "name" and "." not in piece and piece != "_":
                out.append((piece, False))
        return out
    if first == ("op", "["):
        closed = _closing(found, code[0])
        if closed is None or not _is(found, _after(found, closed), "="):
            return []
        return [(found[index][1], False) for index in range(code[0] + 1, closed)
                if found[index][0] == "name" and "." not in found[index][1] and found[index][1] != "_"]
    equals = _assigned(found)
    if first[0] != "name" or first[1] in ("if", "else", "while", "switch") or equals is None or equals[1] != "=":
        return []
    at = _last_name(found[:equals[0]])
    return [(found[at][1], False)] if at is not None else []


def _within(index: int, parents: list[int | None], functions: list) -> bool:
    """True when the statement is a function definition or sits in a function's body."""
    at: int | None = index
    while at is not None:
        if functions[at]:
            return True
        at = parents[at]
    return False


def _declared_names(statements: list[dict], parents: list[int | None], inside_function: list[bool]) -> set[str]:
    """Every name the member declares that takes its prefix.

    A type's fields are not names: they are only ever read after a dot, and each field's own name gets the token
    kind "field" so the renaming leaves it alone. A name Pine reads by itself (close, time, type) stays as written
    when a function declares it for itself, and refuses the script when it is declared for the whole script.
    """
    out: set[str] = set()
    for index, statement in enumerate(statements):
        parent = parents[index]
        if parent is not None and statements[parent]["tokens"][0] == ("name", "type"):
            found = statement["tokens"]
            equals = _assigned(found)
            at = _last_name(found[:equals[0]] if equals else found)
            if at is not None:
                found[at] = ("field", found[at][1])
            continue
        for name, local in _declares(statement):
            if name not in _PINE_WORDS:
                out.add(name)
            elif not (local or (inside_function[index] and not _function(statement))):
                raise ConversionError(f'The script declares its own "{name}", a name Pine already uses, so the member\'s '
                                      "prefix on it would also change Pine's own.")
    return out


# --------------------------------------------------------------------------- what cannot be converted

def _refuse(statements: list[dict], inside_function: list[bool]) -> None:
    """Raise ConversionError for what a checklist cannot carry: libraries, methods, entries that are not one
    statement of their own, and any strategy.* value the conversion has no reading for."""
    for index, statement in enumerate(statements):
        found = statement["tokens"]
        code = _code(found)
        first = found[code[0]]
        if first[0] == "name" and first[1] in ("import", "export", "method"):
            reason = {"import": "it imports a library", "export": "it is a library (export)",
                      "method": "it declares a method"}[first[1]]
            raise ConversionError(f"The script cannot be a checklist member: {reason}.")
        for at in code:
            kind, piece = found[at]
            if kind != "name":
                continue
            if piece == "varip":
                raise ConversionError("The script keeps a value between ticks (varip), which a backtest cannot follow.")
            if piece in ("strategy", "input") and _is(found, _after(found, at), "."):
                raise ConversionError(f"A {piece} call is written with a space before its dot, which the conversion does not read.")
            if not piece.startswith("strategy."):
                continue
            if piece == "strategy.order":
                raise ConversionError("The script places orders with strategy.order, which has no single entry signal.")
            if piece.startswith("strategy.risk."):
                if at != code[0]:
                    raise ConversionError(f"{piece} is used inside another statement.")
                continue
            if piece not in _KNOWN_STRATEGY:
                raise ConversionError(f"The script reads {piece}, and the checklist has no value for it when no trade is ever open.")
            if piece in _READ_CALLS and not _is(found, _after(found, at), "("):
                raise ConversionError(f"{piece} is read without its brackets.")
            if piece == "strategy.entry":
                if _call(found) is None or at != code[0]:
                    raise ConversionError("A strategy.entry shares its statement with other code, so it is not one signal.")
                if inside_function[index]:
                    raise ConversionError("A strategy.entry sits inside a function, where a signal cannot be set.")


def _entry(found: list[tuple[str, str]], call: tuple[str, int, int]) -> tuple[int, list[tuple[str, str]]]:
    """(1 for a long entry or -1 for a short one, the pieces of its when= condition if it has one)."""
    position = 0
    direction: list[tuple[str, str]] = []
    when: list[tuple[str, str]] = []
    for argument in _arguments(found, call[1], call[2]):
        name, value = _named(argument)
        if name in ("stop", "limit"):
            raise ConversionError(f"A strategy.entry waits at a price ({name}=): it is a pending order, not a signal on its bar.")
        if name == "direction" or (not name and position == 1):
            direction = value
        if name == "when":
            when = _flat(value)
        if not name:
            position += 1
    if position > 3:
        raise ConversionError("A strategy.entry gives a limit or stop price: it is a pending order, not a signal on its bar.")
    side = _text(_flat(direction))
    if side not in ("strategy.long", "strategy.short"):
        raise ConversionError("A strategy.entry works its direction out while the script runs; a signal needs "
                              "strategy.long or strategy.short written out.")
    return (1 if side == "strategy.long" else -1), when


# --------------------------------------------------------------------------- settings and strategy values

def _one_value(found: list[tuple[str, str]]) -> bool:
    """True when the pieces are one value that needs no brackets around it: a single piece, a signed number, or
    one call."""
    code = _code(found)
    if len(code) == 1:
        return True
    if len(code) == 2 and found[code[0]] == ("op", "-") and found[code[1]][0] == "number":
        return True
    return bool(found[code[0]][0] == "name" and _is(found, code[1], "(") and _closing(found, code[1]) == code[-1])


def _setting(kind: str, default: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """An input's default as a fixed value that divides the way the input did.

    Pine 5 drops the remainder only when it divides two whole-number constants. A whole-number setting is therefore
    written inside nz(), whose answer is not a constant, and a decimal setting written as a whole number gets ".0".
    """
    value = _flat(default)
    text = _text(value)
    whole = _WHOLE_NUMBER.fullmatch(text) is not None
    if kind in ("int", "time") or (kind == "" and whole):
        return [("name", "nz"), ("op", "(")] + value + [("op", ")")]
    if kind in ("float", "price"):
        if whole:
            return value[:-1] + [("number", value[-1][1] + ".0")]
        if _DECIMAL_NUMBER.fullmatch(text):
            return value
        return [("name", "float"), ("op", "(")] + value + [("op", ")")]
    return value if _one_value(value) else [("op", "(")] + value + [("op", ")")]


def _fixed_settings(found: list[tuple[str, str]], dropped: dict) -> list[tuple[str, str]]:
    """The pieces with every input call replaced by its default value."""
    out: list[tuple[str, str]] = []
    index = 0
    while index < len(found):
        kind, piece = found[index]
        if kind == "name" and (piece == "input" or piece.startswith("input.")):
            opened = _after(found, index)
            closed = _closing(found, opened) if _is(found, opened, "(") else None
            if closed is None:
                raise ConversionError(f"{piece} is used without a complete call, so its value cannot be fixed.")
            default: list[tuple[str, str]] = []
            for position, argument in enumerate(_arguments(found, opened, closed)):
                name, value = _named(argument)
                if name == "defval" or (not name and position == 0):
                    default = value
            if not _code(default):
                raise ConversionError(f"An {piece} call has no default value to fix in the code.")
            out += _setting(piece.partition(".")[2], default)
            dropped["inputs"] += 1
            index = closed + 1
            continue
        out.append((kind, piece))
        index += 1
    return out


def _flat_reads(found: list[tuple[str, str]], number: int) -> list[tuple[str, str]]:
    """The pieces with every strategy.* value replaced by what it reads when no trade was ever taken.

    A value read with brackets (strategy.closedtrades.profit(...)) goes with its brackets. The names put in have the
    kind "desk", so the renaming never takes them for the member's own.
    """
    out: list[tuple[str, str]] = []
    index = 0
    while index < len(found):
        kind, piece = found[index]
        if kind == "name" and piece in _READ_CALLS:
            closed = _closing(found, _after(found, index))
            if closed is None:
                raise ConversionError(f"{piece} is read without its closing bracket.")
            out.append(("desk", f"cf{number}_{_READ_CALLS[piece]}"))
            index = closed + 1
            continue
        out.append(("desk", f"cf{number}_{_READS[piece]}") if kind == "name" and piece in _READS else (kind, piece))
        index += 1
    return out


# --------------------------------------------------------------------------- the member's block

def member_block(run_text: str, number: int) -> dict:
    """One strategy as a checklist member: its code under the prefix m<number>_ with its entries as a signal.

    Returns {"code", "signal", "prefix", "max_bars_back", "lines", "dropped", "on_close"}: the code declares the
    int "cf<number>_sig" (1 on a bar that reaches a long entry, -1 a short one, 0 otherwise) and has no order, no
    input and no comment. Its drawing statements are gone too, except one that sits inside another statement or
    also changes a list. on_close says whether the member's own orders fill on the bar's close. Raises
    ConversionError with the reason when the script cannot be converted.
    """
    number = int(number)
    if number < 1:
        raise ValueError("A member's number starts at 1.")
    # A file saved with a byte-order mark starts with one invisible character, which is not Pine.
    run_text = str(run_text or "").lstrip("\ufeff")
    version = pine_version(run_text)
    if version != PINE_VERSION:
        said = f"is Pine version {version}" if version else "has no //@version line"
        raise ConversionError(f"The script {said}. A checklist is a version {PINE_VERSION} script, and whole numbers "
                              "divide differently between versions, so only a version 5 strategy can be a member.")
    prefix = f"m{number}_"
    statements = _statements(tokens(run_text))
    header = _take_declaration(statements)
    parents = _parents(statements)
    functions = [_function(statement) for statement in statements]
    inside_function = [_within(index, parents, functions) for index in range(len(statements))]
    _refuse(statements, inside_function)
    declared = _declared_names(statements, parents, inside_function)
    dropped = {"drawings": 0, "orders": 0, "inputs": 0}
    gone = _convert_statements(statements, number, dropped)
    _keep_blocks_whole(statements, parents, functions, gone, number)
    own_functions = {function[0] for function in functions if function}
    lines = []
    for index, statement in enumerate(statements):
        if gone[index]:
            continue
        found = _flat_reads(_fixed_settings(statement["tokens"], dropped), number)
        found = _renamed(found, declared, prefix, own_functions, functions[index] is not None)
        lines.append(" " * statement["indent"] + _text(found))
    body = "\n".join(lines)
    helpers = [form.format(name=f"cf{number}_{key}") for key, form in _HELPERS
               if key == "sig" or re.search(rf"\bcf{number}_{key}\b", body)]
    code = "\n".join(helpers + lines)
    _check(code, number)
    return {"code": code, "signal": f"cf{number}_sig", "prefix": prefix, "max_bars_back": header["max_bars_back"],
            "lines": code.count("\n") + 1, "dropped": dropped, "on_close": header["on_close"]}


def _take_declaration(statements: list[dict]) -> dict:
    """Take the strategy() declaration out of the statements. Returns its max_bars_back and whether orders fill on
    the bar's close."""
    for index, statement in enumerate(statements):
        found = statement["tokens"]
        code = _code(found)
        if found[code[0]] != ("name", "strategy") or len(code) < 2 or not _is(found, code[1], "("):
            continue
        closed = _closing(found, code[1])
        if closed is None:
            break
        out = {"max_bars_back": None, "on_close": False}
        for argument in _arguments(found, code[1], closed):
            name, value = _named(argument)
            text = _text(_flat(value))
            if name == "max_bars_back" and text.isdigit():
                out["max_bars_back"] = int(text)
            if name == "process_orders_on_close":
                out["on_close"] = text == "true"
        del statements[index]
        return out
    raise ConversionError("The script has no strategy() declaration, so it has no entries to read.")


def _convert_statements(statements: list[dict], number: int, dropped: dict) -> list[bool]:
    """Turn entries into signals and mark the statements to take out: the member's exits and its drawings.

    Returns one flag per statement, True for a statement that goes. A drawing's declaration stays as an empty
    drawing, so a later statement that passes the name on still reads a value.
    """
    signal = ("desk", f"cf{number}_sig")
    gone = [False] * len(statements)
    sides: dict[int, int] = {}
    only = 0
    drawn: set[str] = set()
    for index, statement in enumerate(statements):
        found = statement["tokens"]
        call = _call(found)
        head = call[0] if call else ""
        if head == "strategy.entry":
            side, when = _entry(found, call)
            value = [("number", "1")] if side > 0 else [("op", "-"), ("number", "1")]
            if when:
                # when= is the entry's own condition: the signal is set only on a bar where it holds.
                value = [("op", "(")] + when + [("op", ")"), ("space", " "), ("op", "?"), ("space", " ")] + value + [
                    ("space", " "), ("op", ":"), ("space", " "), signal]
            statement["tokens"] = [signal, ("space", " "), ("op", ":="), ("space", " ")] + value
            sides[index] = side
        elif head in _ORDER_CALLS or head.startswith("strategy.risk."):
            gone[index] = True
            dropped["orders"] += 1
            if head == "strategy.risk.allow_entry_in":
                # The last rule set is the one that holds (weekly_blend.on_side writes the desk's at the end).
                allowed = [_text(_flat(_named(argument)[1])) for argument in _arguments(found, call[1], call[2])]
                if allowed[:1] not in (["strategy.direction.long"], ["strategy.direction.short"], ["strategy.direction.all"]):
                    raise ConversionError("strategy.risk.allow_entry_in works its side out while the script runs, so the "
                                          "side of the signal is not known from the text.")
                only = {"strategy.direction.long": 1, "strategy.direction.short": -1}.get(allowed[0], 0)
        elif head in _DRAW_CALLS or head.startswith(_DRAW_SPACES) or ("." in head and head.split(".")[0] in drawn):
            if not _changes_a_list(found, call[1]):
                gone[index] = True
                dropped["drawings"] += 1
        else:
            gone[index] = _drawing_variable(statement, drawn, dropped)
    for index, side in sides.items():
        # strategy.risk.allow_entry_in lets one side open trades; the other side's entry never gives a signal.
        if only and side != only:
            gone[index] = True
    for index, statement in enumerate(statements):
        if not gone[index]:
            _refuse_read_back(statement["tokens"], drawn)
    return gone


def _changes_a_list(found: list[tuple[str, str]], opened: int) -> bool:
    """True when a call's arguments hold a call that changes a list, such as array.shift(boxes)."""
    return any(kind == "name" and "." in piece and piece.rsplit(".", 1)[1] in _LIST_CHANGES and _is(found, _after(found, index), "(")
               for index, (kind, piece) in enumerate(found) if index > opened)


def _refuse_read_back(found: list[tuple[str, str]], drawn: set[str]) -> None:
    """Raise ConversionError when a statement reads a value back from a drawing: the drawings are taken out, so
    that value would be missing and the signal would silently change."""
    for kind, piece in found:
        parts = piece.split(".")
        if kind == "name" and len(parts) > 1 and (parts[0] in _DRAWN_TYPES or parts[0] in drawn) and parts[-1].startswith("get_"):
            raise ConversionError(f"The script reads a value back from a drawing ({piece}). A member's drawings are "
                                  "taken out, so that value would be missing.")


def _drawing_variable(statement: dict, drawn: set[str], dropped: dict) -> bool:
    """Handle a statement that declares or changes a variable holding a drawing. Returns True when it goes.

    "p = plot(...)" and "lbl := label.new(...)" go. A declaration of a drawing keeps its name and becomes an empty
    drawing ("var table t = na"), with the type word written in when the declaration has none.
    """
    found = statement["tokens"]
    assigned = _assigned(found)
    if assigned is None or found[_code(found)[0]] == ("name", "for"):
        return False
    at, sign = assigned
    right = _after(found, at)
    maker = found[right][1] if right is not None and found[right][0] == "name" and _is(found, _after(found, right), "(") else ""
    if sign == ":=":
        if maker in _DRAW_MAKERS:
            dropped["drawings"] += 1
            return True
        return False
    name_at = _last_name(found[:at])
    if name_at is None:
        return False
    if maker in _DRAW_CALLS:
        dropped["drawings"] += 1
        return True
    words = [piece for kind, piece in found[:name_at] if kind not in ("space", "newline")]
    typed = next((word for word in words if word in _DRAWN_TYPES), "")
    if any(word != "var" and word not in _DRAWN_TYPES for word in words) or not (typed or maker in _DRAW_MAKERS):
        # A list of drawings ("array<box> x", "label[] x") is a list, not a drawing: it stays as written.
        return False
    drawn.add(found[name_at][1])
    if _text(_flat(found[at + 1:])) == "na":
        return False
    type_word = [] if typed else [("name", maker.split(".")[0]), ("space", " ")]
    statement["tokens"] = found[:name_at] + type_word + [found[name_at], ("space", " "), ("op", "="), ("space", " "), ("name", "na")]
    dropped["drawings"] += 1
    return False


def _keep_blocks_whole(statements: list[dict], parents: list[int | None], functions: list, gone: list[bool], number: int) -> None:
    """Put a statement that does nothing where taking statements out would leave a block empty, or a function
    without its last statement (the value it returns)."""
    children: dict[int, list[int]] = {}
    for index, parent in enumerate(parents):
        if parent is not None:
            children.setdefault(parent, []).append(index)
    count = 0
    for parent, inside in children.items():
        keep = None
        if all(gone[index] for index in inside):
            keep = inside[0]
        elif functions[parent] and gone[inside[-1]]:
            keep = inside[-1]
        if keep is None:
            continue
        count += 1
        gone[keep] = False
        statements[keep]["tokens"] = [("name", "int"), ("space", " "), ("desk", f"cf{number}_skip{count}"), ("space", " "),
                                      ("op", "="), ("space", " "), ("number", "0")]


def _renamed(found: list[tuple[str, str]], declared: set[str], prefix: str, own_functions: set[str],
             is_function: bool) -> list[tuple[str, str]]:
    """The pieces with the member's prefix on every name it declares.

    Left alone: a name after a dot (a field or a method), a type's own field names, text inside quotes, and the
    name of a named argument (length=14), unless the call is to one of the member's own functions or the brackets
    are a function definition's parameter list, where that name is a parameter the member declared.
    """
    out = list(found)
    brackets: list[bool] = []       # for each open bracket: may a "name =" inside it take the prefix
    first_bracket = True
    for index, (kind, piece) in enumerate(found):
        if kind == "op" and piece in ("(", "["):
            before = _before(found, index)
            callee = found[before][1] if before is not None and found[before][0] == "name" else ""
            brackets.append(piece == "(" and (callee in own_functions or (is_function and first_bracket)))
            first_bracket = False
            continue
        if kind == "op" and piece in (")", "]"):
            if brackets:
                brackets.pop()
            continue
        first, dot, _rest = piece.partition(".")
        if kind != "name" or first not in declared or (dot and first in _PINE_GROUPS):
            continue
        if _is(found, _before(found, index), "."):
            continue
        if brackets and not brackets[-1] and _is(found, _after(found, index), "="):
            continue
        out[index] = (kind, prefix + piece)
    return out


def _check(code: str, number: int) -> None:
    """Raise ConversionError when the converted code still holds something a member's block must not: an order, a
    strategy.* value, an input, a comment or a script-wide name without the member's prefix, or when it never sets
    the signal."""
    found = tokens(code)
    for kind, piece in found:
        if kind == "comment":
            raise ConversionError("A comment is left in the converted code.")
        if kind != "name":
            continue
        if piece.startswith("strategy.") and piece not in ("strategy.long", "strategy.short"):
            if piece in _ORDER_CALLS or piece.startswith(("strategy.entry", "strategy.risk.")):
                raise ConversionError(f"{piece} is used inside another statement or a function, so it cannot be taken out.")
            raise ConversionError(f"The script uses {piece} as a value, which a block without orders cannot keep.")
        if piece == "input" or piece.startswith("input."):
            raise ConversionError("An input is left in the converted code.")
    if not any(found[index:index + 3] == [("name", f"cf{number}_sig"), ("space", " "), ("op", ":=")] for index in range(len(found))):
        raise ConversionError("The script has no strategy.entry the checklist can read as a signal.")
    statements = _statements(found)
    functions = [_function(statement) for statement in statements]
    parents = _parents(statements)
    for index, statement in enumerate(statements):
        parent = parents[index]
        if parent is not None and (_within(index, parents, functions) or statements[parent]["tokens"][0] == ("name", "type")):
            # A function's own names and a type's fields are seen only there: they need no prefix.
            continue
        for name, local in _declares(statement):
            if not local and not name.startswith((f"m{number}_", f"cf{number}_")):
                raise ConversionError(f'The name "{name}" was left without the member\'s prefix.')
    _check_engines_agree(statements, parents, functions, number)


# Words that may stand in front of a name where it is declared. "float" is left out on purpose: a name typed float
# is not a whole number.
_TYPE_WORDS = frozenset(("var", "varip", "int", "simple", "series", "const"))


def _past_type(code: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """A statement's code without the type words in front of the name it declares."""
    start = 0
    while start < len(code) and code[start][0] == "name" and code[start][1] in _TYPE_WORDS:
        start += 1
    return code[start:]


def _check_engines_agree(statements: list[dict], parents: list[int | None], functions: list, number: int) -> None:
    """Refuse the three shapes the desk's engine runs and TradingView reads differently (found on the library's own
    scripts, 2026-12-14): a name that is set and never declared, ta.crossover or ta.crossunder where it does not run
    on every bar (inside a block, in an else test, in one arm of a ?:), and a whole-number setting divided by a whole
    number with the remainder handed to a ta.* function, which takes whole lengths on TradingView (one script's
    lookback / 3 ran as a 10.33-bar average on the desk)."""
    own = (f"m{number}_", f"cf{number}_")
    whole: dict[str, int] = {}
    fractions: set[str] = set()
    for statement in statements:
        found = statement["tokens"]
        code = _past_type([found[index] for index in _code(found)])
        # A whole-number setting is written as name = nz(47), with or without its type in front.
        if (len(code) == 6 and code[0][0] == "name" and code[1] == ("op", "=") and code[2] == ("name", "nz")
                and code[3] == ("op", "(") and code[4][0] == "number" and code[4][1].isdigit() and code[5] == ("op", ")")):
            whole[code[0][1]] = int(code[4][1])
    for index, statement in enumerate(statements):
        found = statement["tokens"]
        places = _code(found)
        code = [found[place] for place in places]
        in_function = _within(index, parents, functions) or functions[index] is not None
        if (not in_function and len(code) >= 2 and code[0][0] == "name" and "." not in code[0][1]
                and code[1][0] == "op" and code[1][1] in _SETS and not code[0][1].startswith(own)):
            raise ConversionError(f'The script sets "{code[0][1]}" and never declares it. The desk\'s engine lets '
                                  "that pass and TradingView refuses the script.")
        if not in_function:
            where = "inside a block" if statement["indent"] > 0 else "in an else test" if code[:1] == [("name", "else")] else ""
            asked = False       # past a "?" the rest of the statement is one arm of a ?: and runs on some bars only
            for kind, piece in code:
                if (kind, piece) == ("op", "?"):
                    asked = True
                elif kind == "name" and piece in ("ta.crossover", "ta.crossunder") and (where or asked):
                    raise ConversionError(f"The script calls {piece} {where or 'in one arm of a ?:'}, where it does not "
                                          "run on every bar. TradingView then compares with the last bar it ran on "
                                          "and the desk's engine with the bar before, so the two can disagree.")
        # Which call each piece sits in, so a division inside ta.ema(...) is told from one in plain arithmetic.
        calls: list[str] = []
        inside: list[tuple[str, ...]] = []
        for at, (kind, piece) in enumerate(code):
            if (kind, piece) == ("op", "("):
                calls.append(code[at - 1][1] if at and code[at - 1][0] == "name" else "")
            elif (kind, piece) == ("op", ")") and calls:
                calls.pop()
            inside.append(tuple(calls))
        uneven = False
        for at, (kind, piece) in enumerate(code):
            if (kind, piece) != ("op", "/") or at == 0 or at + 1 >= len(code):
                continue
            left, right = code[at - 1], code[at + 1]
            values = []
            for side_kind, side_piece in (left, right):
                if side_kind == "number" and side_piece.isdigit():
                    values.append(int(side_piece))
                elif side_kind == "name" and side_piece in whole:
                    values.append(whole[side_piece])
            if len(values) != 2 or not (left[1] in whole or right[1] in whole):
                continue
            if values[1] == 0 or values[0] % values[1] == 0:
                continue
            if inside[at] and inside[at][-1] in _WHOLE_AGAIN and code[at - 2] == ("op", "(") and code[at + 2] == ("op", ")"):
                continue
            if any(name.startswith("ta.") for name in inside[at]):
                raise ConversionError(_UNEVEN.format(top=values[0], bottom=values[1]))
            uneven = True
        named = _past_type(code)
        if uneven and len(named) >= 2 and named[0][0] == "name" and named[1][0] == "op" and named[1][1] in ("=", ":="):
            fractions.add(named[0][1])
    for statement in statements:
        found = statement["tokens"]
        code = [found[place] for place in _code(found)]
        calls = []
        for at, (kind, piece) in enumerate(code):
            if (kind, piece) == ("op", "("):
                calls.append(code[at - 1][1] if at and code[at - 1][0] == "name" else "")
            elif (kind, piece) == ("op", ")") and calls:
                calls.pop()
            elif kind == "name" and piece in fractions and any(name.startswith("ta.") for name in calls):
                raise ConversionError(_UNEVEN.format(top="a whole-number setting", bottom="a whole number"))


# --------------------------------------------------------------------------- the probe and the checklist

def probe_script(block: dict) -> str:
    """A script that only plots one member's signal, hidden, as "Signal <number>": one run gives the signal for
    every bar. It places no order."""
    number = _number_of(block)
    back = f", max_bars_back={int(block['max_bars_back'])}" if block.get("max_bars_back") else ""
    return "\n".join([
        f"//@version={PINE_VERSION}",
        'strategy("Confluence probe", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, '
        "default_qty_value=1, pyramiding=0, process_orders_on_close=true, calc_on_every_tick=false, "
        f"commission_type=strategy.commission.cash_per_contract, commission_value=5.50, slippage=1{back})",
        block["code"],
        f'plot({block["signal"]}, "{PLOT_SIGNAL.format(n=number)}", display=display.none)',
        "",
    ])


def _number_of(block: dict) -> int:
    found = re.fullmatch(r"cf(\d+)_sig", str(block.get("signal") or ""))
    if found is None:
        raise ValueError("This is not a member block: it has no cf<number>_sig signal.")
    return int(found.group(1))


def _plain(text: str, limit: int) -> str:
    """A name safe in a comment, a title or a quoted input label: no quotes, brackets or backslashes, one line.

    Brackets go because a comment that holds "strategy (" above the declaration stops the engine's run, and a
    bracket in the strategy title hides the header from the desk's script reader.
    """
    cleaned = re.sub(r"[\"'`\\()\[\]{}]", " ", str(text or ""))
    return " ".join(cleaned.split())[:limit].strip()


def checklist_fill(blocks: list[dict], names: list[str], need: int, window: int) -> str:
    """The part of the checklist script that goes into the desk's template: the checklist's inputs, each member's
    block, the agreement count, long_signal and short_signal, the hidden plots and the checklist table.

    A member agrees with its latest signal while that signal is at most window - 1 bars old. The entry signal is
    the first bar on which at least `need` members agree one way and none agrees the other way.
    """
    count = len(blocks)
    if not 2 <= count <= MOST_MEMBERS or len(names) != count:
        raise ValueError(f"A checklist holds 2 to {MOST_MEMBERS} members, each with its name.")
    if not 1 <= int(need) <= count or not 1 <= int(window) <= LONGEST_WINDOW:
        raise ValueError(f"The signals that must agree run from 1 to the member count, and the window from 1 to {LONGEST_WINDOW} bars.")
    numbers = [_number_of(block) for block in blocks]
    if len(set(numbers)) != count:
        raise ValueError("Each member of a checklist needs its own number.")
    shown = [_plain(name, NAME_CHARS) or f"Strategy {number}" for name, number in zip(names, numbers)]
    lines = ["// ===== CONFLUENCE CHECKLIST (desk) ====="]
    lines += [f"// Signal {number}: {name}" for number, name in zip(numbers, shown)]
    lines += [
        "// Each signal is that strategy's own entry, read as if it never held a trade: 1 long, -1 short, 0 none.",
        "// Its settings are fixed in the code. A whole-number setting is written as nz(47), so that Pine divides it",
        "// the way it divided the input. A trade opens on the first bar where enough signals agree one way and",
        "// none points the other way. The stop, the target and the closes are the desk's own, in the blocks around.",
        f'cf_need   = input.int({int(need)}, "Signals that must agree", minval=1, maxval={count})',
        f'cf_window = input.int({int(window)}, "Bars a signal stays good", minval=1, maxval={LONGEST_WINDOW})',
    ]
    lines += [f'cf_use_{number}  = input.bool(true, "Use signal {number}: {name}")' for number, name in zip(numbers, shown)]
    for number, block in zip(numbers, blocks):
        lines += [f"// ===== SIGNAL {number} =====", block["code"]]
    lines.append("// ===== AGREEMENT =====")
    lines += [f"var int cf_dir_{number} = 0" for number in numbers]
    lines += [f"var int cf_age_{number} = {NO_SIGNAL_YET}" for number in numbers]
    lines += [
        "// A break in the bars of more than half an hour (the 17:00 halt, a weekend, a holiday) ends every signal's",
        "// stay: a signal from before it does not agree with one after it.",
        # The bar before closed one bar's length after it opened (time_close has no history on the desk's checker).
        f"bool cf_break = not na(time[1]) and time - time[1] - (time_close - time) > {BREAK_MINUTES} * 60 * 1000",
        "if cf_break",
    ]
    lines += [f"    cf_age_{number} := {NO_SIGNAL_YET}" for number in numbers]
    for number in numbers:
        lines += [
            f"if cf{number}_sig != 0",
            f"    cf_dir_{number} := cf{number}_sig",
            f"    cf_age_{number} := 0",
            "else",
            f"    cf_age_{number} := cf_age_{number} + 1",
            f"int cf_on_{number} = cf_use_{number} and cf_age_{number} < cf_window ? cf_dir_{number} : 0",
        ]
    lines += [
        "int cf_longs  = " + " + ".join(f"(cf_on_{number} > 0 ? 1 : 0)" for number in numbers),
        "int cf_shorts = " + " + ".join(f"(cf_on_{number} < 0 ? 1 : 0)" for number in numbers),
        "bool cf_long_ok  = cf_longs >= cf_need and cf_shorts == 0",
        "bool cf_short_ok = cf_shorts >= cf_need and cf_longs == 0",
        "bool long_signal  = cf_long_ok and not cf_long_ok[1]",
        "bool short_signal = cf_short_ok and not cf_short_ok[1]",
    ]
    lines += [f'plot(cf{number}_sig, "{PLOT_SIGNAL.format(n=number)}", display=display.none)' for number in numbers]
    lines += [
        f'plot(cf_longs, "{PLOT_LONGS}", display=display.none)',
        f'plot(cf_shorts, "{PLOT_SHORTS}", display=display.none)',
        'plotshape(long_signal, "Confluence long", shape.triangleup, location.belowbar, color.new(color.green, 0), size=size.small)',
        'plotshape(short_signal, "Confluence short", shape.triangledown, location.abovebar, color.new(color.red, 0), size=size.small)',
        f"var table cf_table = table.new(position.top_right, 3, {count + 2}, border_width=1)",
        "if barstate.islast",
        '    table.cell(cf_table, 0, 0, "Signal", text_color=color.white, bgcolor=color.new(color.gray, 20), text_size=size.small)',
        '    table.cell(cf_table, 1, 0, "Says", text_color=color.white, bgcolor=color.new(color.gray, 20), text_size=size.small)',
        '    table.cell(cf_table, 2, 0, "Bars ago", text_color=color.white, bgcolor=color.new(color.gray, 20), text_size=size.small)',
    ]
    for row, (number, name) in enumerate(zip(numbers, shown), start=1):
        lines += [
            f'    table.cell(cf_table, 0, {row}, "{number}. {name}", text_color=color.white, bgcolor=color.new(color.gray, 40), text_size=size.small)',
            f'    table.cell(cf_table, 1, {row}, cf_on_{number} > 0 ? "LONG" : cf_on_{number} < 0 ? "SHORT" : "-", text_color=color.white, '
            f"bgcolor=cf_on_{number} > 0 ? color.new(color.green, 20) : cf_on_{number} < 0 ? color.new(color.red, 20) : color.new(color.gray, 40), text_size=size.small)",
            f'    table.cell(cf_table, 2, {row}, cf_age_{number} >= {NO_SIGNAL_YET} ? "none yet" : str.tostring(cf_age_{number}), text_color=color.white, '
            "bgcolor=color.new(color.gray, 40), text_size=size.small)",
        ]
    lines.append(
        f'    table.cell(cf_table, 0, {count + 1}, "Agree: " + str.tostring(cf_longs) + " long, " + str.tostring(cf_shorts) + " short, need " + str.tostring(cf_need), '
        "text_color=color.white, bgcolor=color.new(color.gray, 20), text_size=size.small)")
    return "\n".join(lines)


def _with_lookback(text: str, bars: int) -> str:
    """The script with max_bars_back=<bars> added to its strategy() declaration."""
    found = tokens(text)
    for index, token in enumerate(found):
        opened = _after(found, index)
        if token == ("name", "strategy") and _is(found, opened, "("):
            closed = _closing(found, opened)
            if closed is not None:
                return f"{_text(found[:closed])}, max_bars_back={int(bars)}{_text(found[closed:])}"
    return text


def checklist_script(title: str, built_from: str, blocks: list[dict], names: list[str], root: str, *, need: int,
                     window: int, stop: float, target: float, side: str = "both", trend: dict | None = None) -> str:
    """The whole checklist strategy as the desk runs it and hands it out: the created-strategy template around
    checklist_fill, with the desk's costs and daily close, this stop and target in dollars, and the desk side
    switch when side is "long", "short" or "trend".

    strategy_team.prepare_backtest gives the same text back, so the script that is measured is the script the owner
    pastes into TradingView. With a side, that takes a second pass: the desk writes an exit under each entry the
    switch has guarded, the same order as the one the template already places. Raises ValueError when the desk's
    limits would change the stop or the take profit asked for.
    """
    from futuresfund import side_switch
    from futuresfund.creation_template import template
    from futuresfund.strategy import _apply_inputs
    from futuresfund.strategy_team import prepare_backtest

    if side not in side_switch.SIDES:
        raise ValueError(f"Unknown side {side!r}.")
    root = str(root or "ES").upper()
    fill = checklist_fill(blocks, names, need, window)
    text = template(_plain(title, TITLE_CHARS) or "Confluence checklist", _plain(built_from, 200), fill, root=root)
    backs = [int(block["max_bars_back"]) for block in blocks if block.get("max_bars_back")]
    if backs:
        # A member that reads far back says so in its own declaration; the checklist needs the longest of them.
        text = _with_lookback(text, max(backs))
    text = prepare_backtest(text, root)
    # The template's stop and take profit are whole-dollar inputs.
    values: dict = {"stop_dollars": int(round(float(stop))), "tp_dollars": int(round(float(target)))}
    if side in side_switch.PARAM_SIDES:
        values[side_switch.PARAM] = side
        values[side_switch.TREND_PARAM] = side_switch.trend_text(trend)
        # prepare_backtest wires an exit right under an entry that has none there, and the switch's guard moves the
        # template's exit one line down. Preparing once more gives the text every later run of the desk arrives at.
        text = prepare_backtest(_apply_inputs(text, values), root)
    else:
        text = _apply_inputs(text, values)
    written = tuple(int(found.group(1)) if found else None for found in (
        re.search(rf"(?m)^{name}[ \t]*=[ \t]*input\.int\([ \t]*(\d+)", text) for name in ("stop_dollars", "tp_dollars")))
    if written != (values["stop_dollars"], values["tp_dollars"]):
        # The desk holds a stop inside its limits and under the take profit (owner, 2026-11-13). A checklist that was
        # searched with one stop must not be handed out with another.
        raise ValueError(f"The desk's inputs hold the stop and take profit at {written[0]} and {written[1]}, not the "
                         f"{values['stop_dollars']} and {values['tp_dollars']} asked for.")
    return text

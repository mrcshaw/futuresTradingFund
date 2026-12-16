"""Pine version 6 scripts written as version 5 (owner, 2026-12-14: "for the scripts that have version=6 replace with
version=5"; and 2026-12-12: "the other scripts use @version=5, all the scripts do").

Changing the version line alone would change what a script does. Version 5 divides two whole-number constants and
drops the remainder (5 / 2 is 2) where version 6 keeps it (2.5), so every divisor that could be a whole-number
constant is made a decimal: a literal 2 becomes 2.0 and a name or a group goes inside float(). After that no division
in the script can be the kind version 5 cuts short, and every division gives what version 6 gave.

Version 6 also stops reading "a and b" as soon as "a" is false, and version 5 always reads both sides. That
matters when the right side does more than read: a call that keeps its own history (ta.*, request.*, math.sum, one of
the script's own functions) or changes a list (shift, pop, push). Only calls known to do neither may stand on the
right side. It also matters when the left side was the guard for the right: "the list has items and its last one is
above the close", or "the object is there and its top is below". Version 5 reads the item or the field anyway, and
TradingView stops the script with an error (the desk's engine does not: measured 2026-12-14). So an item read is
refused when the left side tests a size or uses the same index, and a field read when the script ever sets or tests
that object as na. A script with any of these is not converted: it stays version 6 and says why. The same holds for
what version 5 does not have: enum, a request inside a block, a negative list index.

What the guard check cannot see: a guard kept in a flag of its own ("has_zone and zone.top < close" where has_zone is
set elsewhere). TradingView then stops with an error on the first bar it happens, which is loud, not a wrong result.

What this does not prove: that TradingView's version 5 compiler takes the result, or runs it the same. The desk checks
a converted script on its own engine (the same trades as the version 6 original on a year of bars) before it relies
on one; TradingView itself is the last check.
"""

from __future__ import annotations

import re

from futuresfund.confluence_signals import pine_version, tokens

_VERSION_LINE = re.compile(r"(//[ \t]*@version[ \t]*=[ \t]*)6\b")
# Names that are never whole-number constants: the bar's own prices and counters.
_NEVER_CONSTANT = frozenset((
    "open", "high", "low", "close", "volume", "hl2", "hlc3", "hlcc4", "ohlc4", "time", "time_close", "bar_index",
    "last_bar_index", "timenow", "na",
))
# Calls that only read: running one on a bar where version 6 skipped it changes nothing and cannot fail.
_READS_ONLY = frozenset((
    "na", "nz", "int", "float", "bool", "string", "input", "time", "time_close", "timestamp", "year", "month",
    "weekofyear", "dayofmonth", "dayofweek", "hour", "minute", "second",
))
_READS_ONLY_GROUPS = ("str.", "color.", "input.", "strategy.opentrades.", "strategy.closedtrades.")
# math.sum keeps the last bars it was given, and math.random moves on with every call.
_MATH_KEEPS = frozenset(("math.sum", "math.random"))
# The last word of a call on a list, a map or a matrix that reads without failing on an empty one.
_READS_ONLY_ENDS = frozenset(("size", "includes", "indexof", "lastindexof", "contains", "rows", "columns"))
_WORDS = frozenset(("and", "or", "not", "if", "else", "for", "while", "switch", "in", "to", "by", "true", "false"))
# Pine's own groups of names. A dotted name outside them is a field of one of the script's own objects.
_PINE_GROUPS = frozenset((
    "adjustment", "alert", "array", "barmerge", "barstate", "box", "chart", "color", "currency", "dayofweek", "display",
    "dividends", "earnings", "extend", "font", "format", "hline", "input", "label", "line", "linefill", "location", "log",
    "map", "math", "matrix", "order", "plot", "polyline", "position", "request", "scale", "session", "shape", "size",
    "splits", "str", "strategy", "syminfo", "ta", "table", "text", "ticker", "timeframe", "xloc", "yloc",
))


# The last word of a call that reads one item, which fails on TradingView when the item is not there.
_READS_ITEM = frozenset(("get", "first", "last"))


def _reads_only(piece: str) -> bool:
    """Whether a call to this name only reads: no history of its own, no list changed, nothing that can fail."""
    if piece.startswith(("ta.", "request.")):
        return False
    if piece in _READS_ONLY or piece.startswith(_READS_ONLY_GROUPS):
        return True
    if piece.startswith("math."):
        return piece not in _MATH_KEEPS
    return "." in piece and piece.rpartition(".")[2] in _READS_ONLY_ENDS


def _maybe_na(found: list[tuple[str, str]], places: list[int]) -> set[str]:
    """Names the script sets to na or tests for na as a whole: an object under such a name may not be there."""
    out = set()
    for at, place in enumerate(places):
        kind, piece = found[place]
        if kind != "name" or "." in piece or at + 2 >= len(places) + 1:
            continue
        before = found[places[at - 1]] if at else ("", "")
        before2 = found[places[at - 2]] if at >= 2 else ("", "")
        after = found[places[at + 1]] if at + 1 < len(places) else ("", "")
        after2 = found[places[at + 2]] if at + 2 < len(places) else ("", "")
        if after in (("op", "="), ("op", ":=")) and after2 == ("name", "na"):
            out.add(piece)
        if before == ("op", "(") and before2 == ("name", "na") and after == ("op", ")"):
            out.add(piece)
    return out


def _statement_start(found: list[tuple[str, str]], places: list[int], at: int, depths: list[int]) -> int:
    """The place in `places` where the statement holding places[at] starts."""
    start = at
    while start > 0:
        broke = any(kind == "newline" for kind, _piece in found[places[start - 1]:places[start]])
        if broke and depths[places[start]] == 0 and not _wrapped(found, places[start]):
            break
        start -= 1
    return start


def _guarded(found: list[tuple[str, str]], places: list[int], left: range, call_at: int) -> bool:
    """Whether the left side looks like the guard of the item read at places[call_at]: it tests a size, or it uses a
    name the read's own brackets use (its index)."""
    left_names = {found[places[index]][1] for index in left if found[places[index]][0] == "name"} - _WORDS
    if any(name.rpartition(".")[2] == "size" for name in left_names):
        return True
    closed = _closing(found, places[call_at + 1])
    inner = {found[place][1] for place in places[call_at + 2:] if closed is not None and place < closed
             and found[place][0] == "name" and "." not in found[place][1]} - _WORDS
    return bool(inner & left_names)


class NotConvertible(ValueError):
    """The script uses something version 5 does not have, or would run differently there. The message says what."""


def _code_places(found: list[tuple[str, str]]) -> list[int]:
    return [index for index, (kind, _piece) in enumerate(found) if kind not in ("space", "newline", "comment")]


def _closing(found: list[tuple[str, str]], opened: int) -> int | None:
    """The index of the bracket that closes the one at `opened`."""
    pairs = {"(": ")", "[": "]"}
    wanted = pairs.get(found[opened][1])
    if wanted is None:
        return None
    depth = 0
    for index in range(opened, len(found)):
        kind, piece = found[index]
        if kind != "op":
            continue
        if piece == found[opened][1]:
            depth += 1
        elif piece == wanted:
            depth -= 1
            if depth == 0:
                return index
    return None


def _depths(found: list[tuple[str, str]]) -> list[int]:
    """For every piece, how many brackets are open before it."""
    out, depth = [], 0
    for kind, piece in found:
        if kind == "op" and piece in (")", "]"):
            depth = max(0, depth - 1)
        out.append(depth)
        if kind == "op" and piece in ("(", "["):
            depth += 1
    return out


def _line_ends(found: list[tuple[str, str]], places: list[int], at: int) -> bool:
    """Whether the code piece at places[at] is the last on its line."""
    if at + 1 >= len(places):
        return True
    return any(kind == "newline" for kind, _piece in found[places[at]:places[at + 1]])


def _float_names(found: list[tuple[str, str]], places: list[int]) -> set[str]:
    """Names that are decimals wherever the script declares them: typed float, a decimal input, or one decimal number
    alone. A name = inside brackets is an argument handed to a call, not a declaration, and a name declared a decimal
    in one place and anything else in another is not counted."""
    depths = _depths(found)
    seen: dict[str, bool] = {}
    for at, place in enumerate(places):
        if found[place] != ("op", "=") or depths[place] or at == 0 or at + 1 >= len(places):
            continue
        name = found[places[at - 1]]
        if name[0] != "name" or "." in name[1]:
            continue
        value = at + 1
        if found[places[value]] == ("op", "-") and value + 1 < len(places):
            value += 1
        first = found[places[value]]
        typed = at >= 2 and found[places[at - 2]] == ("name", "float")
        alone = first[0] == "number" and not first[1].isdigit() and _line_ends(found, places, value)
        decimal_input = first == ("name", "input.float") or first == ("name", "input.price")
        seen[name[1]] = seen.get(name[1], True) and (typed or alone or decimal_input)
    return {name for name, decimal in seen.items() if decimal}


def _import_places(found: list[tuple[str, str]]) -> set[int]:
    """The pieces of every import statement: the slashes in "import Publisher/Library/7" are not divisions."""
    out, first, importing = set(), True, False
    for index, (kind, piece) in enumerate(found):
        if kind == "newline":
            first, importing = True, False
            continue
        if kind in ("space", "comment"):
            continue
        if first:
            importing = (kind, piece) == ("name", "import")
            first = False
        if importing:
            out.add(index)
    return out


def _own_functions(found: list[tuple[str, str]], places: list[int]) -> set[str]:
    """The names of the functions the script declares: name(...) =>."""
    out = set()
    for at, place in enumerate(places):
        if found[place][0] != "name" or "." in found[place][1] or at + 1 >= len(places):
            continue
        opened = places[at + 1]
        if found[opened] != ("op", "("):
            continue
        closed = _closing(found, opened)
        if closed is None:
            continue
        after = next((index for index in places if index > closed), None)
        if after is not None and found[after] == ("op", "=>"):
            out.add(found[place][1])
    return out


def _refuse(found: list[tuple[str, str]], places: list[int], own: set[str]) -> None:
    """Raise NotConvertible for what version 5 does not have or would run differently."""
    depths = _depths(found)
    maybe_na = _maybe_na(found, places)
    line_start, indent, depth = True, 0, 0
    for kind, piece in found:
        if kind == "newline":
            line_start, indent = True, 0
            continue
        if kind == "space":
            if line_start:
                indent = len(piece.replace("\t", "    "))
            continue
        if kind == "comment":
            continue
        if kind == "op" and piece in ("(", "["):
            depth += 1
        elif kind == "op" and piece in (")", "]"):
            depth = max(0, depth - 1)
        if kind == "name":
            if line_start and piece == "enum":
                raise NotConvertible("It declares an enum, which Pine version 5 does not have.")
            if piece == "dynamic_requests":
                raise NotConvertible("It turns on dynamic requests, which Pine version 5 does not have.")
            if piece.startswith("request.") and indent > 0 and indent % 4 == 0 and depth == 0:
                raise NotConvertible(f"It calls {piece} inside a block, which Pine version 5 does not allow.")
            if piece in ("timeframe.main_period", "strategy.closedtrades.first_index"):
                raise NotConvertible(f"It reads {piece}, which Pine version 5 does not have.")
        line_start = False
    for at, place in enumerate(places):
        kind, piece = found[place]
        if kind != "name":
            continue
        # A negative index counts from the end of a list in version 6 only.
        if piece.rpartition(".")[2] in ("get", "set", "remove") and at + 1 < len(places) and found[places[at + 1]] == ("op", "("):
            inner = [found[index] for index in places[at + 2:at + 9]]
            if piece.startswith("array."):
                comma = next((number for number, token in enumerate(inner) if token == ("op", ",")), None)
                inner = inner[comma + 1:] if comma is not None else []
            if len(inner) >= 2 and inner[0] == ("op", "-") and inner[1][0] == "number":
                raise NotConvertible("It reads a list from its end with a negative index, which Pine version 5 does not have.")
        if piece not in ("and", "or"):
            continue
        # Version 6 skips the right side when the left side settles it. Version 5 always runs it, so a call there
        # that does more than read would run on bars where version 6 skipped it.
        level = 0
        for later_at in range(at + 1, len(places)):
            later_kind, later_piece = found[places[later_at]]
            if later_kind == "op" and later_piece in ("(", "["):
                level += 1
            elif later_kind == "op" and later_piece in (")", "]"):
                if level == 0:
                    break
                level -= 1
            elif later_kind == "op" and later_piece in (",", "?", ":", "=", ":=", "=>") and level == 0:
                break
            elif (level == 0 and depths[place] == 0
                  and any(kind == "newline" for kind, _piece in found[places[later_at - 1]:places[later_at]])):
                # The statement ended: outside every bracket a new line is the next statement, unless it is a
                # wrapped line. Inside a bracket the statement goes on however the next line is indented.
                if not _wrapped(found, places[later_at]):
                    break
            if later_kind != "name" or later_piece in _WORDS:
                continue
            called = later_at + 1 < len(places) and found[places[later_at + 1]] == ("op", "(")
            if called and later_piece.rpartition(".")[2] in _READS_ITEM and not later_piece.startswith(("ta.", "request.")):
                left = range(_statement_start(found, places, at, depths), at)
                if _guarded(found, places, left, later_at):
                    raise NotConvertible(f'It has "{piece} ... {later_piece}(...)" behind a test of the list: version 6 '
                                         "does not read the item when the left side settles the answer and version 5 "
                                         "always reads it, which stops the script when the item is not there.")
            elif called and not _reads_only(later_piece):
                raise NotConvertible(f'It has "{piece} ... {later_piece}(...)": version 6 skips that call when the left '
                                     "side settles the answer and version 5 always runs it, so the two versions "
                                     "would not run the same script.")
            if (not called and "." in later_piece and later_piece.partition(".")[0] not in _PINE_GROUPS
                    and later_piece.partition(".")[0] in maybe_na):
                raise NotConvertible(f'It has "{piece} ... {later_piece}" and the script sets or tests '
                                     f'"{later_piece.partition(".")[0]}" as na: version 6 does not read that field '
                                     "when the left side settles the answer and version 5 always reads it, which "
                                     "stops the script when the object is not there.")


def _wrapped(found: list[tuple[str, str]], place: int) -> bool:
    """Whether the piece at `place` starts a wrapped line: one indented by a count that is not a multiple of four."""
    index = place - 1
    if index >= 0 and found[index][0] == "space":
        return len(found[index][1].replace("\t", "    ")) % 4 != 0
    return False


def to_version_5(text: str) -> tuple[str, list[str]]:
    """The script as Pine version 5 and what was changed, as plain sentences. A script that is not version 6 comes
    back as it is with nothing changed. Raises NotConvertible when the script cannot run the same under version 5."""
    text = str(text or "")
    if pine_version(text) != 6:
        return text, []
    found = tokens(text)
    places = _code_places(found)
    own = _own_functions(found, places)
    _refuse(found, places, own)
    decimals = _float_names(found, places)
    imports = _import_places(found)
    out = list(found)
    casts = 0
    for at, place in enumerate(places):
        if found[place] != ("op", "/") or at + 1 >= len(places) or place in imports:
            continue
        # The divisor, past a minus sign in front of it.
        first = at + 1
        if found[places[first]] == ("op", "-") and first + 1 < len(places):
            first += 1
        start = places[first]
        kind, piece = found[start]
        after = places[first + 1] if first + 1 < len(places) else None
        if kind == "number":
            if piece.isdigit():
                out[start] = ("number", piece + ".0")
                casts += 1
        elif (kind, piece) == ("op", "("):
            out[start] = ("op", "float(")
            casts += 1
        elif kind == "name":
            called = after is not None and found[after] == ("op", "(")
            indexed = after is not None and found[after] == ("op", "[")
            if called:
                if piece.startswith("math.") or piece in ("int", "nz", "fixnan") or piece in own:
                    closed = _closing(found, after)
                    if closed is not None:
                        out[start] = ("name", "float(" + piece)
                        out[closed] = ("op", "))")
                        casts += 1
            elif not (indexed or "." in piece or piece in _NEVER_CONSTANT or piece in decimals):
                out[start] = ("name", f"float({piece})")
                casts += 1
    converted = "".join(piece for _kind, piece in out)
    converted, changed = _VERSION_LINE.subn(r"\g<1>5", converted, count=1)
    notes = ["The version line now reads 5."] if changed else []
    if casts:
        notes.append(f"{casts} division{'s' if casts != 1 else ''} made decimal, so version 5 keeps the remainder as version 6 does.")
    return converted, notes


def as_version_5(text: str) -> str:
    """The script as version 5 when it can be converted, else as it is. For the places the desk prepares or hands out
    a script: a script that cannot be converted keeps running as the version it was written in."""
    try:
        return to_version_5(text)[0]
    except NotConvertible:
        return text

"""How many contracts a script trades on each entry.

The prepared copy of a script gets a Contracts input, and the strategy() header's default_qty_value
follows that input, so every engine, the library script, and the email show the same count. On a
full-size chart whose trades are counted on the micro (ES, NQ, YM, GC) the count is not searched
(owner, 2026-11-12): the size is solved in micros from the limits (micro_account.py), so the input
stays at what the script wrote, 1 for most. A script run on a micro chart itself may be searched up to
10 contracts, and any other full-size chart up to 5.
"""

from __future__ import annotations

import re

CONTRACTS_INPUT = "trade_contracts"
MICRO_LIMIT = 10
FULL_LIMIT = 5

_DECLARATION = re.compile(r"(?m)^[ \t]*strategy[ \t]*\(")
_INPUT = re.compile(rf"(?m)^[ \t]*{CONTRACTS_INPUT}[ \t]*=[ \t]*input\.int[ \t]*\([ \t]*(\d+)")
_QTY_VALUE = re.compile(r"default_qty_value[ \t]*=[ \t]*(\d+(?:\.\d+)?)")
_QTY_TYPE = re.compile(r"default_qty_type[ \t]*=[ \t]*strategy\.(\w+)")


def contract_limit(root: str | None) -> int:
    """The most contracts the search may try on this instrument. 1 on a full-size chart counted on its micro."""
    from futuresfund.micro_account import signal_root
    from futuresfund.research_rules import is_micro

    if root is not None and signal_root(root):
        return 1
    return MICRO_LIMIT if is_micro(root) else FULL_LIMIT


def _declaration(text: str) -> tuple[int, int] | None:
    """The start and end (after the closing parenthesis) of the strategy() call."""
    found = _DECLARATION.search(text or "")
    if found is None:
        return None
    depth = 0
    quote = ""
    index = found.end() - 1
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return found.start(), index + 1
        index += 1
    return None


def _fixed_size(declaration: str) -> bool:
    kind = _QTY_TYPE.search(declaration)
    return kind is None or kind.group(1) == "fixed"


def promote_contracts(text: str, root: str | None) -> str:
    """Give the script a Contracts input holding the count it wrote. A script sized by cash or percent is left as written.

    The input's maxval is this instrument's limit, never under the script's own count: a script that
    trades 2 contracts keeps 2 (2 micros an entry) on a chart where the count is not searched.
    """
    if not text or _INPUT.search(text):
        return sync_contracts(text)
    span = _declaration(text)
    if span is None:
        return text
    declaration = text[span[0]:span[1]]
    if not _fixed_size(declaration):
        return text
    written = _QTY_VALUE.search(declaration)
    count = max(1, int(float(written.group(1)))) if written else 1
    limit = max(contract_limit(root), count)
    line_end = text.find("\n", span[1])
    line_end = len(text) if line_end < 0 else line_end + 1
    newline = "\r\n" if "\r\n" in text else "\n"
    prefix = "" if line_end <= len(text) and text[line_end - 1:line_end] == "\n" else newline
    added = (
        f'{prefix}{CONTRACTS_INPUT} = input.int({count}, "Contracts", minval=1, maxval={limit}, '
        f'tooltip="Contracts each entry trades. The desk sets default_qty_value to this number.")'
        f"{newline}"
    )
    return sync_contracts(text[:line_end] + added + text[line_end:])


def sync_contracts(text: str) -> str:
    """Set default_qty_value in the strategy() header to the Contracts input's value."""
    if not text:
        return text
    found = _INPUT.search(text)
    span = _declaration(text)
    if found is None or span is None:
        return text
    count = found.group(1)
    declaration = text[span[0]:span[1]]
    if not _fixed_size(declaration):
        return text
    if _QTY_VALUE.search(declaration):
        changed = _QTY_VALUE.sub(f"default_qty_value={count}", declaration, count=1)
    else:
        changed = declaration[:-1].rstrip() + f", default_qty_value={count})"
    return text[:span[0]] + changed + text[span[1]:]


def contracts_of(text: str) -> int:
    """The contracts this script trades on each entry."""
    found = _INPUT.search(text or "")
    if found:
        return int(found.group(1))
    span = _declaration(text or "")
    written = _QTY_VALUE.search(text[span[0]:span[1]]) if span else None
    return max(1, int(float(written.group(1)))) if written else 1

"""Instruments the owner paused in research (owner, 2026-11-14: pause GC and NQ to focus on the others).

A paused instrument is left out of research_instruments(), so no script waits on its charts and none is
filed or tested on it. Its chart engines study the instruments that are not paused. Live trading, the
book and the charts are not affected. The list is kept in memory and saved, so a restart keeps it.
"""

from __future__ import annotations

import json
import threading

from futuresfund.config import _HOME

PATH = _HOME / "research_paused.json"
_LOCK = threading.Lock()
_STATE: dict = {"loaded": False, "paused": set()}


def paused() -> set[str]:
    """The paused instruments. Read from the file once; set_paused keeps memory current after that."""
    with _LOCK:
        if not _STATE["loaded"]:
            try:
                rows = json.loads(PATH.read_text(encoding="utf-8")).get("paused") or []
            except (OSError, ValueError, AttributeError):
                rows = []
            _STATE["paused"] = {str(row).strip().upper() for row in rows if str(row).strip()}
            _STATE["loaded"] = True
        return set(_STATE["paused"])


def is_paused(root: str) -> bool:
    return str(root or "").strip().upper() in paused()


def set_paused(root: str, on: bool) -> set[str]:
    """Pause or resume one research instrument. Only the desk's research instruments can be paused."""
    from futuresfund.roster import ENGINE_ROOTS

    key = str(root or "").strip().upper()
    if key not in ENGINE_ROOTS:
        raise ValueError(f"{root!r} is not a research instrument. These are: {', '.join(ENGINE_ROOTS)}.")
    current = paused()
    if on:
        current.add(key)
    else:
        current.discard(key)
    if on and not [name for name in ENGINE_ROOTS if name not in current]:
        raise ValueError("At least one instrument must stay in research.")
    with _LOCK:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps({"paused": sorted(current)}), encoding="utf-8")
        temporary.replace(PATH)
        _STATE["paused"] = set(current)
        _STATE["loaded"] = True
    return set(current)


def view() -> dict:
    from futuresfund.roster import ENGINE_ROOTS

    held = paused()
    return {"instruments": [{"root": root, "paused": root in held} for root in ENGINE_ROOTS]}

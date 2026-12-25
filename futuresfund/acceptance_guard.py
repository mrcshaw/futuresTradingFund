"""The acceptance criteria change only from the strategy library page (owner, 2026-11-26).

The owner's numbers were lost three times: the book was written without them and the desk fell back to its
$3,000 default. "set this as the acceptance criteria and they better not change."

- The page's save (book.save_strategy_acceptance) pins the numbers in acceptance_pin.json beside the book.
- Inside the desk, a book save that would change them any other way keeps the pinned numbers and records
  which code tried (its call stack).
- Every 15 seconds the desk compares the book file with the pin. A difference made outside the desk process
  (a test run or another program using the same folder) is put back.
- Each change is written to acceptance_changes.jsonl, posted on the Systems Administrator channel and
  emailed to the owner with why it happened, so the cause can be found.
- One exception, once (owner, 2026-12-18): at startup a saved box without the current profile's stamp is moved
  to the profile through the page's own path (move_to_profile, book.migrate_strategy_acceptance) and the board
  says which boxes moved; a stamped box is never touched.
"""

from __future__ import annotations

import json
import os
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

CHECK_SECONDS = 15
# On only inside the desk (supervise turns it on). Tests and other processes write their own books freely.
ENFORCE = {"on": False}
_BOARD = {"board": None}
_PAGE = threading.local()
_LAST_IN_DESK: dict = {}


def _book_path() -> Path:
    from futuresfund.book import BOOK_PATH

    return BOOK_PATH


def pin_path() -> Path:
    return _book_path().with_name("acceptance_pin.json")


def log_path() -> Path:
    return _book_path().with_name("acceptance_changes.jsonl")


def pinned() -> dict | None:
    try:
        found = json.loads(pin_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    values = found.get("values") if isinstance(found, dict) else None
    return values if isinstance(values, dict) else None


def record(event: dict) -> None:
    event = {"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "pid": os.getpid(), **event}
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, default=str) + "\n")


class page_save:
    """The block in which the strategy library page saves the numbers: the only change that is kept."""

    def __enter__(self):
        _PAGE.on = True
        return self

    def __exit__(self, *exc):
        _PAGE.on = False
        return False


def pin(values: dict, before: dict | None = None, *, by: str = "the strategy library page", kind: str = "set on the page") -> None:
    """Called by the page's save: these numbers are the owner's until the page saves new ones. The one-time move
    of the saved box to a new profile (book.migrate_strategy_acceptance) pins the same way and says so in by and kind."""
    path = pin_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps({"values": values, "saved": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                "by": by}, indent=2), encoding="utf-8")
    os.replace(temp, path)
    record({"kind": kind, "before": before, "after": values})


def _caller() -> list[str]:
    """The desk code that tried the change, newest call last, without the guard and the book's own frames."""
    frames = [f for f in traceback.extract_stack()[:-2]
              if Path(f.filename).name != "acceptance_guard.py" and not (Path(f.filename).name == "book.py" and f.name == "save")]
    return [f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in frames[-8:]]


def on_save(out: dict) -> dict:
    """book.save calls this with the book it is about to write. Outside the page's save the pinned numbers stay."""
    if not ENFORCE["on"] or getattr(_PAGE, "on", False):
        return out
    values = pinned()
    if values is None or out.get("strategy_acceptance") == values:
        return out
    found = out.get("strategy_acceptance")
    callers = _caller()
    out = dict(out)
    out["strategy_acceptance"] = dict(values)
    _LAST_IN_DESK.update({"time": time.time(), "callers": callers})
    _report("Desk code tried to " + ("remove" if found is None else "change") + " the acceptance criteria",
            found, values, "A save inside the desk process, made by: " + " <- ".join(reversed(callers)))
    return out


def check() -> dict | None:
    """Compare the book file with the pin and put the pin back when they differ."""
    from futuresfund import book as book_module

    values = pinned()
    if values is None:
        return None
    with book_module.BOOK_LOCK:
        current = book_module.load()
        found = current.get("strategy_acceptance")
        if found == values:
            return None
        try:
            stamp = datetime.fromtimestamp(_book_path().stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        except OSError:
            stamp = "unknown"
        current["strategy_acceptance"] = dict(values)
        with page_save():   # putting the owner's own numbers back is allowed
            book_module.save(current)
    recent = _LAST_IN_DESK if _LAST_IN_DESK and time.time() - _LAST_IN_DESK.get("time", 0) < 3600 else None
    why = (f"The book file (last written {stamp}) no longer held the owner's numbers, and no save inside the desk "
           "process changed them, so another process wrote the book: a test run or another program using "
           f"{_book_path().parent}.")
    if recent:
        why += " Desk code also tried a change in the last hour: " + " <- ".join(reversed(recent["callers"]))
    _report("The acceptance criteria were " + ("removed" if found is None else "changed") + " in the book file",
            found, values, why)
    return {"found": found, "restored": values, "why": why}


def _words(values: dict | None) -> str:
    if not values:
        return "none saved (the desk would use its defaults: $3,000 profit)"
    keys = ("min_profit", "use_profit", "profit_factor", "use_factor", "win_rate", "use_win_rate", "min_trades", "risk_cap",
            "max_fall", "drawdown_times",
            # The one-shot boxes (owner, 2026-12-18).
            "bracket", "use_bracket", "stop_cap", "use_stop_cap", "realised", "use_realised", "use_shape",
            "active_days", "use_active_days", "older_up", "use_older")
    return ", ".join(f"{k} {values.get(k)}" for k in keys)


def _report(title: str, found, restored: dict, why: str) -> None:
    record({"kind": title, "found": found, "restored": restored, "why": why})
    text = f"{title}. Found: {_words(found)}. Put back: {_words(restored)}. Why: {why}"
    board = _BOARD["board"]
    if board is not None:
        try:
            board.log("Systems Administrator", text)
            board.post("Systems Administrator", text, kind="error", channel="Systems Administrator")
        except Exception:
            traceback.print_exc()
    try:
        from futuresfund import mailer

        mailer.send_report(
            f"{title}.\n\nWhat the book held: {_words(found)}.\n\nWhat was put back (your numbers from the strategy "
            f"library page): {_words(restored)}.\n\nWhy: {why}\n\nEvery change is logged in {log_path()}.",
            subject="Acceptance criteria changed and put back",
        )
    except Exception:
        traceback.print_exc()


def move_to_profile(board=None) -> dict | None:
    """Once, at startup: a saved acceptance box without the current profile's stamp is moved to the profile
    (book.migrate_strategy_acceptance) and one board line says which boxes moved, from what to what, and that
    the other saved numbers stayed. Nothing is posted when nothing moved. The answer is the move, or None."""
    from futuresfund import book as book_module

    move = book_module.migrate_strategy_acceptance()
    if move is None:
        return None
    changed = move.get("changed") or {}
    if not changed:
        return move   # the saved values were the profile's already: only the stamp was added
    today = datetime.now().strftime("%Y-%m-%d")
    moves = ", ".join(f"{key} from {old} to {new}" for key, (old, new) in changed.items())
    text = (f"The strategy library page's acceptance boxes were moved to the {book_module.ACCEPTANCE_PROFILE} profile on "
            f"{today} (owner, 2026-12-18): {moves}. Every other saved number stayed as it was. The boxes now: "
            f"{_words(move['after'])}. Saving the page keeps them on this profile.")
    board = board if board is not None else _BOARD["board"]
    if board is not None:
        try:
            board.log("Systems Administrator", text)
            board.post("Systems Administrator", text, kind="info", channel="Systems Administrator")
        except Exception:
            traceback.print_exc()
    return move


def supervise(board=None) -> None:
    if board is not None:
        _BOARD["board"] = board
    if ENFORCE["on"]:
        return
    ENFORCE["on"] = True
    try:
        # Before the first check: the saved box moves to the current profile once, through the page's own path.
        move_to_profile(board)
    except Exception:
        traceback.print_exc()

    def loop():
        while True:
            try:
                check()
            except Exception:
                traceback.print_exc()
            time.sleep(CHECK_SECONDS)

    threading.Thread(target=loop, daemon=True, name="acceptance-guard").start()

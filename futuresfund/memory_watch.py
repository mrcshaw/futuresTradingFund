"""Watch the desk's memory and the research searches (owner, 2026-11-10).

On 2026-11-10, 22 backtests at once filled the desk's 47 GB and pushed about 12 GB into swap. The
searches crawled all day, one attempt in three minutes across 16 year searches, and nothing said so:
the stall check only fires when a backtest stops moving, and the health check only asks that the
settings page answers. This watch reads the memory every minute and the search progress files, and
the Systems Administrator posts and emails once for each spell. The spell ends when the desk recovers,
and a later spell gets its own email.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

SYSTEMS = "Systems Administrator"
CHECK_SECONDS = 60
LOW_SHARE = 0.10          # free memory under this share of the total is low
RECOVERED_SHARE = 0.20    # and the spell ends once it is back above this share
LOW_MINUTES = 5           # low for this many checks in a row before the alert
STALLED_MINUTES = 30      # research on, and no search recorded an attempt for this long
MODEL_MINUTES = 3         # the AI model (Ollama) did not answer for this many checks in a row before the alert
_RESEARCH_ON = Path.home() / ".futuresfund" / "research_on"

_lock = threading.Lock()
_low_checks = 0
_model_misses = 0
_open: set[str] = set()
_started = False


def meminfo(text: str | None = None) -> dict:
    """Total, available and swap use in GB from /proc/meminfo. Empty where it cannot be read, as on Windows."""
    if text is None:
        try:
            text = Path("/proc/meminfo").read_text()
        except OSError:
            return {}
    values = {}
    for line in text.splitlines():
        name, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            values[name.strip()] = int(parts[0]) / 1048576
    if not values.get("MemTotal") or "MemAvailable" not in values:
        return {}
    return {
        "total": values["MemTotal"],
        "available": values["MemAvailable"],
        "swap_used": max(0.0, values.get("SwapTotal", 0.0) - values.get("SwapFree", 0.0)),
    }


def memory_issue(memory: dict) -> str:
    """The low-memory alert text, or empty when there is enough free memory."""
    if not memory or memory["available"] >= LOW_SHARE * memory["total"]:
        return ""
    return (
        f"The desk is low on memory: {memory['available']:.1f} GB free of {memory['total']:.1f} GB, "
        f"and {memory['swap_used']:.1f} GB is in swap. Backtests slow to a crawl when the desk swaps. "
        "Lower Backtests at once on the Research workflow Design page, or stop research, until memory recovers."
    )


def newest_progress(folder: Path | None = None) -> float:
    """When a search last recorded an attempt. 0 when none has."""
    if folder is None:
        from futuresfund.learn import PROGRESS_DIR

        folder = PROGRESS_DIR
    try:
        newest = max((item.stat().st_mtime for item in folder.glob("*.json")), default=0.0)
    except OSError:
        newest = 0.0
    try:
        newest = max(newest, (folder / "_heartbeat").stat().st_mtime)
    except OSError:
        pass
    return newest


def model_answers(timeout: float = 5.0) -> bool:
    """True when Ollama answers its model list. The desk reaches it through FUTURES_OLLAMA_URL."""
    import os
    import urllib.request

    base = os.environ.get("FUTURES_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    try:
        with urllib.request.urlopen(base + "/api/tags", timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False


def check_model(board=None, send=None, *, answers: bool | None = None) -> str:
    """Post and email once when the AI model stops answering (2026-11-20: Ollama stopped twice and research
    stalled for hours with no word). The spell ends when it answers again."""
    global _model_misses
    answers = model_answers() if answers is None else answers
    with _lock:
        if answers:
            _model_misses = 0
            _open.discard("model")
            return ""
        _model_misses += 1
        if _model_misses < MODEL_MINUTES or "model" in _open:
            return ""
        _open.add("model")
    text = (f"The AI model (Ollama) has not answered for {_model_misses} minutes. Research has stopped: the strategy "
            "developers cannot write scripts and compile repairs cannot run. Start Ollama on the desk's machine.")
    if board is not None:
        try:
            board.post(SYSTEMS, text, kind="alert", channel=SYSTEMS)
        except Exception:
            pass
    if send is not None:
        try:
            send(text, "Futures desk: the AI model is not answering")
        except Exception:
            pass
    return text


def progress_issue(newest: float, now: float, research_on: bool) -> str:
    """The stalled-research alert text, or empty while research is off or a search moved recently."""
    if not research_on or newest <= 0:
        return ""
    idle = (now - newest) / 60
    if idle < STALLED_MINUTES:
        return ""
    return (
        f"Research is on, but no backtest search has recorded an attempt for {idle:.0f} minutes. "
        "Check the engines on the Research page: they may be waiting for memory, a worker, or an answer."
    )


def check(board=None, send=None, *, memory: dict | None = None, newest: float | None = None,
          research_on: bool | None = None, now: float | None = None) -> list[str]:
    """Post and email each new alert once. Returns the alert texts sent this check."""
    global _low_checks
    moment = time.time() if now is None else float(now)
    memory = meminfo() if memory is None else memory
    newest = newest_progress() if newest is None else newest
    research_on = _RESEARCH_ON.exists() if research_on is None else research_on
    found = {}
    with _lock:
        low = memory_issue(memory)
        _low_checks = _low_checks + 1 if low else 0
        if low and _low_checks >= LOW_MINUTES:
            found["memory"] = low
        elif memory and memory["available"] >= RECOVERED_SHARE * memory["total"]:
            _open.discard("memory")
        stalled = progress_issue(newest, moment, research_on)
        if stalled:
            found["progress"] = stalled
        else:
            _open.discard("progress")
        fresh = {kind: text for kind, text in found.items() if kind not in _open}
        _open.update(fresh)
    for kind, text in fresh.items():
        subject = "Futures desk is low on memory" if kind == "memory" else "Futures desk research has stopped moving"
        if board is not None:
            try:
                board.post(SYSTEMS, text, kind="alert", channel=SYSTEMS)
            except Exception:
                pass
        if send is not None:
            try:
                send(text, subject)
            except Exception:
                pass
    return list(fresh.values())


def supervise(board) -> None:
    """Start the watch once, on its own thread."""
    global _started
    with _lock:
        if _started:
            return
        _started = True
    threading.Thread(target=_watch, args=(board,), daemon=True, name="futures-memory-watch").start()


def _watch(board) -> None:
    from futuresfund.mailer import send_report

    while True:
        try:
            check(board, send_report)
        except Exception:
            pass
        try:
            check_model(board, send_report)
        except Exception:
            pass
        time.sleep(CHECK_SECONDS)

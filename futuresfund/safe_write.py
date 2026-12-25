"""Write a text file under the project folder while a Windows program may be holding it for a moment.

The desk runs in Docker and sees the project through a Windows bind mount. While a Windows program has a file
there mapped in memory, as git status and git diff do for up to a few seconds, opening it for writing fails with
OSError 22 (Invalid argument) and swapping another file onto it fails with PermissionError. Both work again once
the file is let go. On 2026-12-24 that ended a research thread 30 times between 01:38 and 10:00 ET.

Appending to a mapped file works, so the append-only notes do not need this. Neither does ~/.futuresfund.
"""

from __future__ import annotations

import errno
import os
import threading
import time
from pathlib import Path

# How long a held file is waited for, and the longest pause between two tries.
WAIT_SECONDS = 10.0
PAUSE_SECONDS = 0.25
# A program that only has the file open for reading refuses the swap for as long as it is open, but not a plain
# write. After this long the plain write is tried too.
SWAP_ONLY_SECONDS = 2.0


def _held(problem: OSError) -> bool:
    return isinstance(problem, PermissionError) or problem.errno == errno.EINVAL


def write_text(path: Path, text: str, *, swap_only: bool = False) -> None:
    """Write the whole file as UTF-8 beside the old one, then swap it in, trying again while the file is held.

    Raises the last OSError when the file is still held after WAIT_SECONDS; any other error is raised at once.
    The old file is whole until the new one is in. swap_only never writes straight onto the file, for a caller
    that would rather fail than risk a half-written file when the desk is stopped during the write.
    """
    path = Path(path)
    temp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    started = time.monotonic()
    pause = 0.02
    written = False
    try:
        while True:
            try:
                if not written:
                    temp.write_text(text, encoding="utf-8")
                    written = True
                os.replace(temp, path)
                return
            except OSError as problem:
                if not _held(problem):
                    raise
                waited = time.monotonic() - started
                if written and not swap_only and waited >= SWAP_ONLY_SECONDS and _write_onto(path, text):
                    return
                if waited >= WAIT_SECONDS:
                    raise
            time.sleep(pause)
            pause = min(pause * 2, PAUSE_SECONDS)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def _write_onto(path: Path, text: str) -> bool:
    """Write straight onto the file. A mapped file refuses the open before anything in it is cut off."""
    try:
        path.write_text(text, encoding="utf-8")
        return True
    except OSError as problem:
        if not _held(problem):
            raise
        return False

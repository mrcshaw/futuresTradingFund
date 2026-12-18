"""The volume clock: when each instrument is busy (owner, 2026-12-17: "we need some flexibility with respect to when it is
traded"; 2026-12-18: "the researchers should research this and find the most fitting while meeting the criteria").

For every instrument with a chart folder, the average volume of each 5-minute slot of the day over the last RESEARCH_DAYS
days (weekdays, New York time), from the desk's own research bars. From it: the busiest 30-minute and 60-minute windows
that do not overlap, the evening share (18:00 to 01:00) and the day share (09:30 to 16:00). The search moves a strategy's
windows only inside these hours (research_rules / learn read `hours`), the developers are told them in their prompt
(`text`), and the library page shows them (`table`). Measured 2026-12-17: gold's busiest hour is 09:30 to 10:30 (11.9%
of the day's volume), 08:20 to 09:20 second (8.9%), with a fifth of its volume in the evening; crude peaks at the 14:30
settlement; natural gas at 09:00 and at the settlement; the index futures at 09:30 and then the 15:00 to 16:00 close.

Stored in researchNotes/volume_clock.json, refreshed once a week by `supervise`. The clock reads the last RESEARCH_DAYS
days only, like every other research reader.
"""

from __future__ import annotations

import json
import threading
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
SLOT = 5                       # minutes a slot
RESEARCH_DAYS = 365            # the clock, like research, sees the last year only; research_bars.RESEARCH_DAYS wins when set


def _days() -> int:
    """The research window in days: research_bars.RESEARCH_DAYS (the desk's one setting, a knob on the workflow tab),
    or this module's own when that cannot be read."""
    try:
        from futuresfund import research_bars

        return int(getattr(research_bars, "RESEARCH_DAYS", RESEARCH_DAYS) or RESEARCH_DAYS)
    except Exception:  # noqa: BLE001
        return RESEARCH_DAYS
MIN_DAYS_SHARE = 0.4           # a slot counts when it traded on at least this share of the sessions seen
WINDOWS = (30, 60)             # the window lengths measured, in minutes
TOP = 4                        # busiest windows kept per length
EVENING = (18 * 60, 25 * 60)   # 18:00 to 01:00 next day, as minutes of the day (25:00 = 01:00)
DAY = (9 * 60 + 30, 16 * 60)   # 09:30 to 16:00
REFRESH_SECONDS = 7 * 24 * 3600
FIRST_PULL_SECONDS = 600
_LOCK = threading.Lock()
_CACHE: dict = {"stamp": None, "clock": None}


def path() -> Path:
    return Path(__file__).resolve().parent / "researchNotes" / "volume_clock.json"


def _slot_averages(bars, now: float) -> tuple[dict[int, float], int]:
    """Average volume by 5-minute slot of the day (minutes from midnight New York) over the weekday bars of the last
    RESEARCH_DAYS days, and how many sessions (dates) were seen. A slot counts only when it traded on MIN_DAYS_SHARE of them."""
    since = now - _days() * 86400
    volume: dict[int, float] = defaultdict(float)
    days: dict[int, set] = defaultdict(set)
    dates: set = set()
    for bar in bars:
        stamp = int(bar["t"])
        if stamp < since or not bar.get("v"):
            continue
        when = datetime.fromtimestamp(stamp, NY)
        if when.weekday() >= 5:
            continue
        slot = (when.hour * 60 + when.minute) - (when.hour * 60 + when.minute) % SLOT
        volume[slot] += float(bar["v"])
        days[slot].add(when.date())
        dates.add(when.date())
    sessions = len(dates)
    floor = max(1, int(sessions * MIN_DAYS_SHARE))
    averages = {slot: volume[slot] / len(days[slot]) for slot in volume if len(days[slot]) >= floor}
    return averages, sessions


def _busiest(averages: dict[int, float], minutes: int, total: float) -> list[dict]:
    """The TOP windows of this many minutes with the largest share of the day's volume, none overlapping another."""
    slots = sorted(averages)
    need = minutes // SLOT
    candidates = []
    for k in range(len(slots)):
        run = slots[k:k + need]
        if len(run) < need or run[-1] - run[0] != SLOT * (need - 1):
            continue
        candidates.append((sum(averages[s] for s in run) / total * 100.0 if total else 0.0, run[0]))
    candidates.sort(reverse=True)
    picked: list[dict] = []
    for share, start in candidates:
        if all(abs(start - item["start"]) >= minutes for item in picked):
            picked.append({"start": start, "end": start + minutes, "share": round(share, 1)})
        if len(picked) == TOP:
            break
    return picked


def hhmm(minute_of_day: int) -> str:
    minute = minute_of_day % (24 * 60)
    return f"{minute // 60:02d}:{minute % 60:02d}"


def measure(root: str, bars=None, now: float | None = None, timeframe: str = "5m") -> dict:
    """The clock for one instrument. bars (dicts with t and v) may be given, for tests; otherwise the research 5-minute bars."""
    now = time.time() if now is None else now
    if bars is None:
        from futuresfund.research_bars import research_series

        bars = research_series(root, timeframe, include_live=True)
    averages, sessions = _slot_averages(bars, now)
    total = sum(averages.values())
    evening = sum(v for s, v in averages.items() if EVENING[0] <= s or s < EVENING[1] - 24 * 60)
    day = sum(v for s, v in averages.items() if DAY[0] <= s < DAY[1])
    return {
        "root": str(root).upper(),
        "measured_at": int(now),
        "days": _days(),
        "sessions": sessions,
        "slots": len(averages),
        "busiest": {str(minutes): _busiest(averages, minutes, total) for minutes in WINDOWS},
        "evening_share": round(evening / total * 100.0, 1) if total else 0.0,
        "day_share": round(day / total * 100.0, 1) if total else 0.0,
    }


def refresh_all(roots=None) -> dict:
    """Measure every instrument with a chart folder (or the roots given) and store the clock. One instrument's fault
    leaves its old entry, if any, in place."""
    if roots is None:
        from futuresfund.charts import chart_roots

        roots = chart_roots()
    clock = dict(stored())
    for root in roots:
        try:
            entry = measure(root)
        except Exception as exc:  # noqa: BLE001 - keep measuring the other instruments
            entry = dict(clock.get(str(root).upper()) or {"root": str(root).upper()})
            entry["error"] = str(exc)
        if entry.get("sessions") or "error" in entry:
            clock[str(root).upper()] = entry
    file = path()
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(clock, indent=1), encoding="utf-8")
    tmp.replace(file)
    with _LOCK:
        _CACHE.update(stamp=None, clock=None)
    return clock


def stored() -> dict:
    """The stored clock, {root: measure}, read again only when the file changes."""
    file = path()
    try:
        info = file.stat()
    except OSError:
        return {}
    stamp = (info.st_mtime_ns, info.st_size)
    with _LOCK:
        if _CACHE["stamp"] == stamp and _CACHE["clock"] is not None:
            return _CACHE["clock"]
    try:
        clock = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    with _LOCK:
        _CACHE.update(stamp=stamp, clock=clock)
    return clock


def hours(root: str, count: int = 3, evening: bool = True) -> list[tuple[int, int]]:
    """The busiest `count` hours of the instrument as (start, end) minutes of the day, plus the evening open hour when the
    instrument trades an evening: the hours a strategy's windows may be moved inside. Empty when the clock has not been
    measured, and then the search leaves the windows where the script put them."""
    entry = stored().get(str(root).upper())
    if not entry:
        return []
    out = [(item["start"], item["end"]) for item in (entry.get("busiest") or {}).get("60", [])[:count]]
    if evening and (entry.get("evening_share") or 0) > 0 and all(start != EVENING[0] for start, _ in out):
        out.append((EVENING[0], EVENING[0] + 60))
    return out


def inside(root: str, minute_of_day: int) -> bool:
    """Whether a window start sits inside the instrument's busiest hours (True too when the clock is unmeasured)."""
    spans = hours(root)
    if not spans:
        return True
    return any(start <= minute_of_day < end for start, end in spans)


def text(root: str) -> str:
    """One sentence for a researcher's or developer's prompt."""
    entry = stored().get(str(root).upper())
    if not entry or not entry.get("busiest"):
        return f"{str(root).upper()}: the volume clock has not been measured yet; the 09:30 open is the usual busiest hour."
    busy = ", ".join(f"{hhmm(item['start'])}-{hhmm(item['end'])} ({item['share']}% of the day's volume)" for item in entry["busiest"].get("60", [])[:3])
    return (f"{entry['root']}: busiest hours {busy}; the evening 18:00-01:00 carries {entry.get('evening_share', 0)}% and the day "
            f"09:30-16:00 {entry.get('day_share', 0)}%, over {entry.get('sessions', 0)} sessions of the last {entry.get('days', RESEARCH_DAYS)} days.")


def table() -> list[dict]:
    """Rows for the library page: one per instrument, sortable by the page."""
    rows = []
    for root, entry in sorted(stored().items()):
        hour_items = (entry.get("busiest") or {}).get("60", [])
        half_items = (entry.get("busiest") or {}).get("30", [])
        rows.append({
            "root": root,
            "busiest_hour": f"{hhmm(hour_items[0]['start'])}-{hhmm(hour_items[0]['end'])}" if hour_items else "",
            "busiest_hour_share": hour_items[0]["share"] if hour_items else None,
            "second_hour": f"{hhmm(hour_items[1]['start'])}-{hhmm(hour_items[1]['end'])}" if len(hour_items) > 1 else "",
            "second_hour_share": hour_items[1]["share"] if len(hour_items) > 1 else None,
            "third_hour": f"{hhmm(hour_items[2]['start'])}-{hhmm(hour_items[2]['end'])}" if len(hour_items) > 2 else "",
            "third_hour_share": hour_items[2]["share"] if len(hour_items) > 2 else None,
            "busiest_half_hour": f"{hhmm(half_items[0]['start'])}-{hhmm(half_items[0]['end'])}" if half_items else "",
            "busiest_half_hour_share": half_items[0]["share"] if half_items else None,
            "evening_share": entry.get("evening_share"),
            "day_share": entry.get("day_share"),
            "sessions": entry.get("sessions"),
            "measured_at": entry.get("measured_at"),
            "error": entry.get("error"),
        })
    return rows


def supervise(board=None) -> threading.Thread:
    """Measure every instrument ten minutes after the desk starts and once a week after that."""

    def loop() -> None:
        time.sleep(FIRST_PULL_SECONDS)
        while True:
            try:
                clock = refresh_all()
                if board is not None:
                    board.post("Systems Administrator", f"The volume clock was measured for {len(clock)} instruments.", kind="info", channel="Systems Administrator")
            except Exception as exc:  # noqa: BLE001 - next week tries again
                if board is not None:
                    try:
                        board.post("Systems Administrator", f"The volume clock could not be measured: {exc}", kind="error", channel="Systems Administrator")
                    except Exception:  # noqa: BLE001
                        pass
            time.sleep(REFRESH_SECONDS)

    thread = threading.Thread(target=loop, daemon=True, name="volume-clock")
    thread.start()
    return thread

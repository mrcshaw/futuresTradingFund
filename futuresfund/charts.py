"""ES chart exports. The live book stays on the 15-minute file. Research reads the 5-minute and 15-minute files."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from futuresfund.config import ROOT
from futuresfund.csv_bars import parse_tradingview_csv

# The token is the comma-space prefix in the TradingView file name, so 15 does not match 5, 2, or 1.
_FRAMES = (("1h", ", 60_"), ("15m", ", 15_"), ("5m", ", 5_"), ("2m", ", 2_"), ("1m", ", 1_"))
NOT_INSTRUMENTS = {"DATAUPDATES", "HISTORICALDATA"}


_ROOTS_SECONDS = 60.0
_roots_seen: dict = {"at": 0.0, "roots": None}
_roots_lock = threading.Lock()


def chart_roots() -> list[str]:
    """Instruments that have a chart folder. A strategy is tested on each of these once.

    The folder scan is kept for a minute. Picking a study asks for every script, and each
    scan of chartData took a quarter of a second on the desk's mounted folder.
    """
    with _roots_lock:
        roots = _roots_seen["roots"]
        if roots is not None and time.monotonic() - _roots_seen["at"] < _ROOTS_SECONDS:
            return list(roots)
    roots = _scan_roots()
    with _roots_lock:
        _roots_seen.update(at=time.monotonic(), roots=list(roots))
    return roots


def _scan_roots() -> list[str]:
    folder = ROOT / "chartData"
    found = []
    if folder.is_dir():
        for child in sorted(folder.iterdir(), key=lambda path: path.name.lower()):
            if child.is_dir() and any(child.glob("*.csv")):
                name = child.name.upper()
                if name == "GOLD":
                    name = "GC"
                # chartData/dataUpdates holds new exports waiting to be filed. It is not an instrument.
                if name in NOT_INSTRUMENTS:
                    continue
                if name not in found:
                    found.append(name)
    return found or ["ES"]


def chart_exports(root: str = "ES") -> dict[str, list[Path]]:
    """Every chart export for one root, oldest file first, by timeframe."""
    grouped: dict[str, list[Path]] = {}
    for path in _chart_files(root):
        for frame, token in _FRAMES:
            if token in path.name:
                grouped.setdefault(frame, []).append(path)
                break
    return {frame: sorted(paths, key=lambda path: path.stat().st_mtime) for frame, paths in grouped.items()}


def chart_paths(root: str = "ES") -> dict[str, Path]:
    """Chart files for one root. ES is chartData/es, Nasdaq is chartData/nq, and gold is chartData/gc."""
    grouped = chart_exports(root)
    chosen: dict[str, Path] = {}
    for frame, paths in grouped.items():
        with_volume = [path for path in paths if _header_has_volume(path)]
        pool = with_volume or paths
        chosen[frame] = max(pool, key=lambda path: path.stat().st_mtime)
    return chosen


def _chart_files(root: str) -> list[Path]:
    from futuresfund.contracts import product_root

    folder_name = product_root(root).lower() or "es"
    folder = ROOT / "chartData" / folder_name
    found = [path for path in folder.glob("*.csv")] if folder.is_dir() else []
    if found or root != "ES":
        return found
    seen: set[Path] = set()
    leftover = []
    for pattern in ("CME_MINI_ES1*.csv", "CME_MINI_DL_ES1*.csv"):
        for path in ROOT.glob(pattern):
            if path in seen:
                continue
            seen.add(path)
            leftover.append(path)
    return leftover


def _header_has_volume(path: Path) -> bool:
    names = {"volume", "vol", "v"}
    try:
        line = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()[0]
    except OSError:
        return False
    columns = [part.strip().lower().replace(" ", "") for part in line.split(",") if part.strip()]
    return any(column in names for column in columns)


def chart_columns() -> dict[str, list[str]]:
    """Header columns for each chart file."""
    found: dict[str, list[str]] = {}
    for name, path in chart_paths().items():
        line = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()[0]
        found[name] = [part.strip() for part in line.split(",") if part.strip()]
    return found


_VOLUME_READY = {"stamp": None, "value": False}


def charts_have_volume() -> bool:
    """True when an engine chart actually has contract volume on its bars.

    Alerts can store volume without landing on the exported chart. Those bars do not
    make a volume script runnable.
    """
    stamp = _volume_stamp()
    if _VOLUME_READY["stamp"] == stamp:
        return bool(_VOLUME_READY["value"])
    names = {"volume", "vol", "v"}
    ready = any(column.lower().replace(" ", "") in names for columns in chart_columns().values() for column in columns)
    if not ready:
        ready = any(
            float(bar.get("v") or 0) > 0
            for timeframe in ("5m", "15m")
            for bar in load_chart(timeframe)
        )
    _VOLUME_READY["stamp"] = stamp
    _VOLUME_READY["value"] = ready
    return ready


def _volume_stamp() -> tuple:
    from futuresfund.config import BARS_PATH

    marks = [BARS_PATH.stat().st_mtime if BARS_PATH.is_file() else 0]
    for path in chart_paths().values():
        marks.append(path.stat().st_mtime if path.is_file() else 0)
    return tuple(marks)


def load_chart(timeframe: str, root: str = "ES") -> list[dict]:
    path = chart_paths(root).get(timeframe)
    if path is None:
        return []
    bars = parse_tradingview_csv(path.read_text(encoding="utf-8-sig", errors="replace"))
    if root != "ES":
        return bars
    return _with_recorded_volume(bars)


def _with_recorded_volume(bars: list[dict]) -> list[dict]:
    """Copy volume, profile, and delta from alerts onto the exported bars with the same time."""
    from futuresfund.chart_feed import _epoch_ms
    from futuresfund.research import load_bars

    recorded = {}
    for bar in load_bars():
        if float(bar.get("v") or 0) <= 0:
            continue
        stamp = _epoch_ms(bar.get("t"))
        if stamp is not None:
            recorded[stamp] = bar
    if not recorded:
        return bars
    for bar in bars:
        stamp = _epoch_ms(bar.get("t"))
        live = recorded.get(stamp)
        if not live:
            continue
        bar["v"] = live.get("v") or 0
        for key in ("poc", "poc_volume", "delta", "delta_pct"):
            if live.get(key) is not None:
                bar[key] = live[key]
    return bars

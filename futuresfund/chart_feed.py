"""Live candles from TradingView. Ingestion writes them. The chart folds them into any timeframe."""

from __future__ import annotations

import json
from collections import defaultdict, deque
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from futuresfund.config import LIVE_ARCHIVE_DIR, LIVE_BARS_PATH
from futuresfund.contracts import root_of
from futuresfund.timeframe import bar_minutes, parse_timeframe

_EASTERN = ZoneInfo("America/New_York")
# The chart file as this process last wrote it: its path, time and size, and its rows.
_held: tuple = (None, [])
# Candles of a traded chart that are in the archive already, while the chart file still waits for them.
_early: dict[tuple, dict] = {}


def _epoch_ms(value) -> int | None:
    """Chart times are US Eastern when they have no timezone."""
    text = str(value or "").strip()
    if not text:
        return None
    if text.lstrip("-").isdigit():
        number = int(text)
        return number if abs(number) > 10_000_000_000 else number * 1000
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_EASTERN)
    return int(parsed.timestamp() * 1000)


def record_live_bar(signal: dict, bar: dict) -> dict:
    """Keep the alert's own candle. A repeat of the same minute replaces that minute."""
    global _held
    rows = _rows()
    stored = _stored(signal, bar, rows)
    key = _key(stored)
    kept = [row for row in rows if _key(row) != key]
    kept.append(stored)
    kept.sort(key=lambda row: row.get("epoch") or 0)
    _seed_archive(kept)
    kept = kept[-20000:]
    _save(kept)
    _held = (_stamp(), kept)
    if _early.pop(key, None) != stored:
        _archive(stored)
    return stored


def archive_first(signal: dict, bar: dict) -> dict:
    """Put the candle of a traded chart in the archive, where the strategy's run finds it, ahead of the chart file.

    The chart file holds every contract and is written whole for each candle: on the busy desk that kept a candle
    from the strategy for 5 to 40 seconds (2026-12-24). record_live_bar still follows for the chart.
    """
    path, rows = _held[0], _held[1]
    stored = _stored(signal, bar, rows if path and path[0] == str(LIVE_BARS_PATH) else _load())
    _archive(stored)
    if len(_early) > 200:
        _early.clear()
    _early[_key(stored)] = stored
    return stored


def _key(row: dict) -> tuple:
    return row.get("root"), row.get("timeframe"), row.get("epoch")


def _stored(signal: dict, bar: dict, rows: list[dict]) -> dict:
    frame = parse_timeframe(signal.get("timeframe") or "1m")
    instrument = str(signal.get("instrument") or "ES1!")
    stored = {
        "instrument": instrument,
        "root": _root(instrument),
        "timeframe": frame,
        "t": bar["t"],
        "epoch": _epoch_ms(bar["t"]),
        "o": bar["o"],
        "h": bar["h"],
        "l": bar["l"],
        "c": bar["c"],
        "v": bar.get("v") or 0,
        "macd": _first(signal, bar, "macd"),
        "macd_signal": _first(signal, bar, "macd_signal"),
        "macd_histogram": _first(signal, bar, "macd_histogram"),
        "delta": _first(signal, bar, "delta"),
        "delta_pct": _first(signal, bar, "delta_pct"),
        "delta_high": _first(signal, bar, "delta_high"),
        "delta_low": _first(signal, bar, "delta_low"),
        "poc": _first(signal, bar, "poc"),
        "poc_volume": _first(signal, bar, "poc_volume"),
    }
    root = place_root(stored["root"], stored["c"], _anchors(rows))
    if root and root != stored["root"]:
        stored["root"] = root
        stored["instrument"] = f"{root}1!"
    return stored


def live_bars(root: str) -> list[dict]:
    return [row for row in _load() if row.get("root") == root and row.get("epoch")]


def _archive_dir():
    """The archive sits beside the live candle file, so a test that moves that file moves the archive too."""
    if LIVE_BARS_PATH.parent == LIVE_ARCHIVE_DIR.parent:
        return LIVE_ARCHIVE_DIR
    return LIVE_BARS_PATH.parent / LIVE_ARCHIVE_DIR.name


def archived_bars(root: str) -> list[dict]:
    """Every alert candle kept for one root. The chart file above keeps only the newest 20,000."""
    _seed_archive(None)
    found: dict[tuple, dict] = {}
    folder = _archive_dir()
    if not folder.is_dir():
        return []
    for path in sorted(folder.glob(f"{root}_*.jsonl")):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("root") == root and row.get("epoch"):
                found[(row.get("timeframe"), row["epoch"])] = row
    return [found[key] for key in sorted(found, key=lambda item: item[1])]


def _archive(row: dict) -> None:
    if not row.get("root") or not row.get("epoch"):
        return
    month = datetime.fromtimestamp(row["epoch"] / 1000, timezone.utc).strftime("%Y-%m")
    folder = _archive_dir()
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f"{row['root']}_{month}.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")


def _seed_archive(rows: list[dict] | None) -> None:
    """The first time, copy the candles already on file into the archive."""
    folder = _archive_dir()
    if folder.is_dir():
        return
    folder.mkdir(parents=True, exist_ok=True)
    for row in rows if rows is not None else _load():
        _archive(row)


def place_root(named: str, price: float | None, anchors: dict[str, float]) -> str:
    """Keep a print on the contract it matches. A mislabeled alert must not freeze the other chart."""
    if not named or price is None:
        return named
    try:
        number = float(price)
    except (TypeError, ValueError):
        return named
    named_close = anchors.get(named)
    if named_close in (None, 0):
        return named
    named_distance = abs(number - named_close) / abs(named_close)
    if named_distance <= 0.08:
        return named
    best = named
    best_distance = named_distance
    for root, close in anchors.items():
        if root == named or close in (None, 0):
            continue
        distance = abs(number - close) / abs(close)
        if distance <= 0.02 and distance < best_distance:
            best = root
            best_distance = distance
    return best


def fold_bars(bars: list[dict], timeframe: str) -> list[dict]:
    """Build display candles from finer bars. The last candle stays open until the next one starts."""
    minutes = bar_minutes(timeframe)
    width = minutes * 60 * 1000
    groups: dict[int, list[dict]] = {}
    for bar in bars:
        epoch = bar.get("epoch")
        if epoch is None:
            epoch = _epoch_ms(bar.get("t"))
        if epoch is None:
            continue
        bucket = epoch - (epoch % width)
        groups.setdefault(bucket, []).append(bar)
    candles = []
    for bucket in sorted(groups):
        chunk = sorted(groups[bucket], key=lambda row: row.get("epoch") or 0)
        first, last = chunk[0], chunk[-1]
        candle = {
            "t": datetime.fromtimestamp(bucket / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
            "et": datetime.fromtimestamp(bucket / 1000, timezone.utc).astimezone(_EASTERN).strftime("%Y-%m-%d %H:%M"),
            "o": first["o"],
            "h": max(row["h"] for row in chunk),
            "l": min(row["l"] for row in chunk),
            "c": last["c"],
            "v": sum(float(row.get("v") or 0) for row in chunk),
            "forming": False,
        }
        _last_indicator(candle, chunk, "macd")
        _last_indicator(candle, chunk, "macd_signal")
        _last_indicator(candle, chunk, "macd_histogram")
        _last_indicator(candle, chunk, "poc")
        _last_indicator(candle, chunk, "poc_volume")
        _last_indicator(candle, chunk, "delta_pct")
        deltas = [row.get("delta") for row in chunk if row.get("delta") is not None]
        if deltas:
            candle["delta"] = sum(float(value) for value in deltas)
        candles.append(candle)
    if candles:
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
        last_bucket = _epoch_ms(candles[-1]["t"]) or 0
        candles[-1]["forming"] = last_bucket + width > now
    return candles


def _first(signal: dict, bar: dict, key: str):
    if signal.get(key) is not None:
        return signal.get(key)
    return bar.get(key)


def _last_indicator(candle: dict, chunk: list[dict], key: str) -> None:
    for row in reversed(chunk):
        if row.get(key) is not None:
            candle[key] = row[key]
            return


def _load() -> list[dict]:
    if not LIVE_BARS_PATH.is_file():
        return []
    try:
        data = json.loads(LIVE_BARS_PATH.read_text(encoding="utf-8") or "[]")
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return _put_right(data)


def _stamp() -> tuple | None:
    try:
        seen = LIVE_BARS_PATH.stat()
    except OSError:
        return None
    return str(LIVE_BARS_PATH), seen.st_mtime_ns, seen.st_size


def _rows() -> list[dict]:
    """The chart file for the recorder. Its own last writing is still in memory and is not read back."""
    stamp = _stamp()
    return _put_right(_held[1]) if stamp is not None and stamp == _held[0] else _load()


def _put_right(data: list[dict]) -> list[dict]:
    if _refile(data):
        _save(data)
    now = int(datetime.now(timezone.utc).timestamp() * 1000)
    for row in data:
        epoch = row.get("epoch")
        if not isinstance(epoch, (int, float)) or epoch - now <= 15 * 60 * 1000:
            continue
        text = str(row.get("t") or "")[:19]
        try:
            parsed = datetime.strptime(text, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        row["epoch"] = int(parsed.timestamp() * 1000)
        row["t"] = parsed.strftime("%Y-%m-%dT%H:%M:%S+00:00")
    return data


def _save(rows: list[dict]) -> None:
    LIVE_BARS_PATH.parent.mkdir(parents=True, exist_ok=True)
    LIVE_BARS_PATH.write_text(json.dumps(rows), encoding="utf-8")


def _anchors(rows: list[dict]) -> dict[str, float]:
    """The price each contract trades at: its newest close near the middle of its last 40."""
    closes: dict[str, deque] = defaultdict(lambda: deque(maxlen=40))
    for row in rows:
        if not row.get("root") or row.get("c") in (None, ""):
            continue
        try:
            closes[str(row["root"])].append(float(row["c"]))
        except (TypeError, ValueError):
            continue
    return {root: _anchor_close(sample) for root, sample in closes.items() if sample}


def _anchor_close(sample) -> float:
    median = sorted(sample)[len(sample) // 2]
    if median == 0:
        return median
    for price in reversed(sample):
        if abs(price - median) / abs(median) <= 0.08:
            return price
    return median


def _refile(rows: list[dict]) -> bool:
    anchors = _anchors(rows)
    changed = False
    for row in rows:
        named = str(row.get("root") or "")
        target = place_root(named, row.get("c"), anchors)
        if target and target != named:
            row["root"] = target
            row["instrument"] = f"{target}1!"
            changed = True
    return changed


def _root(contract: str) -> str:
    try:
        return root_of(contract)
    except ValueError:
        return ""

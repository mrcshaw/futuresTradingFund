"""Fill holes in the alert-candle archive with Yahoo Finance 1-minute bars.

Owner, 2026-12-11: the TradingView alerts stopped Dec 7 00:04 to Dec 10 22:09 ET while the tunnel address changed, and
the weekly lists had no week to rank. Yahoo keeps 1-minute futures bars for the last 7 days; on the minutes both had,
highs and lows agreed and opens and closes were off by a tick or two now and then. A filled candle carries
source "yahoo" and no delta or POC (Yahoo has none), and only minutes missing from the archive are added.

Volume is checked (2026-12-12): Yahoo's 1-minute bar at 16:59 can carry about the whole day's volume (NQ Dec 9 16:59:
733,359 where the minutes around it are 200 to 300). That one row made a profile row the point of control for the
week and stopped a volume-profile script from taking the trade TradingView took. Each minute is held against Yahoo's
own 5-minute bar: where a bucket's minutes add up to far more than its 5-minute volume, the largest minute becomes the
5-minute volume less the others. A 5-minute bar of 0 is Yahoo's own hole and is not used.
"""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")


def _marks_path():
    from pathlib import Path

    return Path.home() / ".futuresfund" / "bars_filled.json"


def filled_at(root: str) -> float:
    """When minutes were last filled into this root's archive (or its micro's or full-size contract's), as an epoch;
    0 when never. A run made before it is rerun on the filled bars."""
    from futuresfund.script_trades import SAME_PRICE

    try:
        marks = json.loads(_marks_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0.0
    family = next((group for group in SAME_PRICE if root in group), (root,))
    return max((float(marks.get(member) or 0.0) for member in family), default=0.0)


def _mark(root: str) -> None:
    import time

    path = _marks_path()
    try:
        marks = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        marks = {}
    marks[root] = time.time()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(marks), encoding="utf-8")


def _symbols(root: str) -> list[str]:
    from futuresfund.script_trades import SAME_PRICE

    family = next((group for group in SAME_PRICE if root in group), (root,))
    return [f"{root}=F"] + [f"{member}=F" for member in family if member != root]


def _have(root: str) -> set[int]:
    from futuresfund.chart_feed import _archive_dir

    out = set()
    for path in sorted(_archive_dir().glob(f"{root}_*.jsonl"))[-2:]:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                stamp = json.loads(line).get("epoch")
            except (ValueError, AttributeError):
                continue
            if stamp:
                out.add(int(stamp) // 1000)
    return out


def yahoo_minutes(root: str, start: datetime, end: datetime) -> tuple[str, list[dict]]:
    """The 1-minute bars of the first Yahoo symbol of the root's family that has any, as archive rows."""
    import yfinance as yf

    for symbol in _symbols(root):
        try:
            frame = yf.Ticker(symbol).history(start=start, end=end, interval="1m", prepost=True)
        except Exception:
            continue
        if frame is None or frame.empty:
            continue
        rows = []
        for stamp, bar in frame.iterrows():
            epoch = int(stamp.timestamp())
            rows.append({
                "instrument": f"{root}!", "root": root, "timeframe": "1m",
                "t": datetime.fromtimestamp(epoch, ET).strftime("%Y-%m-%dT%H:%M:%S"), "epoch": epoch * 1000,
                "o": float(bar["Open"]), "h": float(bar["High"]), "l": float(bar["Low"]), "c": float(bar["Close"]),
                "v": float(bar["Volume"]), "macd": None, "macd_signal": None, "macd_histogram": None,
                "delta": None, "delta_pct": None, "delta_high": None, "delta_low": None, "poc": None, "poc_volume": None,
                "source": "yahoo", "yahoo_symbol": symbol,
            })
        return symbol, _checked(symbol, rows, start, end)
    return "", []


VOLUME_TIMES = 3.0   # a bucket's minutes adding to this many times Yahoo's own 5-minute volume hold a bad minute


def yahoo_buckets(symbol: str, start: datetime, end: datetime) -> dict[int, float]:
    """Yahoo's 5-minute volumes by bar open (epoch seconds)."""
    import yfinance as yf

    try:
        frame = yf.Ticker(symbol).history(start=start, end=end, interval="5m", prepost=True)
    except Exception:
        return {}
    if frame is None or frame.empty:
        return {}
    return {int(stamp.timestamp()): float(bar["Volume"]) for stamp, bar in frame.iterrows()}


def volume_fixes(rows: list[dict], buckets: dict[int, float], times: float = VOLUME_TIMES) -> dict[int, float]:
    """The minutes whose volume is not real, with the volume to use: {minute epoch seconds: volume}.

    In a 5-minute bucket whose minutes add up to more than `times` its own 5-minute volume, the largest minute becomes
    the 5-minute volume less the other minutes (never below 0). A bucket Yahoo reports as 0 is left alone: its
    5-minute series has holes where the minutes are real (the 18:00 bars)."""
    by_bucket: dict[int, list[dict]] = {}
    for row in rows:
        second = int(row["epoch"]) // 1000
        by_bucket.setdefault(second - second % 300, []).append(row)
    out = {}
    for bucket, minutes in by_bucket.items():
        whole = float(buckets.get(bucket) or 0.0)
        total = sum(float(m.get("v") or 0.0) for m in minutes)
        if whole <= 0 or total <= times * whole:
            continue
        worst = max(minutes, key=lambda m: float(m.get("v") or 0.0))
        others = total - float(worst.get("v") or 0.0)
        out[int(worst["epoch"]) // 1000] = max(0.0, whole - others)
    return out


def _checked(symbol: str, rows: list[dict], start: datetime, end: datetime) -> list[dict]:
    """The rows with any bad minute's volume put right, the volume Yahoo sent kept beside it."""
    fixes = volume_fixes(rows, yahoo_buckets(symbol, start, end)) if rows else {}
    return [{**row, "v": fixes[int(row["epoch"]) // 1000], "yahoo_volume": row["v"]}
            if int(row["epoch"]) // 1000 in fixes else row for row in rows]


def repair_volumes(root: str, start: datetime, end: datetime) -> dict:
    """Put right the bad Yahoo volumes already in the root's archive between start and end. The corrected minute is
    appended (the last row for a minute is the one read), so nothing is deleted, and the root is marked for a rerun."""
    from futuresfund.chart_feed import _archive, _archive_dir

    lo, hi = int(start.timestamp()), int(end.timestamp())
    latest: dict[int, dict] = {}
    for path in sorted(_archive_dir().glob(f"{root}_*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                second = int(row.get("epoch")) // 1000
            except (ValueError, TypeError, AttributeError):
                continue
            if lo <= second < hi and row.get("timeframe") == "1m":
                latest[second] = row
    filled = [row for row in latest.values() if row.get("source") == "yahoo"]
    fixed = []
    for symbol in sorted({str(row.get("yahoo_symbol") or f"{root}=F") for row in filled}):
        rows = [row for row in filled if str(row.get("yahoo_symbol") or f"{root}=F") == symbol]
        for second, volume in volume_fixes(rows, yahoo_buckets(symbol, start, end)).items():
            row = latest[second]
            _archive({**row, "v": volume, "yahoo_volume": row.get("v")})
            fixed.append({"t": row.get("t"), "was": row.get("v"), "now": volume})
    if fixed:
        _mark(root)
    return {"root": root, "checked": len(filled), "fixed": fixed}


def fill(root: str, start: datetime, end: datetime) -> dict:
    """Append the Yahoo minutes the root's archive is missing between start and end. Appends only, so a live alert
    written at the same moment is never lost; readers sort by epoch."""
    from futuresfund.chart_feed import _archive

    have = _have(root)
    symbol, rows = yahoo_minutes(root, start, end)
    lo, hi = int(start.timestamp()), int(end.timestamp())
    added = [row for row in rows if lo <= row["epoch"] // 1000 < hi and row["epoch"] // 1000 not in have]
    for row in added:
        _archive(row)
    if added:
        _mark(root)
    return {"root": root, "symbol": symbol, "yahoo": len(rows), "added": len(added)}

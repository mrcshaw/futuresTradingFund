"""Import TradingView's own one-minute bars into the alert-candle archive.

Owner, 2026-12-11: the alerts stopped Dec 7 to Dec 10 and the gap was filled from Yahoo, whose bars differ from
TradingView's by a tick or two here and there; the trades on those bars then differ from TradingView's, which is the
validation. TradingView's "Export chart data…" on a 1 minute chart gives its own bars as a CSV (time, open, high,
low, close, Volume; the time as a UNIX stamp or an ISO date, by the export's setting). Those rows replace Yahoo's
for the same minutes and fill minutes nobody had. An alert candle is TradingView's already and is kept.
"""
from __future__ import annotations

import csv
import io
import json
import statistics
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
SOURCE = "tradingview"


def _stamp(value: str) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        number = float(text)
        return int(number / 1000) if number > 10_000_000_000 else int(number)
    except ValueError:
        pass
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int(moment.timestamp())


def parse_export(text: str) -> list[dict]:
    """The export's bars as {epoch (seconds), o, h, l, c, v}, oldest first. Only a 1 minute export is accepted."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    names = {str(name or "").strip().lower(): name for name in (reader.fieldnames or [])}
    need = ["time", "open", "high", "low", "close"]
    missing = [name for name in need if name not in names]
    if missing:
        raise ValueError(f"This is not a TradingView chart export: no {', '.join(missing)} column. "
                         "Use the chart's Export chart data… on the 1 minute chart.")
    volume = names.get("volume")
    rows = []
    for raw in reader:
        epoch = _stamp(raw.get(names["time"]))
        if epoch is None:
            continue
        try:
            rows.append({"epoch": epoch, "o": float(raw[names["open"]]), "h": float(raw[names["high"]]),
                         "l": float(raw[names["low"]]), "c": float(raw[names["close"]]),
                         "v": float(raw.get(volume) or 0) if volume else 0.0})
        except (TypeError, ValueError):
            continue
    rows.sort(key=lambda row: row["epoch"])
    if len(rows) < 2:
        raise ValueError("The export holds fewer than two bars.")
    steps = [b["epoch"] - a["epoch"] for a, b in zip(rows, rows[1:]) if b["epoch"] > a["epoch"]]
    if statistics.median(steps) != 60:
        raise ValueError(f"The export's bars are {int(statistics.median(steps) // 60)} minutes apart; export the 1 minute chart.")
    return rows


def _sources(root: str) -> dict[int, str]:
    """Each archived minute's source for the root: 'alert' unless a row says otherwise; the last row for a minute wins."""
    from futuresfund.chart_feed import _archive_dir

    out: dict[int, str] = {}
    for path in sorted(_archive_dir().glob(f"{root}_*.jsonl"))[-3:]:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                row = json.loads(line)
                epoch = int(row.get("epoch") or 0) // 1000
            except (ValueError, AttributeError, TypeError):
                continue
            if epoch:
                out[epoch] = str(row.get("source") or "alert")
    return out


def import_bars(root: str, text: str) -> dict:
    """Append the export's minutes that are not alert candles to the root's archive, replacing Yahoo's and filling
    the missing ones. Returns the counts and the span. The runs on those bars are marked to rerun."""
    from futuresfund.chart_feed import _archive
    from futuresfund.yahoo_fill import _mark

    root = str(root or "").strip().upper()
    if not root:
        raise ValueError("Pick the market the export is for.")
    rows = parse_export(text)
    have = _sources(root)
    replaced = added = kept = 0
    for row in rows:
        source = have.get(row["epoch"])
        if source == "alert":
            kept += 1
            continue
        if source == SOURCE:
            continue
        _archive({
            "instrument": f"{root}!", "root": root, "timeframe": "1m",
            "t": datetime.fromtimestamp(row["epoch"], ET).strftime("%Y-%m-%dT%H:%M:%S"), "epoch": row["epoch"] * 1000,
            "o": row["o"], "h": row["h"], "l": row["l"], "c": row["c"], "v": row["v"],
            "macd": None, "macd_signal": None, "macd_histogram": None,
            "delta": None, "delta_pct": None, "delta_high": None, "delta_low": None, "poc": None, "poc_volume": None,
            "source": SOURCE,
        })
        if source:
            replaced += 1
        else:
            added += 1
    if replaced or added:
        _mark(root)
    return {"root": root, "bars": len(rows), "replaced": replaced, "added": added, "alerts_kept": kept,
            "from": datetime.fromtimestamp(rows[0]["epoch"], ET).strftime("%Y-%m-%d %H:%M"),
            "through": datetime.fromtimestamp(rows[-1]["epoch"], ET).strftime("%Y-%m-%d %H:%M")}

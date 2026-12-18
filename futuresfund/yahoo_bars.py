"""Yahoo Finance 5-minute bars for the day sessions the desk's own series lacks (owner, 2026-12-17: "can we fill this
data hole, otherwise I will buy the data").

The alert feed missed NQ's day session on 2026-10-23, 10-26 to 10-30, 11-04 and 11-09, ES's on 11-04 and 11-09, and
gold's from 11-02 to 11-16. Yahoo keeps the last 60 days of 5-minute futures bars (NQ=F, ES=F, GC=F ...), read here
straight from its chart API, so no yfinance is needed. update(root) pulls them and keeps every bar in
chartData/<root>/yahoo_5m.json, so a bar stays after Yahoo drops it. research_bars adds a stored bar only where the
series has no bar for that 5-minute slot (or none of the three slots of a 15-minute bar) while the market is open,
with source "yahoo". The desk's own bars always win. Yahoo's 5-minute volume is whole (the 1-minute volume fault
yahoo_fill guards against is not in the 5-minute bars); its prices differ from TradingView's by a tick now and then,
so a trade inside a filled stretch can differ from the Strategy Tester's. The 1-minute archive is not filled from
here: Yahoo keeps 1-minute bars for a week only, and tv_bars.import_bars takes TradingView's own 1-minute export.
"""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path

WIDTH = 300
RANGE = "60d"
_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=5m&range={range}&includePrePost=true"
_LOCK = threading.Lock()
_CACHE: dict[tuple, tuple] = {}


def path(root: str, base: Path | None = None) -> Path:
    """chartData/<root>/yahoo_5m.json, beside the root's TradingView exports."""
    from futuresfund.charts import ROOT
    from futuresfund.contracts import product_root

    folder = (base or ROOT / "chartData") / (product_root(root).lower() or str(root).lower())
    return folder / "yahoo_5m.json"


def _symbols(root: str) -> list[str]:
    from futuresfund.yahoo_fill import _symbols

    return _symbols(str(root or "").upper())


def fetch(root: str, symbol: str | None = None, timeout: float = 60.0) -> tuple[str, dict[int, tuple]]:
    """Yahoo's 5-minute bars for the root, the symbol that answered and {epoch: (o, h, l, c, v)}; empty when none did."""
    for name in ([symbol] if symbol else _symbols(root)):
        request = urllib.request.Request(_URL.format(symbol=name, range=RANGE), headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as answer:
                data = json.load(answer)
            result = data["chart"]["result"][0]
            stamps = result["timestamp"]
            quote = result["indicators"]["quote"][0]
        except Exception:  # noqa: BLE001 - a symbol Yahoo does not know or a network fault: try the next symbol
            continue
        bars = {}
        for k, stamp in enumerate(stamps):
            try:
                row = (float(quote["open"][k]), float(quote["high"][k]), float(quote["low"][k]), float(quote["close"][k]), float(quote["volume"][k] or 0))
            except (TypeError, ValueError, IndexError):
                continue
            if any(value != value for value in row[:4]):
                continue
            bars[int(stamp) - int(stamp) % WIDTH] = tuple(round(value, 4) for value in row)
        if bars:
            return name, bars
    return "", {}


def stored(root: str, base: Path | None = None) -> dict[int, tuple]:
    """The bars kept for the root, {epoch: (o, h, l, c, v)}, read again only when the file changes."""
    file = path(root, base)
    try:
        info = file.stat()
    except OSError:
        return {}
    key = str(file)
    with _LOCK:
        kept = _CACHE.get(key)
        if kept is not None and kept[0] == (info.st_mtime_ns, info.st_size):
            return kept[1]
    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    bars = {int(epoch): tuple(float(v) for v in row[:5]) for epoch, row in (raw.get("bars") or {}).items()}
    with _LOCK:
        _CACHE[key] = ((info.st_mtime_ns, info.st_size), bars)
    return bars


def update(root: str, base: Path | None = None, symbol: str | None = None) -> dict:
    """Pull Yahoo's last 60 days and keep every bar not stored yet. Returns the symbol and the counts."""
    name, fresh = fetch(root, symbol)
    have = dict(stored(root, base))
    added = {epoch: row for epoch, row in fresh.items() if epoch not in have}
    if added:
        have.update(added)
        file = path(root, base)
        file.parent.mkdir(parents=True, exist_ok=True)
        payload = {"root": str(root).upper(), "symbol": name, "width": WIDTH, "bars": {str(epoch): list(row) for epoch, row in sorted(have.items())}}
        tmp = file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.replace(file)
    return {"root": str(root).upper(), "symbol": name, "yahoo": len(fresh), "added": len(added), "stored": len(have)}


def folded(root: str, width: int, base: Path | None = None) -> dict[int: tuple]:
    """The stored bars at a chart width: the 5-minute bars as they are, 15-minute bars from three whole 5-minute ones.
    Any other width gets nothing."""
    bars = stored(root, base)
    if not bars or width == WIDTH:
        return dict(bars)
    if width != 3 * WIDTH:
        return {}
    groups: dict[int, list[int]] = {}
    for epoch in bars:
        groups.setdefault(epoch - epoch % width, []).append(epoch)
    out = {}
    for bucket, stamps in groups.items():
        if len(stamps) < 3:
            continue
        stamps.sort()
        parts = [bars[stamp] for stamp in stamps]
        out[bucket] = (parts[0][0], max(p[1] for p in parts), min(p[2] for p in parts), parts[-1][3], sum(p[4] for p in parts))
    return out

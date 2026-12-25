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
import time
import urllib.request
from pathlib import Path

WIDTH = 300
RANGE = "60d"
_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=5m&range={range}&includePrePost=true"
_LOCK = threading.Lock()
_CACHE: dict[tuple, tuple] = {}


BASE_DIR: Path | None = None   # tests point the store at a folder of their own (tests/__init__.py), never the desk's chart data


def path(root: str, base: Path | None = None) -> Path:
    """chartData/<root>/yahoo_5m.json, beside the root's TradingView exports (or under base, or BASE_DIR when a test set one)."""
    from futuresfund.charts import ROOT
    from futuresfund.contracts import product_root

    folder = Path(base or BASE_DIR or ROOT / "chartData") / (product_root(root).lower() or str(root).lower())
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
            # The newest one is still being built on Yahoo's side, whose prices run ten minutes late, and Yahoo ends
            # the list with the last price as a bar of its own. The next pull has it whole.
            del bars[max(bars)]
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
    # One price and no volume is a last price that was kept as a bar before 2026-12-24. The next pull replaces it.
    bars = {epoch: row for epoch, row in bars.items() if row[4] or min(row[:4]) != max(row[:4])}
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


REFRESH_SECONDS = 6 * 3600   # Yahoo's 60-day window moves a day a day; four pulls a day keep every hole covered
FIRST_PULL_SECONDS = 180     # let the desk finish starting before the first pull


def refresh_all(roots=None, base: Path | None = None) -> list[dict]:
    """Pull Yahoo's bars for every instrument with a chart folder (or the roots given). One instrument's fault
    never stops the others; its row carries the error."""
    if roots is None:
        from futuresfund.charts import chart_roots

        roots = chart_roots()
    out = []
    for root in roots:
        try:
            out.append(update(root, base))
        except Exception as exc:  # noqa: BLE001 - keep pulling the other instruments
            out.append({"root": str(root).upper(), "symbol": "", "yahoo": 0, "added": 0, "stored": 0, "error": str(exc)})
    return out


SOON_SECONDS = 300
_ASKED: dict[str, float] = {}


def fill_soon(root: str) -> bool:
    """Pull one instrument's bars now, on a thread of its own and at most every SOON_SECONDS.

    A running strategy found a hole in its chart (live_trading._hole), and the next pull of every instrument can be
    six hours away. True when a pull was started."""
    name = str(root or "").upper()
    with _LOCK:
        asked = _ASKED.get(name)
        if asked is not None and time.monotonic() - asked < SOON_SECONDS:
            return False
        _ASKED[name] = time.monotonic()
    threading.Thread(target=update, args=(name,), daemon=True, name="yahoo-bars-soon").start()
    return True


def supervise(board=None) -> threading.Thread:
    """Pull the bars for every instrument shortly after the desk starts and every REFRESH_SECONDS after that, so a
    hole in the alert feed is covered while Yahoo still has those days. Posts the counts when something was added."""

    def loop() -> None:
        time.sleep(FIRST_PULL_SECONDS)
        while True:
            try:
                rows = refresh_all()
                added = [f"{row['root']} {row['added']}" for row in rows if row.get("added")]
                failed = [row["root"] for row in rows if row.get("error") or not row.get("symbol")]
                if board is not None and (added or failed):
                    text = "Yahoo 5-minute bars pulled" + (": " + ", ".join(added) if added else "") + (
                        "; nothing came back for " + ", ".join(failed) if failed else "") + "."
                    board.post("Systems Administrator", text, kind="info", channel="Systems Administrator")
            except Exception as exc:  # noqa: BLE001 - the next pull tries again
                if board is not None:
                    try:
                        board.post("Systems Administrator", f"The Yahoo bar pull failed: {exc}", kind="error", channel="Systems Administrator")
                    except Exception:  # noqa: BLE001
                        pass
            time.sleep(REFRESH_SECONDS)

    thread = threading.Thread(target=loop, daemon=True, name="yahoo-bars")
    thread.start()
    return thread


def folded(root: str, width: int, base: Path | None = None, offset: int = 0) -> dict[int, tuple]:
    """The stored bars at a chart width: the 5-minute bars as they are; 15-minute and 1-hour bars only from a whole
    set of 5-minute ones (three, or twelve), so a bar Yahoo itself has a gap in is not built. offset is where the
    chart's bars start past the even clock step (research_bars._open_offset: the cattle hour runs from 09:30).
    Any other width gets nothing."""
    bars = stored(root, base)
    if not bars or width == WIDTH:
        return dict(bars)
    if width % WIDTH or width not in (3 * WIDTH, 12 * WIDTH):
        return {}
    need = width // WIDTH
    groups: dict[int, list[int]] = {}
    for epoch in bars:
        groups.setdefault(epoch - (epoch - offset) % width, []).append(epoch)
    out = {}
    for bucket, stamps in groups.items():
        if len(stamps) < need:
            continue
        stamps.sort()
        parts = [bars[stamp] for stamp in stamps]
        out[bucket] = (parts[0][0], max(p[1] for p in parts), min(p[2] for p in parts), parts[-1][3], sum(p[4] for p in parts))
    return out

"""The accounts' real fills, read from NinjaTrader 8's own database on this PC.

The Live trades page used to build positions only from the TradingView alerts, so a missed alert left a
position open or a trade out (owner, 2026-12-13: "use the NinjaTrader application ... so it is more
reliable"). NinjaTrader writes every execution on every connected account to
Documents\\NinjaTrader 8\\db\\NinjaTrader.sqlite. The desk reads a copy of that file read-only: it never
writes to it and never sends anything to NinjaTrader.

Executions.Time is .NET ticks in UTC (checked against the desk's ES bars, 2026-12-10). Executions.Position
is the account's position in that contract right after the fill, signed, so the round trips are rebuilt
from it without guessing. MarketPosition is 0 for a buy and 1 for a sell.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

_EASTERN = ZoneInfo("America/New_York")
_TICKS_EPOCH = datetime(1, 1, 1, tzinfo=timezone.utc)
# In Docker the db folder is mounted here (docker-compose.yml). On Windows it is in Documents.
DOCKER_PATH = Path("/ninjatrader/db/NinjaTrader.sqlite")
_lock = threading.Lock()
_cache: dict = {"stamp": None, "fills": [], "accounts": {}, "read_at": None, "error": None}


def db_path() -> Path:
    named = os.environ.get("FUTURES_NT_DB", "").strip()
    if named:
        return Path(named)
    if DOCKER_PATH.exists():
        return DOCKER_PATH
    return Path.home() / "Documents" / "NinjaTrader 8" / "db" / "NinjaTrader.sqlite"


def ticks_to_utc(ticks) -> datetime:
    return _TICKS_EPOCH + timedelta(microseconds=int(ticks) // 10)


def _expiry(ticks) -> str:
    try:
        when = ticks_to_utc(ticks)
    except (TypeError, ValueError, OverflowError):
        return ""
    return when.strftime("%m-%y") if when.year > 1900 else ""


def _read(path: Path) -> tuple[list[dict], dict]:
    """Every fill and the accounts, from a private copy of the database (NinjaTrader keeps writing the original)."""
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "nt.sqlite"
        shutil.copyfile(path, copy)
        for extra in ("-journal", "-wal"):
            side = Path(str(path) + extra)
            if side.exists():
                shutil.copyfile(side, Path(str(copy) + extra))
        db = sqlite3.connect(f"file:{copy}?mode=ro", uri=True)
        try:
            accounts = {row[0]: row[1] for row in db.execute("SELECT Id, Name FROM Accounts")}
            rows = db.execute(
                "SELECT e.Account, e.Time, e.Price, e.Quantity, e.MarketPosition, e.Position, e.Commission, "
                "e.ExecutionId, mi.Name, mi.PointValue, mi.TickSize, i.Expiry "
                "FROM Executions e JOIN Instruments i ON i.Id = e.Instrument "
                "JOIN MasterInstruments mi ON mi.Id = i.MasterInstrument ORDER BY e.Time, e.Id"
            ).fetchall()
        finally:
            db.close()
    fills = []
    for account, ticks, price, qty, side, position, commission, exec_id, root, point, tick, expiry in rows:
        name = accounts.get(account)
        if not name:
            continue
        fills.append({
            "account": name,
            "root": root,
            "instrument": f"{root} {_expiry(expiry)}".strip(),
            "time": ticks_to_utc(ticks),
            "price": float(price),
            "qty": int(qty),
            "side": "buy" if int(side) == 0 else "sell",
            "position": int(position),
            "commission": float(commission or 0.0),
            "point": float(point or 1.0),
            "tick": float(tick or 0.0),
            "id": str(exec_id),
        })
    return fills, {name: True for name in accounts.values()}


def fills(path: Path | None = None) -> list[dict]:
    """Every fill, read again only when the database file changed. A copy caught mid-write keeps the last good read."""
    where = path or db_path()
    try:
        info = where.stat()
    except OSError as exc:
        with _lock:
            _cache["error"] = f"NinjaTrader's database was not found at {where}: {exc.strerror or exc}"
            _cache["stamp"] = None
            _cache["fills"] = []
            _cache["accounts"] = {}
        return []
    stamp = (str(where), info.st_mtime_ns, info.st_size)
    with _lock:
        if _cache["stamp"] == stamp:
            return list(_cache["fills"])
    try:
        found, accounts = _read(where)
    except (OSError, sqlite3.Error) as exc:
        with _lock:
            _cache["error"] = f"NinjaTrader's database could not be read: {exc}"
            return list(_cache["fills"])
    with _lock:
        _cache.update({"stamp": stamp, "fills": found, "accounts": accounts, "read_at": time.time(), "error": None})
    return list(found)


def accounts() -> set[str]:
    """The accounts NinjaTrader knows, by name, as of the last read."""
    with _lock:
        return set(_cache["accounts"])


def status() -> dict:
    with _lock:
        last = _cache["fills"][-1]["time"] if _cache["fills"] else None
        return {
            "source": "NinjaTrader",
            "path": str(db_path()),
            "ok": _cache["stamp"] is not None and _cache["error"] is None,
            "error": _cache["error"],
            "read_at": _cache["read_at"],
            "fills": len(_cache["fills"]),
            "last_fill": last.isoformat() if last else None,
            "accounts": len(_cache["accounts"]),
        }


def _stamp(moment: datetime) -> str:
    return moment.astimezone(_EASTERN).strftime("%Y-%m-%d %H:%M:%S")


def session_day(moment: datetime) -> str:
    """The trading day a moment belongs to: the session that opens at 18:00 New York counts as the next day."""
    local = moment.astimezone(_EASTERN)
    if local.hour >= 18:
        local += timedelta(days=1)
    return local.date().isoformat()


def round_trips(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Closed trades and open positions, account by account and contract by contract, from the fills.

    Adding to a position averages its entry. Reducing it closes that many contracts at the average entry. A fill
    that reverses the position closes the old side and opens the new one at the fill price.
    """
    trades: list[dict] = []
    held: dict[tuple, dict] = {}
    for fill in sorted(rows, key=lambda row: row["time"]):
        key = (fill["account"], fill["instrument"])
        now = held.get(key)
        before = now["size"] if now else 0
        after = fill["position"]
        # NinjaTrader's own position after the fill decides, so a fill the desk never saw cannot leave it wrong.
        if before and (after == 0 or (after > 0) != (before > 0) or abs(after) < abs(before)):
            closing = abs(before) if (after == 0 or (after > 0) != (before > 0)) else abs(before) - abs(after)
            share = closing / abs(before)
            pnl = round((fill["price"] - now["entry"]) * closing * (1 if before > 0 else -1) * fill["point"], 2)
            commission = round(now["commission"] * share + fill["commission"] * min(1.0, closing / max(1, fill["qty"])), 2)
            trades.append({
                "account": fill["account"],
                "instrument": fill["instrument"],
                "root": fill["root"],
                "strategy": None,
                "side": "long" if before > 0 else "short",
                "qty": closing,
                "entry": round(now["entry"], 6),
                "exit": fill["price"],
                "pnl": pnl,
                "commission": commission,
                "opened": now["opened"].isoformat(),
                "opened_et": _stamp(now["opened"]),
                "closed": fill["time"].isoformat(),
                "closed_et": _stamp(fill["time"]),
                "day": session_day(fill["time"]),
                "source": "NinjaTrader",
            })
            now["commission"] -= now["commission"] * share
            if after == 0:
                held.pop(key, None)
                continue
            if (after > 0) != (before > 0):
                held[key] = {
                    "size": after, "entry": fill["price"], "opened": fill["time"], "updated": fill["time"],
                    "commission": fill["commission"] * abs(after) / max(1, fill["qty"]),
                    "root": fill["root"], "point": fill["point"],
                }
                continue
            now["size"] = after
            now["updated"] = fill["time"]
            continue
        if not before:
            held[key] = {
                "size": after, "entry": fill["price"], "opened": fill["time"], "updated": fill["time"],
                "commission": fill["commission"], "root": fill["root"], "point": fill["point"],
            }
            continue
        added = abs(after) - abs(before)
        now["entry"] = (now["entry"] * abs(before) + fill["price"] * added) / abs(after)
        now["size"] = after
        now["updated"] = fill["time"]
        now["commission"] += fill["commission"]
    positions = []
    for (account, instrument), now in held.items():
        positions.append({
            "account": account,
            "instrument": instrument,
            "root": now["root"],
            "strategy": None,
            "timeframe": None,
            "size": float(now["size"]),
            "entry": round(now["entry"], 6),
            "opened": now["opened"].isoformat(),
            "opened_et": _stamp(now["opened"]),
            "updated": now["updated"].isoformat(),
            "source": "NinjaTrader",
        })
    return trades, positions

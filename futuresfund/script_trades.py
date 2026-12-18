"""Trades the TradingView scripts place on the prop accounts, tracked from their alerts.

This module only records. It never sends an order, never calls CrossTrade and never touches the
desk's own book of orders. The alert is the same text the script sends to CrossTrade (owner,
2026-11-14): key=...; command=place; account=A,B; instrument=MNQZ2026; action=buy; qty=5;
market_position=long; prev_market_position=flat; ... The CrossTrade key is dropped on arrival and is
never stored or shown.
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from futuresfund.config import _HOME
from futuresfund.contracts import POINT_VALUE, root_of

PATH = _HOME / "script_trades.json"
_EASTERN = ZoneInfo("America/New_York")
_LOCK = threading.Lock()
_PAIR = re.compile(r"([A-Za-z_]+)\s*=\s*([^;\n]*)")
# Fields that never leave this function: the CrossTrade key and the command it runs.
_SECRET = {"key", "command"}
_SIDES = {"long": 1, "short": -1, "flat": 0}
_ACCOUNT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,64}$")
_KEEP_TRADES = 2000
_KEEP_EVENTS = 300
# A price older than this is shown as stale on the page.
STALE_SECONDS = 120


def redact(raw: str) -> str:
    """The alert text with the CrossTrade key blanked, for logs and the board."""
    return re.sub(r"(?i)(\bkey\s*=\s*)[^;\n]*", r"\1(hidden)", raw or "")


def _fields(raw: str) -> dict:
    """The alert's fields by lower-case name, JSON or key=value text, without the CrossTrade key."""
    text = (raw or "").strip().lstrip("﻿")
    if not text:
        raise ValueError("The alert was empty.")
    if text.startswith("{"):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError("The alert JSON could not be read.") from exc
        if not isinstance(payload, dict):
            raise ValueError("The alert JSON must be an object.")
        fields = {str(k).strip().lower(): v for k, v in payload.items()}
    else:
        fields = {}
        for match in _PAIR.finditer(text):
            name = match.group(1).strip().lower()
            if name not in fields:
                fields[name] = match.group(2).strip()
    for name in _SECRET:
        fields.pop(name, None)
    return fields


def is_trade_alert(raw: str) -> bool:
    """A script's CrossTrade order message (account=...; market_position=...), not a candle alert.

    Owner, 2026-11-16: the second alert on each live strategy posts to the order address, so the desk
    tells these apart there and only tracks them."""
    try:
        fields = _fields(raw)
    except ValueError:
        return False
    return bool(fields.get("account")) and "market_position" in fields and bool(fields.get("instrument") or fields.get("ticker"))


def parse(raw: str) -> dict:
    """The fields of one script trade alert. JSON or key=value text. Raises ValueError when unusable."""
    fields = _fields(raw)
    accounts = [part.strip() for part in str(fields.get("account") or "").split(",") if part.strip()]
    if not accounts:
        raise ValueError("The alert named no account.")
    for account in accounts:
        if not _ACCOUNT.fullmatch(account):
            raise ValueError(f"{account!r} is not an account name.")
    instrument = str(fields.get("instrument") or fields.get("ticker") or "").strip()
    try:
        root = root_of(instrument)
    except ValueError as exc:
        raise ValueError(f"{instrument!r} is not a futures contract this desk knows.") from exc
    position = str(fields.get("market_position") or "").strip().lower()
    if position not in _SIDES:
        raise ValueError("market_position must be long, short or flat.")
    previous = str(fields.get("prev_market_position") or "").strip().lower() or None
    if previous is not None and previous not in _SIDES:
        previous = None
    action = str(fields.get("action") or "").strip().lower() or None
    qty = _number(fields.get("qty") if fields.get("qty") not in (None, "") else fields.get("contracts"))
    size = _number(fields.get("position_size"))
    held = abs(size) if size not in (None, 0) else (qty or 0)
    if _SIDES[position] and held <= 0:
        raise ValueError("The alert had no qty for a long or short position.")
    strategy = str(fields.get("strategy") or fields.get("strategy_name") or "").strip()[:120] or None
    timeframe = str(fields.get("timeframe") or fields.get("interval") or "").strip() or None
    return {
        "accounts": accounts,
        "instrument": instrument,
        "root": root,
        "action": action,
        "qty": qty,
        "target": _SIDES[position] * held,
        "market_position": position,
        "prev_market_position": previous,
        "price": _number(fields.get("price") if fields.get("price") not in (None, "") else fields.get("close")),
        "strategy": strategy,
        "timeframe": _timeframe(timeframe),
    }


def _number(value):
    if value is None or str(value).strip() == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _timeframe(value):
    if not value:
        return None
    try:
        from futuresfund.strategy import normalize_timeframe

        return normalize_timeframe(str(value))
    except Exception:
        return None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _eastern_stamp(moment: datetime) -> str:
    """The same naive US Eastern stamp the chart candles carry."""
    return moment.astimezone(_EASTERN).strftime("%Y-%m-%dT%H:%M:%S")


# No trade is held past 4pm ET: the market is shut 4pm to 6pm and every strategy is flat by then (owner, 2026-11-26;
# 4:45pm until then). A position still open is closed at 4pm at the minute price, and the missed alert is emailed.
DAY_CLOSE = (16, 0)   # every trade is closed by 4pm ET; the market is shut 4pm to 6pm (owner, 2026-11-26)


def _day_close_after(moment: datetime) -> datetime:
    """The first 4pm ET after the moment."""
    eastern = moment.astimezone(_EASTERN)
    cut = eastern.replace(hour=DAY_CLOSE[0], minute=DAY_CLOSE[1], second=0, microsecond=0)
    if cut <= eastern:
        cut = (eastern + timedelta(days=1)).replace(hour=DAY_CLOSE[0], minute=DAY_CLOSE[1], second=0, microsecond=0)
    return cut.astimezone(timezone.utc)


_MISSED: list[dict] = []


def _mail_missed() -> None:
    """Email the owner about positions closed at 4pm because their closing alert never arrived."""
    with _LOCK:
        missed = list(_MISSED)
        _MISSED.clear()
    if not missed:
        return
    lines = [f"{t.get('account')} {t.get('instrument')} {t.get('side')} {t.get('qty')}: opened {t.get('opened_et') or t.get('opened')}, "
             f"closed at 4pm ET at {t.get('exit')}, P&L {t.get('pnl')}" for t in missed]
    body = ("These positions were still open at 4pm ET. Every strategy is flat by then, so each one's closing alert "
            "never reached the desk. The desk closed them at the 4pm price.\n\n" + "\n".join(lines) +
            "\n\nCheck the strategy's TradingView alert and the broker: if the position is really still open there, "
            "close it, because the market is shut from 4pm to 6pm.")
    try:
        from futuresfund import mailer

        mailer.send_report(body, subject=f"Missed closing alert: {len(missed)} position{'s' if len(missed) != 1 else ''} closed at 4pm")
    except Exception:
        import traceback

        traceback.print_exc()


def sweep(now: datetime | None = None) -> int:
    """Close what was left open past 4pm and email about it, without waiting for the page or an alert."""
    with _LOCK:
        data = _load()
        before = len(data["trades"])
        if _close_at_day_end(data, now or _now()):
            _save(data)
        closed = len(data["trades"]) - before
    _mail_missed()
    return closed


def supervise() -> None:
    """Check for positions left open past 4pm every minute."""
    import threading as _threading
    import time as _time

    def loop():
        while True:
            try:
                sweep()
            except Exception:
                import traceback

                traceback.print_exc()
            _time.sleep(60)

    _threading.Thread(target=loop, daemon=True, name="script-trades-day-close").start()


def _close_at_day_end(data: dict, now: datetime) -> bool:
    """Close every position that was open at a 4pm ET that has passed. True when one was closed.

    Every strategy is flat by 4pm, so a position still open then means its closing alert never arrived. It is closed
    at the 4pm price and the owner is emailed (owner, 2026-11-26)."""
    changed = False
    for key, held in list(data["positions"].items()):
        try:
            opened = datetime.fromisoformat(str(held.get("opened")))
        except ValueError:
            continue
        if opened.tzinfo is None:
            opened = opened.replace(tzinfo=timezone.utc)
        cut = _day_close_after(opened)
        if cut > now:
            continue
        price = price_at(held["root"], cut)
        trade = _close(held, price, cut, point_value(held["root"]))
        trade["note"] = "closed at the 4pm ET daily close: its closing alert never arrived"
        trade["missed_alert"] = True
        data["trades"].append(trade)
        _MISSED.append(trade)
        data["positions"].pop(key, None)
        changed = True
    return changed


def session_day(moment: datetime) -> str:
    """The trading day starts at 6:00pm ET, like the futures session."""
    eastern = moment.astimezone(_EASTERN) + timedelta(hours=6)
    return eastern.strftime("%Y-%m-%d")


# Contracts that trade at the same price (owner, 2026-11-17: the MGC trades showed no profit or loss).
# A micro reads its full-size contract's minute prices when it has none of its own; gold also reads QO.
SAME_PRICE = (
    ("MNQ", "NQ"), ("MES", "ES"), ("MYM", "YM"), ("M2K", "RTY"),
    ("MGC", "GC", "QO"), ("MCL", "CL"), ("SIL", "SI"), ("MHG", "HG"), ("MBT", "BTC"),
)
# A feed whose price, near the time of another contract's last print, sits this close to it is that
# contract's alert under the wrong name (2026-11-17: the Dow's minute alert arrived named GC from Nov 6).
_LOOKS_LIKE = 0.01
# Feeds of one family further apart than this disagree.
_DISAGREE = 0.08
_LOOK_REACH_MS = 24 * 3600 * 1000
# How far from the minute a trade opened a price may be and still give it its entry.
_ENTRY_REACH = timedelta(minutes=30)
_FEEDS: dict = {"at": 0.0, "rows": {}, "like": {}}
_FEED_SECONDS = 20


def family(root: str) -> list[str]:
    """The root first, then the contracts at the same price, the full-size one before the others."""
    for group in SAME_PRICE:
        if root in group:
            return [root] + [other for other in group if other != root]
    return [root]


def _feed_rows(root: str) -> list[dict]:
    """The TradingView price-alert candles for one root: the live file, and the archive when the other
    instruments have pushed this one out of the live file."""
    try:
        from futuresfund.chart_feed import live_bars
        from futuresfund.chart_view import _alert_bars

        # The archive too: a feed's history shows whose prices it carries (the Dow's under GC from Nov 6).
        rows = _alert_bars(root, live_bars(root))
    except Exception:
        return []
    return [row for row in rows if row.get("epoch") and row.get("c") not in (None, "")]


def _feeds() -> dict[str, list[dict]]:
    """Every root's candles, read once every few seconds: the desk's file reads are slow."""
    import time

    if time.time() - _FEEDS["at"] < _FEED_SECONDS and _FEEDS["rows"]:
        return _FEEDS["rows"]
    roots = set()
    try:
        from futuresfund.chart_feed import _archive_dir, _load

        roots |= {str(row.get("root")) for row in _load() if row.get("root")}
        folder = _archive_dir()
        if folder.is_dir():
            roots |= {item.name.split("_")[0] for item in folder.glob("*_*.jsonl")}
    except Exception:
        pass
    rows = {root: sorted(_feed_rows(root), key=lambda row: row["epoch"]) for root in roots}
    rows = {root: found for root, found in rows.items() if found}
    _FEEDS.update({"at": time.time(), "rows": rows, "like": _likenesses(rows)})
    return _FEEDS["rows"]


def _nearest(rows: list[dict], epoch: int) -> int:
    from bisect import bisect_left

    at = bisect_left([row["epoch"] for row in rows], epoch)
    near = range(max(at - 1, 0), min(at + 1, len(rows)))
    return min(near, key=lambda index: abs(rows[index]["epoch"] - epoch))


def _unbroken(rows: list[dict]) -> bool:
    """No jump between one print and the next: the feed still watches the same chart."""
    closes = [float(row["c"]) for row in rows]
    return all(_apart(after, before) <= _DISAGREE for before, after in zip(closes, closes[1:]))


def _likenesses(feeds: dict[str, list[dict]]) -> dict[str, set]:
    """For each feed, the contracts outside its family whose prices it carries: near the time of that
    contract's last print, it printed within 1% of it."""
    found: dict[str, set] = {}
    for root, rows in feeds.items():
        for other, theirs in feeds.items():
            if other in family(root):
                continue
            last = theirs[-1]
            at = _nearest(rows, last["epoch"])
            near = rows[at]
            # It carries them from that print on, until a jump shows it was moved back to its own chart.
            if abs(near["epoch"] - last["epoch"]) <= _LOOK_REACH_MS and \
                    _apart(float(near["c"]), float(last["c"])) <= _LOOKS_LIKE and _unbroken(rows[at:]):
                found.setdefault(root, set()).add(other)
    return found


def _apart(one: float, other: float) -> float:
    return abs(one - other) / abs(other) if other else float("inf")


def price_source(root: str) -> str | None:
    """The root whose minute prices stand for this contract: its own first, then the others at the same
    price. A feed that carries another contract's prices is never used for its own name; it stands for that
    contract instead when that contract's own feed has gone quiet."""
    feeds = _feeds()
    # The likenesses are kept with the feeds they came from; feeds handed in another way are measured here.
    like = _FEEDS.get("like") or {} if feeds is _FEEDS["rows"] else _likenesses(feeds)
    members = family(root)
    honest = [member for member in members if feeds.get(member) and not like.get(member)]
    borrowed = [other for other, carried in like.items() if feeds.get(other) and carried & set(members)]
    newest = lambda name: feeds[name][-1]["epoch"]
    prices = [float(feeds[member][-1]["c"]) for member in honest]
    if any(_apart(one, other) > _DISAGREE for one in prices for other in prices):
        # Feeds that should share a price disagree and the cause is not known: only the contract's own
        # feed, or none, rather than another contract's price.
        honest = [member for member in honest if member == root]
    pick = None
    if honest:
        pick = root if root in honest else max(honest, key=newest)
    if borrowed:
        lender = max(borrowed, key=newest)
        if pick is None or newest(lender) - newest(pick) > STALE_SECONDS * 1000:
            pick = lender
    return pick


def latest_price(root: str) -> tuple[float | None, str | None]:
    """The newest TradingView price for the contract and its time (UTC ISO), from the minute price alerts,
    read from the full-size contract when the micro has none of its own."""
    source = price_source(root)
    if source is None:
        return None, None
    row = _feeds()[source][-1]
    stamp = datetime.fromtimestamp(row["epoch"] / 1000, tz=timezone.utc).isoformat()
    try:
        return float(row["c"]), stamp
    except (TypeError, ValueError):
        return None, stamp


def price_at(root: str, moment) -> float | None:
    """The minute price nearest the moment, within half an hour: the entry of a trade whose alert had no price."""
    source = price_source(root)
    if source is None or not moment:
        return None
    try:
        when = moment if isinstance(moment, datetime) else datetime.fromisoformat(str(moment))
    except ValueError:
        return None
    target = int(when.timestamp() * 1000)
    reach = _ENTRY_REACH.total_seconds() * 1000
    rows = _feeds()[source]
    best = rows[_nearest(rows, target)]
    if abs(best["epoch"] - target) > reach:
        return None
    # A candle that starts after the moment opened at the price then; one before it closed nearer it.
    return float(best["o"] if best["epoch"] >= target and best.get("o") not in (None, "") else best["c"])


def _fill_entry(held: dict) -> bool:
    """Give an open trade whose alert had no price the minute price from when it opened."""
    if held.get("entry") is not None:
        return False
    found = price_at(held["root"], held.get("opened"))
    if found is None:
        return False
    held["entry"] = found
    held["entry_note"] = "the TradingView minute price when it opened; the alert had no price"
    return True


def point_value(root: str) -> float:
    return float(POINT_VALUE.get(root, 1.0))


def _load() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8") or "{}")
    except (OSError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("positions", {})
    data.setdefault("trades", [])
    data.setdefault("events", [])
    data.setdefault("timeframes", {})
    # The combined equity's highest point and its deepest fall, open profit included (owner, 2026-11-14:
    # track the total drawdown and profit of all the strategies combined). Kept so a fall inside a
    # trade is remembered after the trade closes.
    data.setdefault("combined", {"peak": 0.0, "max_drawdown": 0.0})
    # The accounts the page tracks (owner, 2026-11-14: add and delete them on the page). With none listed,
    # every account an alert names is tracked.
    data.setdefault("accounts", {})
    # Charts the owner added on the page, by root, so a contract shows before its first trade.
    data.setdefault("charts", {})
    return data


def add_chart(text: str, timeframe: str | None = None) -> dict:
    """Add a chart from a script's alert message (its instrument= line) or a contract name like YM or YMZ2026.
    The CrossTrade key in a pasted message is dropped and never stored."""
    raw = str(text or "").strip()
    if not raw:
        raise ValueError("Paste the script's alert message or type a contract.")
    accounts, strategy, frame = [], None, None
    if "=" in raw or raw.startswith("{"):
        fields = _fields(raw)
        instrument = str(fields.get("instrument") or fields.get("ticker") or "").strip()
        if not instrument:
            raise ValueError("The message has no instrument= line.")
        accounts = [part.strip() for part in str(fields.get("account") or "").split(",") if part.strip()]
        strategy = str(fields.get("strategy") or "").strip()[:120] or None
        frame = _timeframe(fields.get("timeframe") or fields.get("interval"))
    else:
        instrument = raw.split()[0]
    if "{{" in instrument:
        raise ValueError("The instrument is a TradingView placeholder; type the contract, like YMZ2026.")
    try:
        root = root_of(instrument)
    except ValueError as exc:
        raise ValueError(f"{instrument!r} is not a futures contract this desk knows.") from exc
    frame = _timeframe(timeframe) or frame
    with _LOCK:
        data = _load()
        kept = data["charts"].get(root) or {"root": root, "added": _now().isoformat()}
        kept.update({"instrument": instrument, "accounts": sorted(set(kept.get("accounts") or []) | set(accounts))})
        if strategy:
            kept["strategy"] = strategy
        if frame:
            kept["timeframe"] = frame
            data["timeframes"][root] = frame
        data["charts"][root] = kept
        listed = dict(data["accounts"])
        _save(data)
    untracked = [account for account in accounts if listed and account not in listed]
    return {**kept, "untracked": untracked}


def remove_chart(root: str) -> bool:
    """Take an added chart off the page. A chart with a live position still shows."""
    key = str(root or "").strip().upper()
    with _LOCK:
        data = _load()
        if key not in data["charts"]:
            return False
        data["charts"].pop(key)
        _save(data)
    return True


def _account_name(name) -> str:
    text = str(name or "").strip()
    if not _ACCOUNT.fullmatch(text):
        raise ValueError("The account must be its name as the prop firm shows it, with no comma or semicolon.")
    return text


def not_traded(account: dict | None, root: str = "") -> set[str]:
    """The instruments an account does not trade, by root: an alert naming the account opens nothing in them.
    A micro and its full-size contract go together (SIL and SI)."""
    roots = {str(r).upper() for r in ((account or {}).get("not_traded") or [])}
    out = set()
    for r in roots:
        out |= set(family(r)) | {r}
    return out


def _fee_value(value, what: str):
    if value in (None, ""):
        return None
    number = _number(value)
    if number is None or number < 0 or number > 100:
        raise ValueError(f"The {what} must be the dollars a contract pays for a round trip, 0 to 100.")
    return number


def add_account(name, balance=None, scripts: str = "", fee=None, fee_micro=None) -> dict:
    """Track an account. Saving it again changes its balance and scripts and keeps its trades.

    fee and fee_micro are what the account pays a contract for a round trip (in and out), on a full-size and on a
    micro contract. NinjaTrader's database holds no commissions, so the owner enters them (owner, 2026-12-17:
    TOF $5.74 an NQ and $1.88 an MNQ, Take Profit $1.50 an MNQ). Left empty, the saved figure stays.
    """
    account = _account_name(name)
    number = None
    if balance not in (None, ""):
        number = _number(balance)
        if number is None or number < 0:
            raise ValueError("The balance must be a number of dollars.")
    full_fee = _fee_value(fee, "fee")
    micro_fee = _fee_value(fee_micro, "micro fee")
    note = " ".join(str(scripts or "").split())[:300]
    with _LOCK:
        data = _load()
        kept = data["accounts"].get(account) or {"account": account, "added": _now().isoformat()}
        if number is not None and number != kept.get("balance"):
            # The balance the owner reads off the account already holds every trade before now, so the
            # account's profit counts only trades closed after it (owner, 2026-11-18).
            kept["balance_set"] = _now().isoformat()
        if number is None and (full_fee is not None or micro_fee is not None):
            # Saving only the fees keeps the balance and scripts already entered.
            number = kept.get("balance")
            note = note or kept.get("scripts") or ""
        kept.update({"balance": number, "scripts": note})
        if full_fee is not None:
            kept["fee"] = full_fee
        if micro_fee is not None:
            kept["fee_micro"] = micro_fee
        data["accounts"][account] = kept
        # The combined numbers cover a different set of accounts now: measure them again.
        data["combined"] = {"peak": 0.0, "max_drawdown": 0.0}
        _save(data)
    return kept


def remove_account(name) -> bool:
    """Stop tracking an account. Its trades stay in the file and come back if it is added again."""
    account = str(name or "").strip()
    with _LOCK:
        data = _load()
        if account not in data["accounts"]:
            return False
        data["accounts"].pop(account)
        data["combined"] = {"peak": 0.0, "max_drawdown": 0.0}
        _save(data)
    return True


def _save(data: dict) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(temp, PATH)


def record(raw: str, moment: datetime | None = None) -> dict:
    """Apply one script alert to the tracked positions. Returns what changed. Sends nothing."""
    alert = parse(raw)
    when = moment or _now()
    price = alert["price"]
    price_note = "from the alert"
    if price is None:
        price, _ = latest_price(alert["root"])
        price_note = "the latest TradingView price"
    point = point_value(alert["root"])
    changes = []
    with _LOCK:
        data = _load()
        _close_at_day_end(data, when)
        if alert["timeframe"]:
            data["timeframes"][alert["root"]] = alert["timeframe"]
        listed = data["accounts"]
        skipped = [account for account in alert["accounts"] if listed and account not in listed]
        for account in alert["accounts"]:
            if account in skipped:
                continue
            if alert["root"] in not_traded(listed.get(account), alert["root"]):
                # The firm does not let this account trade the instrument: the order is rejected there
                # (owner, 2026-11-25: Tradeify's limit on SIL is 0 contracts), so nothing opens.
                continue
            key = f"{account}|{alert['root']}"
            held = data["positions"].get(key)
            if held:
                _fill_entry(held)
            size = float(held["size"]) if held else 0.0
            target = float(alert["target"])
            closed = None
            if held and size and (target == 0 or (target > 0) != (size > 0)):
                closed = _close(held, price, when, point)
                data["trades"].append(closed)
                data["positions"].pop(key, None)
                held, size = None, 0.0
            if target:
                if held and size and abs(target) != abs(size) and price is not None and held.get("entry") is not None:
                    added = abs(target) - abs(size)
                    if added > 0:
                        held["entry"] = (held["entry"] * abs(size) + price * added) / abs(target)
                if held:
                    held["size"] = target
                    held["updated"] = when.isoformat()
                else:
                    held = {
                        "account": account,
                        "instrument": alert["instrument"],
                        "root": alert["root"],
                        "strategy": alert["strategy"],
                        "timeframe": alert["timeframe"],
                        "size": target,
                        "entry": price,
                        **({} if alert["price"] is not None else {"entry_note": price_note}),
                        "opened": when.isoformat(),
                        "opened_et": _eastern_stamp(when),
                        "updated": when.isoformat(),
                    }
                data["positions"][key] = held
            changes.append({"account": account, "from": size, "to": target, "closed": closed})
        data["events"].append({
            "time": when.isoformat(),
            "accounts": alert["accounts"],
            "instrument": alert["instrument"],
            "action": alert["action"],
            "qty": alert["qty"],
            "market_position": alert["market_position"],
            "prev_market_position": alert["prev_market_position"],
            "price": price,
            "price_note": price_note,
            "strategy": alert["strategy"],
            "skipped": skipped,
        })
        data["trades"] = data["trades"][-_KEEP_TRADES:]
        data["events"] = data["events"][-_KEEP_EVENTS:]
        _save(data)
    return {"ok": True, "sent": False, "tracked": bool(changes), "price": price, "price_note": price_note,
            "changes": changes, "skipped": skipped}


def _close(held: dict, price: float | None, when: datetime, point: float) -> dict:
    size = float(held["size"])
    entry = held.get("entry")
    pnl = None
    if entry is not None and price is not None:
        pnl = round((price - float(entry)) * size * point, 2)
    return {
        "account": held["account"],
        "instrument": held["instrument"],
        "root": held["root"],
        "strategy": held.get("strategy"),
        "side": "long" if size > 0 else "short",
        "qty": abs(size),
        "entry": entry,
        "exit": price,
        "pnl": pnl,
        "opened": held.get("opened"),
        "opened_et": held.get("opened_et"),
        "closed": when.isoformat(),
        "closed_et": _eastern_stamp(when),
        "day": session_day(when),
    }


def view(moment: datetime | None = None) -> dict:
    """Open positions with their live profit or loss, closed trades and each account's numbers."""
    now = moment or _now()
    today = session_day(now)
    with _LOCK:
        data = _load()
        if _close_at_day_end(data, now):
            _save(data)
    listed = data["accounts"]
    feed = _from_ninjatrader(data)
    if listed:
        data["positions"] = {key: row for key, row in data["positions"].items() if row.get("account") in listed}
        data["trades"] = [row for row in data["trades"] if row.get("account") in listed]
    missing =[key for key, held in data["positions"].items() if held.get("entry") is None]
    if missing:
        with _LOCK:
            kept = _load()
            filled = False
            for key in missing:
                if key in kept["positions"] and _fill_entry(kept["positions"][key]):
                    data["positions"][key] = kept["positions"][key]
                    filled = True
            if filled:
                _save(kept)
    prices = {}
    positions = []
    for held in data["positions"].values():
        root = held["root"]
        if root not in prices:
            prices[root] = latest_price(root)
        last, stamp = prices[root]
        entry = held.get("entry")
        size = float(held["size"])
        pnl = None
        opened_ms = _millis(held.get("opened"))
        # A price from before the trade opened says nothing about it (YM's feed stopped on Nov 6).
        before_open = opened_ms is not None and _millis(stamp) is not None and _millis(stamp) < opened_ms - 60000
        if last is not None and entry is not None and not before_open:
            pnl = round((last - float(entry)) * size * point_value(root), 2)
        positions.append({
            **held,
            "side": "long" if size > 0 else "short",
            "qty": abs(size),
            "last": last,
            "last_time": stamp,
            "price_from": price_source(root),
            "stale": _stale(stamp, now),
            "pnl": pnl,
            "opened_ms": _millis(held.get("opened")),
        })
    positions.sort(key=lambda row: (row["account"], row["root"]))
    trades = list(reversed(data["trades"]))
    accounts = {}

    def account_row(name):
        return accounts.setdefault(name, {
            "account": name, "open": 0, "open_pnl": 0.0, "day_pnl": 0.0, "day_trades": 0,
            "total_pnl": 0.0, "trades": 0, "wins": 0, "win_rate": None, "last_trade": None,
            "listed": name in listed, "balance": None, "scripts": "", "since_pnl": 0.0,
            "fee": None, "fee_micro": None, "day_fees": 0.0, "since_fees": 0.0, "open_fees": 0.0,
        })

    for name, kept in listed.items():
        stats = account_row(name)
        stats["balance"] = kept.get("balance")
        stats["scripts"] = kept.get("scripts") or ""
        stats["fee"] = kept.get("fee")
        stats["fee_micro"] = kept.get("fee_micro")

    def fees(account: str, root: str, qty) -> float:
        """The round-trip fees of a trade on this account, from the fees the owner entered for it."""
        from futuresfund.research_rules import is_micro

        kept = listed.get(account) or {}
        rate = kept.get("fee_micro") if is_micro(root) else kept.get("fee")
        return round(float(rate or 0.0) * abs(float(qty or 1)), 2)

    for row in positions:
        stats = account_row(row["account"])
        stats["open"] += 1
        stats["open_pnl"] = round(stats["open_pnl"] + (row["pnl"] or 0.0), 2)
        # The way in is paid when the position opens: half the round trip comes off the money already.
        stats["open_fees"] = round(stats["open_fees"] + fees(row["account"], row["root"], row["qty"]) / 2, 2)
    since = {name: _millis(kept.get("balance_set")) for name, kept in listed.items()}
    for trade in data["trades"]:
        stats = account_row(trade["account"])
        gross = trade.get("pnl")
        # The money figures are after fees, as NinjaTrader's cash value is (owner, 2026-12-17). The trade's own
        # P&L stays gross, as NinjaTrader's Gross realized PnL shows it.
        cost = fees(trade["account"], trade.get("root") or root_of(trade.get("instrument") or ""), trade.get("qty")) if gross is not None else 0.0
        pnl = None if gross is None else round(gross - cost, 2)
        set_at = since.get(trade["account"])
        if pnl is not None and (set_at is None or (_millis(trade.get("closed")) or 0) >= set_at):
            stats["since_pnl"] = round(stats["since_pnl"] + pnl, 2)
            stats["since_fees"] = round(stats["since_fees"] + cost, 2)
        stats["trades"] += 1
        if pnl is not None:
            stats["total_pnl"] = round(stats["total_pnl"] + pnl, 2)
            if gross > 0:
                stats["wins"] += 1
        if trade.get("day") == today:
            stats["day_trades"] += 1
            stats["day_pnl"] = round(stats["day_pnl"] + (pnl or 0.0), 2)
            stats["day_fees"] = round(stats["day_fees"] + cost, 2)
        stats["last_trade"] = trade.get("closed")
    for stats in accounts.values():
        stats["win_rate"] = round(100.0 * stats["wins"] / stats["trades"], 1) if stats["trades"] else None
        # What the tracked trades made since the balance was entered: closed after it, and open.
        stats["profit"] = round(stats["since_pnl"] + stats["open_pnl"] - stats["open_fees"], 2)
        # The balance the owner entered plus that profit.
        stats["equity"] = round(stats["balance"] + stats["profit"], 2) if stats["balance"] is not None else None
    funds = _funds(list(accounts.values()))
    combined = _combined(data, positions, now)
    strategies = _strategies(data["trades"], positions)
    charts = {}
    for root, kept in data["charts"].items():
        charts[root] = {
            "root": root, "contract": f"{root}1!",
            "timeframe": kept.get("timeframe") or data["timeframes"].get(root) or "5m",
            "open": 0, "accounts": [], "pnl": 0.0, "added": True,
            "instrument": kept.get("instrument"), "alert_accounts": kept.get("accounts") or [],
        }
    for row in positions:
        chart = charts.setdefault(row["root"], {
            "root": row["root"], "contract": f"{row['root']}1!",
            "timeframe": row.get("timeframe") or data["timeframes"].get(row["root"]) or "5m",
            "open": 0, "accounts": [], "pnl": 0.0,
        })
        chart["open"] += 1
        chart["accounts"].append(row["account"])
        chart["pnl"] = round(chart["pnl"] + (row["pnl"] or 0.0), 2)
    for trade in trades:
        if trade.get("day") != today or trade["root"] in charts:
            continue
        charts[trade["root"]] = {
            "root": trade["root"], "contract": f"{trade['root']}1!",
            "timeframe": data["timeframes"].get(trade["root"]) or "5m",
            "open": 0, "accounts": [], "pnl": 0.0,
        }
    for chart in charts.values():
        last, stamp = prices.get(chart["root"]) or latest_price(chart["root"])
        chart["last"] = last
        chart["last_time"] = stamp
        chart["prices_live"] = not _stale(stamp, now)
    return {
        "positions": positions,
        "analytics": _analytics(data["trades"], positions),
        "trades": trades[:200],
        "accounts": sorted(accounts.values(), key=lambda row: row["account"]),
        "charts": sorted(charts.values(), key=lambda row: (-row["open"], row["root"])),
        "events": list(reversed(data["events"]))[:50],
        "combined": combined,
        "listed": sorted(listed),
        "strategies": strategies,
        "funds": funds,
        "day": today,
        "feed": feed,
    }


# An alert this close to a fill names the strategy that made it.
_ALERT_REACH = timedelta(minutes=5)


def _from_ninjatrader(data: dict) -> dict:
    """Swap in NinjaTrader's real fills for every account NinjaTrader knows (owner, 2026-12-13).

    Those accounts' positions and trades come from the fills, not from the alerts. The strategy name comes from
    the alert sent closest to the fill, within five minutes. Accounts NinjaTrader does not know keep the
    alert-built rows. Returns where the page's trades came from.
    """
    from futuresfund import nt_fills

    rows = nt_fills.fills()
    known = nt_fills.accounts()
    status = nt_fills.status()
    if not known:
        return {**status, "used": False, "accounts_from_fills": []}
    trades, positions = nt_fills.round_trips([row for row in rows if row["account"] in known])
    alerts = []
    for event in data.get("events") or []:
        try:
            root = root_of(event.get("instrument") or "")
            moment = datetime.fromisoformat(event["time"])
        except (KeyError, TypeError, ValueError):
            continue
        for account in event.get("accounts") or []:
            alerts.append((account, root, moment, event.get("strategy")))

    def strategy(account: str, root: str, stamp: str):
        try:
            moment = datetime.fromisoformat(stamp)
        except (TypeError, ValueError):
            return None
        best = None
        for name, alert_root, when, label in alerts:
            if name != account or not label or root not in (alert_root, *family(alert_root)):
                continue
            gap = abs(when - moment)
            if gap <= _ALERT_REACH and (best is None or gap < best[0]):
                best = (gap, label)
        return best[1] if best else None

    for row in trades:
        row["strategy"] = strategy(row["account"], row["root"], row["opened"])
    for row in positions:
        row["strategy"] = strategy(row["account"], row["root"], row["opened"])
    data["positions"] = {
        key: row for key, row in data["positions"].items() if row.get("account") not in known
    }
    for row in positions:
        data["positions"][f"{row['account']}|{row['instrument']}"] = row
    data["trades"] = [row for row in data["trades"] if row.get("account") not in known] + trades
    data["trades"].sort(key=lambda row: row.get("closed") or "")
    used = sorted({row["account"] for row in trades} | {row["account"] for row in positions})
    return {**status, "used": True, "accounts_from_fills": used}


def _funds(accounts: list[dict]) -> dict:
    """Every tracked account added together, for the Total funds under management panel (owner, 2026-12-16).

    Now is each balance plus what its trades made since it was entered, open included, after the fees the owner
    entered for each account (a fee the owner has not entered counts as nothing). The start of the day is
    Now less today's closed and open P&L, which holds whether the balance was entered before today or during it.
    Realized is every closed trade the page tracks on these accounts. An account with no balance adds its P&L
    but no money, and is counted in without_balance.
    """
    tracked = [row for row in accounts if row.get("listed")] or list(accounts)
    priced = [row for row in tracked if row.get("equity") is not None]
    now = sum(row["equity"] for row in priced)
    start = sum(row["equity"] - row["day_pnl"] - row["open_pnl"] + row.get("open_fees", 0.0) for row in priced)
    return {
        "accounts": len(tracked),
        "without_balance": len(tracked) - len(priced),
        "start_of_day": round(start, 2) if priced else None,
        "closed_today": round(sum(row["day_pnl"] for row in tracked), 2),
        "open_pnl": round(sum(row["open_pnl"] for row in tracked), 2),
        "now": round(now, 2) if priced else None,
        "realized": round(sum(row["total_pnl"] for row in tracked), 2),
        "fees_today": round(sum(row.get("day_fees", 0.0) for row in tracked), 2),
    }


def _stale(stamp: str | None, now: datetime) -> bool:
    if not stamp:
        return True
    try:
        seen = datetime.fromisoformat(stamp)
    except ValueError:
        return True
    return (now - seen).total_seconds() > STALE_SECONDS


def _millis(stamp: str | None) -> int | None:
    try:
        return int(datetime.fromisoformat(str(stamp)).timestamp() * 1000)
    except (TypeError, ValueError):
        return None


def _curve(trades: list[dict], open_pnl: float) -> dict:
    """Closed profit in close order, then the open profit: total, peak and deepest fall from a peak."""
    equity = peak = fall = 0.0
    wins = count = priced = 0
    lost, losers = 0.0, 0
    for trade in sorted(trades, key=lambda row: row.get("closed") or ""):
        pnl = trade.get("pnl")
        count += 1
        if pnl is None:
            continue
        priced += 1
        wins += pnl > 0
        if pnl < 0:
            lost += pnl
            losers += 1
        equity += pnl
        peak = max(peak, equity)
        fall = max(fall, peak - equity)
    realized = equity
    equity += open_pnl
    peak = max(peak, equity)
    fall = max(fall, peak - equity)
    return {
        "profit": round(equity, 2),
        "realized": round(realized, 2),
        "open_pnl": round(open_pnl, 2),
        "peak": round(peak, 2),
        "drawdown_now": round(peak - equity, 2),
        "max_drawdown": round(fall, 2),
        "trades": count,
        "wins": wins,
        "win_rate": round(100.0 * wins / count, 1) if count else None,
        # Expectancy: what one closed trade made on average (owner, 2026-11-16).
        "expectancy": round(realized / priced, 2) if priced else None,
        # In R, with the average loss as 1R: a script's alert carries no stop.
        "expectancy_r": round((realized / priced) / (-lost / losers), 3) if priced and losers else None,
    }


def _combined(data: dict, positions: list[dict], now: datetime) -> dict:
    """Every strategy on every account added together, with the deepest fall ever seen on this page."""
    open_pnl = sum(row["pnl"] or 0.0 for row in positions)
    curve = _curve(data["trades"], open_pnl)
    kept = data["combined"]
    peak = max(float(kept.get("peak") or 0.0), curve["peak"])
    fall_now = round(peak - curve["profit"], 2)
    worst = max(float(kept.get("max_drawdown") or 0.0), curve["max_drawdown"], fall_now)
    if peak != kept.get("peak") or worst != kept.get("max_drawdown"):
        with _LOCK:
            fresh = _load()
            fresh["combined"] = {"peak": round(peak, 2), "max_drawdown": round(worst, 2), "updated": now.isoformat()}
            _save(fresh)
    today = session_day(now)
    day = _curve([trade for trade in data["trades"] if trade.get("day") == today], open_pnl)
    return {
        **curve,
        "peak": round(peak, 2),
        "drawdown_now": fall_now,
        "max_drawdown": round(worst, 2),
        "profit_over_drawdown": round(curve["profit"] / worst, 2) if worst > 0 else None,
        "day_profit": day["profit"],
        "day_max_drawdown": day["max_drawdown"],
    }


def _strategies(trades: list[dict], positions: list[dict]) -> list[dict]:
    """Each strategy across its accounts. A script whose alert has no strategy= is named by its contract."""
    def name(row):
        return row.get("strategy") or f"{row['root']} (no strategy name)"

    names = sorted({name(row) for row in trades} | {name(row) for row in positions})
    rows = []
    for label in names:
        mine = [row for row in trades if name(row) == label]
        open_rows = [row for row in positions if name(row) == label]
        curve = _curve(mine, sum(row["pnl"] or 0.0 for row in open_rows))
        curve["strategy"] = label
        curve["open"] = len(open_rows)
        curve["accounts"] = sorted({row["account"] for row in mine} | {row["account"] for row in open_rows})
        rows.append(curve)
    rows.sort(key=lambda row: -row["profit"])
    return rows


def _series(trades: list[dict], open_pnl: float) -> dict:
    """The numbers and the points the analytics charts draw: equity and drawdown after each closed trade,
    profit by trading day, and the trade statistics."""
    ordered = sorted((row for row in trades if row.get("pnl") is not None), key=lambda row: row.get("closed") or "")
    equity = peak = worst = 0.0
    points, days = [], {}
    wins = [row["pnl"] for row in ordered if row["pnl"] > 0]
    losses = [row["pnl"] for row in ordered if row["pnl"] <= 0]
    sides = {"long": {"trades": 0, "pnl": 0.0}, "short": {"trades": 0, "pnl": 0.0}}
    for row in ordered:
        equity += row["pnl"]
        peak = max(peak, equity)
        worst = max(worst, peak - equity)
        points.append({"t": row.get("closed"), "pnl": row["pnl"], "equity": round(equity, 2),
                       "drawdown": round(equity - peak, 2), "account": row.get("account"),
                       "strategy": row.get("strategy"), "side": row.get("side")})
        day = days.setdefault(row.get("day") or "", {"day": row.get("day"), "pnl": 0.0, "trades": 0})
        day["pnl"] = round(day["pnl"] + row["pnl"], 2)
        day["trades"] += 1
        side = sides.setdefault(row.get("side") or "long", {"trades": 0, "pnl": 0.0})
        side["trades"] += 1
        side["pnl"] = round(side["pnl"] + row["pnl"], 2)
    gross_win = sum(wins)
    gross_loss = -sum(losses)
    # 1R is the average losing trade: a script's alert carries no stop.
    losers = [pnl for pnl in losses if pnl < 0]
    one_r = -sum(losers) / len(losers) if losers else None
    return {
        "trades": len(ordered),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(100.0 * len(wins) / len(ordered), 1) if ordered else None,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        "expectancy": round(equity / len(ordered), 2) if ordered else None,
        "expectancy_r": round(equity / len(ordered) / one_r, 3) if ordered and one_r else None,
        "avg_win": round(gross_win / len(wins), 2) if wins else None,
        "avg_loss": round(-gross_loss / len(losses), 2) if losses else None,
        "best": round(max(wins), 2) if wins else None,
        "worst": round(min(losses), 2) if losses else None,
        "closed_profit": round(equity, 2),
        "open_pnl": round(open_pnl, 2),
        "profit": round(equity + open_pnl, 2),
        "max_drawdown": round(worst, 2),
        "long": sides["long"],
        "short": sides["short"],
        "points": points[-1000:],
        "days": [days[key] for key in sorted(days)][-120:],
    }


def _analytics(trades: list[dict], positions: list[dict]) -> dict:
    """The same series for every strategy combined, for each strategy and for each account."""
    def open_of(rows):
        return sum(row.get("pnl") or 0.0 for row in rows)

    def strategy_of(row):
        return row.get("strategy") or f"{row['root']} (no strategy name)"

    combined = _series(trades, open_of(positions))
    combined["name"] = "All strategies combined"
    strategies = []
    for name in sorted({strategy_of(row) for row in trades} | {strategy_of(row) for row in positions}):
        entry = _series([row for row in trades if strategy_of(row) == name],
                        open_of([row for row in positions if strategy_of(row) == name]))
        entry["name"] = name
        strategies.append(entry)
    accounts = []
    for name in sorted({row["account"] for row in trades} | {row["account"] for row in positions}):
        entry = _series([row for row in trades if row["account"] == name],
                        open_of([row for row in positions if row["account"] == name]))
        entry["name"] = name
        accounts.append(entry)
    return {"combined": combined, "strategies": strategies, "accounts": accounts}

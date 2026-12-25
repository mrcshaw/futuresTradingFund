"""Prop-account book. Positions change when CrossTrade accepts an order, not when a desk is still thinking."""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime

from pathlib import Path

from futuresfund.config import BOOK_PATH
from futuresfund.contracts import POINT_VALUE, root_of

# Held around a read, change, and save of the book by ingestion and the traders.
BOOK_LOCK = threading.RLock()
# Held only while the file is compared and replaced. Nothing else is taken inside it.
_FILE_LOCK = threading.Lock()
_GOOD: dict[str, str] = {}
_READ_TRIES = 20


class _Book(dict):
    """A book read from the file. It keeps the text it was read from, so a save writes only what its caller changed."""

    __slots__ = ("_read",)


def _present(path: Path) -> bool | None:
    """True when the book file is there, False when it is not, None when the check itself failed."""
    try:
        return path.is_file()
    except OSError:
        return None


def _read(path: Path) -> tuple[str, dict] | None:
    """The book's text and contents, or None when there is no file.

    A read that meets a file another process holds is tried again. A file that
    cannot be read as a book is never returned as an empty book, because the
    next save would write that empty book over every card, trade, and setting.
    """
    for attempt in range(_READ_TRIES):
        present = _present(path)
        if present is False:
            # On the desk's shared folder a file being swapped in by another writer looks missing for a moment
            # (2026-11-26: 88% of checks during a swap). A book this process has read before is never taken as
            # gone: that made an empty book whose next save wiped the owner's acceptance criteria.
            good = _GOOD.get(str(path))
            if good is None:
                return None   # never read here: there is no book yet
            if attempt >= 2:
                return good, json.loads(good)   # still missing after a moment: the last book this process read
            time.sleep(0.05)
            continue
        if present is None:
            time.sleep(0.05)
            continue
        try:
            text = path.read_text(encoding="utf-8")
            data = json.loads(text)
        except (OSError, ValueError):
            time.sleep(0.05)
            continue
        if isinstance(data, dict):
            _GOOD[str(path)] = text
            return text, data
        time.sleep(0.05)
    good = _GOOD.get(str(path))
    if good is not None:
        return good, json.loads(good)
    kept = path.with_name(f"{path.stem}.unreadable-{datetime.now().strftime('%Y%m%d-%H%M%S')}{path.suffix}")
    try:
        os.replace(path, kept)
    except OSError:
        pass
    return None


def _text(path: Path) -> str | None:
    for _attempt in range(_READ_TRIES):
        present = _present(path)
        if present is False:
            return None
        if present is None:
            time.sleep(0.05)
            continue
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            time.sleep(0.05)
    return None


def _write(path: Path, text: str) -> None:
    """Write the whole file, then swap it in. A reader sees the old book or the new one, never half of one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    temp.write_text(text, encoding="utf-8")
    try:
        for attempt in range(60):
            try:
                os.replace(temp, path)
                return
            except PermissionError:
                # Windows refuses the swap while another reader has the file open.
                time.sleep(0.01 * min(attempt + 1, 5))
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink(missing_ok=True)


_HELD = threading.local()


class held_reads:
    """Inside this block, this thread reads the book file once and reuses that copy.

    A report that judges many rows calls strategy_acceptance a few hundred times. On the desk's bind
    mount every read costs a file stat and a parse. Other threads still read the file every time.
    """

    def __enter__(self):
        self._previous = getattr(_HELD, "book", None), getattr(_HELD, "active", False)
        _HELD.book, _HELD.active = None, True
        return self

    def __exit__(self, *exc):
        _HELD.book, _HELD.active = self._previous
        return False


def refresh_held() -> None:
    """The next read inside held_reads reads the file again: a long search calls this once per attempt,
    so a box the owner saves applies from the next attempt."""
    if getattr(_HELD, "active", False):
        _HELD.book = None


def load() -> dict:
    if getattr(_HELD, "active", False):
        import copy

        if _HELD.book is None:
            _HELD.book = _load_file()
        return copy.deepcopy(_HELD.book)
    return _load_file()


_LOAD = load


def _load_file() -> dict:
    found = _read(BOOK_PATH)
    if found is None:
        # A _Book with no read text: its first save only adds what the file lacks; after that save it merges as usual.
        fresh = _Book(_fresh())
        fresh._read = None
        return fresh
    text, data = found
    data = _Book(data)
    data._read = text
    data.setdefault("positions", {})
    data.setdefault("orders", [])
    data.setdefault("chat", [])
    data.setdefault("strategy", None)
    data.setdefault("intervals", [])
    data.setdefault("notices", [])
    data.setdefault("prop_updates", {})
    data.setdefault("headquarters_rules", None)
    return data


def save(book: dict) -> None:
    """Write the book.

    Ingestion, the traders, the research desks, and the page each load the
    book, change one part, and save it. When the file changed after this book
    was loaded, only the top-level parts this caller changed are written; the
    rest keep what the other writer saved.
    """
    path = BOOK_PATH
    with _FILE_LOCK:
        out = book
        loaded = getattr(book, "_read", None)
        existing = _read(path) if loaded is None else None
        if existing is not None:
            # A book that was not read from the file (an empty one, made when the file looked missing for a moment)
            # only adds parts the file does not have. It never writes over a part that is there: on 2026-11-26 the
            # book page's read got an empty book, seeded the default strategy card and saved it over the real book,
            # which dropped the owner's acceptance criteria.
            out = dict(existing[1])
            for key, value in book.items():
                out.setdefault(key, value)
        elif loaded is not None and _text(path) != loaded:
            current = _read(path)
            if current is None and str(path) in _GOOD:
                current = (_GOOD[str(path)], json.loads(_GOOD[str(path)]))
            if current is not None:
                before = json.loads(loaded)
                out = dict(current[1])
                for key in set(before) | set(book):
                    if key not in book:
                        out.pop(key, None)
                    elif key not in before or book[key] != before[key]:
                        out[key] = book[key]
        # The acceptance criteria change only from the strategy library page (owner, 2026-11-26).
        from futuresfund import acceptance_guard

        out = acceptance_guard.on_save(out)
        text = json.dumps(out, indent=2)
        _write(path, text)
        _GOOD[str(path)] = text
        # A thread holding its reads sees what it just saved.
        refresh_held()
        if isinstance(book, _Book):
            book._read = text if out is book else json.dumps(book)


def record_fill(book: dict, signal: dict, side: str, price: float | None) -> dict:
    key = _key(signal["account"], signal["instrument"])
    current = book["positions"].get(key) or {}
    held = signal.get("position")
    if held is None:
        held = float(current.get("contracts") or 0)
    qty = int(signal["qty"])
    contracts = _close_or_add(held, side, qty)
    contracts = int(contracts) if float(contracts).is_integer() else contracts
    mark = price if price is not None else signal.get("price")
    position = {
        "account": signal["account"],
        "instrument": signal["instrument"],
        "yahoo": signal["yahoo"],
        "contracts": contracts,
        "average_price": mark if contracts else None,
        "last_price": mark,
        "updated": _now(),
    }
    if contracts == 0:
        book["positions"].pop(key, None)
    else:
        book["positions"][key] = position
    return position


def record_interval(book: dict, row: dict) -> dict:
    book.setdefault("intervals", []).append(row)
    book["intervals"] = book["intervals"][-500:]
    save(book)
    return row


def apply_target(book: dict, signal: dict, target: int, price: float | None) -> None:
    key = f"{signal['account']}|{signal['instrument']}"
    old = book["positions"].get(key)
    held = int((old or {}).get("contracts") or 0)
    # A buy closes a short. A sell closes a long. The order cannot open the other side.
    if held and target and (held > 0) != (target > 0):
        target = 0
    _realize(book, old, int(target), price, signal.get("instrument") or "")
    if target == 0:
        book["positions"].pop(key, None)
    else:
        book["positions"][key] = {
            "account": signal["account"],
            "instrument": signal["instrument"],
            "yahoo": signal.get("yahoo") or "",
            "contracts": target,
            "average_price": price,
            "last_price": price,
            "updated": _now(),
        }
    _refresh_paper(book, signal.get("account"), signal.get("instrument"))


def record_order(book: dict, signal: dict, rating: str, result: dict) -> dict:
    order = {
        "time": _now(),
        "account": signal["account"],
        "instrument": signal["instrument"],
        "qty": signal["qty"],
        "rating": rating,
        "side": result.get("side"),
        "price": signal.get("price"),
        "bar_time": signal.get("bar_time"),
        "sent": bool(result.get("sent")),
        "dry_run": bool(result.get("dry_run")),
        "reason": result.get("reason") or "",
    }
    book["orders"].append(order)
    book["orders"] = book["orders"][-40:]
    if result.get("sent") and result.get("side") and not result.get("managed"):
        record_fill(book, signal, result["side"], signal.get("price"))
    save(book)
    return order


def snapshot() -> dict:
    book = load()
    positions = []
    for position in book["positions"].values():
        row = dict(position)
        row["pnl"] = _pnl(row)
        positions.append(row)
    marks = _marks([row for row in positions if row.get("last_price") is None])
    for row in positions:
        live = marks.get(row.get("yahoo"))
        if live is not None:
            row["last_price"] = live
            row["pnl"] = _pnl(row)
    from futuresfund import account_trader
    from futuresfund.live_trading import executing_view
    from futuresfund.strategy import lead_script

    return {
        "positions": positions,
        "orders": list(reversed(book["orders"][-20:])),
        "strategy": _public_strategy(book.get("strategy")),
        "lead": lead_script(),
        "intervals": list(reversed(book.get("intervals", [])[-15:])),
        "interval_count": len(book.get("intervals") or []),
        "headquarters_rules": book.get("headquarters_rules"),
        "prop_updates": book.get("prop_updates") or {},
        "paper": paper_status(book, positions),
        "accounts": display_accounts(book, positions),
        "active_strategies": active_strategies(book),
        "executing": executing_view(book, positions),
        "account_trader": account_trader.brief(book),
        "leaders": _leaders(),
        "running": list(book.get("running") or []),
        "trades": list(reversed((book.get("trades") or [])[-20:])),
        "account_rules": _account_rules(book),
        "strategy_acceptance": strategy_acceptance(book),
        **acceptance_view(book),
        "next_meeting": "8:00am ET Monday through Friday, and 5:00pm ET Sunday through Friday. Saturday has no meeting.",
    }


def _public_strategy(strategy):
    if not isinstance(strategy, dict):
        return strategy
    shown = dict(strategy)
    shown["strategies"] = [
        {key: value for key, value in item.items() if key != "pine"}
        for item in strategy.get("strategies") or []
    ]
    return shown


def _marks(positions: list[dict]) -> dict:
    symbols = sorted({row["yahoo"] for row in positions if row.get("yahoo")})
    if not symbols:
        return {}
    try:
        import yfinance as yf
    except Exception:
        return {}
    marks = {}
    for symbol in symbols:
        try:
            history = yf.Ticker(symbol).history(period="1d")
            if history is not None and not history.empty:
                marks[symbol] = float(history["Close"].iloc[-1])
        except Exception:
            continue
    return marks


def live_mark_note(book: dict, signal: dict, stats: dict) -> str:
    """What ingestion says after a live price. The open trade is named even when this print is another contract."""
    parts = [f"Live {signal.get('instrument')} {signal.get('price')}."]
    named = False
    for position in (book.get("positions") or {}).values():
        try:
            contracts = float(position.get("contracts") or 0)
        except (TypeError, ValueError):
            continue
        if not contracts:
            continue
        named = True
        side = "short" if contracts < 0 else "long"
        parts.append(
            f"Open trade: {side} {abs(contracts):g} {position.get('instrument')} "
            f"from {position.get('average_price')} on {position.get('account')}. "
            f"Last {position.get('last_price')}."
        )
    from futuresfund import account_trader

    its = account_trader.open_line(book)
    if its or not named:
        parts.append(its or "No trade is open.")
    pnl = stats.get("pnl", stats.get("active_pnl"))
    parts.append(f"P&L ${float(pnl or 0):,.2f}. Drawdown ${float(stats.get('drawdown') or 0):,.2f}.")
    return " ".join(parts)


def mark_paper(book: dict, signal: dict) -> dict:
    """Move every open trade in this contract to the latest price. ES1! and ES 12-26 are the same contract."""
    price = signal.get("price")
    instrument = signal.get("instrument")
    with BOOK_LOCK:
        fresh = load()
        if price is not None:
            for position in (fresh.get("positions") or {}).values():
                if instrument and not _same_contract(position.get("instrument"), instrument):
                    continue
                position["last_price"] = price
                position["updated"] = _now()
        _refresh_paper(fresh, signal.get("account"), signal.get("instrument"))
        save(fresh)
        book.clear()
        book.update(fresh)
    return paper_status(book)


def _same_contract(left, right) -> bool:
    try:
        return root_of(str(left or "")) == root_of(str(right or ""))
    except ValueError:
        return left == right


def set_running(strategy_id: str, account: str, enabled: bool) -> list[dict]:
    """Arm or stop one of the three headquarters strategies. Two can run, even on one account."""
    from futuresfund.strategy import consistent_leaders, pine_text

    book = load()
    rows = [dict(row) for row in book.get("running") or [] if isinstance(row, dict)]
    strategy_id = str(strategy_id or "").strip()
    account = str(account or "").strip()
    if not enabled:
        book["running"] = [row for row in rows if row.get("id") != strategy_id]
        _sync_running_scripts(book)
        save(book)
        return book["running"]
    if not account:
        raise ValueError("Type the account this strategy should trade.")
    leader = next((item for item in consistent_leaders(3) if item["id"] == strategy_id), None)
    if leader is None:
        raise ValueError("That strategy is not one of the three on headquarters.")
    others = [row for row in rows if row.get("id") != strategy_id]
    if len(others) >= 2:
        raise ValueError("Two strategies are already running. Stop one before starting another.")
    others.append({
        "id": leader["id"],
        "title": leader["title"],
        "file": leader.get("file") or "",
        "account": account,
        "timeframe": leader.get("timeframe") or "5m",
        "net_profit": leader.get("net_profit"),
        "max_drawdown": leader.get("max_drawdown"),
        "trades": leader.get("trades"),
        "charts": leader.get("charts") or "",
    })
    book["running"] = others
    _sync_running_scripts(book, pine_text)
    save(book)
    return others


def _sync_running_scripts(book: dict, pine_text=None) -> None:
    """The Active strategy tab shows the strategies that are running, each with its account."""
    running = [row for row in book.get("running") or [] if isinstance(row, dict)]
    running_ids = {row.get("id") for row in running}
    kept = []
    for row in book.get("active_strategies") or []:
        if not isinstance(row, dict):
            continue
        if row.get("source") == "headquarters" and row.get("id") not in running_ids:
            continue
        kept.append(row)
    for row in running:
        text = ""
        if pine_text is not None:
            text = pine_text(str(row.get("file") or ""))
        card = {
            "id": row.get("id"),
            "account": row.get("account") or "paper",
            "title": row.get("title") or "Strategy",
            "text": text,
            "locked": True,
            "source": "headquarters",
        }
        existing = next((item for item in kept if item.get("id") == row.get("id")), None)
        if existing:
            if not text:
                card["text"] = existing.get("text") or ""
            existing.update(card)
        else:
            kept.append(card)
    book["active_strategies"] = kept


def _leaders() -> list[dict]:
    from futuresfund.strategy import consistent_leaders

    return consistent_leaders(3)


DEFAULT_ACTIVE_FILE = "ema_bb_mean_reversion_nq.pine"


def active_strategies(book: dict | None = None) -> list[dict]:
    """Strategies the traders follow. A book with no cards starts with EMA BB Mean Reversion NQ on the 2-minute NQ chart, on paper."""
    book = book if book is not None else load()
    rows = book.get("active_strategies")
    if isinstance(rows, list):
        return rows
    book["active_strategies"] = [default_active_card()]
    save(book)
    return book["active_strategies"]


def default_active_card() -> dict:
    """The first card of a new book. The script is the learned copy, or the library copy when research has not filed one."""
    here = Path(__file__).resolve().parent
    path = next(
        (folder / DEFAULT_ACTIVE_FILE for folder in (here / "learnedStrategies", here / "learningLibrary") if (folder / DEFAULT_ACTIVE_FILE).is_file()),
        None,
    )
    text = path.read_text(encoding="utf-8") if path is not None else ""
    return {
        "id": "ema-bb-nq",
        "account": "paper",
        "instrument": "NQ1!",
        "timeframe": "2m",
        "order_instrument": "",
        "title": script_title(text) or "EMA BB Mean Reversion NQ",
        "text": text,
        "locked": False,
    }


def script_title(text: str) -> str:
    import re

    match = re.search(r"strategy\s*\(\s*(?:title\s*=\s*)?\"([^\"]+)\"", text or "")
    return match.group(1).strip() if match else ""


def _has_script(text) -> bool:
    import re

    return bool(re.search(r"\bstrategy\s*\(", str(text or "")))


def _card(row: dict, before: dict | None = None) -> dict:
    """One card as the page sent it. A card with a script is named by the script's title."""
    text = str(row.get("text") or "")
    card = {
        "id": str(row.get("id") or f"strategy-{int(time.time() * 1000)}"),
        "account": str(row.get("account") or "paper"),
        "instrument": str(row.get("instrument") or "ES1!"),
        "timeframe": str(row.get("timeframe") or "5m"),
        "order_instrument": str(row.get("order_instrument") or "").strip(),
        "title": script_title(text) or str(row.get("title") or "Strategy"),
        "text": text,
        "locked": bool(row.get("locked")),
    }
    if before is not None and not text.strip() and _has_script(before.get("text")):
        # A refresh can save the card before the pasted script is in the box. Keep the script.
        card["text"] = str(before.get("text") or "")
        card["title"] = str(before.get("title") or card["title"])
    return card


def _running_ids(book: dict) -> set[str]:
    return {str(slot.get("id")) for slot in book.get("executing") or [] if isinstance(slot, dict)}


def save_active_strategy(row: dict) -> list[dict]:
    """Store one card. The other cards stay as they are. A card a trader is executing does not change until it is stopped."""
    if not isinstance(row, dict) or not str(row.get("id") or "").strip():
        raise ValueError("The card has no id.")
    with BOOK_LOCK:
        book = load()
        cards = [dict(item) for item in active_strategies(book) if isinstance(item, dict)]
        card_id = str(row["id"])
        index = next((i for i, item in enumerate(cards) if str(item.get("id")) == card_id), None)
        if card_id in _running_ids(book):
            return cards
        if index is None:
            cards.append(_card(row))
        else:
            cards[index] = {**cards[index], **_card(row, cards[index])}
        book["active_strategies"] = cards
        _arm_levels(book)
        save(book)
    return cards


def add_active_strategy(row: dict | None = None) -> list[dict]:
    """A new card at the end of the list. The cards already there keep their scripts."""
    row = dict(row or {})
    row.setdefault("id", f"strategy-{int(time.time() * 1000)}")
    with BOOK_LOCK:
        book = load()
        cards = [dict(item) for item in active_strategies(book) if isinstance(item, dict)]
        if any(str(item.get("id")) == str(row["id"]) for item in cards):
            raise ValueError("A card with that id is already on the list.")
        cards.append(_card(row))
        book["active_strategies"] = cards
        save(book)
    return cards


def remove_active_strategy(card_id: str) -> list[dict]:
    """Take one card off the list. A card a trader is executing stays until it is stopped."""
    card_id = str(card_id or "")
    with BOOK_LOCK:
        book = load()
        cards = [dict(item) for item in active_strategies(book) if isinstance(item, dict)]
        if card_id in _running_ids(book):
            raise ValueError("Stop the strategy before removing it. A trader is executing it.")
        kept = [item for item in cards if str(item.get("id")) != card_id]
        if len(kept) == len(cards):
            raise ValueError("That card is not on the active list.")
        book["active_strategies"] = kept
        save(book)
    return kept


def save_active_strategies(rows: list[dict]) -> list[dict]:
    """Store the cards. A card a trader is executing keeps its script and settings until it is stopped."""
    with BOOK_LOCK:
        book = load()
        running = {str(slot.get("id")) for slot in book.get("executing") or [] if isinstance(slot, dict)}
        before = {str(row.get("id")): row for row in book.get("active_strategies") or [] if isinstance(row, dict)}
        kept = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            card = {
                "id": str(row.get("id") or _now()),
                "account": str(row.get("account") or ""),
                "instrument": str(row.get("instrument") or ""),
                "timeframe": str(row.get("timeframe") or ""),
                "order_instrument": str(row.get("order_instrument") or "").strip(),
                "title": str(row.get("title") or "Strategy"),
                "text": str(row.get("text") or ""),
                "locked": bool(row.get("locked")),
            }
            if card["id"] in running and card["id"] in before:
                card = {**before[card["id"]], "locked": True}
            elif not card["text"].strip() and card["id"] in before and "strategy(" in str(before[card["id"]].get("text") or ""):
                # A refresh can save the card before the pasted script is in the box. Keep the script.
                card["text"] = str(before[card["id"]].get("text") or "")
                if card["title"] == "Strategy":
                    card["title"] = str(before[card["id"]].get("title") or card["title"])
            kept.append(card)
        incoming_ids = {card["id"] for card in kept}
        if kept and not any("strategy(" in card["text"] for card in kept):
            restored = [
                before[old_id]
                for old_id in before
                if old_id not in incoming_ids and "strategy(" in str(before[old_id].get("text") or "")
            ]
            if restored:
                kept = restored + kept
        missing = running - {card["id"] for card in kept}
        if missing:
            raise ValueError("Stop the strategy before removing it. A trader is executing it.")
        book["active_strategies"] = kept
        _arm_levels(book)
        save(book)
    return kept


def strategy_exit(text: str, entry: float | None, contracts: int, high: float | None, low: float | None,
                  value: float | None = None) -> dict | None:
    """Stop and take profit from the strategy text, applied to the open trade.

    A script with a stop_dollars input is read by that name, with tp_dollars or target_mult for its target, and value
    is its contract's dollars a point. Its other inputs also say "stop" in their labels (a night stop, a level's
    distance), and the first of those is not the stop of a trade (owner's NQV5, 2026-12-23: read as $25)."""
    if entry is None or not contracts:
        return None
    stop_px = None
    target_px = None
    named = _named_dollars(text or "")
    if named and not value:
        return None
    labeled = [] if named else _labeled_inputs(text or "")
    take = _pick_level(labeled, ("take profit",))
    stop = _pick_level(labeled, ("max stop",)) or _pick_level(labeled, ("stop",))
    point = _pick_level(labeled, ("point value",)) or 50.0
    if named:
        stop, take = named
        point = float(value)
    if take is None and stop is None:
        return None
    if stop is not None and point:
        distance = float(stop) / float(point)
        stop_px = float(entry) - distance if contracts > 0 else float(entry) + distance
    if take is not None and point:
        distance = float(take) / float(point)
        target_px = float(entry) + distance if contracts > 0 else float(entry) - distance
    hit = None
    if contracts > 0:
        if stop_px is not None and low is not None and float(low) <= stop_px:
            hit = "stop"
        elif target_px is not None and high is not None and float(high) >= target_px:
            hit = "target"
    else:
        if stop_px is not None and high is not None and float(high) >= stop_px:
            hit = "stop"
        elif target_px is not None and low is not None and float(low) <= target_px:
            hit = "target"
    return {"stop": stop_px, "take_profit": target_px, "hit": hit}


def _named_dollars(text: str) -> tuple[float, float | None] | None:
    """(stop, target) in dollars from a script's stop_dollars with tp_dollars or target_mult. None without stop_dollars."""
    import re

    def default(name: str) -> float | None:
        match = re.search(rf"(?m)^\s*{name}\s*=\s*input(?:\.\w+)?\(\s*(?:defval\s*=\s*)?([0-9.]+)", text)
        return float(match.group(1)) if match else None

    stop = default("stop_dollars")
    if not stop:
        return None
    target, multiple = default("tp_dollars"), default("target_mult")
    if target:
        return stop, target
    return stop, stop * multiple if multiple else None


def _root_or_none(instrument) -> str | None:
    try:
        return root_of(str(instrument or ""))
    except ValueError:
        return None


def _labeled_inputs(text: str) -> list[tuple[str, float]]:
    import re

    found = []
    for match in re.finditer(r"input\.float\(\s*([0-9.]+)\s*,\s*\"([^\"]+)\"", text):
        found.append((match.group(2).lower(), float(match.group(1))))
    return found


def _pick_level(labeled: list[tuple[str, float]], needles: tuple[str, ...]) -> float | None:
    for label, value in labeled:
        if any(needle in label for needle in needles):
            return value
    return None


def _arm_levels(book: dict) -> None:
    """Write the submitted strategy's stop and take profit onto the open paper trade."""
    rows = [row for row in book.get("active_strategies") or [] if row.get("locked") and row.get("text")]
    if not rows:
        return
    text = rows[0]["text"]
    for position in (book.get("positions") or {}).values():
        if position.get("strategy_id"):
            continue
        try:
            contracts = int(position.get("contracts") or 0)
        except (TypeError, ValueError):
            continue
        root = _root_or_none(position.get("instrument"))
        if _named_dollars(text) and root != _root_or_none(rows[0].get("instrument")):
            continue  # the script's dollars are for its own contract
        levels = strategy_exit(text, position.get("average_price"), contracts, None, None, POINT_VALUE.get(root))
        if not levels:
            continue
        position["stop"] = levels["stop"]
        position["take_profit"] = levels["take_profit"]


ACCEPTANCE_GOALS = ("win_rate", "profit_factor", "min_profit", "min_trades")
ACCEPTANCE_FLAGS = ("use_drawdown", "use_trades", "use_profit", "use_factor", "use_win_rate",
                    "use_bracket", "use_stop_cap", "use_realised", "use_shape", "use_active_days", "use_older")
# The one-shot boxes (owner, 2026-12-18). A save that leaves one of these out keeps its saved state, the way the
# win-rate box does, so an older page that sends only the five boxes above does not switch them off.
SHAPE_FLAGS = ("use_bracket", "use_stop_cap", "use_realised", "use_shape", "use_active_days", "use_older")
# Their numbers, each with the lowest and highest value a save may set.
SHAPE_NUMBERS = {"bracket": (1.0, 100.0), "stop_cap": (1.0, 100_000.0), "realised": (0.0, 100.0), "active_days": (0.0, 100.0), "older_up": (1.0, 3.0)}
_GOAL_FLAG = {
    "win_rate": "use_win_rate",
    "profit_factor": "use_factor",
    "min_profit": "use_profit",
    "min_trades": "use_trades",
}
# The four numbers that size a result on micros (micro_account.settings reads them from here).
ACCEPTANCE_SIZING = ("micro_commission", "risk_cap", "max_fall", "max_micros", "min_profit_micro")
# A result is judged at its solved size on micros (owner, 2026-11-12). min_profit is a year's profit at
# that size ($250 a month). The win rate and the scale goal are not rules. Their keys stay for readers
# that still ask for them: the win rate at 0, its box off, and the goal on the profit.
MICRO_PROFIT_SHARE = 0.1
# The profile the saved acceptance box was last moved to. A box the page saved before 18 December 2026 carries no
# stamp: the desk moves it to this profile once at startup (acceptance_guard.supervise, migrate_strategy_acceptance)
# and says so on the board; a page save stamps it, because the owner saw the boxes. A later profile gets a new name
# and its own PROFILE_KEYS, and an older stamp is moved the same way.
ACCEPTANCE_PROFILE = "one-shot-2to1"
# The keys the one-shot profile changed (owner, 2026-12-18). The move writes their defaults over the saved box and
# keeps every other saved number (min_profit, profit_factor, risk_cap, max_fall, drawdown_times ...) as the owner set it.
PROFILE_KEYS = ("use_profit", "use_factor", "min_trades", "win_rate", "use_win_rate",
                "bracket", "use_bracket", "stop_cap", "use_stop_cap", "realised", "use_realised", "use_shape")
# The owner's criteria from the strategy library page are the defaults too (owner, 2026-11-26). The one-shot
# profile (owner, 2026-12-18): 43 percent of the trades winning on a 2-to-1 bracket, 150 trades, the profit and
# the profit factor boxes off (their numbers stay behind the boxes), a $1,000 stop ceiling, an average win at
# least 1.7 times the average loss, and the shape of the trades (objective.WINDOWS_MAX, PER_WINDOW_MAX, PER_DAY_MAX).
ACCEPTANCE_DEFAULTS = {
    "profile": ACCEPTANCE_PROFILE,   # the defaults are the current profile; a saved box reads its own stamp, or None
    "min_profit": 100_000.0,
    "profit_factor": 1.3,
    "win_rate": 43.0,
    "min_trades": 150,
    "drawdown_pct": 1.5,
    "goal": "min_profit",
    "use_drawdown": True,
    "use_trades": True,
    "use_profit": False,
    "use_factor": False,
    "use_win_rate": True,
    "bracket": 2.0,            # the target at least this many times the stop
    "use_bracket": True,
    "stop_cap": 1000.0,        # the largest stop on one full-size contract; a micro chart takes a tenth
    "use_stop_cap": True,
    "realised": 1.7,           # the average win at least this many times the average loss
    "use_realised": True,
    "use_shape": True,         # the shape of the trades (objective.WINDOWS_MAX, PER_WINDOW_MAX, PER_DAY_MAX), no repeat of a trade that won
    # Trades on at least this percent of the trading days (owner, 2026-12-18: "at least 2 out of 5 days a week").
    "active_days": 40.0,
    "use_active_days": True,
    # Made money, at the same settings, in at least this many of the three periods before research's year (older_years;
    # owner, 2026-12-24).
    "older_up": 2.0,
    "use_older": True,
    "micro_commission": 1.0,   # dollars a side for one micro
    "risk_cap": 5000.0,        # the most one trade may be set to lose, at the solved size
    "max_fall": 25000.0,       # the deepest drawdown a result may have, at the solved size
    "max_micros": 10,          # ten micros are one full-size contract
    # The year's profit box for a script on a micro chart (MES, MNQ, MYM, MGC, M2K): always a tenth of
    # min_profit, the full-size charts' box (strategy_acceptance sets it; owner, 2026-11-17).
    "min_profit_micro": 10_000.0,
    # The year's profit must be at least this many times its drawdown, and research ranks a run by its
    # profit less this many drawdowns (owner, 2026-11-13: big profits with big losses are not as good).
    # 0 is off.
    "drawdown_times": 4.0,
}


def _as_flag(value, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _sizing_number(key: str, value):
    """A sizing number as it is kept, or None when it cannot be used.

    risk_cap and max_fall are above 0, micro_commission is 0 or more, max_micros is a whole number from 1 to 100.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    if key == "max_micros":
        return int(number) if number.is_integer() and 1 <= number <= 100 else None
    if key == "micro_commission":
        return number if number >= 0 else None
    return number if number > 0 else None


_ACCEPTANCE_SEEN: dict[str, tuple] = {}


def _book_stamp():
    try:
        stat = BOOK_PATH.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def strategy_acceptance(book: dict | None = None) -> dict:
    """The acceptance boxes on the strategy library page, and the four numbers that size a result on micros.

    Profit, the profit factor, the trade count, and the drawdown are on until their boxes are cleared.
    The win rate is not a rule: it reads 0 with its box off, and the goal is always the profit.

    Read from the book file, the boxes are kept until the file changes: the research engines ask for them
    thousands of times a minute, and parsing the book each time held the desk's one Python core for about
    8% of its time on 2026-11-22.
    """
    if book is None and load is _LOAD:
        stamp = _book_stamp()
        key = str(BOOK_PATH)
        seen = _ACCEPTANCE_SEEN.get(key)
        if stamp is not None and seen and seen[0] == stamp:
            return dict(seen[1])
        limits = _acceptance_of(load())
        if stamp is not None:
            _ACCEPTANCE_SEEN[key] = (stamp, dict(limits))
        return limits
    return _acceptance_of(book if book is not None else load())


def _acceptance_of(book) -> dict:
    saved = book.get("strategy_acceptance") if isinstance(book, dict) else None
    limits = dict(ACCEPTANCE_DEFAULTS)
    if isinstance(saved, dict):
        # The stamp is the saved box's own: None for a box saved before the profile, never the defaults' name.
        limits["profile"] = str(saved["profile"]) if saved.get("profile") else None
        for key, value in saved.items():
            if key not in limits or value is None:
                continue
            if key in ("goal", "profile"):
                continue
            if key in ACCEPTANCE_FLAGS:
                limits[key] = _as_flag(value, bool(ACCEPTANCE_DEFAULTS[key]))
                continue
            if key in ACCEPTANCE_SIZING:
                number = _sizing_number(key, value)
                if number is not None:
                    limits[key] = number
                continue
            try:
                number = int(value) if key == "min_trades" else float(value)
            except (TypeError, ValueError):
                continue
            limits[key] = number
    limits["min_trades"] = int(limits["min_trades"])
    # A micro is a tenth of its full-size contract, so its profit box is a tenth of the one set on the
    # strategy library page (owner, 2026-11-17: "the micro limit should obviously be one tenth the value of
    # the larger instrument"). A separately saved micro number is not used.
    limits["min_profit_micro"] = round(float(limits["min_profit"]) * MICRO_PROFIT_SHARE, 2)
    limits["drawdown_times"] = max(float(limits["drawdown_times"]), 0.0)
    if float(limits["drawdown_pct"]) <= 0:
        limits["drawdown_pct"] = 1.5
    return limits


def acceptance_goal(limits: dict | None = None) -> str:
    """The scale goal that is actually turned on. A checked-off goal falls back to the trade count."""
    limits = limits if limits is not None else strategy_acceptance()
    goal = str(limits.get("goal") or "min_trades")
    flag = _GOAL_FLAG.get(goal)
    if flag and limits.get(flag):
        return goal
    for candidate, name in (
        ("min_trades", "use_trades"),
        ("win_rate", "use_win_rate"),
        ("profit_factor", "use_factor"),
        ("min_profit", "use_profit"),
    ):
        if limits.get(name):
            return candidate
    return ""


ACCEPTANCE_STAGE_DAYS = (7, 30, 90, 180, 365)


def acceptance_view(book: dict | None = None) -> dict:
    """What each test needs, for the strategy library page: objective.stage_bars on 7, 30, 90, 180, and 365 days,
    and the numbers the page uses to recompute them while the owner types (the same formula).

    The rules carry the four sizing numbers, the profit / drawdown a one-month pass needs (goal_ratio),
    and the most weeks of a year that may lose money, in percent (weeks_down_max).
    """
    from futuresfund import micro_account, objective

    limits = strategy_acceptance(book)
    try:
        stages = [objective.stage_bars(days, limits) for days in ACCEPTANCE_STAGE_DAYS]
        first = stages[0]
        sizing = micro_account.settings(limits)
        rules = {
            "stage_sessions": {str(days): objective.stage_sessions(days) for days in ACCEPTANCE_STAGE_DAYS},
            "research_sessions": objective.RESEARCH_SESSIONS,
            "weeks_per_year": objective.WEEKS_PER_YEAR,
            "min_trades_floor": objective.MIN_TRADES,
            "trades_per_week_floor": first["floor_week"],
            # The risk on one trade at the solved size, under the name the page already reads.
            "trade_loss": sizing["risk_cap"],
            "risk_cap": sizing["risk_cap"],
            "max_fall": sizing["max_fall"],
            "max_micros": sizing["max_micros"],
            "micro_commission": sizing["micro_commission"],
            "goal_ratio": micro_account.goal_ratio(limits),
            "weeks_down_max": first.get("weeks_down_max", round(100.0 - objective.WEEKLY_UP_MIN, 2)),
            # The shape caps (owner, 2026-12-18) are constants, so the page shows them beside the use_shape box.
            "windows_max": objective.WINDOWS_MAX,
            "per_window_max": objective.PER_WINDOW_MAX,
            "per_day_max": objective.PER_DAY_MAX,
        }
    except Exception:
        stages, rules = [], {}
    return {"acceptance_stages": stages, "acceptance_rules": rules}


def save_strategy_acceptance(row: dict) -> dict:
    """Store the numbers a research result must clear before it is filed, and the four that size it on micros.

    Profit, the profit factor, and the trade count are needed. A sizing number (risk_cap, max_fall,
    micro_commission, max_micros) or a drawdown percent that is left out keeps the value already saved.
    The win rate is a rule when its box is on; a win rate or its box left out keeps the value already saved.
    The one-shot numbers (bracket, stop_cap, realised) and boxes (SHAPE_FLAGS) left out keep the saved ones too.
    The scale goal is not a rule: what is sent for it is not kept.
    """
    try:
        profit = float(row.get("min_profit"))
        factor = float(row.get("profit_factor"))
        trades = int(row.get("min_trades"))
    except (TypeError, ValueError) as exc:
        raise ValueError("Profit, profit factor, and trades must be numbers.") from exc
    if profit < 0 or factor <= 0 or trades < 1:
        raise ValueError("Profit cannot be negative. The profit factor must be above zero. Trades must be at least 1.")
    sent = {}
    for key in ACCEPTANCE_SIZING:
        if row.get(key) is None:
            continue
        number = _sizing_number(key, row.get(key))
        if number is None:
            raise ValueError(
                "The risk on one trade and the drawdown must be above zero. The commission for one micro cannot be "
                "negative. The most micros is a whole number from 1 to 100."
            )
        sent[key] = number
    if row.get("drawdown_pct") is not None:
        try:
            drawdown_pct = float(row.get("drawdown_pct"))
        except (TypeError, ValueError) as exc:
            raise ValueError("The drawdown percent must be a number.") from exc
        if drawdown_pct <= 0 or drawdown_pct > 100:
            raise ValueError("The drawdown percent is above 0 and at most 100.")
        sent["drawdown_pct"] = drawdown_pct
    if row.get("drawdown_times") is not None:
        try:
            times = float(row.get("drawdown_times"))
        except (TypeError, ValueError) as exc:
            raise ValueError("Profit over the drawdown must be a number.") from exc
        if times != times or times < 0 or times > 100:
            raise ValueError("Profit over the drawdown is from 0 (off) to 100.")
        sent["drawdown_times"] = times
    for key, (lowest, highest) in SHAPE_NUMBERS.items():
        if row.get(key) is None:
            continue
        try:
            number = float(row.get(key))
        except (TypeError, ValueError) as exc:
            raise ValueError("The bracket, the stop ceiling, and the realised ratio must be numbers.") from exc
        if isinstance(row.get(key), bool) or number != number or number < lowest or number > highest:
            raise ValueError(
                "The bracket is from 1 to 100 times the stop. The stop ceiling is from $1 to $100,000. "
                "The realised ratio is from 0 to 100. The older periods are from 1 to 3."
            )
        sent[key] = number
    saved = {
        "min_profit": profit,
        "profit_factor": factor,
        "win_rate": None,
        "min_trades": trades,
        "goal": ACCEPTANCE_DEFAULTS["goal"],
    }
    # A page save sends every box. A save that leaves the boxes out uses the defaults:
    # profit, the profit factor, the trade count, and the drawdown on. The win rate box is always off.
    boxes = any(name in row for name in ACCEPTANCE_FLAGS)
    for name in ACCEPTANCE_FLAGS:
        saved[name] = _as_flag(row.get(name), False) if boxes else bool(ACCEPTANCE_DEFAULTS[name])
    with BOOK_LOCK:
        book = load()
        before = strategy_acceptance(book)
        rate = row.get("win_rate")
        try:
            rate = float(rate) if rate is not None else float(before["win_rate"])
        except (TypeError, ValueError) as exc:
            raise ValueError("The win rate must be a number from 0 to 100.") from exc
        if rate < 0 or rate > 100:
            raise ValueError("The win rate is from 0 to 100.")
        saved["win_rate"] = rate
        if "use_win_rate" not in row:
            saved["use_win_rate"] = bool(before["use_win_rate"])
        for name in SHAPE_FLAGS:
            if name not in row:
                saved[name] = bool(before[name])
        for key in ("drawdown_pct", "drawdown_times", *ACCEPTANCE_SIZING, *SHAPE_NUMBERS):
            saved[key] = sent.get(key, before[key])
        # The micro box follows the full-size one: a tenth of it (owner, 2026-11-17).
        saved["min_profit_micro"] = round(profit * MICRO_PROFIT_SHARE, 2)
        # The page shows the current profile's boxes, so a save from it is on that profile: the startup move leaves it.
        saved["profile"] = ACCEPTANCE_PROFILE
        book["strategy_acceptance"] = saved
        from futuresfund import acceptance_guard

        with acceptance_guard.page_save():
            save(book)
        acceptance_guard.pin(saved, before)
    return saved


def acceptance_profile_move(saved) -> dict | None:
    """What moving a saved acceptance box to the current profile does, without doing it: None when nothing is
    saved or the box carries the stamp already; else "before" (the box as saved), "after" (the box with the
    profile's keys from ACCEPTANCE_DEFAULTS written over it, every other saved number kept, and the stamp) and
    "changed" (the keys whose value in effect moves, each with its old and new value)."""
    if not isinstance(saved, dict) or saved.get("profile") == ACCEPTANCE_PROFILE:
        return None
    after = dict(saved)
    for key in PROFILE_KEYS:
        after[key] = ACCEPTANCE_DEFAULTS[key]
    after["profile"] = ACCEPTANCE_PROFILE
    before_limits = _acceptance_of({"strategy_acceptance": saved})
    after_limits = _acceptance_of({"strategy_acceptance": after})
    changed = {key: (before_limits[key], after_limits[key]) for key in PROFILE_KEYS if before_limits[key] != after_limits[key]}
    return {"before": saved, "after": after, "changed": changed}


def migrate_strategy_acceptance() -> dict | None:
    """Move the saved acceptance box to the current profile, once: the box the page saved before the profile
    (no stamp) gets the profile's keys from the defaults over it, keeps every other saved number, and is saved
    the way the page saves (acceptance_guard.page_save and pin), so the guard keeps the moved numbers. Returns
    acceptance_profile_move's answer, or None when there was nothing to move (nothing saved, or stamped already).
    The board line is the guard's (acceptance_guard.move_to_profile)."""
    from futuresfund import acceptance_guard

    with BOOK_LOCK:
        book = load()
        move = acceptance_profile_move(book.get("strategy_acceptance"))
        if move is None:
            return None
        before = strategy_acceptance(book)
        book["strategy_acceptance"] = dict(move["after"])
        with acceptance_guard.page_save():
            save(book)
        acceptance_guard.pin(dict(move["after"]), before, by="the move to the " + ACCEPTANCE_PROFILE + " profile",
                             kind="moved to the " + ACCEPTANCE_PROFILE + " profile")
    return move


def save_account_rules(row: dict) -> dict:
    """Store the account the firm is trading and the rules the floor trader must watch."""
    try:
        size = float(row.get("size"))
        profit_target = float(row.get("profit_target"))
        drawdown = float(row.get("max_drawdown"))
        contracts = int(row.get("max_contracts"))
    except (TypeError, ValueError) as exc:
        raise ValueError("Account size, profit target, drawdown, and contracts must be numbers.") from exc
    if size <= 0 or profit_target <= 0 or drawdown <= 0 or contracts < 1:
        raise ValueError("Account size, profit target, drawdown, and contracts must be greater than zero.")
    saved = {
        "account": str(row.get("account") or "").strip(),
        "size": size,
        "profit_target": profit_target,
        "max_drawdown": drawdown,
        "trailing": bool(row.get("trailing", True)),
        "max_contracts": contracts,
    }
    book = load()
    book["account_rules"] = saved
    save(book)
    from futuresfund.prop_rules import rules_sentence

    book = load()
    book["headquarters_rules"] = {"text": rules_sentence(size), "source": "account"}
    strategy = book.get("strategy")
    if isinstance(strategy, dict):
        strategy["account_size"] = size
        strategy["profit_target"] = profit_target
        book["strategy"] = strategy
    save(book)
    return saved


def _account_rules(book: dict) -> dict:
    from futuresfund.prop_rules import active_limits

    size = None
    strategy = book.get("strategy")
    if isinstance(strategy, dict) and strategy.get("account_size"):
        size = strategy.get("account_size")
    return active_limits(size)


def firm_record(view: dict | None = None) -> str:
    """What the portfolio manager can read about the firm. No secrets and no invented results."""
    view = view if view is not None else snapshot()
    paper = view.get("paper") or {}
    strategy = view.get("strategy") if isinstance(view.get("strategy"), dict) else {}
    from futuresfund.objective import acceptance_line

    lines = [
        "Futures desk record. Chat does not place an order.",
        _rules_line(view),
        "Headquarters shows live P&L, the open trade, the three lowest-drawdown profitable strategies, and the lead script. Click a strategy name to copy its Pine script.",
        "Strategy library is its own tab. " + acceptance_line() + " The 7, 30, and 90-day tests need the same boxes pro-rated to their sessions; the risk on one trade, the drawdown, and the profit factor are not scaled. Two or three trades is not a strategy. Each name keeps one run on each contract and timeframe: a run that meets the boxes before one that does not, then the higher profit / drawdown. Another chart stays on its own row. ES, gold, Nasdaq, and the Dow are separate. Click a row to copy the script.",
        "Two strategies can run at once, including on the same account.",
        "A price alert with id desk-bar records the candle. TradingView does not send a buy or sell.",
        "The floor trader and the quantitative trader run an executing strategy on those candles. The entry, the stop, the take profit, and the exit are the ones in the script.",
        "Research starts only when Start is pressed. It does not start on its own.",
        str(view.get("next_meeting") or ""),
    ]
    from futuresfund.config import public_settings

    settings = public_settings()
    if settings.get("dry_run"):
        lines.append("Dry run is on. The floor trader builds the order and does not send it.")
    else:
        lines.append("Dry run is off. An order that matches a running strategy is sent.")
    names = ", ".join(settings.get("accounts") or []) or "none"
    lines.append(f"Configured account names: {names}. A running strategy uses the account named in its alert.")
    for row in view.get("accounts") or paper.get("accounts") or []:
        lines.append(
            f"Account {row.get('account')}: equity {row.get('equity')}, P&L {row.get('pnl')}, "
            f"open P&L {row.get('active_pnl')}, drawdown {row.get('drawdown')}."
        )
    if not (view.get("accounts") or paper.get("accounts")):
        lines.append(
            f"Equity {paper.get('equity')}. P&L {paper.get('pnl')}. "
            f"Open P&L {paper.get('active_pnl')}. Realized {paper.get('realized')}. "
            f"Drawdown {paper.get('drawdown')}. Peak {paper.get('peak')}."
        )
    positions = view.get("positions") or []
    if positions:
        for row in positions:
            lines.append(
                f"Open position: {row.get('account')} {row.get('instrument')} "
                f"{row.get('contracts')} from {row.get('average_price')}, last {row.get('last_price')}, P&L {row.get('pnl')}."
            )
    its = (view.get("account_trader") or {}).get("open") or ""
    if its or not positions:
        lines.append(its or "No position is open.")
    closed = view.get("trades") or []
    if closed:
        last = closed[0]
        lines.append(
            f"Closed trades: {len(closed)}. Last closed trade: {last.get('side')} {last.get('qty')} "
            f"{last.get('instrument')} from {last.get('entry')} to {last.get('exit')}, P&L {last.get('pnl')}."
        )
    else:
        lines.append("No closed trade is on the book.")
    running = view.get("running") or []
    if running:
        for row in running:
            lines.append(f"Running strategy: {row.get('title')} on {row.get('account')}, timeframe {row.get('timeframe')}.")
    else:
        lines.append("No strategy is running.")
    from futuresfund.live_trading import record_lines

    lines.extend(record_lines())
    active = view.get("active_strategies") or []
    if active:
        for row in active:
            contract = row.get("instrument") or "no contract named"
            lines.append(
                f"Active strategy list: {row.get('title')} for {contract} on account {row.get('account')}."
            )
    else:
        lines.append("The active strategy list is empty.")
    for row in view.get("leaders") or []:
        lines.append(
            f"Headquarters strategy: {row.get('title')}, {row.get('timeframe')}, "
            f"profit {row.get('net_profit')}, drawdown {row.get('max_drawdown')}, trades {row.get('trades')}. {row.get('charts')}."
        )
    lead = view.get("lead") or {}
    if lead.get("title"):
        lines.append(
            f"Lead script on headquarters: {lead.get('title')}, {lead.get('timeframe')}, "
            f"profit {lead.get('net_profit')}, drawdown {lead.get('max_drawdown')}, trades {lead.get('trades')}."
        )
    if strategy.get("contract") or strategy.get("timeframe"):
        lines.append(f"Book contract {strategy.get('contract') or 'unset'}, timeframe {strategy.get('timeframe') or 'unset'}.")
    from futuresfund import micro_account
    from futuresfund.library import search_library

    limits = strategy_acceptance()
    for shelf, label in (("ES1!", "ES"), ("GC1!", "Gold"), ("NQ1!", "Nasdaq"), ("YM1!", "Dow")):
        found = search_library(shelf)
        rows = found.get("strategies") or []
        lines.append(f"Library {label}: {len(rows)} profitable scripts.")
        for row in rows[:8]:
            # The dollars are at the solved size, with the size named beside them.
            shown = micro_account.view(row, limits)
            at = micro_account.sized(shown, limits)
            size = micro_account.size_text(shown, limits)
            lines.append(
                f"Library {label} {row.get('title')}: {row.get('timeframe')}, "
                f"profit {at['net_profit']}, drawdown {at['max_drawdown']}{f' at {size}' if size else ''}, trades {row.get('trades')}."
            )
    try:
        from futuresfund.research import load_bars

        lines.append(f"Stored chart bars: {len(load_bars())}.")
    except Exception:
        pass
    rules = (view.get("headquarters_rules") or {}).get("text")
    if rules:
        lines.append(f"Prop rules recorded at the meeting: {str(rules)[:500]}")
    updates = view.get("prop_updates") or {}
    if updates:
        lines.append(f"Prop updates on the book: {updates}.")
    orders = view.get("orders") or []
    if orders:
        lines.append("Recent orders:")
        for order in orders[:5]:
            lines.append(
                f"{order.get('time')} {order.get('account')} {order.get('instrument')} "
                f"{order.get('side') or order.get('rating')}: {str(order.get('reason') or '')[:160]}"
            )
    return "\n".join(line for line in lines if line)


def _rules_line(view: dict) -> str:
    rules = view.get("account_rules") or {}
    if not rules:
        return ""
    kind = "trailing drawdown" if rules.get("trailing", True) else "drawdown"
    name = rules.get("account") or "The account"
    return (
        f"Account rules: {name}, size {rules.get('size')}, profit target {rules.get('profit_target')}, "
        f"{kind} {rules.get('max_drawdown')}, max contracts {rules.get('max_contracts')}."
    )


def open_trade_brief(view: dict) -> str:
    """Stop and take profit for the open live trade. Missing prices are not invented."""
    positions = view.get("positions") or []
    paper = view.get("paper") or {}
    its = (view.get("account_trader") or {}).get("open") or ""
    if not positions:
        return its or "No trade is open."
    lines = []
    for row in positions:
        side = "long" if float(row.get("contracts") or 0) > 0 else "short"
        lines.append(
            f"The open trade is {side} {abs(float(row.get('contracts') or 0)):g} "
            f"{row.get('instrument')} from {row.get('average_price')}. "
            f"Last price {row.get('last_price')}. Active P&L {row.get('pnl')}."
        )
    lines.append(
        f"Current drawdown is {paper.get('drawdown')}. Equity is {paper.get('equity')}."
    )
    stop = None
    target = None
    for row in positions:
        stop = row.get("stop") if row.get("stop") is not None else stop
        target = row.get("take_profit") if row.get("take_profit") is not None else target
    if stop is None and target is None:
        lines.append(
            "This fill did not include a stop price or a take-profit price, so those live levels are not on the book."
        )
    else:
        lines.append(f"Stop on the book is {stop}. Take profit on the book is {target}.")
    levels = _script_levels((view.get("lead") or {}).get("pine") or "")
    if levels:
        title = (view.get("lead") or {}).get("title") or "The headquarters script"
        lines.append(f"{title} is written with {levels}. That is the script, not a live stop price.")
    return " ".join(lines)


def _script_levels(pine: str) -> str:
    if not pine:
        return ""
    import re

    found = []
    for match in re.finditer(r"input\.float\(\s*([0-9.]+)\s*,\s*\"([^\"]+)\"", pine):
        label = match.group(2)
        lowered = label.lower()
        if "stop" in lowered or "take profit" in lowered:
            found.append(f"{label} {match.group(1)}")
    return ", ".join(found)


def _account_names(book: dict, *, include_configured: bool = False) -> list[str]:
    names: list[str] = []

    def add(name) -> None:
        text = str(name or "").strip()
        if text and text not in names:
            names.append(text)

    if include_configured:
        from futuresfund.config import prop_accounts

        for name in sorted(prop_accounts()):
            add(name)
    rules = book.get("account_rules") or {}
    add(rules.get("account"))
    for row in book.get("running") or []:
        if isinstance(row, dict):
            add(row.get("account"))
    for position in (book.get("positions") or {}).values():
        add(position.get("account"))
    for name in book.get("account_books") or {}:
        add(name)
    if not names:
        strategy = book.get("strategy") if isinstance(book.get("strategy"), dict) else {}
        add((strategy or {}).get("account"))
    return names


def _account_size(book: dict, name: str) -> float:
    rules = book.get("account_rules") or {}
    if str(rules.get("account") or "") == name and rules.get("size"):
        return float(rules["size"])
    stored = (book.get("account_books") or {}).get(name) or {}
    if stored.get("size"):
        return float(stored["size"])
    strategy = book.get("strategy") if isinstance(book.get("strategy"), dict) else {}
    return float((strategy or {}).get("account_size") or 50000)


def _account_book(book: dict, name: str) -> dict:
    size = _account_size(book, name)
    books = book.setdefault("account_books", {})
    state = books.setdefault(name, {"size": size, "realized": 0.0, "peak": size})
    if not state.get("size"):
        state["size"] = size
    return state


def account_rows(book: dict, positions: list[dict] | None = None) -> list[dict]:
    """Equity for accounts already on this book. An empty configured account is not added here."""
    if positions is None:
        positions = list((book.get("positions") or {}).values())
    grouped: dict[str, list[dict]] = {}
    for row in positions:
        grouped.setdefault(str(row.get("account") or ""), []).append(row)
    result = []
    for name in _account_names(book):
        size = _account_size(book, name)
        stored = (book.get("account_books") or {}).get(name) or {}
        realized = float(stored.get("realized") or 0)
        active = 0.0
        for row in grouped.get(name, []):
            pnl = row.get("pnl")
            if pnl is None:
                pnl = _pnl(row)
            if pnl is not None:
                active += float(pnl)
        equity = size + realized + active
        peak = max(float(stored.get("peak") or size), equity)
        result.append({
            "account": name,
            "size": size,
            "active_pnl": round(active, 2),
            "realized": round(realized, 2),
            "pnl": round(realized + active, 2),
            "drawdown": round(max(0.0, peak - equity), 2),
            "equity": round(equity, 2),
            "peak": round(peak, 2),
        })
    return result


def display_accounts(book: dict, positions: list[dict] | None = None) -> list[dict]:
    """Every configured account, with its own live P&L, drawdown, and equity."""
    rows = {row["account"]: row for row in account_rows(book, positions)}
    for name in _account_names(book, include_configured=True):
        if name in rows:
            continue
        size = _account_size(book, name)
        stored = (book.get("account_books") or {}).get(name) or {}
        peak = max(float(stored.get("peak") or size), size)
        rows[name] = {
            "account": name,
            "size": size,
            "active_pnl": 0.0,
            "realized": round(float(stored.get("realized") or 0), 2),
            "pnl": round(float(stored.get("realized") or 0), 2),
            "drawdown": round(max(0.0, peak - size - float(stored.get("realized") or 0)), 2),
            "equity": round(size + float(stored.get("realized") or 0), 2),
            "peak": round(peak, 2),
        }
    return [rows[name] for name in _account_names(book, include_configured=True)]


def reset_paper() -> dict:
    """Clear equity back to each account's starting size."""
    book = load()
    strategy = book.get("strategy") if isinstance(book.get("strategy"), dict) else {}
    books = {}
    for name in _account_names(book, include_configured=True):
        size = _account_size(book, name)
        books[name] = {"size": size, "realized": 0.0, "peak": size}
    book["account_books"] = books
    first = next(iter(books.values()), {"size": 50000})
    book["paper"] = {"realized": 0.0, "peak": first["size"]}
    book["positions"] = {}
    book["trades"] = []
    if isinstance(strategy, dict):
        strategy["working"] = None
        strategy["positions_working"] = None
        book["strategy"] = strategy
    save(book)
    return paper_status(book)


def paper_status(book: dict | None = None, positions: list[dict] | None = None) -> dict:
    """P&L and equity for the book. Each account keeps its own figures."""
    book = book if book is not None else load()
    rows = account_rows(book, positions)
    if not rows:
        strategy = book.get("strategy") if isinstance(book.get("strategy"), dict) else {}
        size = float((strategy or {}).get("account_size") or 50000)
        return {
            "mode": "paper",
            "account": "",
            "active_pnl": 0.0,
            "realized": 0.0,
            "pnl": 0.0,
            "drawdown": 0.0,
            "equity": size,
            "peak": size,
            "accounts": [],
        }
    realized = sum(row["realized"] for row in rows)
    active = sum(row["active_pnl"] for row in rows)
    return {
        "mode": "paper",
        "account": rows[0]["account"] if len(rows) == 1 else "",
        "active_pnl": round(active, 2),
        "realized": round(realized, 2),
        "pnl": round(realized + active, 2),
        "drawdown": round(sum(row["drawdown"] for row in rows), 2),
        "equity": round(sum(row["equity"] for row in rows), 2),
        "peak": round(sum(row["peak"] for row in rows), 2),
        "accounts": rows,
    }


def _realize(book: dict, old: dict | None, target: int, price: float | None, instrument: str) -> None:
    if not old or price is None or old.get("average_price") is None:
        return
    try:
        held = int(old.get("contracts") or 0)
    except (TypeError, ValueError):
        return
    if held == 0:
        return
    closed = held if target == 0 or (held > 0) != (target > 0) else held - target
    if closed == 0 or (held > 0 and closed < 0) or (held < 0 and closed > 0):
        return
    try:
        value = POINT_VALUE[root_of(instrument or old.get("instrument") or "")]
    except (ValueError, KeyError):
        return
    gained = (float(price) - float(old["average_price"])) * closed * value
    account = str(old.get("account") or "").strip() or "account"
    state = _account_book(book, account)
    state["realized"] = round(float(state.get("realized") or 0) + gained, 2)
    paper = book.setdefault("paper", {"realized": 0.0, "peak": state["size"]})
    paper["realized"] = round(sum(float(row.get("realized") or 0) for row in book.get("account_books", {}).values()), 2)
    book.setdefault("trades", []).append({
        "time": _now(),
        "account": old.get("account"),
        "instrument": old.get("instrument") or instrument,
        "side": "short" if held < 0 else "long",
        "qty": abs(int(closed)),
        "entry": old.get("average_price"),
        "exit": float(price),
        "pnl": round(gained, 2),
    })
    book["trades"] = book["trades"][-40:]


def _refresh_paper(book: dict, account: str | None, instrument: str | None) -> None:
    books = book.setdefault("account_books", {})
    for row in account_rows(book):
        state = books.setdefault(row["account"], {"size": row["size"], "realized": row["realized"], "peak": row["size"]})
        state["peak"] = max(float(state.get("peak") or row["size"]), row["equity"])
        state["realized"] = row["realized"]
    status = paper_status(book)
    paper = book.setdefault("paper", {"realized": 0.0, "peak": status["peak"]})
    paper["peak"] = status["peak"]
    paper["realized"] = status["realized"]


def _pnl(row: dict):
    avg = row.get("average_price")
    last = row.get("last_price")
    contracts = row.get("contracts") or 0
    if avg is None or last is None or not contracts:
        return None
    try:
        value = POINT_VALUE[root_of(row["instrument"])]
    except (ValueError, KeyError):
        return None
    return round((float(last) - float(avg)) * float(contracts) * value, 2)


def _close_or_add(held: float, side: str, qty: int) -> int:
    """Add to a flat or same-side position. An opposite order stops at flat."""
    held_n = int(held or 0)
    size = abs(int(qty))
    delta = size if side == "BUY" else -size
    if held_n == 0 or (held_n > 0) == (delta > 0):
        return held_n + delta
    if held_n > 0:
        return max(0, held_n - size)
    return min(0, held_n + size)


def _flatten(signal: dict, side: str, held: float) -> bool:
    if signal.get("flatten_first") is True:
        return True
    if signal.get("flatten_first") is False:
        return False
    if not held:
        return False
    return (held > 0 and side == "SELL") or (held < 0 and side == "BUY")


def _key(account: str, instrument: str) -> str:
    return f"{account}|{instrument}"


def _fresh() -> dict:
    return {"positions": {}, "orders": [], "chat": [], "strategy": None, "intervals": [], "notices": [], "prop_updates": {}, "headquarters_rules": None, "last_morning": "", "last_afternoon": ""}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

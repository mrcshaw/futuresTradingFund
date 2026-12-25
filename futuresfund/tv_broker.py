"""TradingView's broker emulator for one futures contract.

With process_orders_on_close, a market order sent while the script runs on a
bar fills at that bar's close. Without it, the order fills at the next bar's
open. Either way the fill is one slippage tick against the order. An exit
order fills inside a bar along TradingView's path: open, the extreme nearer
the open, the other extreme, close. A stop or limit set while the trade is
open is moved to the next tick away from the fill, so the offset is never
shortened. A stop fills one slippage tick beyond its price, and a limit fills
at its price. A gap through either level fills at the open.

A stop or limit entry waits from the bar after it is placed and fills on the
first point of that path to reach it: at its price, or at the open when the
open is already past it. A stop entry takes a slippage tick in its direction,
a limit entry none. On the fill bar only the rest of the path can reach the
new trade's exits, so a stop entry can take its target on the move that filled
it and is stopped only by a later move back or by the close, and a limit entry
the mirror. An entry filled at the open keeps the whole bar. These are the
PineTS desk patches "entry past the open" and "exit on the entry bar".
On a bar where a trade is open and an opposite entry is waiting, the waiting
orders are filled before the open trade's exits are walked, as PineTS does,
where TradingView would take whichever level the path reaches first.
"""

from __future__ import annotations

import copy
import math
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TICK = 0.25
ET = ZoneInfo("America/New_York")
_CLOSE_MINUTE = 16 * 60 + 45
_REOPEN_MINUTE = 18 * 60


def round_tick(price: float, tick: float = TICK) -> float:
    """The nearest tick, ties up, like math.round_to_mintick.

    The product is snapped to ten decimals: on a tick that is not a power of two
    (0.1, 0.01, 0.005, 0.001, 0.0005, 0.025) it lands an ulp off a third of the
    time, and a stop stored as 1500.1000000000001 misses a bar whose high is 1500.1.
    """
    return round(math.floor(price / tick + 0.5 + 1e-9) * tick, 10)


def round_toward(price: float, up: bool, tick: float = TICK) -> float:
    """The tick on one side of a price: up to the next tick, or down to the one before. An on-tick price stays.

    A stop or limit entry is rounded in the order's direction, never across its level, as PineTS
    fills them: a buy stop and a sell limit up, a sell stop and a buy limit down.
    """
    if tick <= 0:
        return price
    steps = price / tick
    steps = math.ceil(steps - 1e-9) if up else math.floor(steps + 1e-9)
    return round(steps * tick, 10)


def round_away(entry: float, price: float, tick: float = TICK) -> float:
    """The next tick further from the fill.

    TradingView does not shorten a stop or a target onto the nearer tick.
    An offset that is already on a tick stays there.
    """
    if tick <= 0:
        return price
    offset = price - entry
    if abs(offset) <= 1e-9:
        return round_tick(price, tick)
    steps = abs(offset) / tick
    whole = math.floor(steps + 1e-8)
    if steps - whole < 1e-8:
        ticks = whole
    else:
        ticks = whole + 1
    return entry + math.copysign(ticks * tick, offset)


def bar_path(bar) -> list[float]:
    """TradingView's path inside a bar: open, the extreme nearer the open, the other extreme, close.

    An open exactly halfway goes to the low first, as TradingView does (pinets_run.mjs, "exit path on a tie").
    """
    if abs(bar.h - bar.o) < abs(bar.o - bar.l):
        return [bar.o, bar.h, bar.l, bar.c]
    return [bar.o, bar.l, bar.h, bar.c]


def session_reopened(when: datetime) -> bool:
    """The first bars of the 18:00 ET reopen. The script gets this bar before a forced flat."""
    minute = when.hour * 60 + when.minute
    return minute >= _REOPEN_MINUTE and not past_session_close(when)


def past_session_close(when: datetime) -> bool:
    """From 16:45 ET until the 18:00 open, and from Friday 16:45 until Sunday 18:00."""
    minute = when.hour * 60 + when.minute
    day = when.weekday()
    if day == 5 or (day == 6 and minute < _REOPEN_MINUTE) or (day == 4 and minute >= _CLOSE_MINUTE):
        return True
    return _CLOSE_MINUTE <= minute < _REOPEN_MINUTE


def session_deadline(when: datetime) -> datetime:
    """The 16:45 ET by which a position that is open at this moment has to be flat."""
    minute = when.hour * 60 + when.minute
    day = when.weekday()
    if day == 6 and minute >= _REOPEN_MINUTE:
        shift = 1
    elif day <= 3 and minute >= _REOPEN_MINUTE:
        shift = 1
    elif day == 5:
        shift = -1
    elif day == 6:
        shift = -2
    else:
        shift = 0
    return (when + timedelta(days=shift)).replace(hour=16, minute=45, second=0, microsecond=0)


def touch(stop: float | None, limit: float | None, side: int, price: float, at_open: bool, slip: float) -> tuple[float, str] | None:
    """The exit fill when this point on the path reaches the stop or the limit, and which one it was."""
    if stop is not None and (price <= stop if side > 0 else price >= stop):
        return (price if at_open else stop) - slip * side, "stop"
    if limit is not None and (price >= limit if side > 0 else price <= limit):
        return (price if at_open else limit), "limit"
    return None


def sharpe_ratio(pnls: list[float], days: float | None = None) -> float | None:
    """Average trade divided by the variation between trades.

    When the test covers a known number of trading days, the figure is scaled to a year of 252 sessions.
    """
    if len(pnls) < 2:
        return None
    mean = sum(pnls) / len(pnls)
    variance = sum((pnl - mean) ** 2 for pnl in pnls) / (len(pnls) - 1)
    if variance <= 0:
        return None
    ratio = mean / math.sqrt(variance)
    if days and days > 0:
        ratio *= math.sqrt(len(pnls) / (float(days) / 252.0))
    return round(ratio, 3)


def mark_price_jumps(trades: list[dict], bars, point: float, tick: float, where: dict | None = None) -> None:
    """Record on each losing trade how much of its loss came from price jumping past the exit.

    A stop can only fill at the next price that trades. When a bar opens past the last close
    against the trade and the exit fills at that open, the jump is in dollars under "jump".
    where is each bar's New York minute to its index, when the caller already has it.
    """
    if where is None:
        where = {bar.when.strftime("%Y-%m-%d %H:%M"): index for index, bar in enumerate(bars)}
    for trade in trades:
        index = where.get(str(trade.get("exit_time") or ""))
        if not index or trade.get("pnl") is None or float(trade["pnl"]) >= 0 or trade.get("exit_price") is None:
            continue
        bar, before = bars[index], bars[index - 1]
        jump = before.c - bar.o if trade.get("side") == "long" else bar.o - before.c
        if jump > 0 and abs(float(trade["exit_price"]) - bar.o) <= 2 * tick:
            trade["jump"] = round(jump * point * abs(float(trade.get("size") or 1)), 2)


def deepest_dips(dips: dict[float, float]) -> list[list[float]]:
    """[profit high, deepest drawdown from it] pairs, keeping only the ones a drawdown rule could fail on.

    The allowed drawdown never shrinks as the profit high rises, so a dip is left out when a dip at
    the same or a lower high was at least as deep.
    """
    kept: list[list[float]] = []
    deepest = 0.0
    for high in sorted(dips):
        dip = dips[high]
        if dip > deepest + 0.005:
            deepest = dip
            kept.append([round(high, 2), round(dip, 2)])
    return kept


def tv_metrics(trades: list[dict]) -> dict:
    """The Strategy Tester figures for closed trades.

    The drawdown runs from the highest closed-trade equity to the lowest point
    an open trade reached, so a trade's adverse excursion counts. The profit
    ratio is the average winning trade divided by the average losing trade.
    """
    closed = [trade for trade in trades if trade.get("exit_time") and trade.get("pnl") is not None]
    realized = 0.0
    peak = 0.0
    drawdown = 0.0
    # The deepest dip below each profit high, so the drawdown rule can allow more once more has been made.
    dips: dict[float, float] = {}
    gross_profit = 0.0
    gross_loss = 0.0
    wins = 0
    pnls: list[float] = []
    held: list[float] = []
    for trade in closed:
        pnl = float(trade["pnl"])
        pnls.append(pnl)
        held.append(pnl + float(trade.get("jump") or 0.0))
        adverse = trade.get("adverse")
        if adverse is not None:
            dip = peak - (realized + min(float(adverse), 0.0))
            drawdown = max(drawdown, dip)
            dips[peak] = max(dips.get(peak, 0.0), dip)
        realized += pnl
        peak = max(peak, realized)
        drawdown = max(drawdown, peak - realized)
        dips[peak] = max(dips.get(peak, 0.0), peak - realized)
        if pnl > 0:
            wins += 1
            gross_profit += pnl
        elif pnl < 0:
            gross_loss -= pnl
    winners = [pnl for pnl in pnls if pnl > 0]
    losers = [pnl for pnl in pnls if pnl < 0]
    profit_ratio = None
    if winners and losers:
        profit_ratio = round((sum(winners) / len(winners)) / abs(sum(losers) / len(losers)), 3)
    return {
        "net_profit": round(realized, 2),
        "max_drawdown": round(drawdown, 2),
        "dips": deepest_dips(dips),
        "trades": len(closed),
        "wins": wins,
        "win_rate": round(100.0 * wins / len(closed), 2) if closed else None,
        "gross_profit": round(gross_profit, 2),
        "gross_loss": round(gross_loss, 2),
        "profit_factor": round(gross_profit / gross_loss, 3) if gross_loss else None,
        "profit_ratio": profit_ratio,
        "sharpe": sharpe_ratio(pnls),
        "biggest_winner": round(max(pnls), 2) if pnls else None,
        "biggest_loser": round(min(pnls), 2) if pnls else None,
        "held_loser": round(min(held), 2) if held else None,
    }


class Broker:
    def __init__(
        self,
        bars,
        point: float,
        commission: float,
        slip_ticks: float = 1,
        tick: float = TICK,
        qty: int = 1,
        *,
        on_close: bool = True,
        commission_type: str = "cash_per_contract",
    ) -> None:
        self.bars = bars
        self.point = float(point)
        self.commission = float(commission)
        self.commission_type = commission_type
        self.tick = float(tick)
        self.slip = float(slip_ticks) * self.tick
        self.qty = int(qty)
        self.on_close = on_close
        self.position = 0
        self.trades: list[dict] = []
        self._open: dict | None = None
        self._exits: dict[str, dict] = {}
        self._queued: list[tuple] = []
        # Stop and limit entries by id, waiting for their price. Each remembers the bar it was placed on,
        # because TradingView first considers an order on the bar after the one that sent it.
        self._waiting: dict[str, dict] = {}
        self._bar = -1
        self._carry: dict | None = None
        self._carry_bar: int | None = None
        self._risk: dict | None = None
        self._risk_peak = 0.0
        self._cap = 0.0
        # Live trading only (run_pine_live with inner): the 1-minute candles inside a bar, by the bar's epoch,
        # and on each trade a stop or limit entry opened inside a bar "inside", which such trade of the bar it is
        # (1 is the first), with the minutes it filled in.
        self.inner: dict[int, list] = {}
        self.live = False

    # Orders the script sends while it runs on a bar.

    def entry(
        self,
        entry_id: str,
        side: int,
        qty: int | None = None,
        *,
        stop: float | None = None,
        limit: float | None = None,
        comment: str | None = None,
    ) -> None:
        """A market entry for the next fill, or a stop or limit entry that waits for its price.

        A priced entry is first considered on the bar after this one and replaces a waiting
        order with the same id, as TradingView modifies the pending order. A market entry
        with that id drops the waiting one. The comment is the trade list's entry signal.
        """
        size = int(qty or self.qty)
        if stop is None and limit is None:
            self._waiting.pop(entry_id, None)
            self._queued.append(("entry", entry_id, side, size, comment))
            return
        if stop is not None and limit is not None:
            raise ValueError("A stop-limit entry is not supported.")
        self._queued = [order for order in self._queued if not (order[0] == "entry" and order[1] == entry_id)]
        sign = 1 if side > 0 else -1
        # An off-tick level is rounded in the order's direction, so the fill is never across it:
        # a buy stop and a sell limit up, a sell stop and a buy limit down.
        self._waiting[entry_id] = {
            "id": entry_id,
            "side": sign,
            "qty": size,
            "stop": round_toward(float(stop), sign > 0, self.tick) if stop is not None else None,
            "limit": round_toward(float(limit), sign < 0, self.tick) if limit is not None else None,
            "placed": self._bar,
            "comment": comment,
        }

    def exit(
        self,
        exit_id: str,
        from_entry: str,
        stop: float | None = None,
        limit: float | None = None,
        profit: float | None = None,
        loss: float | None = None,
        label: str | None = None,
        label_loss: str | None = None,
        label_profit: str | None = None,
    ) -> None:
        """Place or replace the exit for that entry. It waits until the entry fills. The labels are the trade list's signals.

        A new stop or limit replaces the old one, including a stop that moves farther away.
        na clears that price. A call with no stop and no limit removes the order, so a flat
        bar does not leave the previous trade's exit armed for the next entry. label_loss
        names a stop fill and label_profit a target fill (comment_loss and comment_profit);
        either falls back to the label, then to the exit id.
        """
        key = from_entry or "*"
        # The prices are moved away from the fill only for the open trade's own exit; an exit
        # waiting for another entry is rounded to the tick.
        entry = self.entry_price if not from_entry or from_entry == self._open_id() else None
        new_stop = self._round_exit(entry, stop)
        new_limit = self._round_exit(entry, limit)
        if new_stop is None and new_limit is None and profit is None and loss is None:
            self._exits.pop(key, None)
            return
        self._exits[key] = {
            "id": exit_id,
            "label": label or exit_id,
            "label_loss": label_loss or label or exit_id,
            "label_profit": label_profit or label or exit_id,
            "stop": new_stop,
            "limit": new_limit,
            "profit": profit,
            "loss": loss,
        }

    def close(self, entry_id: str, comment: str) -> None:
        """Close an entry that is already open. A close beside a new entry does not flatten that entry."""
        if self.position != 0 and self._open and self._open_id() == str(entry_id):
            self._queued.append(("close_id", entry_id, comment))

    def close_all(self, comment: str) -> None:
        """Close the open position. It does nothing while the strategy is flat."""
        if self.position != 0:
            self._queued.append(("close", comment))

    def cancel(self, order_id: str) -> None:
        """Drop the order with that id: a waiting or queued entry, an exit, and the exit bound to that entry."""
        self._exits = {key: order for key, order in self._exits.items() if order["id"] != order_id and key != order_id}
        self._queued = [order for order in self._queued if not (order[0] == "entry" and order[1] == order_id)]
        self._waiting.pop(order_id, None)

    def cancel_all(self) -> None:
        self._exits = {}
        self._waiting = {}
        self._queued = [order for order in self._queued if order[0] != "entry"]

    def arm_risk(self, settings: dict) -> None:
        """Cap every open trade with the dollar stop, the dollar target, and the optional trail."""
        self._risk = {
            "stop_dollars": float(settings.get("stop_dollars") or 0),
            "tp_dollars": float(settings.get("tp_dollars") or 0),
            "use_trail": bool(settings.get("use_trail")),
            "trail_pct": float(settings.get("trail_pct") or 0),
            "trail_step_amt": float(settings.get("trail_step_amt") or 0),
            "trail_step_pct": float(settings.get("trail_step_pct") or 0),
            "trail_min_dollars": float(settings.get("trail_min_dollars") or 0),
        }
        self._risk_peak = 0.0

    def cap_loss(self, dollars: float | None) -> None:
        """Close a trade once it is this many dollars a contract against its entry.

        Unlike arm_risk, the script's own orders are left exactly as it sent them: a trade that
        never reaches the cap fills as it does without one.
        """
        self._cap = max(0.0, float(dollars or 0))

    def cap_stop(self, entry: float | None, side: int, stop: float | None) -> float | None:
        """The tighter of a stop and the loss cap, for a trade filled at entry."""
        if not self._cap or entry is None or side == 0 or self.point <= 0:
            return stop
        level = self._cap_level(float(entry), side)
        if stop is None or (stop - level) * side < 0:
            return level
        return stop

    def _cap_level(self, entry: float, side: int) -> float:
        """The cap's price, on the tick nearer the entry so it is never wider than its dollars."""
        raw = entry - (self._cap / self.point) * side
        tick = self.tick if self.tick > 0 else TICK
        steps = raw / tick
        steps = math.ceil(steps - 1e-9) if side > 0 else math.floor(steps + 1e-9)
        return round(steps * tick, 10)

    def _cap_fill(self, side: int, price: float, at_open: bool) -> tuple[float, str] | None:
        if not self._cap or self._open is None or self._open.get("entry_price") is None or self.point <= 0:
            return None
        level = self._cap_level(float(self._open["entry_price"]), side)
        hit = touch(level, None, side, price, at_open, self.slip)
        return (hit[0], "Risk") if hit is not None else None

    @property
    def entry_id(self) -> str:
        """The open trade's entry order id (strategy.position_entry_name), not its comment."""
        return self._open_id()

    def _open_id(self) -> str:
        if not self._open:
            return ""
        return str(self._open.get("entry_id", self._open.get("entry_signal", "")))

    def _exit_for_open(self) -> dict | None:
        """The exit order bound to the open trade's entry id, else the one placed for any entry."""
        if self._open is None:
            return None
        return self._exits.get(self._open_id()) or self._exits.get("*")

    @property
    def entry_price(self) -> float | None:
        """strategy.position_avg_price while a trade is open."""
        return self._open["entry_price"] if self._open else None

    @property
    def open_trade(self) -> dict | None:
        return self._open

    def pending(self) -> dict:
        """What the broker holds after the last bar.

        "exit" is the open trade's stop and target, "queued" the market orders for the next fill,
        and "waiting" the stop and limit entries still waiting for their price. The exit's "label"
        is the order's own label; "label_loss" and "label_profit" are the trade list's signals for
        a stop fill and a target fill, so a live caller can name the side that filled.
        """
        levels = None
        if self._open is not None:
            side = 1 if self.position > 0 else -1
            order = self._exit_for_open()
            if order:
                stop, limit = self._levels(order, side)
                label = order.get("label") or order["id"]
                levels = {
                    "stop": stop, "limit": limit, "label": label,
                    "label_loss": order.get("label_loss") or label, "label_profit": order.get("label_profit") or label,
                }
            if self._cap:
                held = levels or {"stop": None, "limit": None, "label": "Risk", "label_loss": "Risk", "label_profit": "Risk"}
                capped = self.cap_stop(self._open["entry_price"], side, held["stop"])
                if capped != held["stop"]:
                    held = {**held, "stop": capped, "label": "Risk", "label_loss": "Risk"}
                levels = held
        queued = []
        for order in self._queued:
            if order[0] == "entry":
                queued.append({"kind": "entry", "id": order[1], "side": order[2], "qty": order[3], "exit": self._exits.get(order[1]) or self._exits.get("*")})
            elif order[0] == "close":
                queued.append({"kind": "close", "id": None, "comment": order[1]})
            else:
                queued.append({"kind": "close", "id": order[1], "comment": order[2]})
        waiting = []
        for order in self._waiting.values():
            waiting.append({
                "kind": "entry", "id": order["id"], "side": order["side"], "qty": order["qty"],
                "stop": order["stop"], "limit": order["limit"], "comment": order.get("comment"),
                "exit": self._exits.get(order["id"]) or self._exits.get("*"),
            })
        return {"exit": levels, "queued": queued, "waiting": waiting}

    def exit_levels(self, order: dict, side: int, entry: float | None) -> tuple[float | None, float | None]:
        """The stop and limit prices of an exit order for a trade filled at entry."""
        stop = order.get("stop")
        limit = order.get("limit")
        if stop is None and order.get("loss") is not None and entry is not None:
            stop = round_tick(entry - float(order["loss"]) * self.tick * side, self.tick)
        if limit is None and order.get("profit") is not None and entry is not None:
            limit = round_tick(entry + float(order["profit"]) * self.tick * side, self.tick)
        if entry is not None:
            stop, limit = self.protect(entry, side, stop, limit)
        return stop, limit

    def protect(self, entry: float, side: int, stop: float | None, limit: float | None) -> tuple[float | None, float | None]:
        """The tighter of the script's exit and the dollar stop. A wider ATR stop does not replace it."""
        risk = self._risk
        if not risk or entry is None or side == 0:
            return stop, limit
        point = self.point or 1.0
        if point <= 0 or risk["stop_dollars"] <= 0:
            return stop, limit
        capped_stop = entry - (risk["stop_dollars"] / point) * side
        if stop is None or (stop - capped_stop) * side < 0:
            stop = capped_stop
        if risk["tp_dollars"] > 0:
            capped_limit = entry + (risk["tp_dollars"] / point) * side
            if limit is None or (limit - capped_limit) * side > 0:
                limit = capped_limit
        return stop, limit

    def fee(self, price: float, qty: int) -> float:
        return self._fee(price, qty)

    def _round_exit(self, entry: float | None, price: float | None) -> float | None:
        if price is None:
            return None
        if entry is None:
            return round_tick(price, self.tick)
        return round_away(entry, price, self.tick)

    # The bar cycle.

    def inside(self, bar, minutes: list) -> "Broker":
        """A copy of this broker after the part of the next bar that has traded so far. This one is left as it was.

        bar is the forming bar and minutes its finished 1-minute candles, oldest first. A stop or limit entry, a
        stop, or a target those minutes reached is filled in the copy as the finished bar will fill it, so a live
        caller can act inside the bar and agree with the engine when the bar closes.
        """
        twin = copy.copy(self)
        twin.bars = [*self.bars, bar]
        twin.inner = {**self.inner, int(bar.epoch): minutes}
        twin.trades = list(self.trades)
        twin._open = dict(self._open) if self._open else None
        twin._exits = {key: dict(order) for key, order in self._exits.items()}
        twin._waiting = {key: dict(order) for key, order in self._waiting.items()}
        twin._queued = list(self._queued)
        twin.start_bar(len(twin.bars) - 1)
        return twin

    def start_bar(self, i: int) -> None:
        """Before the script runs on bar i: orders from the last bar fill at the open, then exits fill inside the bar.

        Market orders fill at the open first, then the waiting stop and limit entries are checked
        along the bar's path, then the open trade's exits are walked: the whole path for a trade
        that was already open, the rest of the path for one a waiting entry just filled.
        The script closes the session when it calls strategy.close_all. The broker does not
        flatten at 16:45 on its own, because TradingView only fills the order the script sent.
        """
        self._bar = i
        if not self.on_close and self._queued:
            self._fill_market(i, self.bars[i].o)
        if self._waiting:
            self._fill_waiting(i)
        if self.position == 0 or self._open is None or i < self._open["checks_from"]:
            if self.position == 0:
                self._risk_peak = 0.0
            return
        self._apply_risk()
        self._walk_stop(i)

    def end_bar(self, i: int) -> None:
        """With process_orders_on_close, the market orders fill at the close of bar i."""
        if self.on_close and self._queued:
            self._fill_market(i, self.bars[i].c)
        # The script may have just replaced the stop with a wider ATR stop.
        # Put the dollar stop back and test this bar against it before the next bar.
        self._apply_risk()
        if self._risk and self.position != 0 and self._open is not None and i >= self._open["checks_from"]:
            self._walk_stop(i)
        carry = self._carry
        carry_bar = self._carry_bar
        self._carry = None
        self._carry_bar = None
        if carry is not None and carry_bar is not None and self._open is carry and self.position != 0:
            side = 1 if self.position > 0 else -1
            self._close(carry_bar, self.bars[carry_bar].c - self.slip * side, "Session")

    # Inside the emulator.

    def _fill_market(self, i: int, price: float) -> None:
        queued, self._queued = self._queued, []
        for order in queued:
            kind = order[0]
            if kind == "close":
                if self.position != 0:
                    side = 1 if self.position > 0 else -1
                    self._close(i, price - self.slip * side, order[1])
            elif kind == "close_id":
                if self.position != 0 and self._open and self._open_id() == str(order[1]):
                    side = 1 if self.position > 0 else -1
                    # strategy.close names the entry it closes, so that id is the exit order's id.
                    self._close(i, price - self.slip * side, order[2], str(order[1]))
            elif kind == "entry":
                entry_id, side, qty = order[1], order[2], order[3]
                comment = order[4] if len(order) > 4 else None
                if self._entry_is_shut(i):
                    continue
                if self.position * side > 0:
                    continue
                if self.position != 0:
                    self._close(i, price + self.slip * side, comment or entry_id, entry_id)
                self._open_trade(i, side, price + self.slip * side, entry_id, qty, comment=comment)

    def _fill_waiting(self, i: int) -> None:
        """Fill the first waiting stop or limit entry the bar's path reaches. The others wait for the next bar.

        An order placed on this bar is not looked at: TradingView first considers it on the next
        bar. An order the open is already past fills at the open. Two orders reached on the same
        move fill the one nearer the point the move started from. A fill reverses an opposite
        position at its price; a same-side order is dropped, as pyramiding is off, and so is one
        reached at or after the 16:45 session close, judged on the bar's start.
        """
        bar = self.bars[i]
        live = [order for order in self._waiting.values() if order["placed"] < i]
        if not live:
            return
        path = self._path(bar)
        for k, price in enumerate(path):
            reached = []
            for order in live:
                fill = self._reach(order, price, k % 4 == 0)
                if fill is not None:
                    reached.append((abs(fill - path[k - 1]) if k else 0.0, len(reached), order, fill))
            for _, _, order, fill in sorted(reached):
                self._waiting.pop(order["id"], None)
                side = order["side"]
                if self._entry_is_shut(i, at_close=False) or self.position * side > 0:
                    continue
                if self.position != 0:
                    if self.live:
                        self._stamp_minute("exit_minute", bar, k)
                    self._close(i, fill, order["comment"] or order["id"], order["id"])
                self._open_trade(i, side, fill, order["id"], order["qty"], comment=order["comment"], checks_from=i, path_from=k)
                if self.live:
                    self._open["inside"] = 1 + sum(1 for trade in self.trades[-9:] if trade.get("inside") and trade["entry_ms"] == self._open["entry_ms"])
                    self._stamp_minute("entry_minute", bar, k)
                return

    def _reach(self, order: dict, price: float, at_open: bool) -> float | None:
        """The entry fill when this point on the path reaches the order's stop or limit.

        A stop fills at its price plus a slippage tick in the entry's direction, a limit at its
        price with none; at the open, a level the open is already past fills at the open.
        """
        side = order["side"]
        stop = order.get("stop")
        if stop is not None:
            if price >= stop if side > 0 else price <= stop:
                return (price if at_open else stop) + self.slip * side
            return None
        limit = order.get("limit")
        if limit is not None and (price <= limit if side > 0 else price >= limit):
            return price if at_open else limit
        return None

    def _flatten_session(self, i: int) -> None:
        """Close a trade that has reached 16:45 ET. A later bar does not get to exit it."""
        if self.position == 0 or self._open is None or i < 1:
            return
        current = self._when(self.bars[i])
        previous = self._when(self.bars[i - 1])
        if current is None or previous is None:
            return
        deadline = session_deadline(previous)
        if current < deadline:
            return
        side = 1 if self.position > 0 else -1
        on_the_close = past_session_close(current) and current - deadline <= timedelta(hours=2)
        if on_the_close:
            self._close(i, self.bars[i].o - self.slip * side, "Session")
        elif session_reopened(current):
            # The script gets the reopen bar, so its own close can fill there.
            # A script that leaves the trade open is flattened at the last bar
            # before 16:45, which is the price that was still trading.
            self._carry = self._open
            self._carry_bar = i - 1
        else:
            self._close(i - 1, self.bars[i - 1].c - self.slip * side, "Session")

    def _entry_is_shut(self, i: int, at_close: bool | None = None) -> bool:
        """A fill at or after 16:45 ET is the session close, so it cannot open a trade.

        A market fill is at the bar's close with process_orders_on_close; at_close says so for a
        fill that is not a market fill, such as a stop entry reached inside the bar (False).
        """
        when = self._when(self.bars[i])
        if when is None:
            return False
        if self.on_close if at_close is None else at_close:
            when = when + timedelta(seconds=self._width(i))
        return past_session_close(when)

    def _width(self, i: int) -> int:
        if i + 1 < len(self.bars):
            return max(60, int(self.bars[i + 1].epoch) - int(self.bars[i].epoch))
        if i > 0:
            return max(60, int(self.bars[i].epoch) - int(self.bars[i - 1].epoch))
        return 60

    def _when(self, bar):
        when = getattr(bar, "when", None)
        if when is not None:
            return when
        epoch = getattr(bar, "epoch", None)
        if epoch is None:
            return None
        return datetime.fromtimestamp(int(epoch), timezone.utc).astimezone(ET)

    def _path(self, bar) -> list[float]:
        """The prices the bar went through: its 1-minute candles in order when they are known, else its own four points.

        Every candle gives four points, so a point whose place divides by four is an open.
        """
        minutes = self.inner.get(int(bar.epoch)) if self.inner else None
        if not minutes:
            return bar_path(bar)
        return [price for candle in minutes for price in bar_path(candle)]

    def _stamp_minute(self, name: str, bar, k: int) -> None:
        """Write on the open trade the minute, in epoch seconds, that holds point k of the bar's path."""
        minutes = self.inner.get(int(bar.epoch))
        if minutes and self._open is not None:
            self._open[name] = int(minutes[min(k // 4, len(minutes) - 1)].epoch)

    def _apply_risk(self) -> None:
        """Tighten the open trade to the dollar stop and target. A tighter exit already on the trade stays."""
        risk = self._risk
        if not risk or self.position == 0 or self._open is None:
            return
        entry = self._open.get("entry_price")
        point = self.point or 1.0
        if entry is None or point <= 0 or risk["stop_dollars"] <= 0:
            return
        side = 1 if self.position > 0 else -1
        stop = entry - (risk["stop_dollars"] / point) * side
        limit = entry + (risk["tp_dollars"] / point) * side if risk["tp_dollars"] > 0 else None
        key = self._open_id()
        order = self._exit_for_open()
        if order:
            existing_stop, existing_limit = self.exit_levels(order, side, entry)
            if existing_stop is not None and (existing_stop - stop) * side > 0:
                stop = existing_stop
            if existing_limit is not None and (limit is None or (limit - existing_limit) * side > 0):
                limit = existing_limit
        if risk["use_trail"] and self._risk_peak * point >= risk["trail_min_dollars"]:
            step_amt = risk["trail_step_amt"]
            steps = math.floor(self._risk_peak * point / step_amt) if step_amt else 0
            keep = min(risk["trail_pct"] + steps * risk["trail_step_pct"], 95.0) / 100.0
            candidate = entry + self._risk_peak * keep * side
            if (candidate - stop) * side > 0:
                stop = candidate
        label = (order or {}).get("label") or "Risk"
        exit_id = (order or {}).get("id") or "Risk"
        self.exit(exit_id, key, stop=stop, limit=limit, label=label,
                  label_loss=(order or {}).get("label_loss"), label_profit=(order or {}).get("label_profit"))

    def _remember_peak(self, bar, side: int) -> None:
        if not self._risk or self._open is None:
            return
        entry = self._open.get("entry_price")
        if entry is None:
            return
        favorable = (bar.h - entry) if side > 0 else (entry - bar.l)
        if favorable > self._risk_peak:
            self._risk_peak = favorable

    def _levels(self, order: dict, side: int) -> tuple[float | None, float | None]:
        return self.exit_levels(order, side, self._open["entry_price"] if self._open else None)

    def _walk_stop(self, i: int) -> None:
        """See whether this bar already traded through the stop. An ATR stop is capped first.

        A trade a waiting entry filled on this bar is walked from the point that ended the move
        that filled it: the open and an extreme that came before the entry never touch it.
        """
        order = self._exit_for_open()
        bar = self.bars[i]
        side = 1 if self.position > 0 else -1
        start = int(self._open.get("path_from") or 0) if self._open.get("index") == i else 0
        for k, price in enumerate(self._path(bar)):
            if k < start:
                continue
            at_open = k % 4 == 0
            fill = self._trigger(order, side, price, at_open) if order else None
            exit_id = order["id"] if fill is not None else None
            if self._cap:
                capped = self._cap_fill(side, price, at_open)
                # One point on the path can pass both: price reached the one nearer the entry first.
                if capped is not None and (fill is None or (capped[0] - fill[0]) * side > 0):
                    fill = capped
                    exit_id = "Risk"
            if fill is not None:
                level, signal = fill
                if self.live:
                    self._stamp_minute("exit_minute", bar, k)
                self._close(i, level, signal, exit_id)
                return
            self._excursion(price)
        self._remember_peak(bar, side)

    def _loss_floor(self, side: int) -> float | None:
        """The price at which a long or short has lost the armed dollar stop. A gap cannot go past it."""
        risk = self._risk
        trade = self._open
        if not risk or trade is None or self.point <= 0 or risk["stop_dollars"] <= 0:
            return None
        entry = trade.get("entry_price")
        if entry is None:
            return None
        entry = float(entry)
        qty = abs(int(trade.get("size") or self.qty or 1))
        room = risk["stop_dollars"] - (self._fee(entry, qty) * 2)
        if room <= 0:
            room = risk["stop_dollars"]
        return entry - (room / self.point) * side

    def _trigger(self, order: dict, side: int, price: float, at_open: bool) -> tuple[float, str] | None:
        """The fill if this point on the path reaches the stop or the limit, with the label of the side that filled."""
        stop, limit = self._levels(order, side)
        fill = touch(stop, limit, side, price, at_open, self.slip)
        if fill is None:
            return None
        level, kind = fill
        if kind == "stop":
            floor = self._loss_floor(side)
            if floor is not None and (level - floor) * side < 0:
                level = floor
        label = order.get("label_loss") if kind == "stop" else order.get("label_profit")
        return level, label or order.get("label") or order["id"]

    def _fee(self, price: float, qty: int) -> float:
        if self.commission_type == "percent":
            return abs(price) * self.point * qty * self.commission / 100.0
        if self.commission_type == "cash_per_order":
            return self.commission
        return self.commission * qty

    def _open_trade(
        self,
        i: int,
        side: int,
        price: float,
        entry_id: str,
        qty: int,
        comment: str | None = None,
        checks_from: int | None = None,
        path_from: int = 0,
    ) -> None:
        """Open the trade. checks_from is the first bar whose path tests its exits, path_from the first point on it.

        A market fill at the close is tested from the next bar and one at the open from this bar's
        start; a stop or limit entry filled inside the bar is tested from the point that filled it.
        entry_signal is what TradingView's trade list shows: the comment when the order has one,
        else the id. entry_id is always the order id.
        """
        bar = self.bars[i]
        self.position = side * qty
        self._open = {
            "index": i,
            "checks_from": checks_from if checks_from is not None else (i + 1 if self.on_close else i),
            "path_from": int(path_from or 0),
            "side": "long" if side > 0 else "short",
            "size": side * qty,
            "entry_time": bar.when.strftime("%Y-%m-%d %H:%M"),
            "entry_ms": bar.epoch * 1000,
            "entry_price": round(price, 2),
            "entry_id": entry_id,
            "entry_signal": comment or entry_id,
            "entry_fee": self._fee(price, qty),
            "best": price,
            "worst": price,
        }

    def _close(self, i: int, price: float, signal: str, exit_id: str | None = None) -> None:
        """Close the open trade at price. signal is the trade list's exit signal, exit_id the order's id when it has one."""
        trade = self._open
        if trade is None:
            self.position = 0
            return
        self._excursion(price)
        side = 1 if trade["size"] > 0 else -1
        qty = abs(trade["size"])
        points = (price - trade["entry_price"]) * side
        fees = trade["entry_fee"] + self._fee(price, qty)
        trade.update({
            "exit_time": self.bars[i].when.strftime("%Y-%m-%d %H:%M"),
            "exit_ms": self.bars[i].epoch * 1000,
            "exit_price": round(price, 2),
            "exit_signal": signal,
            "exit_id": exit_id or signal,
            "exit_index": i,
            "commission": round(fees, 2),
            "pnl": round(points * self.point * qty - fees, 2),
            "favorable": round((trade["best"] - trade["entry_price"]) * side * self.point * qty - trade["entry_fee"], 2),
            "adverse": round((trade["worst"] - trade["entry_price"]) * side * self.point * qty - trade["entry_fee"], 2),
        })
        self.trades.append(trade)
        self._exits.pop(self._open_id(), None)
        self._exits.pop("*", None)
        self._open = None
        self.position = 0

    def _excursion(self, price: float) -> None:
        trade = self._open
        if trade is None:
            return
        side = 1 if trade["size"] > 0 else -1
        if (price - trade["best"]) * side > 0:
            trade["best"] = price
        if (price - trade["worst"]) * side < 0:
            trade["worst"] = price

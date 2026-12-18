"""Research backtests run through PineTS.

PineTS is the Pine runtime from https://github.com/LuxAlgo/PineTS. The desk
sends the script and the candles to a Node process and reads the closed
trades back. Profit uses the contract point value. Commission and slippage
are what the script's strategy() sets, and nothing when it sets neither,
which is what TradingView's Strategy Tester charts.
"""

from __future__ import annotations

import atexit
import json
import os
import queue
import re
import subprocess
import threading
import time
from collections import OrderedDict, deque
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from futuresfund.contracts import POINT_VALUE, TICK_SIZE

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent.parent
RUNNER = Path(__file__).resolve().parent / "pinets_run.mjs"
# A backtest is stopped only when PineTS stops moving: no heartbeat from its bar loop for this long.
# A long run that keeps working through its bars is not cut, however long it takes.
STALL_SECONDS = 300
# The last guard, far past any real run (the slowest year runs take well under an hour).
RUN_SECONDS = 6 * 3600
# The Node process is started again after this many backtests, so nothing it holds grows without end.
SERVER_RUNS = 50
# It is also started again before a backtest once it holds more memory than this. 22 of them at 1 to 3.7 GB
# each filled the desk's memory on 2026-11-10 and pushed it into swap.
SERVER_MEMORY_MB = 2048
# Candle windows kept in this process for the trade excursions: the stage being searched and one more.
# Node keeps its own three.
_KEEP_CANDLES = 2
_MARK = "@@desk "


class PineTSError(RuntimeError):
    """PineTS could not run the script."""


class PineTSStalled(PineTSError):
    """PineTS stopped moving through the bars. run_pinets tries the run once more on a fresh Node."""


class PineTSScriptError(PineTSError):
    """PineTS ran and the script itself raised, such as an invalid session string. Running it again gives the same error."""


def _timeframe(timeframe: str) -> str:
    text = str(timeframe or "1").strip().lower()
    if text.endswith("m"):
        return text[:-1] or "1"
    if text.endswith("h"):
        return str(int(float(text[:-1] or "1")) * 60)
    if text.endswith("d"):
        return f"{text[:-1] or '1'}D"
    return text


def _clock(millis) -> str:
    try:
        stamp = int(millis) / 1000
    except (TypeError, ValueError):
        return ""
    return datetime.fromtimestamp(stamp, timezone.utc).astimezone(ET).strftime("%Y-%m-%d %H:%M")


_EXIT_ID = re.compile(r"strategy\.exit\s*\(\s*(?:id\s*=\s*)?[\"']([^\"']+)[\"']")
_ON_CLOSE = re.compile(r"\bprocess_orders_on_close\s*=\s*true\b")


def _bar_path(bar: dict) -> list[float]:
    """TradingView's broker emulator inside one bar: the open, the nearer extreme, the other extreme, the close."""
    o, h, l, c = bar["open"], bar["high"], bar["low"], bar["close"]
    if abs(o - h) <= abs(o - l):
        return [o, h, l, c]
    return [o, l, h, c]


def _path_to(bar: dict, price: float) -> list[float]:
    """The prices a bar visits until a stop or limit fills at price."""
    points = _bar_path(bar)
    seen = []
    for here, there in zip(points, points[1:]):
        seen.append(here)
        if min(here, there) <= price <= max(here, there):
            seen.append(price)
            return seen
    return points


def _excursions(raw: dict, candles: list[dict], point: float, on_close: bool, exit_orders: set[str]) -> tuple[float, float] | None:
    """The trade's adverse and favorable excursion in dollars, as the Strategy Tester lists them.

    PineTS's own max_drawdown does not follow TradingView's bar path, so the
    path is walked here. A fill at the bar open counts that whole bar; a fill at
    the close starts on the next bar. A strategy.exit stop or limit counts its
    bar up to the fill. A market exit counts the open it filled at, or the whole
    bar when orders fill on the close. The entry commission is in both numbers.
    """
    try:
        first = int(raw["entry_bar_index"])
        last = int(raw["exit_bar_index"])
        entry = float(raw["entry_price"])
        exit_price = float(raw["exit_price"])
        size = float(raw.get("size") or 0)
    except (KeyError, TypeError, ValueError):
        return None
    if size == 0 or first < 0 or last >= len(candles) or last < first:
        return None
    seen: list[float] = []
    start = first + 1 if on_close else first
    for index in range(start, last):
        seen.extend((candles[index]["high"], candles[index]["low"]))
    if last >= start:
        bar = candles[last]
        if raw.get("exit_id") in exit_orders:
            seen.extend(_path_to(bar, exit_price))
        elif on_close:
            seen.extend(_bar_path(bar))
        elif last > first:
            seen.append(bar["open"])
        else:
            seen.extend(_bar_path(bar))
    seen.append(exit_price)
    side = 1.0 if size > 0 else -1.0
    worst = min(seen) if side > 0 else max(seen)
    best = max(seen) if side > 0 else min(seen)
    qty = abs(size)
    fee = float(raw.get("commission") or 0) / 2.0
    adverse = min(0.0, (worst - entry) * side * point * qty) - fee
    favorable = max(0.0, (best - entry) * side * point * qty) - fee
    return round(adverse, 2), round(favorable, 2)


def _trade(raw: dict, excursion: tuple[float, float] | None = None) -> dict | None:
    if not isinstance(raw, dict) or raw.get("exit_time") is None or raw.get("profit") is None:
        return None
    adverse = raw.get("max_drawdown")
    try:
        adverse = -abs(float(adverse)) if adverse is not None else None
    except (TypeError, ValueError):
        adverse = None
    favorable = None
    if excursion is not None:
        adverse, favorable = excursion
    try:
        size = float(raw.get("size") or 0)
    except (TypeError, ValueError):
        size = 0.0
    return {
        "entry_time": _clock(raw.get("entry_time")),
        "exit_time": _clock(raw.get("exit_time")),
        "side": "long" if size > 0 else "short",
        "entry_price": raw.get("entry_price"),
        "exit_price": raw.get("exit_price"),
        "pnl": round(float(raw["profit"]), 2),
        "size": raw.get("size"),
        "entry_signal": raw.get("entry_comment") or raw.get("entry_id") or "",
        "exit_signal": raw.get("exit_comment") or raw.get("exit_id") or "",
        "adverse": adverse,
        "favorable": favorable,
    }


def _payload(text: str) -> dict | None:
    """The runner's JSON object. Log lines can sit in front of it and must not hide the trades."""
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        pass
    for line in reversed(raw.splitlines()):
        piece = line.strip()
        if not piece.startswith("{"):
            continue
        try:
            value = json.loads(piece)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _candles(bars) -> list[dict]:
    return [
        {
            "open": float(bar.o),
            "high": float(bar.h),
            "low": float(bar.l),
            "close": float(bar.c),
            "volume": float(bar.v or 0),
            "openTime": int(bar.epoch) * 1000,
        }
        for bar in bars or []
    ]


_built: "OrderedDict[str, list[dict]]" = OrderedDict()
_built_lock = threading.Lock()


def _candles_for(bars, key: str | None) -> list[dict]:
    """The candles of these bars. A window with a key is built once and kept for the next attempt on it."""
    if not key:
        return _candles(bars)
    with _built_lock:
        found = _built.get(key)
        if found is not None:
            _built.move_to_end(key)
            return found
    found = _candles(bars)
    with _built_lock:
        _built[key] = found
        while len(_built) > _KEEP_CANDLES:
            _built.popitem(last=False)
    return found


# request.security on a higher timeframe reads bars that start before the backtest window, as on
# TradingView, where the higher timeframe has its own history. A script that calls it gets this many
# days of the chart's bars before the window. PineTS builds the higher-timeframe bars from them and
# the window; the chart itself still runs on the window alone. 60 days warm up a 200-bar average on 240 minutes.
LEAD_DAYS = 60
_SECURITY = re.compile(r"request\s*\.\s*security\s*\(")
_leads: "OrderedDict[str, list[dict]]" = OrderedDict()


def _lead_for(bars, root: str, timeframe: str, key: str | None) -> list[dict]:
    """The chart's candles in the LEAD_DAYS before the first bar of the window, none older than the run's own cut.

    The cut is research_bars.RESEARCH_DAYS before the window's newest bar, the same count the engine's bars were
    cut with. Empty when there are none.
    """
    if not bars:
        return []
    from futuresfund import research_bars

    first = int(bars[0].epoch)
    # RESEARCH_DAYS is read here, when the run asks, so the value a worker is sent with each job (engine_workers)
    # and the owner's knob both apply. The cut is part of the cache key: two windows that start on the same bar
    # but end on different ones have different cuts.
    cut = int(bars[-1].epoch) - int(research_bars.RESEARCH_DAYS) * 86400
    cache = f"{root}|{timeframe}|{first}|{cut}|{key or ''}"
    with _built_lock:
        found = _leads.get(cache)
        if found is not None:
            _leads.move_to_end(cache)
            return found
    from bisect import bisect_left

    from futuresfund.research_bars import research_series

    # The lead is research, so it reads the cut series: the year window's higher timeframe starts cold, because no
    # bar older than the cut may reach a research engine; the proving stages keep their lead inside the year. That
    # series leaves the alert tail out, so its own cut sits RESEARCH_DAYS before the download's last bar, months
    # before the engine's when the download is old (2026-12-18: 76 days); the run's own cut below bounds the lead
    # whatever the series holds.
    try:
        rows = research_series(root, timeframe, include_live=False)
    except Exception:  # noqa: BLE001 - without the lead the higher timeframe starts at the window, as before
        rows = []
    end = bisect_left(rows, first, key=lambda row: int(row["t"]))
    begin = max(
        bisect_left(rows, first - LEAD_DAYS * 86400, key=lambda row: int(row["t"])),
        bisect_left(rows, cut, key=lambda row: int(row["t"])),
    )
    found = [
        {
            "open": float(row["o"]),
            "high": float(row["h"]),
            "low": float(row["l"]),
            "close": float(row["c"]),
            "volume": float(row.get("v") or 0),
            "openTime": int(row["t"]) * 1000,
        }
        for row in rows[begin:end]
    ]
    with _built_lock:
        _leads[cache] = found
        while len(_leads) > _KEEP_CANDLES:
            _leads.popitem(last=False)
    return found


def _server_wanted() -> bool:
    return os.environ.get("FUTURES_PINETS_SERVER", "1").strip().lower() not in {"0", "false", "no", "off"}


class _Server:
    """One Node process that runs backtest after backtest, so Node and PineTS load once.

    It is started on the first backtest and again after it stops, after a backtest stalls (no
    heartbeat from the bar loop for STALL_SECONDS), and after SERVER_RUNS backtests. Its stderr is read all the time, so a script
    that writes many log lines never fills the pipe.
    """

    def __init__(self, node_args: tuple = ()) -> None:
        # Extra arguments for this Node alone, such as a heap cap for one large run (run_pinets_plots).
        self.node_args = tuple(node_args)
        self.proc: subprocess.Popen | None = None
        self.replies: queue.Queue = queue.Queue()
        self.errors: deque = deque(maxlen=40)
        self.runs = 0
        self.seq = 0
        self.held: OrderedDict = OrderedDict()

    def _start(self) -> None:
        self.close()
        self.replies = queue.Queue()
        self.errors = deque(maxlen=40)
        self.held = OrderedDict()
        self.runs = 0
        proc = subprocess.Popen(
            ["node", *self.node_args, str(RUNNER), "--serve"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(ROOT),
        )
        self.proc = proc
        threading.Thread(target=self._read_replies, args=(proc, self.replies), daemon=True, name="pinets-replies").start()
        threading.Thread(target=self._read_errors, args=(proc, self.errors), daemon=True, name="pinets-errors").start()

    @staticmethod
    def _read_replies(proc: subprocess.Popen, replies: queue.Queue) -> None:
        try:
            for line in proc.stdout:
                if not line.startswith(_MARK):
                    continue
                try:
                    replies.put(json.loads(line[len(_MARK):]))
                except json.JSONDecodeError:
                    continue
        except (OSError, ValueError):
            pass
        finally:
            replies.put(None)
            try:
                proc.stdout.close()
            except OSError:
                pass

    @staticmethod
    def _read_errors(proc: subprocess.Popen, errors: deque) -> None:
        try:
            for line in proc.stderr:
                errors.append(line.rstrip("\n"))
        except (OSError, ValueError):
            pass
        finally:
            try:
                proc.stderr.close()
            except OSError:
                pass

    def close(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass

    def memory_mb(self) -> float:
        """The Node process's resident memory in MB. 0 where /proc is not available, as on Windows."""
        proc = self.proc
        if proc is None:
            return 0.0
        try:
            for line in Path(f"/proc/{proc.pid}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
        except (OSError, ValueError, IndexError):
            pass
        return 0.0

    def _detail(self, fallback: str) -> str:
        # A copy first: the thread that reads Node's stderr may still be adding lines.
        lines = list(self.errors)
        text = "\n".join(lines).strip()
        # Node's out-of-memory line comes before a long stack, so the last 500 characters alone would lose it.
        memory = next((line.strip() for line in lines if _OUT_OF_MEMORY.search(line)), "")
        return (f"{memory}\n" if memory else "") + text[-500:] or fallback

    def _ask(self, message: dict) -> dict:
        proc = self.proc
        if proc is None or proc.poll() is not None:
            raise PineTSError(self._detail("PineTS stopped."))
        try:
            proc.stdin.write(json.dumps(message) + "\n")
            proc.stdin.flush()
        except OSError as exc:
            self.close()
            raise PineTSError(self._detail("PineTS stopped.")) from exc
        began = time.monotonic()
        heard = began
        while True:
            now = time.monotonic()
            if now - heard >= STALL_SECONDS:
                self.close()
                raise PineTSStalled(f"PineTS stopped moving: no progress through the bars for {STALL_SECONDS // 60} minutes.")
            if now - began >= RUN_SECONDS:
                self.close()
                raise PineTSStalled(f"PineTS was still running after {RUN_SECONDS // 3600} hours.")
            try:
                reply = self.replies.get(timeout=0.5)
            except queue.Empty:
                continue
            if reply is None:
                # Node exited. What it wrote last on stderr says why.
                self.close()
                time.sleep(0.05)
                raise PineTSError(self._detail("PineTS stopped."))
            if reply.get("id") != message["id"]:
                continue
            if "beat" in reply:
                # The bar loop is still moving through the bars.
                heard = time.monotonic()
                continue
            return reply

    def run(self, request: dict, candles: list[dict], key: str | None, lead: list[dict] | None = None) -> dict:
        if self.proc is None or self.proc.poll() is not None or self.runs >= SERVER_RUNS or self.memory_mb() > SERVER_MEMORY_MB:
            self._start()
        self.seq += 1
        message = {**request, "id": self.seq}
        if key:
            message["key"] = key
        # The lead candles go with the window's candles, and Node keeps them together.
        window = {"candles": candles, **({"lead": lead} if lead else {})}
        if not key or key not in self.held:
            message.update(window)
        reply = self._ask(message)
        if reply.get("need") == "candles":
            self.held.pop(key, None)
            reply = self._ask({**message, **window})
        if key:
            self.held[key] = True
            self.held.move_to_end(key)
            while len(self.held) > 3:
                self.held.popitem(last=False)
        self.runs += 1
        return reply


_server: _Server | None = None
_server_lock = threading.Lock()


def close_server() -> None:
    """Stop the Node process this process started. The next backtest starts another."""
    global _server
    server, _server = _server, None
    if server is not None:
        server.close()


atexit.register(close_server)


def _run_private(request: dict, candles: list[dict], lead: list[dict] | None = None, node_args: tuple = ()) -> dict:
    """One backtest on a Node of its own, with the same heartbeat as the shared one, while another thread has that one."""
    server = _Server(node_args)
    try:
        reply = server.run(request, candles, None, lead)
    except OSError as exc:
        raise PineTSError("Node is not available, so PineTS cannot run.") from exc
    finally:
        server.close()
    if reply.get("error"):
        raise PineTSScriptError(str(reply["error"])[:500])
    return reply


def _run_once(payload: dict) -> dict:
    """The old way, used only when the server is turned off: one Node process for one backtest, with no heartbeat."""
    try:
        completed = subprocess.run(
            ["node", str(RUNNER)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=RUN_SECONDS,
            cwd=str(ROOT),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PineTSStalled(f"PineTS was still running after {RUN_SECONDS // 3600} hours.") from exc
    except OSError as exc:
        raise PineTSError("Node is not available, so PineTS cannot run.") from exc
    result = _payload(completed.stdout or "")
    if result is None:
        # A crash prints its reason last, after any log lines the script wrote.
        detail = (completed.stderr or completed.stdout or "PineTS returned nothing.").strip()
        raise PineTSError(detail[-500:] or "PineTS returned nothing.")
    if result.get("error"):
        raise PineTSScriptError(str(result["error"])[:500])
    if completed.returncode != 0:
        raise PineTSError(((completed.stderr or "").strip()[-500:]) or "PineTS stopped.")
    return result


def _run_served(request: dict, candles: list[dict], key: str | None, lead: list[dict] | None = None) -> dict | None:
    """Run on this process's Node server. None when another thread has it, so that run starts its own Node."""
    global _server
    if not _server_lock.acquire(blocking=False):
        return None
    try:
        if _server is None:
            _server = _Server()
        try:
            reply = _server.run(request, candles, key, lead)
        except OSError as exc:
            _server.close()
            raise PineTSError("Node is not available, so PineTS cannot run.") from exc
    finally:
        _server_lock.release()
    if reply.get("error"):
        raise PineTSScriptError(str(reply["error"])[:500])
    return reply


def run_pinets(source: str, bars, timeframe: str = "2m", root: str = "ES", *, candles_key: str | None = None) -> list[dict]:
    """Closed trades for one script. Each bar needs epoch, o, h, l, c, and v.

    candles_key names this exact window of bars. The candles of a named window are built once
    here and sent to Node once, and later attempts on that window send only the script.
    """
    symbol = str(root or "ES").upper()
    candles = _candles_for(bars, candles_key)
    if not candles:
        return []
    if not RUNNER.is_file():
        raise PineTSError("The PineTS runner is not installed.")
    request = {
        "source": source or "",
        "symbol": symbol,
        "timeframe": _timeframe(timeframe),
        "pointvalue": float(POINT_VALUE.get(symbol, 50)),
        "mintick": float(TICK_SIZE.get(symbol, 0.25)),
    }
    # A script that calls request.security gets the lead candles for its higher timeframes. Node keeps
    # them with the window under their own key, so a window first sent without a lead is sent again.
    lead = _lead_for(bars, symbol, str(timeframe), candles_key) if _SECURITY.search(source or "") else []
    key = f"{candles_key}|lead" if candles_key and lead else candles_key
    result = None
    for attempt in range(2):
        try:
            if not _server_wanted():
                result = _run_once({**request, "candles": candles, **({"lead": lead} if lead else {})})
            else:
                result = _run_served(request, candles, key, lead)
                if result is None:
                    result = _run_private(request, candles, lead)
            break
        except PineTSScriptError:
            raise
        except PineTSError:
            # A stall or a Node that died is run once more on a fresh Node before it counts against the stage.
            if attempt:
                raise
    text = source or ""
    on_close = _ON_CLOSE.search(text) is not None
    exit_orders = set(_EXIT_ID.findall(text))
    trades = []
    for raw in result.get("trades") or []:
        trade = _trade(raw, _excursions(raw, candles, request["pointvalue"], on_close, exit_orders))
        if trade is not None:
            trades.append(trade)
    return trades


# Node's own words when a run needs more memory than its heap cap allows.
_OUT_OF_MEMORY = re.compile(r"heap out of memory|Reached heap limit|Allocation failed", re.IGNORECASE)


class PineTSMemory(PineTSError):
    """The run needed more memory than the cap it was given. Running it again gives the same end."""


def run_pinets_plots(source: str, bars, timeframe: str = "2m", root: str = "ES", plots=(), *, lead=None,
                     memory_mb: int | None = None) -> dict:
    """The closed trades of one script and, for each plot title asked for, that plot's value on every bar.

    The Confluence researcher reads a strategy's entry signal bar by bar this way (owner, 2026-12-14): the
    script plots the signal, and nothing is read back from its trades. Returns {"trades", "plots", "epochs",
    "attempts"}: plots[title] is one value per bar (None where the plot has none), or None for a title the script
    does not plot; epochs are the bars' open times in seconds; attempts is 2 when the first run stalled and it was
    run again. The run has a Node of its own, so it never waits for, or holds, the Node the research engines share.

    lead: the chart's own bars just before the first bar, for a script that calls request.security. A run that
    starts cold in the middle of the chart passes them, so its higher timeframe has the history before the start
    that TradingView's has; without them the desk's downloaded history before the window is used, as run_pinets does.
    memory_mb: a cap on this Node's heap. A run that passes it raises PineTSMemory and is not tried again.
    """
    symbol = str(root or "ES").upper()
    titles = [str(title) for title in plots or ()]
    candles = _candles(bars)
    if not candles:
        return {"trades": [], "plots": {title: [] for title in titles}, "epochs": [], "attempts": 0}
    if not RUNNER.is_file():
        raise PineTSError("The PineTS runner is not installed.")
    request = {
        "source": source or "",
        "symbol": symbol,
        "timeframe": _timeframe(timeframe),
        "pointvalue": float(POINT_VALUE.get(symbol, 50)),
        "mintick": float(TICK_SIZE.get(symbol, 0.25)),
        "plots": titles,
    }
    if not _SECURITY.search(source or ""):
        before = []
    elif lead is not None:
        before = _candles(lead)
    else:
        before = _lead_for(bars, symbol, str(timeframe), None)
    node_args = (f"--max-old-space-size={int(memory_mb)}",) if memory_mb else ()
    reply = None
    attempts = 0
    for attempt in range(2):
        attempts = attempt + 1
        try:
            reply = _run_private(request, candles, before, node_args)
            break
        except PineTSScriptError:
            raise
        except PineTSError as error:
            if memory_mb and _OUT_OF_MEMORY.search(str(error)):
                raise PineTSMemory(f"The run needed more than {int(memory_mb)} MB of memory.") from error
            # A stall or a Node that died is run once more on a fresh Node.
            if attempt:
                raise
    text = source or ""
    on_close = _ON_CLOSE.search(text) is not None
    exit_orders = set(_EXIT_ID.findall(text))
    trades = []
    for raw in reply.get("trades") or []:
        trade = _trade(raw, _excursions(raw, candles, request["pointvalue"], on_close, exit_orders))
        if trade is not None:
            trades.append(trade)
    found = reply.get("plots") if isinstance(reply.get("plots"), dict) else {}
    return {"trades": trades, "plots": {title: found.get(title) for title in titles}, "epochs": [int(bar.epoch) for bar in bars],
            "attempts": attempts}

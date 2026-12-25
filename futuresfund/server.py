"""Futures desk. Meetings and the bar engine set the strategy. Interval alerts place the orders."""

from __future__ import annotations

import asyncio
import importlib
import itertools
import logging
import secrets
import sys
import threading
import time
import traceback
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from futuresfund.alerts import parse_alert
from futuresfund.board import Board
from futuresfund.book import snapshot as book_snapshot
from futuresfund.config import load_env, public_settings, webhook_token
from futuresfund.contracts import crosstrade_name, yahoo_symbol
from futuresfund.discuss import run_discussion
from futuresfund.research import save_bars, sync_lead
from futuresfund.csv_bars import parse_tradingview_csv
from futuresfund.strategy import get_strategy, normalize_timeframe, store_strategy
from futuresfund.session import handle_interval, scheduler, strategy_meeting, trade_candle

load_env()

STATIC = Path(__file__).resolve().parent / "static"
board = Board()
app = FastAPI(title="Futures Trading Desk")
app.mount("/static", StaticFiles(directory=STATIC), name="static")

from futuresfund import errors as _errors  # noqa: E402  the journal needs the board to exist first

board.on_error = _errors.journal_post


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception):
    """A request the server could not serve is an error in the workflow: it goes on the board and into the journal."""
    board.post(
        _errors.SYSTEMS,
        f"Request {request.method} {request.url.path} failed: {type(exc).__name__}: {exc}",
        kind="error",
        channel=_errors.SYSTEMS,
    )
    return JSONResponse(status_code=500, content={"detail": f"{type(exc).__name__}: {exc}"})


@app.get("/api/errors")
def error_journal():
    """The error journal and the last report, for the page and for checks."""
    last = _errors.last_report()
    rows = _errors.entries(last.get("time"))
    return {"last_report": last, "since_last": rows[-100:], "summary": _errors.summary_lines()}

board.post(
    "System",
    "Futures desk is online. Upload a TradingView bar file, with the account size and profit target. "
    "The desk tests several different rules on that file. Each profitable rule stays on the book, and you choose which ones are active. "
    "Ingestion adds each TradingView alert to the chart. Two strategies can run at once, each on the account assigned to it. "
    "The trading analyst confirms the fill with NinjaTrader. "
    "Research continues until three rules pass risk. The vote is 8:00am Monday through Friday and 5:00pm Sunday through Friday.",
    kind="system",
    channel="headquarters",
)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/roster")
def roster():
    from futuresfund.roster import ROSTER
    return {"agents": ROSTER}


@app.get("/api/state")
def state():
    return board.snapshot()


@app.get("/api/lab")
def lab_report():
    from futuresfund.lab import load_report, running
    from futuresfund.learn import chart_progress, research_slate

    report = load_report()
    report["running"] = running()
    report["studying"] = board.research in {"running", "stopping"}
    report["slate"] = research_slate()
    report["progress"] = chart_progress()
    report["trials"] = report.get("trials", [])[-40:]
    from futuresfund.backtrader_engine import engine_status

    report["engines"] = engine_status()
    from futuresfund.acceptance_gaps import gaps_report

    report["gaps"] = gaps_report()
    from futuresfund.acceptance_gaps import published_report

    report["acceptance_report"] = published_report()
    return report


_checks: dict = {"stamp": None, "reports": [], "running": False, "checked_at": None}
_checks_lock = threading.Lock()


def _checks_stamp() -> tuple:
    from futuresfund.tv_checks import exports

    return tuple((path.name, path.stat().st_mtime) for path in exports())


def _run_checks(stamp: tuple) -> None:
    from datetime import datetime

    from futuresfund.tv_checks import check_all

    try:
        reports = check_all()
    except Exception as exc:
        reports = [{"error": f"The TradingView check stopped: {exc}"}]
    with _checks_lock:
        _checks.update({"stamp": stamp, "reports": reports, "running": False, "checked_at": datetime.now().strftime("%H:%M")})
    for report in reports:
        if report.get("error") or report.get("matched") is None:
            continue
        board.post(
            "Systems Administrator",
            f"TradingView check for {report['title']} on the {report['timeframe']} {report['instrument']} chart: "
            f"{report['matched']} of {report['expected']} TradingView trades are identical on the engine.",
            kind="report",
            channel="Systems Administrator",
        )


def start_checks(force: bool = False) -> None:
    """Check the engine against every Strategy Tester export in the project root, in the background."""
    stamp = _checks_stamp()
    with _checks_lock:
        if _checks["running"] or (not force and stamp == _checks["stamp"]):
            return
        _checks["running"] = True
    threading.Thread(target=_run_checks, args=(stamp,), daemon=True, name="tradingview-checks").start()


@app.get("/api/tradingview-checks")
def tradingview_checks():
    start_checks()
    with _checks_lock:
        return {"running": _checks["running"], "checked_at": _checks["checked_at"], "reports": list(_checks["reports"])}


@app.post("/api/rnd/acceptance-report")
def acceptance_report():
    """The Portfolio Manager files the acceptance table and returns it for the R&D page."""
    from futuresfund.acceptance_gaps import backtest_report_text, published_report

    text = backtest_report_text()
    board.post("Portfolio Manager", text, kind="report", channel="Portfolio Manager")
    return published_report()


@app.post("/api/lab/run")
def lab_run():
    from futuresfund.lab import running, start_search
    if running():
        raise HTTPException(status_code=409, detail="The developer is already running the engine.")
    if not start_search(board):
        raise HTTPException(status_code=409, detail="The developer is already running the engine.")
    return {"ok": True}


class ActiveStrategies(BaseModel):
    strategies: list[dict]


@app.post("/api/active-strategies")
def save_strategies(body: ActiveStrategies, request: Request):
    from futuresfund.book import save_active_strategies

    _this_page_only(request)
    try:
        return {"strategies": save_active_strategies(body.strategies)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ActiveCard(BaseModel):
    id: str = ""
    account: str = "paper"
    instrument: str = ""
    timeframe: str = ""
    order_instrument: str = ""
    title: str = ""
    text: str = ""
    locked: bool = False


@app.post("/api/active-strategies/add")
def add_strategy_card(body: ActiveCard | None = None):
    from futuresfund.book import add_active_strategy

    row = {key: value for key, value in (body.model_dump() if body else {}).items() if value not in ("", None)}
    try:
        return {"strategies": add_active_strategy(row)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/active-strategies/{card_id}")
def save_strategy_card(card_id: str, body: ActiveCard, request: Request):
    from futuresfund.book import save_active_strategy

    _keep_the_accounts_strategy(card_id, request)
    try:
        return {"strategies": save_active_strategy({**body.model_dump(), "id": card_id})}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/active-strategies/{card_id}/remove")
def remove_strategy_card(card_id: str, request: Request):
    from futuresfund.book import remove_active_strategy

    _keep_the_accounts_strategy(card_id, request)
    try:
        return {"strategies": remove_active_strategy(card_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _execution(message: str, work):
    from futuresfund.crew import get_crew

    def guarded():
        try:
            return work()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return get_crew(board).application(message, guarded, announce=True)


@app.post("/api/execution/{card_id}/start")
def execution_start(card_id: str, request: Request):
    from futuresfund.live_trading import executing_view, start

    _keep_the_accounts_strategy(card_id, request)

    def work():
        start(board, card_id)
        return {"executing": executing_view()}

    return _execution("Handing an active strategy to a trader", work)


@app.post("/api/execution/{card_id}/stop")
def execution_stop(card_id: str, request: Request):
    from futuresfund.live_trading import executing_view, stop

    _keep_the_accounts_strategy(card_id, request)

    def work():
        result = stop(board, card_id)
        return {"note": result["note"], "executing": executing_view()}

    return _execution("Stopping an executing strategy", work)


class AccountTrader(BaseModel):
    source: str = "alerts"
    paper: bool = True
    account: str = ""
    strategy_id: str = ""
    contract: str = ""
    qty: int | str = 1
    daily_loss: float | str | None = None


class AccountSwitch(BaseModel):
    on: bool
    close: bool = False
    # What the page showed when the owner pressed On.
    turn: int | None = None
    account: str | None = None
    strategy_id: str | None = None
    contract: str | None = None
    qty: int | None = None


_THIS_COMPUTER = {"127.0.0.1", "localhost", "[::1]"}


def _from_outside(request: Request) -> bool:
    """True for a request that came through the public address, which Cloudflare marks, or by any name but this computer's
    own: a web page can point its own name at this computer."""
    return any(request.headers.get(name) for name in ("cf-ray", "cf-connecting-ip", "cdn-loop")) or not _is_here(request.headers.get("host") or "")


def _is_here(address: str) -> bool:
    return address.split("://", 1)[-1].rsplit(":", 1)[0].lower() in _THIS_COMPUTER


def _this_page_only(request: Request) -> None:
    """The account's switch, its settings and its strategy answer only this desk's own page, opened on this computer.

    The public address is refused. So is another web page the owner has open: a browser sends the X-Desk-Page
    header across sites only after asking this server, which never says yes, and the names in Host and Origin
    must be this computer's.
    """
    if _from_outside(request) or not _is_here(request.headers.get("origin") or "127.0.0.1") or request.headers.get("x-desk-page") != "1":
        raise HTTPException(status_code=403, detail="The account and its strategy are changed only on the desk's page, opened on the computer it runs on.")


def _keep_the_accounts_strategy(card_id: str, request: Request) -> None:
    """Whoever can change the script of the strategy that trades the account decides what it buys."""
    from futuresfund import account_trader
    from futuresfund.book import load

    if account_trader.trades(load(), card_id):
        _this_page_only(request)


@app.get("/api/account-trader")
def account_trader_view(request: Request):
    from futuresfund import account_trader

    return account_trader.view(outside=_from_outside(request))


@app.post("/api/account-trader")
def account_trader_save(body: AccountTrader, request: Request):
    from futuresfund import account_trader

    _this_page_only(request)

    def work():
        account_trader.save_settings(body.model_dump())
        return account_trader.view()

    return _execution("Saving the account to trade", work)


@app.post("/api/account-trader/switch")
def account_trader_switch(body: AccountSwitch, request: Request):
    from futuresfund import account_trader

    _this_page_only(request)
    if not body.on:
        # Off and Close never wait in the desk's queue behind an opening library or a research stop.
        account_trader.turn_off(board, close=body.close)
        return account_trader.view()

    def work():
        account_trader.turn_on(board, body.model_dump(exclude={"on", "close"}))
        return account_trader.view()

    return _execution("Turning the account trader on", work)


@app.post("/api/account-trader/trial")
def account_trader_trial(request: Request):
    """One trade now, so the owner can watch the program buy, set the stop and the target, and close."""
    from futuresfund import account_trader

    _this_page_only(request)

    def work():
        account_trader.ask_trial(board)
        return account_trader.view()

    return _execution("Trying one trade on the account", work)


@app.post("/api/trading-mode")
def trading_mode_gone():
    """Only a page opened before 24 December 2026 still has this button."""
    raise HTTPException(status_code=404, detail="This page is out of date. Reload it.")


@app.post("/api/account-trader/exchange")
def account_trader_exchange(body: dict, request: Request):
    """The Windows program beside TradingView, about once a second. It shows the word in account_trader.key."""
    from futuresfund import account_trader

    if _from_outside(request) or not account_trader.key_matches(request.headers.get("x-trader-key") or ""):
        raise HTTPException(status_code=403, detail="Only the account trader on this computer may ask.")
    return account_trader.exchange(board, body)


@app.post("/api/account-trader/alerts")
async def account_trader_alerts(body: dict, request: Request):
    """The Windows program waits here for TradingView's next order alert, and has it a few hundredths of a second after it came."""
    from futuresfund import account_trader

    if _from_outside(request) or not account_trader.key_matches(request.headers.get("x-trader-key") or ""):
        raise HTTPException(status_code=403, detail="Only the account trader on this computer may ask.")
    try:
        after = int(body.get("after") or 0)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="after must be a number.") from None
    end = time.monotonic() + 15
    while not (alerts := account_trader.alerts_after(after)) and time.monotonic() < end and not await request.is_disconnected():
        await asyncio.sleep(0.02)
    return {"now": time.time(), "alerts": alerts}


class _QuietExchange(logging.Filter):
    """The program asks every second. Its lines would bury every other request in the container's log."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not any(path in record.getMessage() for path in ("/api/account-trader/exchange", "/api/account-trader/alerts"))


logging.getLogger("uvicorn.access").addFilter(_QuietExchange())


class RunningStrategy(BaseModel):
    id: str
    account: str = "paper"
    enabled: bool = True


@app.post("/api/running")
def run_strategy(body: RunningStrategy):
    from futuresfund.book import set_running

    try:
        rows = set_running(body.id, body.account, body.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"running": rows}


class AccountRules(BaseModel):
    account: str = ""
    size: float
    profit_target: float
    max_drawdown: float
    trailing: bool = True
    max_contracts: int


class StrategyAcceptance(BaseModel):
    min_profit: float
    profit_factor: float
    min_trades: int
    # The four numbers that size a result on micros. One that is left out keeps the value already saved.
    risk_cap: float | None = None
    max_fall: float | None = None
    micro_commission: float | None = None
    max_micros: float | None = None
    # The win rate is a rule when use_win_rate is on (owner, 2026-11-13). One left out keeps the value saved.
    win_rate: float | None = None
    use_win_rate: bool | None = None
    # Not rules. They are taken so a page that still sends them is not refused. Only the drawdown percent is kept.
    drawdown_pct: float | None = None
    # The year's profit at least this many times its drawdown; 0 is off. Left out keeps the saved value.
    drawdown_times: float | None = None
    goal: str | None = None
    use_drawdown: bool = True
    use_trades: bool = True
    use_profit: bool = True
    use_factor: bool = True
    # The one-shot 2-to-1 rules (owner, 2026-12-18): the bracket (target at least this many times the stop), the stop
    # cap in full-size dollars (a tenth on a micro), the realised ratio (average win over average loss) and the shape
    # check (two windows, two entries a window, three a day, no retry after a win). One left out keeps the saved value.
    bracket: float | None = None
    use_bracket: bool | None = None
    stop_cap: float | None = None
    use_stop_cap: bool | None = None
    realised: float | None = None
    use_realised: bool | None = None
    use_shape: bool | None = None
    # Trades on at least this percent of the trading days (owner, 2026-12-18: at least 2 of every 5).
    active_days: float | None = None
    use_active_days: bool | None = None
    # Made money in at least this many of the three older periods research never tunes on (owner, 2026-12-24).
    older_up: float | None = None
    use_older: bool | None = None


@app.post("/api/strategy-acceptance")
def strategy_acceptance(body: StrategyAcceptance):
    from futuresfund.book import save_strategy_acceptance

    try:
        # Only what was sent is passed on, so a number that was left out is not reset.
        saved = save_strategy_acceptance({name: value for name, value in body.model_dump().items() if value is not None})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"strategy_acceptance": saved}


@app.post("/api/account-rules")
def account_rules(body: AccountRules):
    from futuresfund.book import save_account_rules
    from futuresfund.prop_rules import rules_sentence

    try:
        saved = save_account_rules({
            "account": body.account,
            "size": body.size,
            "profit_target": body.profit_target,
            "max_drawdown": body.max_drawdown,
            "trailing": body.trailing,
            "max_contracts": body.max_contracts,
        })
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    sentence = rules_sentence(saved["size"])
    board.post("Floor Trader", f"Account rules saved. {sentence}", kind="report", channel="Floor Trader")
    board.post("Compliance & Operations", sentence, kind="report", channel="Compliance & Operations")
    return {"rules": saved}


@app.get("/api/news")
def market_news():
    """The Market news page: stories scored for NQ, ES and GC with the move after each, big moves, and the calendar."""
    from futuresfund import news_feed

    return news_feed.view()


@app.get("/api/alert-status")
def alert_status(request: Request):
    """The alert light and the desk's current public address (owner, 2026-12-10).

    The address of a quick tunnel changes when the tunnel restarts, so the page always shows the newest one.
    The full TradingView alert link holds the webhook token: it is only given to a page opened on this computer,
    never through the public tunnel."""
    from futuresfund import alert_watch
    from futuresfund.tunnel import current_url, trades_hook_line, webhook_line

    shown = alert_watch.status()
    public = _from_outside(request)
    shown["address"] = current_url() or None
    if not public:
        price = webhook_line().split(": ", 1)
        trades = trades_hook_line().split(": ", 1)
        shown["price_alert_url"] = price[1] if len(price) == 2 else None
        shown["trade_alert_url"] = trades[1] if len(trades) == 2 else None
    return shown


@app.get("/api/chart")
def chart(contract: str = "ES1!", timeframe: str = "5m", limit: int = 160):
    from futuresfund.chart_view import chart_payload

    try:
        return chart_payload(contract, timeframe, limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ResearchGuide(BaseModel):
    text: str = ""


@app.get("/api/research-guide")
def research_guide():
    from futuresfund.learn import research_guidelines

    return {"text": research_guidelines()}


@app.post("/api/research-guide")
def save_research_guide(body: ResearchGuide):
    from futuresfund.indicator_guidance import save_guidance

    try:
        text = save_guidance(body.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    board.post(
        "Risk Manager",
        "The research guide was edited on the Under the hood page. The researchers read that text.",
        kind="report",
        channel="Risk Manager",
    )
    return {"ok": True, "text": text}


@app.get("/api/risk-suggestions")
def risk_suggestions():
    from futuresfund.risk_style import look

    message, rows = look()
    if message:
        board.post("Risk Manager", message, kind="report", channel="Risk Manager")
    return {"suggestions": rows}


@app.post("/api/risk-suggestions/{suggestion_id}/apply")
@app.post("/api/risk-suggestions/{suggestion_id}/approve")
def apply_risk_suggestion(suggestion_id: str):
    from futuresfund.risk_style import apply

    try:
        saved = apply(suggestion_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="That suggestion is not on the list.") from exc
    board.post(
        "Risk Manager",
        f"Applied a research-guide change: {saved.get('proposed')}",
        kind="report",
        channel="Risk Manager",
    )
    return {"ok": True, "suggestion": saved}


@app.post("/api/risk-suggestions/{suggestion_id}/deny")
def deny_risk_suggestion(suggestion_id: str):
    from futuresfund.risk_style import deny

    try:
        saved = deny(suggestion_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="That suggestion is not on the list.") from exc
    board.post(
        "Risk Manager",
        f"Denied a research-guide change: {saved.get('proposed')} The guide was not changed.",
        kind="report",
        channel="Risk Manager",
    )
    return {"ok": True, "suggestion": saved}


# The backend modules of the one-shot 2-to-1 desk each expose a FastAPI APIRouter named "router": the full-data test
# (POST and GET /api/library/full-test), the instrument round (GET /api/instruments) and the weekly re-measure
# (POST /api/library/remeasure, GET /api/library/year-now). A module that is missing or does not import posts one
# board line, and the desk serves every other route. The routers are included before GET /api/library/{strategy_id}
# below, so their fixed paths under /api/library are not read as a strategy id.
OPTIONAL_ROUTERS = ("full_data_test", "instrument_round", "library_week")


def _include_optional_routers(names=OPTIONAL_ROUTERS) -> list[str]:
    """Include each module's router when the module imports and has one. Returns the names that were included."""
    included = []
    for name in names:
        try:
            module = importlib.import_module(f"futuresfund.{name}")
        except Exception as exc:  # noqa: BLE001 - one missing module must not take the desk down
            board.post("Systems Administrator", f"The {name} routes are not available: {type(exc).__name__}: {exc}", kind="error", channel="Systems Administrator")
            continue
        router = getattr(module, "router", None)
        if router is None:
            continue
        # Each route is added flat with add_api_route rather than app.include_router: this FastAPI keeps an included
        # router as one lazy entry without a path, and the desk's checks and tests read the paths off app.routes.
        for route in getattr(router, "routes", []):
            methods = sorted(getattr(route, "methods", None) or [])
            app.add_api_route(route.path, route.endpoint, methods=methods or None, name=getattr(route, "name", None))
        included.append(name)
    return included


_include_optional_routers()


@app.get("/api/library")
def library(contract: str = "ES1!", q: str = ""):
    from futuresfund.crew import get_crew
    from futuresfund.library import search_library

    return get_crew(board).application("Opening the strategy library", lambda: search_library(contract, q))


class LibraryAdd(BaseModel):
    title: str = ""
    contract: str = "ES1!"
    pine: str = ""
    timeframe: str = ""


@app.post("/api/library")
def library_add(body: LibraryAdd):
    from futuresfund.crew import get_crew
    from futuresfund.library import add_strategy

    def add():
        try:
            return add_strategy(body.title, body.contract, body.pine, body.timeframe)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return get_crew(board).application("Adding a library strategy", add, announce=True)


@app.delete("/api/library/{strategy_id}")
def library_delete(strategy_id: str, contract: str = ""):
    from futuresfund.crew import get_crew
    from futuresfund.library import remove_strategy

    def remove():
        if not remove_strategy(strategy_id, contract or None):
            raise HTTPException(status_code=404, detail="That strategy is not on the shelf.")
        return {"ok": True, "id": strategy_id}

    return get_crew(board).application("Removing a library strategy", remove, announce=True)


@app.get("/api/library/{strategy_id}")
def library_one(strategy_id: str, contract: str = ""):
    from futuresfund.crew import get_crew
    from futuresfund.library import library_script

    def open_script():
        row = library_script(strategy_id, contract or None)
        if row is None or not row.get("pine"):
            raise HTTPException(status_code=404, detail="That strategy script is not in the library.")
        return row

    return get_crew(board).application("Opening a library script", open_script, announce=True)


@app.get("/api/volume-clock")
def volume_clock_table():
    """When each instrument is busy: the volume clock's rows for the library page, one per instrument."""
    from futuresfund import volume_clock

    return volume_clock.table()


_CLOCK_RUN = threading.Lock()


@app.post("/api/volume-clock/refresh")
def volume_clock_refresh():
    """Measure the volume clock now, on its own thread; the board reports when it is done. The handler takes the lock
    itself (not the thread), so two clicks in the same instant cannot both start a measurement; the thread releases it."""
    from futuresfund import volume_clock

    if not _CLOCK_RUN.acquire(blocking=False):
        return {"started": False, "detail": "The volume clock is being measured already."}

    def run() -> None:
        try:
            try:
                clock = volume_clock.refresh_all()
            except Exception as exc:  # the board reports it, the desk keeps running
                board.post("Systems Administrator", f"The volume clock could not be measured: {exc}", kind="error", channel="Systems Administrator")
                return
            board.post("Systems Administrator", f"The volume clock was measured for {len(clock)} instruments.", kind="info", channel="Systems Administrator")
        finally:
            _CLOCK_RUN.release()

    try:
        threading.Thread(target=run, daemon=True, name="volume-clock-now").start()
    except Exception:
        _CLOCK_RUN.release()
        raise
    return {"started": True}


@app.get("/api/indicators")
def indicators_list(q: str = ""):
    from futuresfund.crew import get_crew
    from futuresfund.indicators import all_indicators

    def work():
        needle = q.strip().lower()
        rows = []
        for row in all_indicators():
            text = f"{row['name']} {row.get('summary', '')} {' '.join(row.get('scripts', []))}".lower()
            if needle and needle not in text:
                continue
            rows.append({key: row.get(key) for key in ("id", "name", "kind", "signature", "summary", "scripts", "engine", "added_by", "added_at")})
        return {"indicators": rows}

    return get_crew(board).application("Opening the indicator library", work)


@app.get("/api/indicators/{indicator_id:path}")
def indicator_one(indicator_id: str):
    from futuresfund.crew import get_crew
    from futuresfund.indicators import indicator

    def work():
        row = indicator(indicator_id)
        if row is None:
            raise HTTPException(status_code=404, detail="That indicator is not in the library.")
        if row["kind"] == "built-in":
            text = f"// {row['signature']}\n// {row['summary']}\n"
            if row.get("example"):
                text += f"// Used in {row['scripts'][0] if row['scripts'] else 'a script'}:\n{row['example']}\n"
        else:
            text = f"// {row['name']} from {', '.join(row['scripts'][:3])}\n"
            if row.get("summary"):
                text += f"// {row['summary']}\n"
            text += row["source"] + "\n"
            for variant in row.get("variants", [])[:2]:
                text += f"\n// Another version, from {variant['script']}:\n{variant['source']}\n"
        return {"id": row["id"], "title": row["name"], "pine": text}

    return get_crew(board).application("Opening an indicator", work)


class GoldenEntry(BaseModel):
    idea: str
    pine: str
    export_name: str
    export_text: str


@app.get("/api/golden")
def golden_list():
    from futuresfund.golden import CONFIRM_SHARE, confirmed, rows

    data = rows()
    for row in data["rows"]:
        row["confirmed"] = confirmed(row)
    return {**data, "confirm_share": CONFIRM_SHARE}


@app.post("/api/golden")
def golden_enter(body: GoldenEntry):
    from futuresfund.golden import enter

    if len(body.export_text) > 8_000_000:
        raise HTTPException(status_code=400, detail="The export is larger than 8 MB.")
    try:
        return enter(body.pine, body.export_name, body.export_text, body.idea)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/golden/{key}/activate")
def golden_activate(key: str):
    from futuresfund.golden import make_active

    if not make_active(key):
        raise HTTPException(status_code=404, detail="That golden strategy is not on the list.")
    return {"ok": True}


@app.delete("/api/golden/{key}")
def golden_remove(key: str):
    from futuresfund.golden import remove

    if not remove(key):
        raise HTTPException(status_code=404, detail="That golden strategy is not on the list.")
    return {"ok": True}


@app.get("/api/proving")
def proving_list():
    from futuresfund.proving import STAGES, rows

    return {"stages": list(STAGES), "rows": rows()}


@app.get("/api/proving/script")
def proving_script(id: str, days: int):
    from futuresfund.proving import passed_script

    row = passed_script(id, days)
    if row is None:
        raise HTTPException(status_code=404, detail="That stage has no saved script.")
    return row


class WorkflowKnobs(BaseModel):
    knobs: dict = Field(default_factory=dict)


class WorkflowReset(BaseModel):
    keys: list = Field(default_factory=list)


class WorkflowLayout(BaseModel):
    layout: dict = Field(default_factory=dict)


class WorkflowQueue(BaseModel):
    names: list = Field(default_factory=list)


@app.get("/api/workflow-design")
def workflow_design():
    from futuresfund.workflow_design import state

    return state()


@app.post("/api/workflow-design/knobs")
def workflow_design_knobs(body: WorkflowKnobs):
    from futuresfund.workflow_design import save_knobs

    try:
        return save_knobs(body.knobs)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/workflow-design/reset")
def workflow_design_reset(body: WorkflowReset):
    from futuresfund.workflow_design import reset

    try:
        return reset(body.keys)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/workflow-design/layout")
def workflow_design_layout(body: WorkflowLayout):
    from futuresfund.workflow_design import save_layout

    try:
        return save_layout(body.layout)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/workflow-design/queue")
def workflow_design_queue(body: WorkflowQueue):
    from futuresfund.workflow_design import save_queue

    try:
        return save_queue(body.names)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class QuestionAnswer(BaseModel):
    text: str = ""


@app.get("/api/questions")
def questions_list():
    """The researchers' open questions for the owner and the recent answered ones (questions.py)."""
    from futuresfund.questions import view

    return view()


@app.post("/api/questions/{qid}/answer")
def questions_answer(qid: str, body: QuestionAnswer):
    """The desk's own answer box: the same parser as an emailed reply. The researcher who asked applies it."""
    from futuresfund.questions import answer, get

    if not str(body.text or "").strip():
        raise HTTPException(status_code=400, detail="Write an answer first.")
    if get(qid) is None:
        raise HTTPException(status_code=404, detail=f"{qid} is not a question the desk asked.")
    result = answer(qid, body.text, "desk", board=board)
    if not result.get("ok") and result.get("status") != "open":
        raise HTTPException(status_code=409, detail=result.get("reason") or "The answer was not taken.")
    return result


@app.get("/api/workflow-design/changes")
def workflow_design_changes(limit: int = 80):
    from futuresfund.workflow_design import changes

    return changes(limit)


@app.get("/api/engines/results/{run}/script")
def engine_result_script(run: int):
    from futuresfund.backtrader_engine import engine_result_script as result_script

    row = result_script(run)
    if row is None:
        raise HTTPException(status_code=404, detail="That result has left the engine's list. Open a newer one.")
    return row


@app.get("/api/leaders/{strategy_id}")
def leader(strategy_id: str):
    from futuresfund.strategy import leader_script

    row = leader_script(strategy_id)
    if row is None or not row.get("pine"):
        raise HTTPException(status_code=404, detail="That strategy script is not on headquarters.")
    return row


@app.get("/api/sentiment")
def sentiment():
    """Bull, bear, and risk on the last closed 18:00–16:00 session, with political and energy headlines."""
    from futuresfund.sentiment import current_gauge

    return current_gauge()


@app.get("/api/book")
def book():
    payload = book_snapshot()
    payload["settings"] = public_settings()
    return payload


@app.get("/api/settings")
def settings():
    return public_settings()


@app.post("/api/research")
async def research(
    request: Request,
    file: UploadFile = File(...),
    contract: str = Form(...),
    timeframe: str = Form("5m"),
    account: str = Form(...),
    account_size: float = Form(...),
    profit_target: float = Form(...),
):
    if _from_outside(request):
        # It decides which strategy an order alert trades.
        raise HTTPException(status_code=403, detail="Upload bars on the computer the desk runs on.")
    if board.busy:
        raise HTTPException(status_code=409, detail="The desks are already in a meeting.")
    raw = await file.read()
    if len(raw) > 8_000_000:
        raise HTTPException(status_code=400, detail="The bar file is larger than 8 MB.")
    try:
        frame = normalize_timeframe(timeframe)
        instrument = crosstrade_name(contract)
        bars = parse_tradingview_csv(raw.decode("utf-8-sig", errors="replace"))
        if len(bars) < 80:
            raise ValueError("The file needs at least 80 bars before a strategy can be tested.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    save_bars(bars)
    current = get_strategy() or {}
    current.update({
        "contract": instrument,
        "timeframe": frame,
        "account": account.strip(),
        "account_size": account_size,
        "profit_target": profit_target,
        "yahoo": yahoo_symbol(instrument),
    })
    store_strategy(current)

    def _discuss():
        run_discussion(board, "Upload")

    threading.Thread(target=_discuss, daemon=True, name="futures-discussion").start()
    return {"ok": True, "started": True, "bars": len(bars)}


@app.post("/api/engines/{engine_id}/skip")
def skip_engine(engine_id: int):
    """Skip the script on this engine and take the next one."""
    from futuresfund.backtrader_engine import request_skip

    try:
        return request_skip(engine_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/engines/{engine_id}/restart")
def restart_engine(engine_id: int):
    """Stop a hung backtest on this engine. Engine 4 then takes a learning script."""
    from futuresfund.learn import restart_research_engine

    try:
        return restart_research_engine(engine_id, board)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/runs/hold-new")
def hold_new_scripts():
    """The strategy team stops writing a new script. The chart engines keep backtesting the learning folder."""
    from futuresfund.crew import get_crew
    from futuresfund.learn import hold_chart_research

    return get_crew(board).application("Holding new strategies", lambda: hold_chart_research(board))


@app.post("/api/runs/release-new")
def release_new_scripts():
    """The strategy team may write scripts again."""
    from futuresfund.crew import get_crew
    from futuresfund.learn import release_chart_research

    return get_crew(board).application("Taking new scripts", lambda: release_chart_research(board))


@app.get("/api/research/instruments")
def research_instruments_paused():
    """The research instruments and which ones the owner paused."""
    from futuresfund import research_pause

    return research_pause.view()


@app.post("/api/research/instruments/{root}/{action}")
def research_instrument_pause(root: str, action: str):
    """Pause or resume research on one instrument. Its chart engines help the other instruments while it is paused."""
    from futuresfund import research_pause

    if action not in {"pause", "resume"}:
        raise HTTPException(status_code=404, detail="Use pause or resume.")
    try:
        research_pause.set_paused(root, action == "pause")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    key = root.strip().upper()
    if action == "pause":
        board.post("Portfolio Manager", f"{key} research is paused. Its chart engines study the other instruments until it is resumed.", kind="log", channel="Portfolio Manager")
    else:
        board.post("Portfolio Manager", f"{key} research is resumed. Its chart engines study {key} again.", kind="log", channel="Portfolio Manager")
    return research_pause.view()


# Research that was running before a restart starts again on its own. A stop is kept.
_RESEARCH_ON = Path.home() / ".futuresfund" / "research_on"


@app.get("/api/failure-reasons")
def failure_reasons_report(top: int = 3, since: str = ""):
    """Why scripts fail: each failed chart counted once, by what its closest attempt still missed."""
    from futuresfund import failure_reasons

    if since:
        return {**failure_reasons.report(since=since, top=top), "lines": failure_reasons.lines(since=since, top=top)}
    return failure_reasons.cached_report(top=max(1, min(int(top), 10)))


@app.get("/api/account-mix")
def account_mix_report(worst: float = 1000.0, top: int = 5):
    """The weekly rule judged on the filed strategies run together: 2 of every 4 weeks up, no week worse than the limit."""
    from futuresfund import account_mix

    return account_mix.cached_report(-abs(float(worst)), max(1, min(int(top), 20)))


@app.post("/api/account-mix/measure")
def account_mix_measure():
    """Rerun the filed strategies that have no calendar weeks yet, in the background."""
    from futuresfund import account_mix

    return account_mix.measure_in_background()


@app.get("/api/account-mix/steady")
def steady_mix_report(top: int = 5, budget: float = 2000.0):
    """Blends of the filed strategies on micro contracts, ranked by profit / drawdown (open trades at their worst)."""
    from futuresfund import steady_mix

    return steady_mix.cached_report(max(1, min(int(top), 20)), max(100.0, float(budget)))


@app.post("/api/account-mix/steady/measure")
def steady_mix_measure():
    """Rerun the filed strategies that have no trades kept yet, in the background."""
    from futuresfund import steady_mix

    return steady_mix.measure_in_background()


@app.get("/api/weekly-blends")
def weekly_blends_view():
    """Blends of profitable backtested strategies that made money every week, sized for the 100k and 50k accounts."""
    from futuresfund import weekly_blend

    return weekly_blend.view()


class BlendSettings(BaseModel):
    drawdown: dict[str, float]


@app.post("/api/weekly-blends/settings")
def weekly_blends_settings(row: BlendSettings):
    """The drawdown for each account, set on the Weekly blends page. Used from the next blend run."""
    from futuresfund import weekly_blend

    try:
        weekly_blend.save_settings(row.drawdown)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return weekly_blend.view()


@app.post("/api/weekly-blends/refresh")
def weekly_blends_refresh():
    """Measure the candidates not kept yet and compute the table again, in the background."""
    from futuresfund import weekly_blend

    return weekly_blend.refresh_in_background()


class BlendKey(BaseModel):
    key: str


@app.get("/api/weekly-blends/script")
def weekly_blends_script(key: str, side: str | None = None):
    """The script of a strategy in the blend tables, to view or copy (owner, 2026-11-16). A trend blend member
    asks for its trend's side, and the copy takes only that side (owner, 2026-11-21)."""
    from futuresfund import weekly_blend

    row = weekly_blend.script_for_key(key, side)
    if row is None:
        raise HTTPException(status_code=404, detail="That strategy's script was not found.")
    return row


@app.get("/api/streak-search")
def streak_search_view():
    """The Streak researcher's table (owner, 2026-12-11): each instrument's two strategies that won every trade for
    the most weeks in a row, at least 2 trades a week, from 4 weeks up."""
    from futuresfund import streak_search

    return streak_search.view()


@app.post("/api/streak-search/refresh")
def streak_search_refresh():
    """Search again in the background."""
    from futuresfund import streak_search

    return streak_search.refresh_in_background()


@app.get("/api/streak-search/script")
def streak_search_script(key: str):
    """A listed version's script with the values the search found and its side set."""
    from futuresfund import streak_search

    row = streak_search.script(key)
    if row is None:
        raise HTTPException(status_code=404, detail="That strategy's script was not found.")
    return row


@app.get("/api/confluence")
def confluence_view():
    """The Confluence researcher's table (owner, 2026-12-14): the checklists where two to four strategies' signals
    agree, each with its script, the 90 days it was found on and the bars the search never saw."""
    from futuresfund import confluence

    return confluence.view()


@app.post("/api/confluence/refresh")
def confluence_refresh():
    """Look again in the background: follow the kept checklists and search the charts that are due."""
    from futuresfund import confluence

    return confluence.refresh_in_background()


@app.get("/api/confluence/script")
def confluence_script(key: str):
    """A kept checklist's script, exactly as the desk ran it."""
    from futuresfund import confluence

    row = confluence.script(key)
    if row is None:
        raise HTTPException(status_code=404, detail="That checklist's script was not found.")
    return row


@app.get("/api/eval-blends")
def eval_blends_view():
    """Evaluation blends (owner, 2026-11-16): the blends that try to make +$6,000 within 30 days on a 100k evaluation."""
    from futuresfund import eval_blend

    return eval_blend.view()


@app.post("/api/eval-blends/refresh")
def eval_blends_refresh():
    """Screen and size the evaluation blends again in the background."""
    from futuresfund import eval_blend

    return eval_blend.refresh_in_background()


class TrendSettings(BaseModel):
    indicator: str = "best"
    timeframe: str = "best"
    length: int | None = None
    overrides: dict[str, str] = Field(default_factory=dict)
    sides: str = "trend"   # With the trend (the desk side switch) or the trend's side now (owner, 2026-11-28)


@app.get("/api/trend-blends")
def trend_blends_view():
    """Trend blends and the long vs short report (owner, 2026-11-19)."""
    from futuresfund import trend_blend

    return trend_blend.view()


@app.post("/api/trend-blends/settings")
def trend_blends_settings(row: TrendSettings):
    """Save the trend indicator, timeframe, length and recent weeks, then blend again from the kept reruns."""
    from futuresfund import trend_blend

    saved = trend_blend.save_settings(row.model_dump())
    return {"settings": saved, **trend_blend.refresh_in_background(rerun=False)}


@app.post("/api/trend-blends/refresh")
def trend_blends_refresh():
    """Rerun what has newer bars, then read the trend and blend again, in the background."""
    from futuresfund import trend_blend

    return trend_blend.refresh_in_background()


@app.post("/api/weekly-blends/delete")
def weekly_blends_delete(row: BlendKey):
    """Hide one blend from the table. The strategies and their trades are kept."""
    from futuresfund import weekly_blend

    if not weekly_blend.delete_blend(row.key):
        raise HTTPException(status_code=400, detail="Name the blend to delete.")
    return weekly_blend.view()


@app.post("/api/runs/stop")
def stop_run():
    from futuresfund.crew import get_crew
    from futuresfund.learn import end_research

    _RESEARCH_ON.unlink(missing_ok=True)
    return get_crew(board).application("Stopping the researchers", lambda: end_research(board))


@app.post("/api/runs/start")
def start_run():
    from futuresfund.crew import get_crew
    from futuresfund.learn import begin_research

    _RESEARCH_ON.parent.mkdir(parents=True, exist_ok=True)
    _RESEARCH_ON.touch()
    return get_crew(board).application("Starting the researchers", lambda: begin_research(board))


@app.get("/hooks/tradingview/{token}")
def tradingview_ready(token: str):
    """Opening the alert address in a browser shows that it is live. TradingView still posts the prices."""
    expected = webhook_token()
    if not expected or not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=404, detail="Unknown webhook.")
    last = _last_price_bar()
    return PlainTextResponse(
        "This TradingView alert address is live.\n"
        "TradingView sends each price with a POST. Opening this page does not send a price.\n"
        f"Last price bar: {last}\n"
    )


def _last_price_bar() -> str:
    import json

    from futuresfund.config import LIVE_BARS_PATH

    try:
        rows = json.loads(LIVE_BARS_PATH.read_text(encoding="utf-8") or "[]")
    except (OSError, json.JSONDecodeError):
        return "none stored"
    if not isinstance(rows, list) or not rows or not isinstance(rows[-1], dict):
        return "none stored"
    row = rows[-1]
    return f"{row.get('root') or row.get('instrument') or ''} {row.get('timeframe') or ''} {row.get('t') or ''}".strip()


async def _take_alert(token: str, request: Request):
    """One TradingView alert on either hook address: a script's trade alert is tracked, a candle is recorded, and an
    interval alert goes to the floor (owner, 2026-12-11: price alerts posted to the trade address were logged as
    untracked trade alerts thousands of times a day; the two addresses now take the same alerts)."""
    expected = webhook_token()
    if not expected:
        raise HTTPException(status_code=503, detail="Set TV_WEBHOOK_TOKEN before TradingView can call this desk.")
    if not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=404, detail="Unknown webhook.")
    raw = (await request.body()).decode("utf-8", errors="replace")
    if raw.strip() == "desk-link-check":
        return {"ok": True, "probe": "desk-link-check"}
    from futuresfund.alert_watch import note_alert

    # Any alert TradingView delivers ends a quiet spell, even one the desk then declines.
    note_alert()
    from futuresfund.script_trades import is_trade_alert, redact

    if is_trade_alert(raw):
        from futuresfund import account_trader

        account_trader.take_alert(raw)   # to the program that trades the account, before anything slower
        # Owner, 2026-11-16: a strategy's trade alert sent here is tracked like one sent to /hooks/trades/.
        # It never reaches the order path: the owner places these trades on TradingView.
        return _later("trades", lambda: _track_script_trade(raw), "Tracking the trade alert")
    preview = " ".join(redact(raw).split())
    if len(preview) > 280:
        preview = preview[:277].rstrip() + "..."
    board.log("Ingestion", "Reading a TradingView alert")
    board.post("Ingestion", f"TradingView alert arrived.\n{preview or '(empty body)'}", kind="report", channel="Ingestion")
    try:
        signal = parse_alert(raw)
    except ValueError as exc:
        board.log("Ingestion", f"The alert was not recorded: {exc}")
        board.post("Ingestion", f"The alert was not recorded: {exc}", kind="error", channel="Ingestion")
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    from futuresfund.alerts import BAR_FEED_ID

    if signal.get("id") == BAR_FEED_ID:
        traded = _is_traded(signal)
        if traded:
            _later("traded", lambda: trade_candle(board, signal), "Trading on the candle")
        return _later("candles", lambda: _record_candle(signal), "Recording the candle", first=traded)
    if board.busy:
        board.log("Ingestion", "A meeting is running. This alert was not recorded.")
        raise HTTPException(status_code=409, detail="The desks are in a meeting or the initial analysis. This interval alert was not sent.")
    try:
        from starlette.concurrency import run_in_threadpool

        # Off the server's one request loop, so the other alerts arriving that minute are not held behind it.
        result = await run_in_threadpool(handle_interval, board, signal)
    except Exception as exc:
        board.log("Floor Trader", f"The order was not sent: {exc}")
        board.post("Floor Trader", f"The order was not sent: {exc}", kind="error", channel="Floor Trader")
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return result


@app.post("/hooks/tradingview/{token}")
async def tradingview(token: str, request: Request):
    return await _take_alert(token, request)


@app.post("/hooks/trades/{token}")
async def script_trade_alert(token: str, request: Request):
    """A trade a TradingView script placed on the prop accounts, recorded for the Live trades page only; this route
    never sends an order (owner, 2026-11-14). A price alert posted here is recorded as a candle, like on the other
    address (owner, 2026-12-11)."""
    return await _take_alert(token, request)



# TradingView gives up on a webhook after about 3 seconds. Recording a candle took 2 to 4 seconds and ran on the
# server's one request loop, so the ten price alerts that arrive each minute waited on one another and most timed
# out (owner, 2026-11-22). Candles and tracked trades are now answered at once and processed after, in the order
# they arrived, each kind on its own thread. An order alert still waits for its result, off the request loop.
_LANES: dict = {}
_LANES_LOCK = threading.Lock()


def _lane(name: str):
    import queue

    with _LANES_LOCK:
        jobs = _LANES.get(name)
        if jobs is None:
            jobs = _LANES[name] = queue.PriorityQueue()

            def run():
                while True:
                    _rank, _number, work = jobs.get()
                    try:
                        work()
                    except HTTPException:
                        pass  # already posted on the Ingestion channel
                    except Exception:
                        traceback.print_exc()

            threading.Thread(target=run, daemon=True, name=f"alerts-{name}").start()
    return jobs


_NUMBER = itertools.count()


def _is_traded(signal: dict) -> bool:
    """A candle of a chart a running strategy trades. It waited behind the other contracts for 7 seconds at the median
    and up to 68 (2026-12-24), and every second counts for an entry at the bar's close. So it has a lane of its own to
    the strategy (session.trade_candle), and goes first where every candle is recorded."""
    from futuresfund.book import load
    from futuresfund.contracts import root_of
    from futuresfund.live_trading import _slots

    try:
        return root_of(str(signal.get("instrument") or "")) in {slot.get("root") for slot in _slots(load())}
    except ValueError:
        return False


def _later(name: str, work, what: str, *, first: bool = False) -> dict:
    """Put work on a lane. first goes before what is already waiting there; works of one kind keep their order."""
    _lane(name).put((0 if first else 1, next(_NUMBER), work))
    return {"ok": True, "queued": True, "sent": False, "reason": f"{what} after answering TradingView."}


def _record_candle(signal: dict) -> None:
    try:
        handle_interval(board, signal)
    except Exception as exc:
        board.log("Ingestion", f"The candle was not recorded: {exc}")
        board.post("Ingestion", f"The candle was not recorded: {exc}", kind="error", channel="Ingestion")


def _track_script_trade(raw: str) -> dict:
    """Record one script trade alert on the Live trades page. Sends nothing."""
    from futuresfund import script_trades

    try:
        result = script_trades.record(raw)
    except ValueError as exc:
        from futuresfund.script_trades import redact

        preview = " ".join(redact(raw).split())[:160]
        board.post("Ingestion", f"A script trade alert was not tracked: {exc} The alert read: {preview}", kind="error", channel="Ingestion")
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if result.get("skipped"):
        board.post(
            "Ingestion",
            "A script trade alert named accounts the Live trades page does not track: "
            + ", ".join(result["skipped"]) + ". Add them on the page to track them.",
            kind="report",
            channel="Ingestion",
        )
    moved = ", ".join(
        f"{change['account']} {change['from']:+g} to {change['to']:+g}" for change in result["changes"]
    )
    price = result.get("price")
    if result["changes"]:
        board.post(
            "Ingestion",
            f"Script trade tracked (no order sent): {moved} at {price if price is not None else 'no price yet'} "
            f"({result['price_note']}).",
            kind="report",
            channel="Ingestion",
        )
    return result


@app.get("/api/notifications")
def notifications_view():
    from futuresfund import notifications

    return notifications.view()


class NotificationEmails(BaseModel):
    kind: str
    emails: list[str] | str = []


@app.post("/api/notifications")
def notifications_save(row: NotificationEmails):
    """The addresses that get one kind of notification email (the Notifications page)."""
    from futuresfund import notifications

    try:
        notifications.set_recipients(row.kind, row.emails)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return notifications.view()


class BarsImport(BaseModel):
    root: str
    text: str = Field(max_length=50_000_000)


@app.post("/api/bars/import")
def bars_import(row: BarsImport, request: Request):
    """TradingView's own 1 minute bars (Export chart data…) replace the minutes filled from Yahoo (owner, 2026-12-11).

    A false candle here can cause a real trade, and the public address asks nobody for a password."""
    from futuresfund import tv_bars

    if _from_outside(request):
        raise HTTPException(status_code=403, detail="Load a chart export on the computer the desk runs on.")
    try:
        return tv_bars.import_bars(row.root, row.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/script-trades")
def script_trades_view():
    from futuresfund import script_trades

    return script_trades.view()


class TrackedAccount(BaseModel):
    account: str
    balance: float | None = None
    scripts: str = ""
    fee: float | None = None
    fee_micro: float | None = None


def _keep_the_accounts_fees(account: str, request: Request) -> None:
    """The fees of the account the desk trades count against the most it may lose in a day."""
    from futuresfund import account_trader
    from futuresfund.book import load

    if _from_outside(request) and " ".join(account.split()).lower() == account_trader.row_of(load())["account"].lower():
        raise HTTPException(status_code=403, detail="The desk trades this account. Change its fees on the computer the desk runs on.")


@app.post("/api/script-trades/accounts")
def script_trades_add_account(row: TrackedAccount, request: Request):
    """Track an account's script trades on the Live trades page. Nothing is sent to the account."""
    from futuresfund import script_trades

    _keep_the_accounts_fees(row.account, request)
    try:
        saved = script_trades.add_account(row.account, row.balance, row.scripts, row.fee, row.fee_micro)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"account": saved, "view": script_trades.view()}


class TrackedChart(BaseModel):
    text: str
    timeframe: str | None = None


@app.post("/api/script-trades/charts")
def script_trades_add_chart(row: TrackedChart):
    """Add a chart to the Live trades page from a script's alert message or a contract. The message's
    CrossTrade key is dropped; nothing is sent."""
    from futuresfund import script_trades

    try:
        saved = script_trades.add_chart(row.text, row.timeframe)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"chart": saved, "view": script_trades.view()}


@app.post("/api/script-trades/charts/{root}/remove")
def script_trades_remove_chart(root: str):
    from futuresfund import script_trades

    if not script_trades.remove_chart(root):
        raise HTTPException(status_code=404, detail="That chart was not added on the page.")
    return {"removed": root, "view": script_trades.view()}


@app.post("/api/script-trades/accounts/{account}/remove")
def script_trades_remove_account(account: str, request: Request):
    from futuresfund import script_trades

    _keep_the_accounts_fees(account, request)
    if not script_trades.remove_account(account):
        raise HTTPException(status_code=404, detail="That account is not tracked.")
    return {"removed": account, "view": script_trades.view()}


@app.post("/hooks/mail/{token}")
async def inbound_mail(token: str, request: Request):
    """Prop-firm mail. The systems administrator records it for the 5:00pm meeting."""
    import os

    from futuresfund.account_mail import accept_mail

    expected = os.environ.get("MAIL_WEBHOOK_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="Set MAIL_WEBHOOK_TOKEN before prop-firm mail can reach this desk.")
    if not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=404, detail="Unknown webhook.")
    payload = await _mail_payload(request)
    from futuresfund.questions import QID, accept_answer

    if QID.search(str(payload.get("subject") or "")):
        # A reply to one of the researchers' questions goes to the Portfolio Manager, not to the prop-firm mail.
        return accept_answer(payload, board)
    return accept_mail(board, payload)


async def _mail_payload(request: Request) -> dict:
    content_type = request.headers.get("content-type", "")
    raw = (await request.body()).decode("utf-8", errors="replace")
    if "application/json" in content_type:
        import json

        try:
            body = json.loads(raw or "{}")
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="The email body was not JSON.") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="The email body must be an object.")
        return body
    return {
        "subject": request.headers.get("subject", ""),
        "from": request.headers.get("from", ""),
        "text": raw,
        "in_reply_to": request.headers.get("in-reply-to", ""),
        "references": request.headers.get("references", ""),
        "authentication_results": request.headers.get("authentication-results", ""),
    }


class ToggleRequest(BaseModel):
    active: bool


def _strategy_row(strategy_id: str) -> tuple[dict, dict]:
    strategy = get_strategy()
    if not strategy:
        raise HTTPException(status_code=404, detail="No strategies are on file yet.")
    for item in strategy.get("strategies") or []:
        if item.get("id") == strategy_id:
            return strategy, item
    raise HTTPException(status_code=404, detail="That strategy is not on file.")


@app.get("/api/strategies/{strategy_id}")
def strategy_pine(strategy_id: str):
    _book, item = _strategy_row(strategy_id)
    return {"id": item["id"], "title": item["title"], "formula": item["formula"], "pine": item.get("pine") or ""}


@app.post("/api/strategies/{strategy_id}")
def strategy_toggle(strategy_id: str, body: ToggleRequest):
    strategy, item = _strategy_row(strategy_id)
    if body.active and not item.get("proven"):
        raise HTTPException(status_code=400, detail="Only a profitable strategy can be turned on.")
    item["active"] = body.active
    sync_lead(strategy)
    store_strategy(strategy)
    active = [row["title"] for row in strategy["strategies"] if row.get("active")]
    return {"ok": True, "active": active}


@app.post("/api/review")
def review_now():
    if board.busy:
        raise HTTPException(status_code=409, detail="A futures analysis is already running.")

    def _run():
        strategy_meeting(board, "Manual")

    threading.Thread(target=_run, daemon=True, name="futures-review").start()
    return {"ok": True}


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=60000)
    agent: str = "Portfolio Manager"


_chat_lock = threading.Lock()
_chat_busy: set[str] = set()
CHAT_PROMPT_LIMIT = 3500  # answer_chat clips the prompt here; the question must not be the part that is cut.


@app.post("/api/chat")
def chat(body: ChatRequest):
    text = body.message.strip()
    name = _agent_name(body.agent) or "Portfolio Manager"
    with _chat_lock:
        if name in _chat_busy:
            raise HTTPException(status_code=409, detail=f"{name} is still answering.")
        _chat_busy.add(name)
    from futuresfund.desk_chat import pine_script, script_title

    source = pine_script(text)
    if source:
        shown = text[: len(text) - len(source)].strip()
        title = script_title(source) or "a Pine script"
        shown = f"{shown} [pasted {title}, {len(source.splitlines())} lines]".strip()
    else:
        shown = text
    board.post("You", shown, kind="chat", channel=name)

    def work():
        try:
            answer = _ask_agent(name, text)
            board.post(name, answer, kind="chat", channel=name)
            _relay(name, answer)
        except Exception as exc:
            board.post(name, f"I could not answer just now: {exc}", kind="error", channel=name)
        finally:
            with _chat_lock:
                _chat_busy.discard(name)

    from futuresfund.crew import get_crew

    get_crew(board).submit(name, "Reading the firm book", work, during_stop=True)
    return {"ok": True}


def _strategy_facts(view: dict) -> str:
    """Answer strategy questions from the engine. The chat model was inventing trade counts."""
    from futuresfund.lab import load_report

    rows = load_report().get("accepted") or []
    if not rows:
        rows = [
            item for item in (view.get("strategy") or {}).get("strategies") or []
            if item.get("proven")
        ]
    if not rows:
        return "No rule has cleared the Apex trailing drawdown yet. Nothing is up for discussion."
    from futuresfund.book import open_trade_brief

    lines = [open_trade_brief(view), "These are backtests, not live positions."]
    for number, item in enumerate(rows, start=1):
        backtest = item.get("backtest") or {}
        lines.append(
            f"{number}. {item.get('title')}: {backtest.get('trades')} trades, "
            f"profit {backtest.get('net_profit')}, drawdown {backtest.get('max_drawdown')}. "
            f"{item.get('formula')}"
        )
    lines.append("None of these are live. Turn one on from the active strategy page. The trader then uses that script's stop, take profit, and exit.")
    from futuresfund.strategy import lead_script

    lead = lead_script()
    if lead:
        lines.append(
            f"The headquarters script is the lowest-drawdown profitable one of these: {lead['title']}. "
            f"{lead['trades']} trades, drawdown {lead['max_drawdown']}, profit {lead['net_profit']}. "
            f"{lead['pine']}"
        )
    return " ".join(lines)


def _agent_name(raw: str) -> str | None:
    from futuresfund.roster import ROSTER

    text = (raw or "").strip().lower()
    if not text:
        return None
    for agent in ROSTER:
        if agent["name"].lower() == text:
            return agent["name"]
    return None


def _ask_agent(name: str, message: str) -> str:
    """A question about the application is answered from the desk's records first. The model answers the rest."""
    from futuresfund.book import firm_record, open_trade_brief
    from futuresfund.desk_chat import answer, facts_for
    from futuresfund.llm import answer_chat
    from futuresfund.roster import ROSTER

    direct = answer(board, name, message)
    if direct:
        return direct
    view = book_snapshot()
    asked = message.lower()
    trade_detail = ""
    if any(word in asked for word in ("stop", "take profit", "take-profit", "open trade", "current trade")):
        trade_detail = open_trade_brief(view)
    names = ", ".join(agent["name"] for agent in ROSTER)
    head = (
        f"You are {name} on this futures desk. A person asked you something. "
        "Answer the question that was asked, directly, in the first sentence. Do not summarize the desk unless asked to. "
        "Use the facts and the firm record below. If a number is not there, say you do not have that number. "
        "Do not invent a profit, a drawdown, a trade count, or an open position. "
        "Do not place an order. Do not debate whether a trade should have been taken. "
        "Do not write a To: line. "
        f"The desks are: {names}.\n\n"
        f"Question: {message[:1200]}\n\n"
        f"Facts for this question:\n{facts_for(board, message)}\n\n"
        + (f"Open trade detail:\n{trade_detail}\n\n" if trade_detail else "")
    )
    # The chat model reads about 3500 characters. The question and the facts come first; the record fills the rest.
    room = max(600, CHAT_PROMPT_LIMIT - len(head) - 40)
    record = firm_record(view)
    if len(record) > room:
        record = record[: room - 1].rstrip() + "…"
    prompt = f"{head}Firm record:\n{record}\n\nAnswer the question: {message[:300]}"
    return answer_chat(name, prompt, board=board) or "I have nothing to add."


def _relay(speaker: str, text: str) -> None:
    """One written handoff. The next desk answers once and does not hand it on again."""
    target = None
    note: list[str] = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if target is None and stripped.lower().startswith("to:"):
            target = _agent_name(stripped.split(":", 1)[1])
            continue
        if target and stripped:
            note.append(stripped)
    if not target or target == speaker or not note:
        return
    from futuresfund.discuss import hand_report

    handed = " ".join(note)[:500]
    hand_report(board, speaker, target, handed)
    from futuresfund.crew import get_crew

    reply = get_crew(board).run(
        target,
        f"Reading a note from {speaker}",
        lambda: _ask_agent(target, f"{speaker} handed you this written report: {handed}"),
        during_stop=True,
    )
    if not reply:
        return
    board.post(target, reply, kind="chat", channel=speaker)
    if target != speaker:
        board.post(target, reply, kind="chat", channel=target)


@app.on_event("shutdown")
def _shutdown():
    """The desk is going down (a restart or a deploy). Research is told first, so a stage cut off here is an
    interruption that resumes, not an engine fault that counts against its resumes. The research-on marker
    stays, so research starts again on the next boot."""
    board.cancel.set()
    time.sleep(3)


def _warm_candidates() -> None:
    try:
        from futuresfund import weekly_blend

        weekly_blend.remember(weekly_blend.candidates())
    except Exception:
        traceback.print_exc()


@app.on_event("startup")
def _startup():
    # The research threads keep Python busy, and each file look of a request waited for a turn of every one of them. With
    # turns of 1 ms in place of 5 a small request takes 0.08 s, not 0.34; the busy threads lose a tenth (2026-12-24).
    sys.setswitchinterval(0.001)
    from futuresfund.crew import get_crew
    from futuresfund.engine_workers import start_engines
    from futuresfund.learn import load_hold
    from futuresfund import acceptance_guard

    # First, before anything at startup can save the book: on 2026-11-26 a save within seconds of the desk
    # starting dropped the owner's acceptance criteria. The guard keeps them and logs the code that tried.
    acceptance_guard.supervise(board)
    try:
        from futuresfund import script_trades

        # Live trades: a position left open past 4pm ET is closed and emailed as a missed alert (owner, 2026-11-26).
        script_trades.supervise()
    except Exception as exc:
        board.post("Systems Administrator", f"The 4pm close of live trades could not start: {exc}", kind="error", channel="Systems Administrator")
    try:
        from futuresfund import notifications

        # The Notifications page's emails: new library strategies, five days of winning trades (owner, 2026-11-27).
        notifications.supervise()
    except Exception as exc:
        board.post("Systems Administrator", f"The notification emails could not start: {exc}", kind="error", channel="Systems Administrator")
    try:
        from futuresfund import yahoo_bars

        # Yahoo's 5-minute bars for every instrument, four times a day, so a hole in the alert feed is covered while
        # Yahoo still has those days (owner, 2026-12-17: "can we fill this data hole").
        yahoo_bars.supervise(board)
    except Exception as exc:
        board.post("Systems Administrator", f"The Yahoo bar pull could not start: {exc}", kind="error", channel="Systems Administrator")
    try:
        from futuresfund import volume_clock

        # The volume clock: when each instrument is busy, measured ten minutes after the start and weekly, so the
        # search keeps a script's windows inside the busy hours and the library page shows them (owner, 2026-12-18).
        volume_clock.supervise(board)
    except Exception as exc:
        board.post("Systems Administrator", f"The volume clock could not start: {exc}", kind="error", channel="Systems Administrator")
    try:
        from futuresfund import library_week

        # The weekly re-measure of every library row on the newest year with its exact values; a row under the bar
        # is re-opened for a values-only search (owner, 2026-12-18).
        library_week.supervise(board)
    except Exception as exc:
        board.post("Systems Administrator", f"The weekly library re-measure could not start: {exc}", kind="error", channel="Systems Administrator")
    if load_hold():
        board.set_hold_new(True)
    start_engines()
    get_crew(board)
    threading.Thread(target=scheduler, args=(board,), daemon=True, name="futures-scheduler").start()
    try:
        from futuresfund.questions import start as start_questions

        # The Portfolio Manager's question outbox and inbox. FUTURES_MAIL_OFF keeps them off.
        start_questions(board)
    except Exception:
        traceback.print_exc()
    from futuresfund.ninjatrader import start_listener

    start_listener(board)
    from futuresfund.live_trading import resume
    from futuresfund.trading_engine import start_trading_engines

    start_trading_engines()
    resume(board)
    from futuresfund import account_trader

    account_trader.supervise(board)

    def _boot():
        from futuresfund.discuss import load_chart_file
        from futuresfund.research import load_bars

        try:
            from futuresfund.learn import chart_progress

            chart_progress()
        except Exception:
            traceback.print_exc()

        if _RESEARCH_ON.exists():
            try:
                start_run()
            except Exception:
                traceback.print_exc()

        try:
            from futuresfund.tunnel import supervise

            supervise(board)
        except Exception as exc:
            board.post("Systems Administrator", f"The phone address could not be watched: {exc}", kind="error", channel="Systems Administrator")
        try:
            from futuresfund import alert_watch

            # Five open-market minutes with no TradingView alert: the portfolio manager emails the alert address.
            alert_watch.supervise(board)
        except Exception as exc:
            board.post("Systems Administrator", f"The TradingView alerts could not be watched: {exc}", kind="error", channel="Systems Administrator")
        try:
            from futuresfund import news_feed

            # Market news scored for NQ, ES and gold, the move after it, big moves and calendar warnings (owner, 2026-12-10).
            news_feed.supervise(board)
            # The research notes are parsed once here, so the first click on a script does not wait 80 seconds for it.
            threading.Thread(target=_warm_candidates, daemon=True, name="warm-candidates").start()
        except Exception as exc:
            board.post("Systems Administrator", f"The market news feed could not start: {exc}", kind="error", channel="Systems Administrator")
        try:
            from futuresfund import weekly_blend

            # Its own workflow: measures the profitable backtested strategies and blends them, apart from research.
            weekly_blend.supervise(board)
        except Exception as exc:
            board.post("Systems Administrator", f"The weekly blends could not start: {exc}", kind="error", channel="Systems Administrator")
        try:
            from futuresfund import eval_blend

            # The Evaluation researcher: blends for +$6,000 within 30 days on a 100k evaluation, on its own.
            eval_blend.supervise(board)
        except Exception as exc:
            board.post("Systems Administrator", f"The evaluation blends could not start: {exc}", kind="error", channel="Systems Administrator")
        try:
            from futuresfund import trend_blend

            # The Trend researcher: current reruns with each trade's side, the market trend and the trend blends.
            trend_blend.supervise(board)
        except Exception as exc:
            board.post("Systems Administrator", f"The trend blends could not start: {exc}", kind="error", channel="Systems Administrator")
        try:
            from futuresfund import streak_search

            # The Streak researcher: the versions that won every trade for the most weeks in a row (owner, 2026-12-11).
            streak_search.supervise(board)
        except Exception as exc:
            board.post("Systems Administrator", f"The streak search could not start: {exc}", kind="error", channel="Systems Administrator")
        try:
            from futuresfund import confluence

            # The Confluence researcher: checklists where several strategies' signals agree (owner, 2026-12-14).
            confluence.supervise(board)
        except Exception as exc:
            board.post("Systems Administrator", f"The confluence search could not start: {exc}", kind="error", channel="Systems Administrator")
        try:
            from futuresfund import acceptance_guard

            # The acceptance criteria change only from the strategy library page: any other change is put back,
            # logged and emailed with why (owner, 2026-11-26).
            acceptance_guard.supervise(board)
        except Exception as exc:
            board.post("Systems Administrator", f"The acceptance criteria could not be guarded: {exc}", kind="error", channel="Systems Administrator")
        try:
            from futuresfund import memory_watch

            # Low memory, or research that stopped moving: the Systems Administrator posts and emails once.
            memory_watch.supervise(board)
        except Exception as exc:
            board.post("Systems Administrator", f"The desk's memory could not be watched: {exc}", kind="error", channel="Systems Administrator")
        count = load_chart_file()
        stored = len(load_bars())
        if count:
            board.post(
                "System",
                f"Loaded {count} bars from the 15-minute ES file. Ingestion adds the next TradingView alert onto this series.",
                kind="system",
                channel="headquarters",
            )
        elif stored:
            board.post(
                "System",
                f"Keeping {stored} bars. Ingestion adds the next TradingView alert, and the next meeting discusses that series.",
                kind="system",
                channel="headquarters",
            )
        bars_on_disk = stored or count
        from futuresfund.roster import CHART_DESKS, engine_layout

        developer = CHART_DESKS[0]["developer"]
        board.post(
            developer,
            f"Orders fill at the bar close of the full-size chart. A stop can fill inside a later bar. Slippage is one tick. {_micro_rules()}",
            kind="report",
            channel=developer,
        )
        board.post(
            "Systems Administrator",
            f"This desk is running on this machine with {bars_on_disk} bars loaded. Ingestion appends each TradingView alert. Prop-firm mail is posted to this desk. There is no exchange co-location.",
            kind="report",
            channel="Systems Administrator",
        )
        board.post(
            "Compliance & Operations",
            "New risk stops at 4:45pm ET, 15 minutes before the 5:00pm ET futures halt. "
            "Open contracts are flattened until 6:00pm ET. The trailing drawdown and any daily loss limit stated by the prop firm are enforced with the systems administrator.",
            kind="report",
            channel="Compliance & Operations",
        )
        board.post(
            "System",
            f"Processing is stopped. Press Start to run the Pine scripts. Each agent has their own thread. {engine_layout()} The engines share a pool of worker processes, one backtest per worker at a time. The strategy developers write new scripts from scratch the whole time research is running, and engine 4 develops them. A new library strategy is learned before the next script. The systems administrator serves the library and the other desk requests.",
            kind="system",
            channel="headquarters",
        )
        from futuresfund.crew import get_crew
        from futuresfund.llm import ensure_agent_models

        ensure_agent_models()
        get_crew(board)
        from futuresfund.indicators import seed

        held = seed()
        board.post(
            "Systems Administrator",
            f"The indicator library holds {held} indicators: the built-in ones the engine runs and the ones our scripts calculate. Every desk can read it.",
            kind="report",
            channel="Systems Administrator",
        )
        _rerank_notes_if_needed()
        _point_headquarters()
        _refold_library_if_needed()
        _recheck_library_if_stale()
        _start_recent_checks()
        start_checks(force=True)

    threading.Thread(target=_boot, daemon=True, name="futures-boot").start()


def _micro_rules() -> str:
    """How research counts and ranks a result, in two sentences, with the numbers saved on the strategy library page."""
    from futuresfund import micro_account

    numbers = micro_account.settings()
    return (
        f"A script's signals come from the full-size chart, and its trades are counted on the micro at "
        f"${numbers['micro_commission']:,.2f} a side. The size is solved, not searched: the most micros, up to "
        f"{numbers['max_micros']}, that keep the risk on one trade at or under ${numbers['risk_cap']:,.0f} and the "
        f"drawdown at or under ${numbers['max_fall']:,.0f}, and results are ranked by profit / drawdown."
    )


def _point_headquarters() -> None:
    """Headquarters follows the best finished study under the objective until a meeting decides."""
    from futuresfund.strategy import absorb_research_notes

    try:
        absorb_research_notes()
    except Exception as exc:
        board.post("Chart researcher", f"Headquarters could not be pointed at the best study: {exc}", kind="error", channel="Chart researcher")


def _rerank_notes_if_needed() -> None:
    """Studies finished under an older objective get their best result chosen again under objective.py."""
    from futuresfund.learn import rerank_notes
    from futuresfund.objective import short

    try:
        changed = rerank_notes()
    except Exception as exc:
        board.post("Chart researcher", f"The finished studies could not be ranked again: {exc}", kind="error", channel="Chart researcher")
        return
    if changed:
        board.post(
            "Chart researcher",
            f"The research objective: {short().rstrip('.')}. {changed} finished studies had their best result "
            "chosen again under it. The trials are unchanged; only which attempt counts as best moved.",
            kind="report",
            channel="Chart researcher",
        )


def _refold_library_if_needed() -> None:
    """A shelf folded under an older objective is read again from the notes under objective.py."""
    from futuresfund.library import refold_if_needed

    try:
        changed = refold_if_needed()
    except Exception as exc:  # the shelf is not worth a failed boot
        board.post("Systems Administrator", f"The strategy library could not be refolded: {exc}", kind="error", channel="Systems Administrator")
        return
    if changed:
        board.post(
            "Systems Administrator",
            "The strategy library was refolded from the research notes. On each contract and chart a script keeps the run that meets the acceptance boxes, "
            f"the library trade count included, with the highest profit / drawdown. {_micro_rules()} "
            "Two or three trades stays off the shelf. Engine 4 measures each row again next.",
            kind="report",
            channel="Systems Administrator",
        )


_RECENT_RUN = threading.Lock()
# Hour and minute, New York, of the daily recent market check: after the 16:00 close, while the desk is flat.
RECENT_CHECK_AT = (16, 10)


def _run_recent_check() -> None:
    """The recent market check of every library strategy (owner, 2026-12-16), reported on the board."""
    from futuresfund.library import RECENT_DAYS, recheck_recent

    if not _RECENT_RUN.acquire(blocking=False):
        return
    try:
        counts = recheck_recent()
    except Exception as exc:  # the board reports it, the desk keeps running
        board.post("Systems Administrator", f"The recent market check of the library stopped: {exc}", kind="report", channel="Systems Administrator")
        return
    finally:
        _RECENT_RUN.release()
    days = " and ".join(str(day) for day in RECENT_DAYS)
    board.post(
        "Systems Administrator",
        f"The library strategies were run again on the last {days} days with their filed inputs: "
        f"{counts['Holding up']} holding up, {counts['Slipping']} slipping (the last 30 days lost), "
        f"{counts['Failing']} failing (the 90 days lost), {counts['Not measured']} not measured. The Last 30 / 90 days column has each one.",
        kind="report",
        channel="Systems Administrator",
    )


def _start_recent_checks() -> None:
    """Run the recent market check once a day at RECENT_CHECK_AT New York, and at start when the last one is a day old."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from futuresfund.library import recent_results

    def loop() -> None:
        stamps = [str(item.get("checked_at") or "") for item in recent_results().values()]
        if not stamps or max(stamps) < (datetime.now(ZoneInfo("America/New_York")) - timedelta(hours=20)).strftime("%Y-%m-%d %H:%M"):
            _run_recent_check()
        while True:
            now = datetime.now(ZoneInfo("America/New_York"))
            due = now.replace(hour=RECENT_CHECK_AT[0], minute=RECENT_CHECK_AT[1], second=0, microsecond=0)
            if due <= now:
                due += timedelta(days=1)
            time.sleep(max(60.0, (due - now).total_seconds()))
            _run_recent_check()

    threading.Thread(target=loop, daemon=True, name="library-recent").start()


@app.post("/api/library/recent")
def library_recent_now():
    """Start the recent market check of the library now; the board reports when it is done."""
    if _RECENT_RUN.locked():
        return {"started": False, "detail": "The recent market check is already running."}
    threading.Thread(target=_run_recent_check, daemon=True, name="library-recent-now").start()
    return {"started": True}


def _recheck_library_if_stale() -> None:
    """Library rows measured on an older engine are measured again on engine 4 when the desk starts."""
    from futuresfund.library import LIBRARY_ENGINE, index_engine, recheck_library

    if index_engine() == LIBRARY_ENGINE:
        return
    board.post(
        "Systems Administrator",
        "The strategy library was measured on an older engine. Engine 4 is measuring each row again on PineTS.",
        kind="report",
        channel="Systems Administrator",
    )
    result = recheck_library()
    board.post(
        "Systems Administrator",
        f"The strategy library was measured again from {result['tested_from']} ET. "
        f"{result['kept']} rows meet the acceptance boxes at their solved size on micros, each the highest profit / drawdown of its script on that contract and chart, "
        f"and {result['dropped']} left the shelf.",
        kind="report",
        channel="Systems Administrator",
    )

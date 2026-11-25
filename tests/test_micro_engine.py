"""A backtest on a full-size chart comes back counted on its micro; any other contract comes back as before."""

from __future__ import annotations

import pickle
import queue
import tempfile
import threading
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from futuresfund.micro_account import ROW_KEYS

SCRIPT = """//@version=6
strategy("Micro engine test")
length = input.int(10, "Length")
"""
PER_DAY = 8


def _as_run(stop: int | None):
    """A stand-in for script_as_run: the text PineTS is handed, with this dollar stop on the chart (or none)."""
    line = f'stop_dollars = input.int({stop}, "Stop ($)", minval=50, maxval=1500)\n' if stop is not None else ""
    return lambda source, inputs, root="ES", **_kept: SCRIPT + line


def _bars() -> list[dict]:
    """Two weeks of sessions, Monday 2026-01-05 to Friday 2026-01-16: eight 15-minute bars a day from 10:00 New York."""
    rows = []
    monday = datetime(2026, 1, 5, 15, 0, tzinfo=timezone.utc)
    price = 6000.0
    for day in (0, 1, 2, 3, 4, 7, 8, 9, 10, 11):
        base = int((monday + timedelta(days=day)).timestamp())
        for index in range(PER_DAY):
            # Every third bar opens a point under the close before it.
            price += 0.5 if index % 3 else -0.75
            rows.append({"t": base + index * 900, "o": price - 0.25, "h": price + 1, "l": price - 1, "c": price, "v": 10 + index})
    return rows


def _es_trade(bars, session: int, entry: float, leave: float, worst: float, best: float, signal: str, last: int = 5) -> dict:
    """One long contract as PineTS lists it on ES: $50 a point and $5.50 a side, in on bar 1 of that session."""
    opened, closed = bars[session * PER_DAY + 1], bars[session * PER_DAY + last]
    return {
        "entry_time": opened.when.strftime("%Y-%m-%d %H:%M"),
        "exit_time": closed.when.strftime("%Y-%m-%d %H:%M"),
        "side": "long", "entry_price": entry, "exit_price": leave, "size": 1,
        "pnl": round((leave - entry) * 50.0 - 11.0, 2),
        "entry_signal": "Long", "exit_signal": signal,
        "adverse": worst - 5.5, "favorable": best - 5.5,
    }


def _four(source, bars, timeframe, root, candles_key=None):
    """A stand-in for run_pinets: win $989, lose $711, win $989 in the first week, lose $711 in the second."""
    return [
        _es_trade(bars, 0, 6000.0, 6020.0, -100.0, 1000.0, "Target"),
        _es_trade(bars, 1, 6000.0, 5986.0, -700.0, 50.0, "Stop"),
        _es_trade(bars, 2, 6000.0, 6020.0, -200.0, 1000.0, "Target"),
        _es_trade(bars, 7, 6000.0, 5986.0, -700.0, 0.0, "Stop"),
    ]


def _gapped(source, bars, timeframe, root, candles_key=None):
    """One losing trade whose stop filled at the open of a bar that opened a point under the last close."""
    leave = bars[1 * PER_DAY + 6].o
    return [_es_trade(bars, 1, leave + 14.0, leave, -700.0, 0.0, "Stop", last=6)]


def _none(source, bars, timeframe, root, candles_key=None):
    return []


class _ThreadContext:
    """Stands in for the spawn context: a worker is a thread of this process, so the PineTS stand-in and the
    temp book reach it. The worker's own code and the desk's hand-off are the real ones."""

    Queue = queue.Queue

    @staticmethod
    def RawValue(kind, value):
        return types.SimpleNamespace(value=value)

    class Process(threading.Thread):
        pid = 0

        def terminate(self):
            pass


class _TempBook(unittest.TestCase):
    """The sizing numbers come from a book in a temp folder, where nothing is saved: the defaults."""

    def setUp(self):
        from futuresfund import book as bookmod

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(bookmod, "BOOK_PATH", Path(folder.name) / "book.json")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run(self, pinets, instrument="ES", stop: int | None = 1000):
        from futuresfund import backtrader_engine as engine

        with mock.patch("futuresfund.pinets_engine.run_pinets", pinets), \
                mock.patch.object(engine, "script_as_run", _as_run(stop)):
            return engine.execute_script(SCRIPT, _bars(), "15m", {}, instrument, "micro", 1)


class MicroPricedRunTests(_TempBook):
    def test_an_es_run_comes_back_in_one_micro_dollars(self):
        from futuresfund.tv_broker import sharpe_ratio

        row = self._run(_four)
        # Each trade is a tenth of the move at $1.00 a side: $98, -$72, $98, -$72.
        self.assertEqual(row["net_profit"], 52.0)
        self.assertEqual(row["max_drawdown"], 93.0)
        self.assertEqual(row["dips"], [[0.0, 11.0], [98.0, 93.0]])
        self.assertEqual((row["trades"], row["wins"], row["win_rate"]), (4, 2, 50.0))
        self.assertEqual((row["gross_profit"], row["gross_loss"]), (196.0, 144.0))
        self.assertEqual((row["profit_factor"], row["profit_ratio"]), (1.361, 1.361))
        self.assertEqual((row["biggest_winner"], row["biggest_loser"], row["held_loser"]), (98.0, -72.0, -72.0))
        self.assertEqual(row["sharpe"], sharpe_ratio([98.0, -72.0, 98.0, -72.0], row["days"]))
        self.assertEqual(row["days"], 10)

    def test_every_later_figure_is_built_from_the_micro_trades(self):
        row = self._run(_four)
        self.assertEqual(row["exits"], [
            {"exit": "Target", "trades": 2, "pnl": 196.0, "favorable": 99.0, "adverse": -16.0},
            {"exit": "Stop", "trades": 2, "pnl": -144.0, "favorable": 1.5, "adverse": -71.0},
        ])
        self.assertEqual(row["clock"], {"10:00": [4, 52.0]})
        self.assertEqual(row["spans"]["7"], {"net_profit": -72.0, "trades": 1, "biggest_loser": -72.0, "held_loser": -72.0})
        self.assertEqual(row["spans"]["30"], {"net_profit": 52.0, "trades": 4, "biggest_loser": -72.0, "held_loser": -72.0})
        weekly = row["weekly"]
        self.assertEqual((weekly["weeks"], weekly["weeks_up"], weekly["weeks_down"]), (2, 1, 1))
        self.assertEqual((weekly["worst_week"], weekly["best_week"]), (-72.0, 124.0))
        self.assertEqual(weekly["by_week"], {"2026-01-05": 124.0, "2026-01-12": -72.0})

    def test_the_row_gains_exactly_the_micro_keys(self):
        row = self._run(_four)
        own = self._run(_four, instrument="MES")
        self.assertEqual(set(row) - set(own), set(ROW_KEYS))
        self.assertEqual(set(own) - set(row), set())
        self.assertEqual((row["signals_on"], row["trades_on"]), ("ES", "MES"))
        self.assertEqual((row["unit_contracts"], row["micro_commission"]), (1, 1.0))
        # A tenth of the $1,000 stop and both commissions.
        self.assertEqual(row["unit_risk"], 102.0)
        # What the TradingView tester shows for the same trades on the ES chart at one contract.
        self.assertEqual(row["full_size"], {"net_profit": 556.0, "max_drawdown": 916.5})
        # Four micros keep the risk on one trade at or under $500.
        self.assertEqual((row["micros"], row["risk"]), (4, 408.0))
        self.assertEqual(row["sized"], {"net_profit": 208.0, "max_drawdown": 372.0})
        self.assertEqual(row["ratio"], 0.255)

    def test_the_row_still_says_its_chart_and_the_stop_stays_in_full_size_dollars(self):
        row = self._run(_four)
        self.assertEqual((row["instrument"], row["timeframe"]), ("ES", "15m"))
        self.assertEqual(row["stop_dollars"], 1000.0)
        self.assertEqual((row["engine"], row["runner"], row["engine_slot"]), ("pinets", "pinets", 2))
        self.assertEqual(row["tested_through"], "2026-01-16 11:45")
        done = row["logs"][-1]
        self.assertIn("profit 52.0  drawdown 93.0  on one MES a contract  (ES at full size: profit 556.0  drawdown 916.5)", done)

    def test_a_price_jump_is_marked_at_full_size_and_then_counted_on_the_micro(self):
        row = self._run(_gapped)
        self.assertEqual(row["full_size"]["net_profit"], -711.0)
        self.assertEqual(row["biggest_loser"], -72.0)
        # The bar opened one ES point ($50) past the last close: $5 of the micro's loss was the jump.
        self.assertEqual(row["held_loser"], -67.0)
        self.assertEqual(row["spans"]["30"]["held_loser"], -67.0)

    def test_a_run_with_no_trades_is_still_a_finished_micro_row(self):
        row = self._run(_none)
        self.assertEqual((row["net_profit"], row["max_drawdown"], row["trades"]), (0.0, 0.0, 0))
        self.assertEqual((row["trades_on"], row["unit_risk"], row["micros"]), ("MES", 102.0, 4))
        self.assertEqual(row["full_size"], {"net_profit": 0.0, "max_drawdown": 0.0})


class StopBeforeSizeTests(_TempBook):
    def test_the_size_follows_the_stop_the_run_was_set_to(self):
        row = self._run(_four, stop=1250)
        self.assertEqual(row["stop_dollars"], 1250.0)
        self.assertEqual(row["unit_risk"], 127.0)
        self.assertEqual((row["micros"], row["risk"]), (3, 381.0))

    def test_a_run_with_no_dollar_stop_is_sized_on_its_largest_loss(self):
        row = self._run(_four, stop=None)
        self.assertIsNone(row["stop_dollars"])
        self.assertEqual(row["unit_risk"], 72.0)
        self.assertEqual(row["micros"], 6)

    def test_the_stop_is_read_before_the_trades_are_priced(self):
        from futuresfund import micro_account

        with mock.patch.object(micro_account, "price_run", wraps=micro_account.price_run) as priced:
            self._run(_four, stop=1250)
        priced.assert_called_once()
        trades, instrument, stop = priced.call_args.args
        self.assertEqual((instrument, stop), ("ES", 1250.0))
        # The engine hands over its own full-size trades.
        self.assertEqual([trade["pnl"] for trade in trades], [989.0, -711.0, 989.0, -711.0])


class OwnContractTests(_TempBook):
    def test_an_mes_run_is_unchanged(self):
        from futuresfund.script_diagnosis import exit_summary
        from futuresfund.tv_broker import tv_metrics

        trades = _four(SCRIPT, _chart_bars(), "15m", "MES")
        row = self._run(_four, instrument="MES")
        for key in ROW_KEYS:
            self.assertNotIn(key, row)
        figures = tv_metrics(trades)
        for key in figures:
            if key != "sharpe":
                self.assertEqual(row[key], figures[key], key)
        # The trades' own dollars, as PineTS listed them.
        self.assertEqual((row["net_profit"], row["max_drawdown"], row["biggest_loser"]), (556.0, 916.5, -711.0))
        self.assertEqual(row["exits"], exit_summary(trades))
        self.assertEqual(row["clock"], {"10:00": [4, 556.0]})
        self.assertEqual(row["weekly"]["by_week"], {"2026-01-05": 1267.0, "2026-01-12": -711.0})
        self.assertEqual((row["stop_dollars"], row["instrument"], row["timeframe"]), (1000.0, "MES", "15m"))
        self.assertNotIn("on one", row["logs"][-1])

    def test_a_root_with_no_micro_on_the_desk_is_unchanged(self):
        row = self._run(_four, instrument="QO")
        self.assertEqual(row["net_profit"], 556.0)
        self.assertEqual(set(ROW_KEYS) & set(row), set())

    def test_an_error_row_is_unchanged(self):
        from futuresfund.pinets_engine import PineTSError

        def broken(source, bars, timeframe, root, candles_key=None):
            raise PineTSError("no such function")

        row = self._run(broken)
        self.assertEqual(row, {
            "engine": "pinets",
            "runner": "pinets",
            "error": "The script stopped in PineTS: no such function",
            "fatal": True,
            "script_error": False,
            "net_profit": None,
            "max_drawdown": None,
            "trades": 0,
            "timeframe": "15m",
            "instrument": "ES",
            "logs": ["STOP   PineTS  micro  the script stopped: no such function"],
        })


class WorkerTests(_TempBook):
    """The row is the same whether it ran in a worker or in this process."""

    def test_a_worker_hands_back_the_whole_micro_row(self):
        from futuresfund import backtrader_engine as engine
        from futuresfund import engine_workers

        slot = engine.slot_for("15m", "ES")
        with mock.patch("futuresfund.pinets_engine.run_pinets", _four):
            local = engine.execute_script(SCRIPT, _bars(), "15m", {}, "ES", "micro worker", slot)
            local.pop("logs")
            with mock.patch.object(engine_workers.mp, "get_context", lambda kind: _ThreadContext()):
                desk = engine_workers.EngineDesk()
                desk.start()
            try:
                remote = desk.run(slot, SCRIPT, _bars(), "15m", {}, "ES", "micro worker", None, "START  PineTS  micro worker")
            finally:
                desk.stop()
        for key in ROW_KEYS:
            self.assertIn(key, remote)
        self.assertEqual(remote["trades_on"], "MES")
        self.assertEqual(remote, local)
        # The result crosses to the desk on a process queue: it is plain data and comes back whole.
        self.assertEqual(pickle.loads(pickle.dumps(remote)), remote)
        # The engine card's last result says the size the dollars are at.
        card = engine.engine_status()[slot]["results"][-1]
        self.assertEqual(card["script"], "micro worker")
        for key in ROW_KEYS:
            self.assertEqual(card[key], remote[key], key)

    def test_a_run_in_this_process_puts_the_same_keys_on_the_engine_card(self):
        from futuresfund import backtrader_engine as engine

        slot = engine.slot_for("15m", "ES")
        with mock.patch("futuresfund.pinets_engine.run_pinets", _four), \
                mock.patch("futuresfund.engine_workers.active_desk", lambda: None):
            row = engine.run_script(SCRIPT, _bars(), "15m", {}, None, "ES", "micro inline", slot)
        self.assertNotIn("logs", row)
        card = engine.engine_status()[slot]["results"][-1]
        self.assertEqual(card["script"], "micro inline")
        self.assertEqual((card["net_profit"], card["trades_on"], card["micros"]), (row["net_profit"], "MES", row["micros"]))
        for key in ROW_KEYS:
            self.assertEqual(card[key], row[key], key)

    def test_a_result_on_its_own_contract_adds_nothing_to_the_engine_card(self):
        from futuresfund import backtrader_engine as engine

        engine.record_engine_result(0, {"script": "Own contract", "net_profit": 120.0, "max_drawdown": 40.0, "trades": 3})
        card = engine.engine_status()[0]["results"][-1]
        self.assertEqual(card["script"], "Own contract")
        self.assertEqual(set(ROW_KEYS) & set(card), set())


def _chart_bars():
    """The test bars as the engine hands them to PineTS."""
    from futuresfund.backtrader_engine import _bars_from

    return _bars_from(_bars())



# Counting on the micro is switched off on the desk (micro_account.COUNT_ON_MICRO, owner 2026-11-12).
# These tests keep checking that switchable workflow, so they turn it on for this module.
_SAVED_SWITCH = None


def setUpModule():
    global _SAVED_SWITCH
    from futuresfund import micro_account

    _SAVED_SWITCH = micro_account.COUNT_ON_MICRO
    micro_account.COUNT_ON_MICRO = True


def tearDownModule():
    from futuresfund import micro_account

    micro_account.COUNT_ON_MICRO = _SAVED_SWITCH


if __name__ == "__main__":
    unittest.main()

"""The Live trades page tracks the scripts' TradingView trades and never sends an order (owner, 2026-11-14)."""

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from futuresfund import script_trades

ALERT = """key=NOT-A-REAL-KEY;
command=place;
account=PAAPEX4415870000007,APEX4415870000061;
instrument=MNQZ2026;
action=buy;
qty=5;
order_type=market;
tif=day;
sync_strategy=true;
market_position=long;
prev_market_position=flat;
out_of_sync=flatten;
"""

START = datetime(2026, 11, 16, 15, 0, tzinfo=timezone.utc)


def alert(action, position, previous, extra=""):
    return (ALERT.replace("action=buy", f"action={action}")
            .replace("market_position=long;", f"market_position={position};", 1)
            .replace("prev_market_position=flat", f"prev_market_position={previous}") + extra)


class ScriptTradesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "script_trades.json"
        self.price = [20000.0]
        for patch in (
            mock.patch.object(script_trades, "PATH", self.path),
            mock.patch.object(script_trades, "latest_price", lambda root: (self.price[0], START.isoformat())),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_parse_drops_the_crosstrade_key_and_reads_both_accounts(self):
        parsed = script_trades.parse(ALERT)
        self.assertEqual(parsed["accounts"], ["PAAPEX4415870000007", "APEX4415870000061"])
        self.assertEqual(parsed["root"], "MNQ")
        self.assertEqual(parsed["target"], 5)
        self.assertNotIn("NOT-A-REAL-KEY", str(parsed))
        self.assertIn("key=(hidden)", script_trades.redact(ALERT))

    def test_an_account_that_does_not_trade_silver_opens_nothing_in_it(self):
        # Owner, 2026-11-25: one alert names all three accounts, but Tradeify rejects SIL (its limit is 0).
        for name in ("PAAPEX4415870000007", "APEX4415870000061"):
            script_trades.add_account(name, 50000)
        with script_trades._LOCK:
            data = script_trades._load()
            data["accounts"]["APEX4415870000061"]["not_traded"] = ["SIL"]
            script_trades._save(data)
        self.assertEqual(script_trades.not_traded({"not_traded": ["SIL"]}), {"SIL", "SI"})
        silver = ALERT.replace("instrument=MNQZ2026", "instrument=SILZ2026").replace("qty=5", "qty=1")
        script_trades.record(silver, START)
        script_trades.record(ALERT, START)
        held = {(row["account"], row["root"]) for row in script_trades.view(START + timedelta(seconds=30))["positions"]}
        self.assertEqual(held, {("PAAPEX4415870000007", "SIL"), ("PAAPEX4415870000007", "MNQ"), ("APEX4415870000061", "MNQ")})

    def test_a_long_then_flat_is_one_closed_trade_per_account(self):
        result = script_trades.record(ALERT, START)
        self.assertFalse(result["sent"])
        self.price[0] = 20010.0
        seen = script_trades.view(START + timedelta(seconds=30))
        self.assertEqual([row["pnl"] for row in seen["positions"]], [100.0, 100.0])  # 10 points x 5 MNQ x $2
        self.price[0] = 19990.0
        script_trades.record(alert("sell", "flat", "long"), START + timedelta(minutes=5))
        seen = script_trades.view(START + timedelta(minutes=6))
        self.assertEqual(seen["positions"], [])
        self.assertEqual(sorted(trade["pnl"] for trade in seen["trades"]), [-100.0, -100.0])
        self.assertNotIn("NOT-A-REAL-KEY", self.path.read_text(encoding="utf-8"))

    def test_combined_drawdown_keeps_the_fall_inside_an_open_trade(self):
        script_trades.record(ALERT, START)
        self.price[0] = 20020.0
        script_trades.view(START + timedelta(seconds=10))  # both accounts up $200: the combined peak is $400
        self.price[0] = 19990.0
        script_trades.record(alert("sell", "flat", "long"), START + timedelta(minutes=5))
        combined = script_trades.view(START + timedelta(minutes=6))["combined"]
        self.assertEqual(combined["profit"], -200.0)
        self.assertEqual(combined["peak"], 400.0)
        self.assertEqual(combined["max_drawdown"], 600.0)
        self.assertEqual(combined["drawdown_now"], 600.0)

    def test_a_reversal_closes_the_long_and_opens_the_short(self):
        script_trades.record(ALERT, START)
        self.price[0] = 20005.0
        script_trades.record(alert("sell", "short", "long"), START + timedelta(minutes=2))
        seen = script_trades.view(START + timedelta(minutes=3))
        self.assertEqual({row["side"] for row in seen["positions"]}, {"short"})
        self.assertEqual({row["entry"] for row in seen["positions"]}, {20005.0})
        self.assertEqual(sorted(trade["pnl"] for trade in seen["trades"]), [50.0, 50.0])

    def test_alert_price_and_strategy_name_are_used(self):
        script_trades.record(ALERT + "price=20100.25;\nstrategy=NQ 2 min EMA VWMA Cross;\ntimeframe=2;", START)
        seen = script_trades.view(START)
        self.assertEqual({row["entry"] for row in seen["positions"]}, {20100.25})
        self.assertEqual(seen["strategies"][0]["strategy"], "NQ 2 min EMA VWMA Cross")
        self.assertEqual(seen["charts"][0]["timeframe"], "2m")

    def test_a_flat_alert_with_nothing_open_changes_nothing(self):
        script_trades.record(alert("sell", "flat", "flat"), START)
        seen = script_trades.view(START)
        self.assertEqual((seen["positions"], seen["trades"]), ([], []))

    def test_bad_alerts_are_refused(self):
        with self.assertRaises(ValueError):
            script_trades.parse("command=place;instrument=MNQZ2026;market_position=long;qty=1")
        with self.assertRaises(ValueError):
            script_trades.parse("account=A;instrument=XYZ;market_position=long;qty=1")
        with self.assertRaises(ValueError):
            script_trades.parse("account=A;instrument=MNQZ2026;market_position=sideways;qty=1")

    def test_only_listed_accounts_are_tracked_once_any_is_listed(self):
        script_trades.add_account("PAAPEX4415870000007", 50127.42, "NQ 2 min EMA VWMA Cross")
        result = script_trades.record(ALERT, START)
        self.assertEqual(result["skipped"], ["APEX4415870000061"])
        self.price[0] = 20010.0
        seen = script_trades.view(START)
        self.assertEqual([row["account"] for row in seen["positions"]], ["PAAPEX4415870000007"])
        row = seen["accounts"][0]
        self.assertEqual((row["balance"], row["equity"], row["profit"]), (50127.42, 50227.42, 100.0))
        self.assertEqual(row["scripts"], "NQ 2 min EMA VWMA Cross")

    def test_a_listed_account_with_no_trades_still_shows(self):
        script_trades.add_account("TDFYG100977590920", 99644.08)
        row = script_trades.view(START)["accounts"][0]
        self.assertEqual((row["account"], row["equity"], row["trades"]), ("TDFYG100977590920", 99644.08, 0))

    def test_removing_an_account_hides_its_trades_and_adding_it_back_shows_them(self):
        script_trades.add_account("PAAPEX4415870000007")
        script_trades.add_account("APEX4415870000061")
        script_trades.record(ALERT, START)
        self.assertTrue(script_trades.remove_account("APEX4415870000061"))
        self.assertFalse(script_trades.remove_account("APEX4415870000061"))
        self.assertEqual([row["account"] for row in script_trades.view(START)["positions"]], ["PAAPEX4415870000007"])
        script_trades.add_account("APEX4415870000061")
        self.assertEqual(len(script_trades.view(START)["positions"]), 2)

    def test_bad_account_names_are_refused(self):
        for name in ("", "A,B", "A;B"):
            with self.assertRaises(ValueError):
                script_trades.add_account(name)
        with self.assertRaises(ValueError):
            script_trades.add_account("A", -5)

    def test_a_pasted_message_adds_its_chart_and_drops_the_key(self):
        script_trades.add_account("PAAPEX4415870000007")
        message = ALERT.replace("instrument=MNQZ2026", "instrument=YMZ2026").replace(
            "account=PAAPEX4415870000007,APEX4415870000061", "account=PAAPEX4415870000007,TDFYG100977590920")
        chart = script_trades.add_chart(message)
        self.assertEqual(chart["root"], "YM")
        self.assertEqual(chart["untracked"], ["TDFYG100977590920"])
        self.assertNotIn("NOT-A-REAL-KEY", self.path.read_text(encoding="utf-8"))
        charts = script_trades.view(START)["charts"]
        self.assertEqual([row["root"] for row in charts], ["YM"])
        self.assertTrue(charts[0]["added"])

    def test_a_typed_contract_adds_its_chart_and_it_can_be_removed(self):
        self.assertEqual(script_trades.add_chart("ym", "5m")["timeframe"], "5m")
        self.assertTrue(script_trades.remove_chart("YM"))
        self.assertFalse(script_trades.remove_chart("YM"))
        self.assertEqual(script_trades.view(START)["charts"], [])
        with self.assertRaises(ValueError):
            script_trades.add_chart("instrument={{ticker}};")
        with self.assertRaises(ValueError):
            script_trades.add_chart("XYZ")

    def test_analytics_has_combined_strategy_and_account_series(self):
        script_trades.record(ALERT + "strategy=NQ 2 min EMA VWMA Cross;", START)
        self.price[0] = 20010.0
        script_trades.record(alert("sell", "flat", "long", "strategy=NQ 2 min EMA VWMA Cross;"), START + timedelta(minutes=5))
        self.price[0] = 20000.0
        script_trades.record(alert("sell", "short", "flat", "strategy=NQ 2 min EMA VWMA Cross;"), START + timedelta(minutes=10))
        self.price[0] = 20020.0
        script_trades.record(alert("buy", "flat", "short", "strategy=NQ 2 min EMA VWMA Cross;"), START + timedelta(minutes=15))
        view = script_trades.view(START + timedelta(minutes=20))
        analytics = view["analytics"]
        combined = analytics["combined"]
        self.assertEqual((combined["trades"], combined["wins"], combined["losses"]), (4, 2, 2))
        self.assertEqual(combined["closed_profit"], -200.0)  # two +$100 longs, two -$200 shorts
        self.assertEqual(combined["profit_factor"], 0.5)
        self.assertEqual(combined["max_drawdown"], 400.0)
        self.assertEqual(combined["days"], [{"day": "2026-11-16", "pnl": -200.0, "trades": 4}])
        self.assertEqual([row["name"] for row in analytics["strategies"]], ["NQ 2 min EMA VWMA Cross"])
        self.assertEqual([row["name"] for row in analytics["accounts"]], ["APEX4415870000061", "PAAPEX4415870000007"])
        self.assertEqual(analytics["accounts"][0]["short"], {"trades": 1, "pnl": -200.0})
        # Expectancy: the closed profit over the closed trades, for each strategy and in the strategy table.
        for entry in [analytics["combined"], *analytics["strategies"], *analytics["accounts"]]:
            if entry["trades"]:
                self.assertAlmostEqual(entry["expectancy"], round(entry["closed_profit"] / entry["trades"], 2))
        for row in view["strategies"]:
            self.assertAlmostEqual(row["expectancy"], round(row["realized"] / row["trades"], 2))
        # In R, 1R is the average losing trade: the alerts carry no stop.
        whole = analytics["combined"]
        self.assertAlmostEqual(whole["expectancy_r"], whole["expectancy"] / -whole["avg_loss"], places=2)


class ScriptTradeRouteTest(unittest.TestCase):
    def test_the_trades_hook_records_and_never_trades(self):
        from futuresfund import server

        request = mock.Mock()
        request.body = mock.AsyncMock(return_value=ALERT.encode())
        recorded = {"ok": True, "sent": False, "tracked": True, "price": 1.0, "price_note": "x",
                    "changes": [{"account": "A", "from": 0.0, "to": 5.0, "closed": None}]}
        with mock.patch.object(server, "webhook_token", return_value="tok"), \
             mock.patch.object(server, "handle_interval", side_effect=AssertionError("must not trade")), \
             mock.patch("futuresfund.crosstrade.send", side_effect=AssertionError("must not send"), create=True), \
             mock.patch.object(script_trades, "record", return_value=recorded) as record, \
             mock.patch.object(server.board, "post") as post:
            result = asyncio.run(server.script_trade_alert("tok", request))
        self.assertFalse(result["sent"])
        record.assert_called_once()
        self.assertNotIn("NOT-A-REAL-KEY", str(post.call_args_list))

    def test_a_trade_alert_sent_to_the_order_hook_is_tracked_and_never_traded(self):
        from futuresfund import server

        request = mock.Mock()
        request.body = mock.AsyncMock(return_value=ALERT.encode())
        recorded = {"ok": True, "sent": False, "tracked": True, "price": 1.0, "price_note": "x",
                    "changes": [{"account": "A", "from": 5.0, "to": 0.0, "closed": None}], "skipped": []}
        with mock.patch.object(server, "webhook_token", return_value="tok"), \
             mock.patch.object(server, "parse_alert", side_effect=AssertionError("must not read as an order")), \
             mock.patch.object(server, "handle_interval", side_effect=AssertionError("must not trade")), \
             mock.patch("futuresfund.alert_watch.note_alert"), \
             mock.patch.object(script_trades, "record", return_value=recorded) as record, \
             mock.patch.object(server.board, "post") as post:
            result = asyncio.run(server.tradingview("tok", request))
        self.assertFalse(result["sent"])
        record.assert_called_once()
        self.assertNotIn("NOT-A-REAL-KEY", str(post.call_args_list))

    def test_a_trade_alert_is_told_apart_from_a_candle_alert(self):
        self.assertTrue(script_trades.is_trade_alert(ALERT))
        self.assertTrue(script_trades.is_trade_alert(alert("sell", "flat", "long")))
        self.assertFalse(script_trades.is_trade_alert('{"ticker": "ES1!", "interval": "2", "open": 1, "close": 2}'))
        self.assertFalse(script_trades.is_trade_alert("desk-link-check"))
        self.assertFalse(script_trades.is_trade_alert(""))

    def test_the_order_hook_preview_hides_the_key(self):
        from futuresfund import server

        request = mock.Mock()
        request.body = mock.AsyncMock(return_value=ALERT.replace("prev_market_position=flat;", "").replace("market_position=long;", "").encode())
        with mock.patch.object(server, "webhook_token", return_value="tok"), \
             mock.patch.object(server, "parse_alert", side_effect=ValueError("stop here")), \
             mock.patch("futuresfund.alert_watch.note_alert"), \
             mock.patch.object(server.board, "log"), \
             mock.patch.object(server.board, "post") as post:
            with self.assertRaises(Exception):
                asyncio.run(server.tradingview("tok", request))
        self.assertTrue(post.call_args_list)
        self.assertNotIn("NOT-A-REAL-KEY", str(post.call_args_list))


def minutes(root, first, closes):
    epoch = int(first.timestamp() * 1000)
    return [{"root": root, "epoch": epoch + i * 60000, "o": c, "c": c} for i, c in enumerate(closes)]


class SamePriceTest(unittest.TestCase):
    """A micro reads its full-size contract's minute prices; a feed under the wrong name is skipped (owner, 2026-11-17)."""

    def feeds(self, rows):
        patch = mock.patch.object(script_trades, "_feeds", lambda: rows)
        patch.start()
        self.addCleanup(patch.stop)

    def test_mgc_reads_gold_and_not_a_dow_feed_named_gc(self):
        self.feeds({
            "GC": minutes("GC", START, [51480.0, 51489.0]),   # the Dow's alert under the GC name
            "YM": minutes("YM", START - timedelta(minutes=14), [51515.0]),
            "QO": minutes("QO", START, [3879.25, 3869.0]),
        })
        self.assertEqual(script_trades.price_source("MGC"), "QO")
        self.assertEqual(script_trades.latest_price("MGC")[0], 3869.0)
        # The Dow's prices kept coming under the GC name after YM's feed stopped: the micro Dow reads them.
        dow = {
            "YM": minutes("YM", START - timedelta(minutes=20), [51515.0]),
            "GC": minutes("GC", START - timedelta(minutes=6), [51536.0] + [51600.0] * 5 + [52400.0]),
            "QO": minutes("QO", START, [3879.25]),
        }
        self.feeds(dow)
        self.assertEqual(script_trades.price_source("MYM"), "GC")
        self.assertEqual(script_trades.latest_price("MYM")[0], 52400.0)
        self.assertEqual(script_trades.price_source("MGC"), "QO")
        # Only the GC feed for gold, and it carries the Dow: gold has no price rather than the Dow's.
        self.feeds({"YM": dow["YM"], "GC": dow["GC"]})
        self.assertIsNone(script_trades.price_source("MGC"))
        # GC moved back to a gold chart: the jump ends the Dow's prices there, and the Dow has no fresh price.
        self.feeds(dict(dow, GC=dow["GC"] + minutes("GC", START + timedelta(minutes=1), [3866.8, 3867.0])))
        self.assertEqual(script_trades.price_source("MGC"), "GC")
        self.assertEqual(script_trades.latest_price("MGC")[0], 3867.0)
        self.assertEqual(script_trades.price_source("MYM"), "YM")
        # Gold feeds that disagree for no known reason: no price rather than the wrong one.
        self.feeds({"GC": minutes("GC", START, [51480.0]), "QO": minutes("QO", START, [3879.25])})
        self.assertIsNone(script_trades.price_source("MGC"))
        self.assertEqual(script_trades.price_source("QO"), "QO")

    def test_a_micro_without_its_own_prices_reads_the_full_size_contract(self):
        self.feeds({"NQ": minutes("NQ", START, [27300.0, 27320.5])})
        self.assertEqual(script_trades.latest_price("MNQ")[0], 27320.5)
        self.feeds({"MNQ": minutes("MNQ", START, [27301.0]), "NQ": minutes("NQ", START, [27300.0])})
        self.assertEqual(script_trades.price_source("MNQ"), "MNQ")

    def test_a_trade_whose_alert_had_no_price_gets_the_minute_price_when_it_opened(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(script_trades, "PATH", Path(folder.name) / "script_trades.json")
        patch.start()
        self.addCleanup(patch.stop)
        self.feeds({})
        gold = ALERT.replace("instrument=MNQZ2026", "instrument=MGCZ2026").replace("qty=5", "qty=1")
        script_trades.record(gold, START)
        self.assertEqual([row["pnl"] for row in script_trades.view(START)["positions"]], [None, None])
        self.feeds({"QO": minutes("QO", START, [3879.25, 3875.0, 3869.0])})
        seen = script_trades.view(START + timedelta(minutes=2))
        self.assertEqual([row["entry"] for row in seen["positions"]], [3879.25, 3879.25])
        self.assertEqual([row["pnl"] for row in seen["positions"]], [-102.5, -102.5])   # 10.25 points x $10
        self.assertTrue(all(row["price_from"] == "QO" for row in seen["positions"]))

    def test_a_price_from_before_the_trade_opened_gives_no_profit_or_loss(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(script_trades, "PATH", Path(folder.name) / "script_trades.json")
        patch.start()
        self.addCleanup(patch.stop)
        self.feeds({"YM": minutes("YM", START - timedelta(days=10), [51515.0])})
        dow = ALERT.replace("instrument=MNQZ2026", "instrument=MYMZ2026").replace("qty=5", "qty=1")
        script_trades.record(dow + "price=51467;", START)
        self.assertEqual([row["pnl"] for row in script_trades.view(START)["positions"]], [None, None])


if __name__ == "__main__":
    unittest.main()


class DayCloseTest(ScriptTradesTest):
    """No trade is held past 4pm ET: the market is shut 4pm to 6pm (owner, 2026-11-26; 4:45pm before)."""

    def test_a_position_open_at_4pm_is_closed_there_and_the_missed_alert_is_emailed(self):
        script_trades.record(ALERT, START)  # 10:00am ET on Nov 16
        sent = []
        with mock.patch.object(script_trades, "price_at", lambda root, moment: 20020.0),                 mock.patch("futuresfund.mailer.send_report", side_effect=lambda body, subject="": sent.append((subject, body))):
            before = script_trades.view(START + timedelta(hours=5, minutes=55))  # 3:55pm ET
            self.assertEqual(len(before["positions"]), 2)
            self.assertEqual(script_trades.sweep(START + timedelta(hours=6, minutes=5)), 2)  # 4:05pm ET
            after = script_trades.view(START + timedelta(hours=7))
        self.assertEqual(after["positions"], [])
        closed = after["trades"][0]
        self.assertEqual(closed["closed_et"], "2026-11-16T16:00:00")
        self.assertEqual(closed["exit"], 20020.0)
        self.assertEqual(closed["pnl"], 200.0)
        self.assertTrue(closed["missed_alert"])
        self.assertIn("closing alert never arrived", closed["note"])
        self.assertEqual(len(sent), 1)
        self.assertIn("Missed closing alert: 2 positions", sent[0][0])
        self.assertIn("APEX4415870000061", sent[0][1])

    def test_an_evening_entry_stays_open_until_the_next_4pm(self):
        evening = datetime(2026, 11, 16, 23, 30, tzinfo=timezone.utc)  # 6:30pm ET
        script_trades.record(ALERT, evening)
        seen = script_trades.view(evening + timedelta(hours=12))
        self.assertEqual(len(seen["positions"]), 2)

    def test_funds_add_every_account_and_start_the_day_before_its_trades(self):
        # A balance entered after today's first trade already holds it: the start of the day is before it.
        script_trades.record(ALERT, START)
        self.price[0] = 20010.0
        script_trades.record(alert("sell", "flat", "long"), START + timedelta(minutes=5))
        with mock.patch.object(script_trades, "_now", lambda: START + timedelta(hours=1)):
            script_trades.add_account("APEX4415870000061", 50880.76)
            script_trades.add_account("TOF409861", 150000)
            script_trades.add_account("TOF409862")
        funds = script_trades.view(START + timedelta(hours=2))["funds"]
        self.assertEqual(funds["accounts"], 3)
        self.assertEqual(funds["without_balance"], 1)
        self.assertEqual(funds["now"], 200880.76)
        self.assertEqual(funds["closed_today"], 100.0)
        self.assertEqual(funds["open_pnl"], 0.0)
        self.assertEqual(funds["start_of_day"], 200780.76)
        self.assertEqual(funds["realized"], 100.0)

    def test_the_money_figures_are_after_the_fees_entered_for_the_account(self):
        # Owner, 2026-12-17: NinjaTrader's cash value is after commissions and its database holds none, so the
        # fee per contract (in and out) is entered with the account. 5 MNQ at $1.88 is $9.40 off a $100 trade.
        with mock.patch.object(script_trades, "_now", lambda: START - timedelta(hours=1)):
            script_trades.add_account("APEX4415870000061", 50000, fee=5.74, fee_micro=1.88)
            script_trades.add_account("PAAPEX4415870000007", 50000)
        script_trades.record(ALERT, START)
        self.price[0] = 20010.0
        open_view = script_trades.view(START + timedelta(minutes=1))
        held = next(r for r in open_view["accounts"] if r["account"] == "APEX4415870000061")
        self.assertEqual(held["open_pnl"], 100.0)
        self.assertEqual(held["open_fees"], 4.7)
        self.assertEqual(held["equity"], 50095.3)
        self.assertEqual(open_view["funds"]["start_of_day"], 100000.0)
        script_trades.record(alert("sell", "flat", "long"), START + timedelta(minutes=5))
        seen = script_trades.view(START + timedelta(minutes=6))
        row = next(r for r in seen["accounts"] if r["account"] == "APEX4415870000061")
        self.assertEqual((row["since_pnl"], row["day_pnl"], row["day_fees"], row["equity"]), (90.6, 90.6, 9.4, 50090.6))
        other = next(r for r in seen["accounts"] if r["account"] == "PAAPEX4415870000007")
        self.assertEqual((other["since_pnl"], other["equity"]), (100.0, 50100.0))
        self.assertEqual([t["pnl"] for t in seen["trades"]], [100.0, 100.0])  # each trade's own P&L stays gross
        funds = seen["funds"]
        self.assertEqual((funds["now"], funds["closed_today"], funds["fees_today"], funds["start_of_day"]), (100190.6, 190.6, 9.4, 100000.0))
        # Saving only the fees keeps the balance.
        script_trades.add_account("APEX4415870000061", fee_micro=1.5)
        kept = next(r for r in script_trades.view(START + timedelta(minutes=7))["accounts"] if r["account"] == "APEX4415870000061")
        self.assertEqual((kept["balance"], kept["fee"], kept["fee_micro"]), (50000.0, 5.74, 1.5))

    def test_profit_counts_only_trades_after_the_balance(self):
        script_trades.record(ALERT, START)
        self.price[0] = 20010.0
        script_trades.record(alert("sell", "flat", "long"), START + timedelta(minutes=5))
        with mock.patch.object(script_trades, "_now", lambda: START + timedelta(hours=1)):
            script_trades.add_account("APEX4415870000061", 50880.76)
        row = next(r for r in script_trades.view(START + timedelta(hours=2))["accounts"] if r["account"] == "APEX4415870000061")
        self.assertEqual(row["total_pnl"], 100.0)
        self.assertEqual(row["profit"], 0.0)
        self.assertEqual(row["equity"], 50880.76)

"""The creation team's two-window skeleton (owner, 2026-12-18): one entry and one retry after a stop in each of two
windows, never more than three a day, a 2-to-1 bracket under the $1,000 ceiling, flat by flat_at, a label on an empty
window. Proved on the desk's runtime and on PineTS with synthetic 5-minute NQ bars."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import creation_focus as cf, creation_template as ct, strategy_team as st
from futuresfund.backtrader_engine import Bar
from futuresfund.pine_check import tv_problems
from futuresfund.pine_runtime import run_pine
from futuresfund.research_rules import chart_root

ROOT = Path(__file__).resolve().parents[1]
NY = ZoneInfo("America/New_York")
# The trivial fill: every up bar is a long signal, every down bar a short one, so the skeleton's own rules decide.
FILL = "long_signal = close > open\nshort_signal = close < open"
# A bar moves 5 NQ points; the $500 stop is 25 points (5 bars), the 2-to-1 target 50 points (10 bars).
PATTERNS = {
    "lose_then_win": [5] + [-5] * 5 + [-5] * 10,   # the first trade is stopped, the retry reaches its target
    "win_then_signal": [5] * 11 + [-5],            # the first trade wins; the down bar inside the window is no entry
    "hold": [5],                                   # the first trade neither wins nor loses: the flat time closes it
    "lose_lose": [5] + [-5] * 5 + [5] * 5,         # the first trade and the retry are both stopped: no third
    "none": [],                                    # no signal at all: the window is labelled
    "lose_then_block": [5] + [-5] * 5 + [-5] * 3,  # the retry would fire, but the day already has three entries
}
# (window 1 pattern, window 2 pattern) for ten trading days, Monday 30 November to Friday 11 December 2026.
DAYS = [
    ("lose_then_win", "win_then_signal"),
    ("win_then_signal", "lose_then_win"),
    ("lose_then_win", "lose_then_block"),
    ("hold", "hold"),
    ("none", "none"),
    ("lose_lose", "none"),
    ("win_then_signal", "hold"),
    ("lose_then_win", "lose_lose"),
    ("none", "win_then_signal"),
    ("hold", "none"),
]
CLOCK = {"GC": {"root": "GC", "sessions": 240, "days": 365, "evening_share": 19.8, "day_share": 55.0,
                "busiest": {"60": [{"start": 500, "end": 560, "share": 11.9}, {"start": 570, "end": 630, "share": 8.9}],
                            "30": [{"start": 570, "end": 600, "share": 6.1}]}},
         "LE": {"root": "LE", "sessions": 20, "days": 365, "evening_share": 0.0, "day_share": 100.0,
                "busiest": {"60": [{"start": 570, "end": 630, "share": 20.0}], "30": [{"start": 570, "end": 600, "share": 12.0}]}}}


def weekdays(start: datetime, count: int) -> list[datetime]:
    out, day = [], start
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


def globex_open(when: datetime) -> bool:
    """A Globex market has a 5-minute bar here: Sunday 18:00 to Friday 17:00, out from 17:00 to 18:00 each day."""
    minute = when.hour * 60 + when.minute
    open_market = when.weekday() < 5 or (when.weekday() == 6 and minute >= 18 * 60)
    return open_market and not (17 * 60 <= minute < 18 * 60)


def cattle_open(when: datetime) -> bool:
    """Live cattle trades one day session, 09:30 to 14:05 New York, Monday to Friday (contracts.DAY_SESSION)."""
    minute = when.hour * 60 + when.minute
    return when.weekday() < 5 and 9 * 60 + 30 <= minute < 14 * 60 + 5


def early_close(day: str):
    """A Globex market that closes at 13:00 on this date and reopens at 18:00, as on the day after Thanksgiving."""
    closed = datetime.strptime(day, "%Y-%m-%d").date()

    def is_open(when: datetime) -> bool:
        minute = when.hour * 60 + when.minute
        return globex_open(when) and not (when.date() == closed and 13 * 60 <= minute < 18 * 60)

    return is_open


def market_bars(plan: dict, start: datetime, end: datetime, *, is_open=globex_open, price: float = 20000.0, pad: float = 0.5) -> list[Bar]:
    """5-minute bars from start to end New York, one wherever is_open says the market trades, moving only where the plan
    ((date, minute of the day) -> points) says; a quiet bar has half the pad either side of its unchanged price."""
    bars, when = [], start
    while when < end:
        if is_open(when):
            delta = plan.get((when.date(), when.hour * 60 + when.minute), 0)
            close = price + delta
            room = pad if delta else pad / 2
            bars.append(Bar(int(when.timestamp()), price, max(price, close) + room, min(price, close) - room, close, 10))
            price = close
        when += timedelta(minutes=5)
    return bars


def synthetic_bars(start: str = "2026-11-30") -> list[Bar]:
    """Ten trading days of 5-minute bars, 18:00 to 17:00 New York with the weekend out, moving only where a pattern says."""
    first = datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=NY)
    plan = {}
    for day, (w1, w2) in zip(weekdays(first, len(DAYS)), DAYS):
        for k, delta in enumerate(PATTERNS[w1]):
            plan[(day.date(), 9 * 60 + 30 + 5 * k)] = delta
        for k, delta in enumerate(PATTERNS[w2]):
            minute = 18 * 60 + 5 * k
            plan[((day + timedelta(days=minute // 1440)).date(), minute % 1440)] = delta
    end = weekdays(first, len(DAYS))[-1] + timedelta(days=1, hours=9, minutes=30)
    return market_bars(plan, first, end)


def day_plan(moves: dict, start: str = "2026-11-30") -> dict:
    """A plan from {"YYYY-MM-DD HH:MM": points}."""
    plan = {}
    for stamp, delta in moves.items():
        when = datetime.strptime(stamp, "%Y-%m-%d %H:%M")
        plan[(when.date(), when.hour * 60 + when.minute)] = delta
    return plan


def ny(stamp: str) -> datetime:
    return datetime.strptime(stamp, "%Y-%m-%d %H:%M").replace(tzinfo=NY)


def with_inputs(source: str, **values) -> str:
    """The template with these window inputs' defaults changed, as the search writes them (one input per name)."""
    for name, value in values.items():
        source, count = re.subn(rf"(?m)^({name}\s*=\s*input\.int\()\d+", rf"\g<1>{value}", source, count=1)
        assert count == 1, name
    return source


def brief(trades: list[dict]) -> list[tuple]:
    return [(row["entry_time"], entry_id(row), row["exit_time"], row["exit_signal"]) for row in trades]


def trading_day(stamp: str) -> str:
    """The New York date an entry belongs to: a bar before 09:30 is the evening of the day before (spec 1.3)."""
    when = datetime.strptime(stamp, "%Y-%m-%d %H:%M")
    if when.hour * 60 + when.minute < 9 * 60 + 30:
        when -= timedelta(days=1)
    return when.strftime("%Y-%m-%d")


def minute_of(stamp: str) -> int:
    when = datetime.strptime(stamp, "%Y-%m-%d %H:%M")
    return when.hour * 60 + when.minute


def entry_id(trade: dict) -> str:
    return str(trade.get("entry_id") or trade.get("entry_signal") or "")


def pinets_bundle() -> Path | None:
    dist = ROOT / ".tools" / "pinets" / "node_modules" / "pinets" / "dist"
    desk = sorted(dist.glob("pinets.desk*.es.js"), key=lambda path: int(re.search(r"desk(\d+)", path.name).group(1)))
    if desk:
        return desk[-1]
    stock = dist / "pinets.min.es.js"
    return stock if stock.is_file() else None


class WindowTemplateTests(unittest.TestCase):
    def test_the_skeleton_compiles_and_passes_the_checker_on_a_full_size_and_a_micro_chart(self):
        for root, stop, ceiling in (("NQ", 500, 1000), ("MES", 50, 100), ("LE", 500, 1000)):
            with self.subTest(root=root):
                source = ct.template("Window test", "lib", FILL, root=root, windows=True)
                for name in cf.CORE_INPUTS:
                    self.assertRegex(source, rf"(?m)^{name}\s*=\s*input\.")
                for order in cf.ENTRY_IDS:
                    self.assertIn(f'strategy.entry("{order}", ', source)
                    self.assertIn(f'strategy.exit("X{order}", "{order}", ', source)
                self.assertIn(f'stop_dollars = input.int({stop}, "Stop ($), window 1", minval=10, maxval={ceiling}', source)
                self.assertIn(f'w2_stop_dollars = input.int({stop}, "Stop ($), window 2", minval=10, maxval={ceiling}', source)
                self.assertIn("target_mult = input.float(2.0,", source)
                self.assertIn('var string why_no_trade = ""', source)
                # The shared risk block's names are not written: the skeleton prices its own bracket.
                self.assertNotRegex(source, r"(?m)^(?:long_stop|long_limit|short_stop|short_limit)\s*=")
                self.assertNotIn("use_trail", source)
                self.assertNotIn("tp_dollars", source)
                self.assertTrue(cf.has_core(source))
                with chart_root(root):
                    repaired = st.repair_pine(source)
                    self.assertEqual(repaired.strip(), source.strip())
                    self.assertEqual(st.pine_problems(repaired), [])
                self.assertEqual(tv_problems(source), [])
        # The plain shape stays for the confluence checklists, with the shared risk block and its entries.
        plain = ct.template("Plain", "lib", FILL, root="ES")
        self.assertIn(ct.ENTRIES, plain)
        self.assertIn("tp_dollars", plain)
        self.assertFalse(cf.has_core(plain))
        # A Globex chart is flat from flat_at (16:00 to 16:55) to 18:00; cattle, with one day session, is flat by its
        # session end, 14:05, whatever flat_at is set to, and its Flat by input sits in the hour before the end.
        globex = ct.template("Window test", "lib", FILL, root="NQ", windows=True)
        self.assertIn('flat_at = input.int(1600, "Flat by (HHMM): a day trade is closed by this time", minval=1600, maxval=1655, step=5)', globex)
        self.assertIn("bool flat_now = ny_close_minute >= flat_from and ny_close_minute < 1080\n", globex)
        cattle = ct.template("Window test", "lib", FILL, root="LE", windows=True)
        self.assertIn('flat_at = input.int(1405, "Flat by (HHMM): a day trade is closed by this time", minval=1310, maxval=1405, step=5)', cattle)
        self.assertIn("bool flat_now = (ny_close_minute >= flat_from and ny_close_minute < 1080) or ny_close_minute >= 845\n", cattle)
        self.assertEqual(ct.day_session_end("GF"), 14 * 60 + 5)
        self.assertIsNone(ct.day_session_end("GC"))
        self.assertEqual(ct.flat_bounds("GF"), (1310, 1405))
        self.assertEqual(ct.flat_bounds("MNQ"), (1600, 1655))

    def test_the_counters_reset_at_each_windows_first_bar_and_the_label_is_read_before_them(self):
        block = ct.WINDOW_ENTRIES
        self.assertIn("if w1_in and not w1_in[1]\n    w1_entries := 0\n    w1_lost := false\n", block)
        self.assertIn("if w2_in and not w2_in[1]\n    w2_entries := 0\n    w2_lost := false\n", block)
        self.assertIn("if new_trading_day\n    day_entries := 0\n", block)
        self.assertNotIn("if new_trading_day\n    w1_entries := 0", block)
        # The empty-window labels sit above every reset and read the reason as the window's last bar left it.
        labels = block.index("if not w1_in and w1_in[1] and w1_entries == 0")
        self.assertLess(labels, block.index("if w1_in and not w1_in[1]\n    w1_entries := 0"))
        self.assertLess(block.index("if not w2_in and w2_in[1] and w2_entries == 0"), block.index("if new_trading_day\n    day_entries := 0"))
        self.assertIn('"No trade in window 1: " + (why_no_trade[1] == "" ? "no signal" : why_no_trade[1])', block)
        # The reason is cleared when a window opens, not at the 09:30 split.
        self.assertIn("if (w1_in and not w1_in[1]) or (w2_in and not w2_in[1])\n    why_no_trade := \"\"", ct.WINDOW_CLOCK)
        self.assertNotIn("or new_trading_day\n", ct.WINDOW_CLOCK)
        # Any trade is out at the day split, a window-2 trade is out when window 1 opens, and a blocked signal is said.
        self.assertIn('if strategy.position_size != 0 and day_split\n    strategy.close_all(comment="Out before the day session")', block)
        self.assertIn('if strategy.position_size != 0 and w2_trade_open and w1_in and not w1_in[1]\n    strategy.close_all(comment="Out before window 1")', block)
        self.assertIn('why_no_trade := "a trade was open"', block)

    def test_the_prompt_says_the_cap_in_the_charts_own_dollars(self):
        from futuresfund import volume_clock

        with mock.patch.object(volume_clock, "stored", lambda: {}):
            full = ct.fill_prompt("NQ", "5-minute", examples=[])
            micro = ct.fill_prompt("MES", "5-minute", examples=[])
        self.assertIn("the 2-to-1 bracket with the stop capped at $1,000, the retry after a stop", full)
        self.assertIn("the 2-to-1 bracket with the stop capped at $100, the retry after a stop", micro)
        self.assertNotIn("capped at $1,000", micro)
        self.assertIn('stop_dollars = input.int(50, "Stop ($), window 1", minval=10, maxval=100, step=5)', micro)

    def test_the_run_copy_holds_the_stop_ceiling_and_flattens_from_flat_at(self):
        source = ct.template("Window test", "lib", FILL, root="NQ", windows=True)
        prepared = st.prepare_backtest(source, "NQ")
        self.assertIn(st.WINDOW_CLOSE_MARKER, prepared)
        self.assertIn("desk_closed = desk_close_t >= flat_at and desk_close_t < 1800", prepared)
        self.assertNotIn(st.DAILY_CLOSE_MARKER, prepared)
        self.assertRegex(prepared, r"(?m)^stop_dollars\s*=\s*input\.int\(500, [^\n]*maxval=1000")
        self.assertRegex(prepared, r"(?m)^w2_stop_dollars\s*=\s*input\.int\(500, [^\n]*maxval=1000")
        self.assertEqual(st.prepare_backtest(prepared, "NQ"), prepared)
        # The ceiling is strategy.fit_stop_maxval's, the one path every run copy takes; the creation code has no second copy.
        self.assertFalse(hasattr(st, "cap_window_stops"))

    def test_the_daily_close_follows_flat_at_only_when_a_script_declares_it(self):
        plain = ('//@version=5\nstrategy("Late", overlay=true)\nif strategy.position_size == 0\n'
                 '    strategy.entry("Long", strategy.long)\n')
        closed = st.add_daily_close(plain)
        self.assertTrue(closed.endswith(st.DAILY_CLOSE + "\n"))
        self.assertEqual(st.add_daily_close(closed), closed)
        windowed = plain.replace('strategy("Late", overlay=true)\n',
                                 'strategy("Late", overlay=true)\nflat_at = input.int(1630, "Flat by (HHMM)", minval=1600, maxval=1655, step=5)\n')
        self.assertTrue(st.has_flat_at(windowed))
        flat = st.add_daily_close(windowed)
        self.assertTrue(flat.endswith(st.WINDOW_CLOSE + "\n"))
        self.assertIn("desk_close_t >= flat_at", flat)
        self.assertNotIn("Desk close 16:00", flat)
        self.assertEqual(st.add_daily_close(flat), flat)
        self.assertFalse(st.has_flat_at(plain))

    def test_the_second_stop_is_checked_like_the_first(self):
        source = ct.template("Window test", "lib", FILL, root="NQ", windows=True)
        with chart_root("NQ"):
            self.assertEqual(st.pine_problems(source), [])
            tiny = source.replace('w2_stop_dollars = input.int(500,', 'w2_stop_dollars = input.int(2,')
            self.assertTrue(any("w2_stop_dollars" in item and "one tick" in item for item in st.pine_problems(tiny)))
            tall = source.replace('w2_stop_dollars = input.int(500,', 'w2_stop_dollars = input.int(2000,')
            self.assertTrue(any("w2_stop_dollars" in item and "ceiling" in item for item in st.pine_problems(tall)))

    def test_a_fill_cannot_redeclare_the_skeletons_names_but_may_set_why_no_trade(self):
        fill = ('w1_start = input.int(1000, "Mine", minval=0, maxval=2359)\nint ny_minute = 5\n'
                'len = input.int(20, "Len", minval=5, maxval=200)\nif close < open\n    why_no_trade := "red candle"\n'
                "long_signal = close > ta.ema(close, len)\nshort_signal = close < ta.ema(close, len)")
        kept, dropped = ct.clean_fill(fill)
        self.assertEqual(dropped, ["w1_start", "ny_minute"])
        self.assertIn('why_no_trade := "red candle"', kept)
        self.assertEqual(ct.fill_problems(kept), [])
        built = ct.build("Title: T\n```pine\n" + fill + "\n```", "NQ", "5-minute")
        self.assertEqual(built["problems"], [])
        self.assertEqual(len(re.findall(r"(?m)^w1_start\s*=", built["source"])), 1)
        with chart_root("NQ"):
            self.assertEqual(st.pine_problems(st.repair_pine(built["source"])), [])
        # Orders stay the template's.
        orders = ct.fill_problems(kept + '\nif long_signal\n    strategy.entry("L", strategy.long)')
        self.assertTrue(any("orders" in item for item in orders))

    def test_the_prompt_carries_the_clock_the_windows_the_chance_list_and_the_window_rule(self):
        from futuresfund import volume_clock

        with mock.patch.object(volume_clock, "stored", lambda: CLOCK):
            prompt = ct.fill_prompt("GC", "5-minute", examples=[])
            revise = ct.fill_prompt("GC", "5-minute", examples=[], revise={
                "name": "created_a.pine", "result": "$20,000 profit, 41% won.", "findings": ["Is it trading chop? Guard: add one."],
                "fill": "x = 1\nlong_signal = true\nshort_signal = false"})
        self.assertIn(f"Fill in the template below with {cf.LABEL} for GC on the 5-minute chart.", prompt)
        self.assertIn("Where GC is busy: GC: busiest hours 08:20-09:20 (11.9% of the day's volume)", prompt)
        self.assertIn("window 1 from 08:20 for 60 minutes, window 2 from 18:00 for 360 minutes, flat by 16:00", prompt)
        self.assertIn("Already measured and found to be chance, so do not write them again: carrying the day's direction into "
                      "the evening (45 to 54% same way, no edge); continuing the 16:00 to 17:00 move at 18:05 at 2-to-1", prompt)
        self.assertIn("24 chart patterns (49 to 55% of even brackets).", prompt)
        self.assertIn("5. A signal needs at least two agreeing conditions, such as a level break and a confirmation. The desk takes "
                      "one entry per window and one retry only after a stop, never more than three a day", prompt)
        self.assertIn("no var inside a function", prompt)
        self.assertIn("A time is one input.int written as HHMM", prompt)
        self.assertIn('w1_start = input.int(820, "Window 1 start (HHMM, New York)"', prompt)
        self.assertIn("why_no_trade", prompt)
        self.assertNotIn("the dollar stop and take profit, the session, and the entries", prompt)
        # The revise branch carries the clock line and the window rule too.
        self.assertTrue(revise.startswith("Revise YOUR PART of the draft below for GC"))
        self.assertIn("Where GC is busy:", revise)
        self.assertIn("one retry only after a stop", revise)
        self.assertNotIn("Fill in the template below with a new", revise)

    def test_the_window_defaults_follow_the_volume_clock(self):
        from futuresfund import volume_clock

        with mock.patch.object(volume_clock, "stored", lambda: CLOCK):
            gold = ct.window_defaults("GC")
            cattle = ct.window_defaults("LE")
        with mock.patch.object(volume_clock, "stored", lambda: {}):
            unmeasured = ct.window_defaults("ES")
        self.assertEqual(gold, {"w1_start": 820, "w1_minutes": 60, "w2_start": 1800, "w2_minutes": 360, "flat_at": 1600})
        self.assertEqual(cattle["w2_minutes"], 0)
        self.assertEqual(cattle["w1_start"], 930)
        # Cattle is flat by its session end, with or without a measured clock.
        self.assertEqual(cattle["flat_at"], 1405)
        self.assertEqual(ct.window_defaults("GF")["flat_at"], 1405)
        self.assertEqual(unmeasured, ct.WINDOW_DEFAULTS)
        self.assertIn("no window 2 (its length is 0", ct.window_text(cattle))
        self.assertIn("flat by 14:05", ct.window_text(cattle))

    def test_has_core_and_the_focus_files(self):
        self.assertTrue(cf.has_core(ct.template("T", "lib", FILL, root="NQ", windows=True)))
        self.assertFalse(cf.has_core(FILL))
        self.assertFalse(cf.has_core("or_minutes = input.int(15)\nor_high = high\nor_low = low\nor_last_hr = 11"))
        self.assertTrue(cf.is_focus_file(cf.EXAMPLE_FILE, ""))
        self.assertTrue(cf.is_focus_file("Final NQ Open ROC + Band Re-entry Any Chart.txt", "x = 1"))
        self.assertFalse(cf.is_focus_file("Delta Breakout.txt", "x = 1"))
        # The owner's scripts under the names the engines run (learningStrategies) and under strategy_picks' chart suffix.
        self.assertIn("Broad market NQ Open + Evening Pull 2 to 1.txt", cf.OWNER_FILES)
        self.assertTrue(cf.is_focus_file("Broad market NQ Open + Evening Pull 2 to 1.txt", "x = 1"))
        self.assertTrue(cf.is_focus_file("Broad market NQ Open + Evening Pull 2 to 1 Combined 5m.pine", ""))
        self.assertTrue(cf.is_focus_file("Final NQ Open + Evening Pull 2 to 1 Combined 5m.pine", ""))
        self.assertTrue(cf.is_focus_file("NQ Evening Pull to the Day High-Low 2 to 1 1m.pine", ""))
        self.assertTrue(cf.is_focus_file("Final NQ Open ROC + Band Re-entry 15m.pine", ""))
        self.assertEqual(cf.file_stem("Broad market NQ Open + Evening Pull 2 to 1 Combined 5m.pine"), "broad market nq open + evening pull 2 to 1 combined")
        self.assertEqual(cf.file_stem("Final NQ Open ROC + Band Re-entry Any Chart.txt"), "final nq open roc + band re-entry")
        for other in ("Final.txt", "Broad market.pine", "NQ Evening Pull.txt", "Broad Delta Breakout 5m.pine", ""):
            self.assertFalse(cf.is_focus_file(other, "x = 1"), other)
        self.assertEqual(cf.GOAL_WIN, 43.0)
        self.assertEqual(cf.GOAL_RATIO, 2.0)
        self.assertEqual(cf.stop_ceiling("NQ"), 1000.0)
        self.assertEqual(cf.stop_ceiling("MNQ"), 100.0)
        self.assertEqual(len(cf.CHANCE_RESULTS), 11)
        self.assertEqual(len(cf.FAMILIES), 12)

    def test_the_families_fit_the_instrument(self):
        with mock.patch.dict(cf._TURN, {"n": cf._EVENING_FAMILY}):
            self.assertTrue(cf.next_family("NQ").startswith("Evening pull"))
        with mock.patch.dict(cf._TURN, {"n": cf._EVENING_FAMILY}):
            # Cattle has no evening and no settlement hour: the next family that fits is the close.
            self.assertTrue(cf.next_family("LE").startswith("The close for the index futures"))
        with mock.patch.dict(cf._TURN, {"n": cf._SETTLEMENT_FAMILY}):
            self.assertTrue(cf.next_family("CL").startswith("Settlement hour"))
        with mock.patch.dict(cf._TURN, {"n": cf._SETTLEMENT_FAMILY}):
            self.assertTrue(cf.next_family("ES").startswith("The close for the index futures"))

    def test_the_owners_example_shows_both_halves_within_the_budget(self):
        from futuresfund.learn import LEARNING

        owners = LEARNING / cf.EXAMPLE_FILE
        self.assertTrue(owners.is_file(), owners)
        text = owners.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("//@version=5"))
        shown = ct.owner_example(text)
        self.assertLessEqual(len(shown), cf.OWNER_EXAMPLE_CHARS)
        self.assertGreater(len(shown), cf.OWNER_EXAMPLE_CHARS - 400)
        self.assertIn("open_minutes", shown)
        self.assertIn("ev_before_pct", shown)
        with mock.patch.object(ct, "_library_rows", lambda: []):
            examples = ct.library_examples("NQ")
        self.assertEqual(examples[0]["file"], cf.EXAMPLE_FILE)
        self.assertIn("ev_before_pct", examples[0]["source"])
        # The Broad market learning copy is a focus example by its name, ahead of a better-ranked script of another kind.
        broad = "Broad market NQ Open + Evening Pull 2 to 1.txt"
        self.assertTrue((LEARNING / broad).is_file(), broad)
        rows = [{"file": broad, "contract": "NQ", "timeframe": "5m", "profit_to_drawdown": 1.0, "net_profit": 1000},
                {"file": cf.EXAMPLE_FILE, "contract": "NQ", "timeframe": "5m", "profit_to_drawdown": 9.0, "net_profit": 9000}]
        with mock.patch.object(ct, "_library_rows", lambda: rows):
            examples = ct.library_examples("NQ")
        self.assertEqual([example["file"] for example in examples], [cf.EXAMPLE_FILE, broad])


class WindowBehaviourTests(unittest.TestCase):
    """The skeleton on synthetic bars: what it must never do, checked trade by trade."""

    @classmethod
    def setUpClass(cls):
        cls.bars = synthetic_bars()
        cls.source = ct.template("Window test", "lib", FILL, root="NQ", windows=True)
        cls.runtime = run_pine(cls.source, cls.bars, {}, root="NQ", timeframe="5m")

    def check_shape(self, trades):
        self.assertTrue(trades)
        by_day: dict[str, list[dict]] = {}
        for trade in trades:
            self.assertIn(entry_id(trade), cf.ENTRY_IDS)
            by_day.setdefault(trading_day(trade["entry_time"]), []).append(trade)
        for day, rows in by_day.items():
            self.assertLessEqual(len(rows), 3, (day, rows))
            for window in ("W1", "W2"):
                mine = [row for row in rows if entry_id(row) in (window, window + "R")]
                self.assertLessEqual(len(mine), 2, (day, mine))
                if len(mine) == 2:
                    self.assertEqual(entry_id(mine[0]), window, (day, mine))
                    self.assertEqual(entry_id(mine[1]), window + "R", (day, mine))
                    self.assertLess(mine[0]["pnl"], 0, "a retry only after a loss")
                if mine and mine[0]["pnl"] > 0:
                    self.assertEqual(len(mine), 1, "never a retry after a win")
        for trade in trades:
            exit_minute = minute_of(trade["exit_time"])
            # Nothing is held through the flat time: every exit bar opens before 16:00 or from 18:00.
            self.assertTrue(exit_minute < 16 * 60 or exit_minute >= 18 * 60, trade)
        return by_day

    def test_two_entries_a_window_three_a_day_no_retry_after_a_win(self):
        by_day = self.check_shape(self.runtime)
        ids = {day: [entry_id(row) for row in rows] for day, rows in by_day.items()}
        self.assertEqual(ids["2026-11-30"], ["W1", "W1R", "W2"])
        self.assertEqual(ids["2026-12-01"], ["W1", "W2", "W2R"])
        # The third day: W1 lost, W1R won, W2 lost; the W2 retry would fire but the day already has three entries.
        self.assertEqual(ids["2026-12-02"], ["W1", "W1R", "W2"])
        self.assertEqual(ids["2026-12-07"], ["W1", "W1R"])
        self.assertEqual(ids["2026-12-09"], ["W1", "W1R", "W2"])
        self.assertNotIn("2026-12-04", ids)   # no signal all day: no trade
        signals = [(row["entry_time"], entry_id(row), row["exit_signal"]) for row in by_day["2026-12-01"]]
        self.assertEqual(signals, [("2026-12-01 09:30", "W1", "Target"), ("2026-12-01 18:00", "W2", "Stop"), ("2026-12-01 18:25", "W2R", "Target")])

    def test_flat_by_flat_at_and_out_before_the_day_session(self):
        held = [row for row in self.runtime if row["exit_signal"] == "Flat by"]
        self.assertEqual([(row["entry_time"], row["exit_time"]) for row in held],
                         [("2026-12-03 09:30", "2026-12-03 15:55"), ("2026-12-11 09:30", "2026-12-11 15:55")])
        evening = [row for row in self.runtime if row["exit_signal"] == "Out before the day session"]
        self.assertEqual([(row["entry_time"], row["exit_time"]) for row in evening],
                         [("2026-12-03 18:00", "2026-12-04 09:25"), ("2026-12-08 18:00", "2026-12-09 09:25")])
        # A later Flat by closes later: 16:30 holds the trade to the bar that closes then.
        from futuresfund.strategy import _apply_inputs

        later = run_pine(_apply_inputs(self.source, {"flat_at": 1630}), self.bars, {}, root="NQ", timeframe="5m")
        self.assertIn(("2026-12-03 09:30", "2026-12-03 16:25"), [(row["exit_signal"] == "Flat by" and row["entry_time"], row["exit_time"]) for row in later])

    def test_the_counts_are_the_shape_the_acceptance_measures(self):
        try:
            from futuresfund.trade_shape import shape_of
        except ImportError:
            self.skipTest("trade_shape is not on this branch yet")
        shape = shape_of(self.runtime, {"w1_start": 930, "w1_minutes": 60, "w2_start": 1800, "w2_minutes": 360}, "NQ")
        self.assertEqual(shape["max_per_window"], 2)
        self.assertEqual(shape["max_per_day"], 3)
        self.assertEqual(shape["retries_after_win"], 0)
        self.assertEqual(shape["outside_window"], 0)
        self.assertTrue(shape["declared"])

    @unittest.skipUnless(shutil.which("node"), "PineTS needs node")
    def test_pinets_takes_the_same_trades(self):
        from futuresfund.pinets_engine import run_pinets

        pinets = run_pinets(self.source, self.bars, "5m", "NQ")
        self.check_shape(pinets)
        key = lambda row: (row["entry_time"], row["entry_signal"], row["exit_time"], row["exit_signal"], round(row["pnl"]))
        self.assertEqual([key(row) for row in pinets], [key(row) for row in self.runtime])

    @unittest.skipUnless(shutil.which("node"), "PineTS needs node")
    def test_an_empty_window_is_labelled_with_the_developers_reason(self):
        from futuresfund.pinets_engine import _candles

        bundle = pinets_bundle()
        self.assertIsNotNone(bundle, "the PineTS bundle is not installed")
        quiet = FILL + '\nif not (close > open or close < open)\n    why_no_trade := "flat candles"'
        labels = {}
        for name, fill in (("plain", FILL), ("reason", quiet)):
            source = ct.template("Window test", "lib", fill, root="NQ", windows=True)
            request = {"bundle": str(bundle), "source": source, "symbol": "NQ", "timeframe": "5", "pointvalue": 20,
                       "mintick": 0.25, "candles": _candles(self.bars)}
            out = subprocess.run(["node", str(ROOT / "tests" / "creation_label_probe.mjs")], input=json.dumps(request),
                                 capture_output=True, text=True, timeout=300, cwd=str(ROOT))
            reply = json.loads(out.stdout)
            self.assertIsNone(reply.get("error"), reply)
            labels[name] = [(self.bars[int(label["x"])].when.strftime("%Y-%m-%d %H:%M"), label["text"]) for label in reply["labels"]]
        self.assertEqual(labels["plain"], [
            ("2026-12-04 10:30", "No trade in window 1: no signal"),
            ("2026-12-07 00:00", "No trade in window 2: no signal"),   # Sunday evening, the week's first session
            ("2026-12-08 00:00", "No trade in window 2: no signal"),
            ("2026-12-10 10:30", "No trade in window 1: no signal"),
        ])
        self.assertEqual(labels["reason"], [
            ("2026-12-04 10:30", "No trade in window 1: flat candles"),
            ("2026-12-07 00:00", "No trade in window 2: flat candles"),
            ("2026-12-08 00:00", "No trade in window 2: flat candles"),
            ("2026-12-10 10:30", "No trade in window 1: flat candles"),
        ])


class WindowRuleTests(unittest.TestCase):
    """The rules the 18 December review found broken: a window across 09:30 is one window, nothing is carried into the
    trading day or across a cattle session, an evening trade is out when window 1 opens, and the labels tell the truth.
    Each scenario runs on the desk's runtime and, when node is installed, on PineTS, which must take the same trades."""

    def run_both(self, source: str, bars: list[Bar], root: str = "NQ") -> list[tuple]:
        trades = brief(run_pine(source, bars, {}, root=root, timeframe="5m"))
        if shutil.which("node"):
            from futuresfund.pinets_engine import run_pinets

            self.assertEqual(brief(run_pinets(source, bars, "5m", root)), trades, "PineTS takes other trades")
        return trades

    def test_a_window_across_the_day_split_takes_one_entry_and_one_retry(self):
        # Window 1 from 09:00 to 10:00 with a signal at 09:00, 09:30 and 09:55 (the fill reads the clock, as a developer's
        # may): the 09:00 long is stopped, the 09:30 signal is its one retry, not a new first entry (the counters no
        # longer reset at 09:30), and the 09:55 signal is no entry. Before the fix this window took W1, W1 and W1R.
        at_signal = "long_signal = close > open and (ny_minute == 540 or ny_minute == 570 or ny_minute == 595)\nshort_signal = false"
        plan = day_plan({"2026-11-30 09:00": 5, "2026-11-30 09:05": -10, "2026-11-30 09:10": -10, "2026-11-30 09:15": -10,
                         "2026-11-30 09:30": 5, "2026-11-30 09:35": -10, "2026-11-30 09:40": -10, "2026-11-30 09:45": -10,
                         "2026-11-30 09:55": 5})
        bars = market_bars(plan, ny("2026-11-30 00:00"), ny("2026-12-01 09:30"))
        source = with_inputs(ct.template("Window test", "lib", at_signal, root="NQ", windows=True), w1_start=900)
        trades = self.run_both(source, bars)
        self.assertEqual(trades, [("2026-11-30 09:00", "W1", "2026-11-30 09:15", "Stop"),
                                  ("2026-11-30 09:30", "W1R", "2026-11-30 09:45", "Stop")])
        # The same bars with the window at 09:30 to 10:30: one entry and one retry too.
        plain = self.run_both(ct.template("Window test", "lib", at_signal, root="NQ", windows=True), bars)
        self.assertEqual([row[1] for row in plain], ["W1", "W1R"])

    def test_an_early_close_day_cannot_carry_a_trade_into_the_next_days_window(self):
        # Monday closes at 13:00 and reopens at 18:00: the 09:30 long never reaches its bracket, and no bar closes between
        # 16:00 and 18:00, so the day's flat does not fire. It is out before Tuesday's session, and Tuesday's window 1 trades.
        plan = day_plan({"2026-11-30 09:30": 5, "2026-12-01 09:30": 5})
        bars = market_bars(plan, ny("2026-11-30 00:00"), ny("2026-12-01 17:00"), is_open=early_close("2026-11-30"))
        self.assertFalse([bar for bar in bars if bar.when.strftime("%Y-%m-%d %H") in ("2026-11-30 13", "2026-11-30 16")])
        trades = self.run_both(ct.template("Window test", "lib", FILL, root="NQ", windows=True), bars)
        self.assertEqual(trades, [("2026-11-30 09:30", "W1", "2026-12-01 09:25", "Out before the day session"),
                                  ("2026-12-01 09:30", "W1", "2026-12-01 15:55", "Flat by")])

    def test_an_evening_trade_is_out_when_window_1_opens(self):
        # Gold's clock puts window 1 at 08:20. A window-2 long at 23:55 that never reaches its bracket is closed on window
        # 1's first bar, whose signal it blocks; the next signal is window 1's entry, out before 09:30 like any open trade.
        plan = day_plan({"2026-11-30 23:55": 5, "2026-12-01 08:20": 5, "2026-12-01 08:25": 5})
        bars = market_bars(plan, ny("2026-11-30 18:00"), ny("2026-12-01 12:00"))
        source = with_inputs(ct.template("Window test", "lib", FILL, root="NQ", windows=True), w1_start=820)
        trades = self.run_both(source, bars)
        self.assertEqual(trades, [("2026-11-30 23:55", "W2", "2026-12-01 08:20", "Out before window 1"),
                                  ("2026-12-01 08:25", "W1", "2026-12-01 09:25", "Out before the day session")])

    def test_cattle_is_flat_at_its_session_end_and_never_holds_across_sessions(self):
        # Live cattle trades 09:30 to 14:05 only. A long at 09:30 that never reaches its bracket is closed on the session's
        # last bar, whatever flat_at says, so Tuesday's window 1 starts flat and trades again.
        plan = day_plan({"2026-11-30 09:30": 0.1, "2026-12-01 09:30": 0.1})
        bars = market_bars(plan, ny("2026-11-30 00:00"), ny("2026-12-03 00:00"), is_open=cattle_open, price=180.0, pad=0.1)
        self.assertEqual((bars[0].when.strftime("%H:%M"), bars[-1].when.strftime("%H:%M")), ("09:30", "14:00"))
        source = ct.template("Window test", "lib", FILL, root="LE", windows=True)
        # A Flat by after the session end, as an input with the Globex bounds would allow: the session end still flattens.
        globex_flat = with_inputs(source.replace("minval=1310, maxval=1405", "minval=1600, maxval=1655"), flat_at=1600)
        for name, text in (("flat_at 14:05", source), ("flat_at 16:00", globex_flat)):
            with self.subTest(name):
                trades = self.run_both(text, bars, root="LE")
                self.assertEqual(trades, [("2026-11-30 09:30", "W1", "2026-11-30 14:00", "Flat by"),
                                          ("2026-12-01 09:30", "W1", "2026-12-01 14:00", "Flat by")])
                for row in trades:
                    self.assertEqual(row[0][:10], row[2][:10], row)

    @unittest.skipUnless(shutil.which("node"), "PineTS needs node")
    def test_the_labels_tell_the_truth_on_the_split_bar_and_when_a_trade_blocked_the_window(self):
        from futuresfund.pinets_engine import _candles

        bundle = pinets_bundle()
        self.assertIsNotNone(bundle, "the PineTS bundle is not installed")
        cases = {
            # Window 1 from 08:30 ends on the 09:30 split bar; it traded on Monday, so only Tuesday's empty windows are labelled.
            "ends on the split bar": (830, day_plan({"2026-11-30 08:30": 5}), ny("2026-11-30 00:00"), ny("2026-12-01 10:00"),
                                      [("2026-12-01 00:00", "No trade in window 2: no signal"),
                                       ("2026-12-01 09:30", "No trade in window 1: no signal")]),
            # A window-2 long still open at 08:20 blocks window 1's only signal: the label says so, not "no signal".
            "a trade was open": (820, day_plan({"2026-11-30 23:55": 5, "2026-12-01 08:20": 5}), ny("2026-11-30 18:00"),
                                 ny("2026-12-01 12:00"), [("2026-12-01 09:20", "No trade in window 1: a trade was open")]),
        }
        for name, (start, plan, first, last, expected) in cases.items():
            with self.subTest(name):
                bars = market_bars(plan, first, last)
                source = with_inputs(ct.template("Window test", "lib", FILL, root="NQ", windows=True), w1_start=start)
                request = {"bundle": str(bundle), "source": source, "symbol": "NQ", "timeframe": "5", "pointvalue": 20,
                           "mintick": 0.25, "candles": _candles(bars)}
                out = subprocess.run(["node", str(ROOT / "tests" / "creation_label_probe.mjs")], input=json.dumps(request),
                                     capture_output=True, text=True, timeout=300, cwd=str(ROOT))
                reply = json.loads(out.stdout)
                self.assertIsNone(reply.get("error"), reply)
                labels = [(bars[int(label["x"])].when.strftime("%Y-%m-%d %H:%M"), label["text"]) for label in reply["labels"]]
                self.assertEqual(labels, expected)


if __name__ == "__main__":
    unittest.main()

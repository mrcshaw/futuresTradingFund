"""The template of created strategies since 25 December 2026: two to four setups in one script (setup_template).

One trade at a time, at most three entries a window and four a day, a second try of a setup only after a loss, the stop at the
setup's own level inside the window's dollars, a target at least twice the risk or a ride to the band's middle, flat on time.
Checked trade by trade on the desk's runtime and on PineTS."""

import json
import random
import re
import shutil
import subprocess
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import creation_focus as cf, creation_template as ct, setup_template as t, strategy_team as st
from futuresfund.backtrader_engine import Bar
from futuresfund.pine_check import tv_problems
from futuresfund.pine_runtime import run_pine
from futuresfund.research_rules import chart_root
from futuresfund.trade_shape import setup_of, setup_results, shape_of

ROOT = Path(__file__).resolve().parents[1]
NY = ZoneInfo("America/New_York")
NODE = shutil.which("node")


def setups(**named) -> str:
    """A fill from {letter: (long, short, stop long, stop short, ride)}."""
    lines = []
    for letter, (up, down, stop_up, stop_down, ride) in named.items():
        lines += [f'{letter}_name = "Kind {letter}"', f"{letter}_long = {up}", f"{letter}_short = {down}",
                  f"{letter}_stop_long = {stop_up}", f"{letter}_stop_short = {stop_down}", f"{letter}_ride = {ride}"]
    return "\n".join(lines)


PLAIN = ("close > open", "close < open", "float(na)", "float(na)", "false")
FILL = setups(a=PLAIN, b=PLAIN, c=PLAIN)
# Setup B never fires: what A does alone.
ONLY_A = setups(a=PLAIN, b=("false", "false", "float(na)", "float(na)", "false"))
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
    open_market = when.weekday() < 4 or (when.weekday() == 4 and minute < 17 * 60) or (when.weekday() == 6 and minute >= 18 * 60)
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


def pinets_bundle() -> Path | None:
    dist = ROOT / ".tools" / "pinets" / "node_modules" / "pinets" / "dist"
    desk = sorted(dist.glob("pinets.desk*.es.js"), key=lambda path: int(re.search(r"desk(\d+)", path.name).group(1)))
    if desk:
        return desk[-1]
    stock = dist / "pinets.min.es.js"
    return stock if stock.is_file() else None


def script(fill: str = FILL, root: str = "NQ", **values) -> str:
    """The template on this fill with 60-minute and six-hour windows and $500 stops, so the scenarios stay short."""
    source = t.template("Setup test", "lib", fill, root=root)
    if root == "NQ":
        values = {"stop_dollars": 500, "w2_stop_dollars": 500, "w1_minutes": 60, "w2_minutes": 360, **values}
    return with_inputs(source, **values)


def random_bars(seed: int, first: str = "2026-11-30 18:00", last: str = "2026-12-12 17:00") -> list[Bar]:
    rng = random.Random(seed)
    start, end, plan = ny(first), ny(last), {}
    when, drift = start, 0.0
    while when < end:
        minute = when.hour * 60 + when.minute
        if minute % 120 == 0:
            drift = rng.choice((-3, -1, 0, 1, 3))
        plan[(when.date(), minute)] = round((rng.gauss(drift, 14)) * 4) / 4
        when += timedelta(minutes=5)
    return market_bars(plan, start, end, pad=3.0)


def brief(trades: list[dict]) -> list[tuple]:
    return [(row["entry_time"], row["entry_signal"], row["exit_time"], row["exit_signal"]) for row in trades]


class TemplateTests(unittest.TestCase):
    def test_it_compiles_and_passes_both_checkers_on_every_kind_of_market(self):
        for root, stop, ceiling in (("NQ", 1000, 1000), ("ES", 500, 1000), ("GC", 1000, 1000), ("MES", 50, 100), ("LE", 500, 1000)):
            for name, fill in (("plain", FILL), ("example", t.EXAMPLE_FILL)):
                with self.subTest(root=root, fill=name):
                    source = t.template("Setup test", "lib", fill, root=root)
                    for item in cf.CORE_INPUTS:
                        self.assertRegex(source, rf"(?m)^{item}\s*=\s*input\.")
                    self.assertIn(f'stop_dollars = input.int({stop}, "Stop ($), window 1", minval=10, maxval={ceiling}', source)
                    self.assertIn(f'w2_stop_dollars = input.int({stop}, "Stop ($), window 2", minval=10, maxval={ceiling}', source)
                    self.assertTrue(cf.has_core(source))
                    with chart_root(root):
                        self.assertEqual(st.repair_pine(source).strip(), source.strip())
                        self.assertEqual(st.pine_problems(source), [])
                    self.assertEqual(tv_problems(source), [])

    def test_no_name_the_desk_declares_is_left_out_of_the_reserved_list(self):
        source = t.template("Setup test", "lib", "<fill>", root="NQ")
        declared = {match.group(1) for match in (ct._DECLARED.match(line) for line in source.splitlines()) if match}
        developers = {f"{letter}_{part}" for letter in t.LETTERS for part in ("name", "long", "short", "stop_long", "stop_short", "ride")}
        self.assertEqual(sorted(declared - set(t.RESERVED) - developers), [])

    def test_the_run_copy_keeps_the_ceiling_and_flattens_from_flat_at(self):
        source = t.template("Setup test", "lib", FILL, root="NQ")
        prepared = st.prepare_backtest(source, "NQ")
        self.assertIn(st.WINDOW_CLOSE_MARKER, prepared)
        self.assertNotIn(st.DAILY_CLOSE_MARKER, prepared)
        self.assertRegex(prepared, r"(?m)^w2_stop_dollars\s*=\s*input\.int\(1000, [^\n]*maxval=1000")
        self.assertEqual(st.prepare_backtest(prepared, "NQ"), prepared)

    def test_the_second_stop_is_checked_like_the_first(self):
        source = t.template("Setup test", "lib", FILL, root="NQ")
        with chart_root("NQ"):
            for value, word in ((2, "one tick"), (2000, "ceiling")):
                wrong = with_inputs(source, w2_stop_dollars=value)
                self.assertTrue(any("w2_stop_dollars" in item and word in item for item in st.pine_problems(wrong)), word)

    def test_the_news_dates_are_sorted_dates_that_have_not_run_out(self):
        for days in (t.FED_DAYS, t.CPI_EVES):
            self.assertEqual(list(days), sorted(set(days)))
            for day in days:
                datetime.strptime(str(day), "%Y%m%d")
            self.assertGreater(datetime.strptime(str(days[-1]), "%Y%m%d"), datetime.now() + timedelta(days=30),
                               "add the next year's dates to setup_template")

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

    def test_has_core_and_the_focus_files(self):
        self.assertTrue(cf.has_core(t.template("T", "lib", FILL, root="NQ")))
        self.assertFalse(cf.has_core(FILL))
        # A script on the two-window skeleton of 18 December still counts.
        self.assertTrue(cf.has_core(" ".join(cf.CORE_INPUTS) + ' "W1" "W1R"'))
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

    def test_the_window_defaults_follow_the_volume_clock(self):
        from futuresfund import volume_clock

        with mock.patch.object(volume_clock, "stored", lambda: CLOCK):
            gold, cattle = t.window_values("GC"), t.window_values("LE")
            kinds = t.next_kinds("LE")
        self.assertEqual(gold, {"w1_start": 820, "w1_minutes": 180, "w2_start": 1800, "w2_minutes": 840, "flat_at": 1600})
        # Cattle trades one day session: no window 2, flat by its end, and no night setup is asked for.
        self.assertEqual((cattle["w2_minutes"], cattle["flat_at"]), (0, 1405))
        self.assertTrue(set(kinds) <= {text for text, _lost in t.OPENING + t.LATER})
        self.assertEqual(ct.flat_bounds("GF"), (1310, 1405))
        self.assertEqual(ct.flat_bounds("MNQ"), (1600, 1655))
        self.assertIn("or ny_close_minute >= 845\n", t.template("Setup test", "lib", FILL, root="LE"))


class ReplyTests(unittest.TestCase):
    def reply(self, fill: str) -> str:
        return f"Title: Three setups\nBuilt from: NQV5\n```pine\n{fill}\n```"

    def test_a_reply_becomes_a_script(self):
        built = t.build(self.reply("//@version=5\npv = input.float(5)\nw1_start = input.int(1000)\n" + FILL), "NQ", "5-minute")
        self.assertEqual((built["title"], built["problems"], built["dropped"]), ("Three setups", [], ["the version line", "pv", "w1_start"]))
        with chart_root("NQ"):
            self.assertEqual(st.pine_problems(st.repair_pine(built["source"])), [])
        self.assertEqual(ct.fill_of(built["source"]), built["fill"])

    def test_what_a_setup_leaves_out_is_filled_in(self):
        fill = "a_long = w1_first\nb_short = w2_first"
        source = t.build(self.reply(fill), "NQ", "5-minute")["source"]
        for line in ('a_name = "Setup A"', "a_short = false", "b_long = false", "b_stop_short = float(na)", "b_ride = false"):
            self.assertIn(line + "\n", source)
        with chart_root("NQ"):
            self.assertEqual(st.pine_problems(source), [])

    def test_a_reply_that_cannot_be_used_says_why(self):
        for fill, words in (("", "no code"), ("x = close", "declares no setup"), ("a_long = true", "declares 1 setup."),
                            ("a_long = true\nc_long = true", "in that order"),
                            (FILL + '\nif a_long\n    strategy.entry("L", strategy.long)', "places or closes orders")):
            reply = self.reply(fill) if fill else "I could not write it."
            built = t.build(reply, "NQ", "5-minute")
            self.assertTrue(any(words in item for item in built["problems"]), (words, built["problems"]))
            self.assertEqual(built["source"], "")

    def test_a_setups_name_is_never_read_as_a_repeat_of_another_trade(self):
        fill = FILL.replace('"Kind b"', '"Second push, again and again (retry) of the day"')
        source = t.build(self.reply(fill), "NQ", "5-minute")["source"]
        name = re.search(r'(?m)^b_name = "([^"]*)"$', source).group(1)
        self.assertLessEqual(len(name), t.NAME_CHARS)
        self.assertEqual(setup_of(f"Setup B: {name} long"), "setup b")
        self.assertEqual(setup_of("Setup A: Second push short"), "setup a")


class PromptTests(unittest.TestCase):
    def prompt(self, root="NQ", **more) -> str:
        from futuresfund import volume_clock

        with mock.patch.object(volume_clock, "stored", lambda: {}):
            return t.fill_prompt(root, "5-minute", **more)

    def test_a_new_script_is_asked_for_three_kinds_at_different_times_and_shown_nqv5(self):
        text = self.prompt(reviews=[{"title": "Draft A", "review": ["It traded 40 times and needs 100."]}],
                           example={"file": "Golden.txt", "root": "NQ", "timeframe": "5m", "net_profit": 36566.0, "win_rate": 43.19,
                                    "profit_factor": 1.5, "source": "x = close"})
        self.assertTrue(text.startswith("Write a strategy of several setups for NQ on the 5-minute chart"))
        shown = text.split("How setups of NQV5 look", 1)[1].split("```pine\n", 1)[1].split("```", 1)[0]
        self.assertGreaterEqual(len(t.setups_in(shown)), 1)
        self.assertLessEqual(shown.count("_name ="), 4)
        self.assertIn("Give each setup one reason to enter and at most one filter of its own", text)
        self.assertIn("Draft A: It traded 40 times and needs 100.", text)
        self.assertIn("It made $36,566 in a year on NQ 5m", text)
        self.assertIn("24 chart patterns (49 to 55% of even brackets).", text)
        self.assertNotIn("20211103", text)   # the news dates are not worth the reader's room
        self.assertLess(len(text), 24_000)
        again = self.prompt(problems="YOUR PART declares 1 setup.", previous="a_long = true")
        self.assertIn("sent back: YOUR PART declares 1 setup.", again)
        self.assertTrue(again.rstrip().endswith("a_long = true\n```"))

    def test_the_goal_is_what_the_library_pages_boxes_say(self):
        from futuresfund import book

        limits = {**book.strategy_acceptance(), "use_trades": True, "min_trades": 137, "use_win_rate": True, "win_rate": 41.5}
        with mock.patch.object(book, "strategy_acceptance", lambda *a, **k: dict(limits)):
            text = self.prompt()
        self.assertIn("at least 137 trades", text)
        self.assertIn("at least 41.5 percent of the trades winning", text)

    def test_the_kinds_come_one_from_each_part_of_the_day_and_change_every_time(self):
        seen = set()
        with mock.patch.dict(t._TURN, {"n": 0}):
            for _ in range(84):
                first, later, night = self.kinds("NQ")
                self.assertIn(first, [text for text, _lost in t.OPENING])
                self.assertIn(later, [text for text, _lost in t.LATER])
                self.assertIn(night, [text for text, _lost in t.NIGHT])
                seen.add((first, later, night))
            self.assertEqual(len(seen), 84)
            for _ in range(84):
                for text in self.kinds("ES"):
                    self.assertFalse(any(text == kind and "ES" in lost for kind, lost in t.LATER + t.NIGHT), text)

    def kinds(self, root):
        from futuresfund import volume_clock

        with mock.patch.object(volume_clock, "stored", lambda: {}):
            return t.next_kinds(root)

    def test_no_kind_is_an_idea_measured_as_chance(self):
        for text, _lost in t.OPENING + t.LATER + t.NIGHT:
            for word in ("VWAP", "gap", "premarket", "wick", "delta"):
                self.assertNotIn(word.lower(), text.lower())

    def test_a_revision_keeps_what_worked_and_an_old_draft_becomes_setup_a(self):
        ask = {"name": "created_a.pine", "result": "$20,000 profit.", "findings": ["Setup B: Kind b lost $900 in 20 trades."], "fill": FILL}
        text = self.prompt(revise=ask)
        self.assertTrue(text.startswith("Revise YOUR PART of the draft below for NQ"))
        self.assertIn("Setup B: Kind b lost $900", text)
        self.assertIn("keep every setup that made money", text)
        self.assertNotIn("Build it from these kinds", text)
        self.assertNotIn("Make its signal setup a", text)
        old = self.prompt(revise={**ask, "fill": "long_signal = close > open\nshort_signal = false"})
        self.assertIn("Make its signal setup a, and add one or two setups", old)

    def test_a_script_writer_is_not_told_to_follow_other_notes(self):
        from futuresfund.llm import _system

        text = _system("5 min strategy developer")
        self.assertNotIn("before any other source", text)
        self.assertNotIn("strategy.close_all", text)


class TrialTests(unittest.TestCase):
    """One run on the last year before a new script is queued (setup_template.trial_problems, strategy_team._trial)."""

    LIMITS = {"min_trades": 150}

    def look(self, measured, fill=FILL):
        with mock.patch("futuresfund.objective.stage_bars", return_value=self.LIMITS):
            return t.trial_problems(measured, fill)

    def test_a_setup_that_cannot_come_true_is_named_with_the_reason(self):
        rolling = "a_hi = ta.highest(high, 5)\n" + FILL.replace("a_long =", "a_long = close > a_hi and ", 1)
        self.assertEqual(t._never_true(rolling, "a"), "close > a_hi")
        self.assertEqual(t._never_true(rolling.replace("close > a_hi", "close > a_hi[1]"), "a"), "")
        self.assertEqual(t._never_true(rolling.replace("ta.highest(high, 5)", "ta.highest(high, 5)[1]"), "a"), "")
        stops, again = self.look({"trades": 200, "setups": {"Setup B: Kind b": [1.0, 100, 50], "Setup C: Kind c": [1.0, 100, 50]}}, rolling)
        self.assertEqual(stops, [])
        self.assertEqual(len(again), 1)
        self.assertIn("Setup a traded 0 times", again[0])
        self.assertIn("close > a_hi can never be true", again[0])

    def test_enough_trades_need_no_second_look_and_too_few_do(self):
        full = {"Setup A: Kind a": [0.0, 60, 20], "Setup B: Kind b": [0.0, 60, 20], "Setup C: Kind c": [0.0, 60, 20]}
        self.assertEqual(self.look({"trades": 180, "setups": full}), ([], []))
        few = {key: [0.0, 10, 4] for key in full}
        self.assertEqual(self.look({"trades": 30, "setups": few}), ([], ["All setups together traded 30 times and need 150 a year."]))

    def test_an_engine_error_stops_the_script(self):
        self.assertEqual(self.look({"error": "bad line"}), (["The engine stopped it: bad line"], []))

    def test_the_trial_never_costs_a_draft(self):
        board = mock.Mock()
        with mock.patch("futuresfund.research_bars.research_series", side_effect=OSError("no file")):
            self.assertEqual(st._trial(board, "x", "NQ", "5m", FILL), ([], []))
        with mock.patch("futuresfund.research_bars.research_series", return_value=[{}] * 100), \
                mock.patch("futuresfund.backtrader_engine.run_script", return_value={"stopped": True}):
            self.assertEqual(st._trial(board, script(FILL), "NQ", "5m", FILL), ([], []))


class StopTests(unittest.TestCase):
    def test_a_stop_given_as_an_input_is_the_stop_that_runs(self):
        # merge_risk's $1,000 target, which these scripts do not have, turned a $1,000 stop into $750 (2026-12-25).
        from futuresfund.backtrader_engine import script_as_run

        source = script(FILL, stop_dollars=1000)
        with chart_root("NQ"):
            plain = script_as_run(source, None, "NQ")
            self.assertIn("stop_dollars = input.int(1000,", plain)
            for name in ("stop_dollars", "Stop ($), window 1"):
                self.assertEqual(script_as_run(source, {name: 1000}, "NQ"), plain)

    def test_a_script_with_its_own_target_still_keeps_the_stop_under_it(self):
        from futuresfund.strategy import _keep_target_above_stop

        text = 'stop_dollars = input.int(500, "Stop ($)")\ntp_dollars = input.int(400, "Take Profit ($)")'
        self.assertEqual(_keep_target_above_stop(text, {"stop_dollars": 500, "tp_dollars": 400})["stop_dollars"], 300)


class ExampleTests(unittest.TestCase):
    def test_the_example_never_shows_the_answer(self):
        self.assertEqual(t.example_fill(), t.EXAMPLE_FILL.strip())
        asked = [t.OPENING[0][0], t.LATER[0][0], t.NIGHT[0][0]]
        left = t.example_fill(asked, "NQ")
        self.assertEqual(t.setups_in(left), ["a"])
        self.assertIn('a_name = "Ride after a win"', left)
        self.assertNotIn("d_", left.replace("and_", ""))
        for root in ("NQ", "ES", "GC"):
            for kinds in ([], asked):
                built = t.build(f"Title: X\nBuilt from: y\n```pine\n{t.example_fill(kinds, root)}\n```", root, "5-minute")
                self.assertEqual([p for p in built["problems"] if "setup" not in p.lower()], [], (root, kinds))


class BehaviourTests(unittest.TestCase):
    """What the template must never do, trade by trade."""

    def run_both(self, source: str, bars: list[Bar], root: str = "NQ") -> list[dict]:
        trades = run_pine(source, bars, {}, root=root, timeframe="5m")
        if NODE:
            from futuresfund.pinets_engine import run_pinets

            other = run_pinets(source, bars, "5m", root)
            self.assertEqual([(*row, round(item["pnl"])) for row, item in zip(brief(other), other)],
                             [(*row, round(item["pnl"])) for row, item in zip(brief(trades), trades)], "PineTS takes other trades")
        return trades

    def test_the_limits_hold_on_random_markets(self):
        for seed in (1, 2, 3):
            for values in ({}, {"setup_tries_max": 2}):
                with self.subTest(seed=seed, **values):
                    trades = self.run_both(script(**values), random_bars(seed))
                    self.assertGreater(len(trades), 20)
                    shape = shape_of(trades, {"w1_start": 930, "w1_minutes": 60, "w2_start": 1800, "w2_minutes": 360}, "NQ")
                    self.assertEqual((shape["max_per_window"], shape["max_per_day"]), (3, 4))
                    self.assertEqual((shape["retries_after_win"], shape["outside_window"]), (0, 0))
                    for before, after in zip(trades, trades[1:]):
                        self.assertLessEqual(before["exit_time"], after["entry_time"])
                    for trade in trades:
                        # The stop is $500; a bar that opens past it can only cost more by its gap, and these bars have none.
                        self.assertGreaterEqual(trade["pnl"], -520, trade)
                        minute = int(trade["exit_time"][11:13]) * 60 + int(trade["exit_time"][14:16])
                        self.assertFalse(16 * 60 <= minute < 18 * 60, trade)

    def moves(self, start: str, points: list[float]) -> dict:
        first = ny(start)
        return {(when.date(), when.hour * 60 + when.minute): point
                for when, point in ((first + timedelta(minutes=5 * k), point) for k, point in enumerate(points))}

    def bars_for(self, points: list[float], **more) -> list[Bar]:
        return market_bars(self.moves("2026-12-01 09:30", points), ny("2026-12-01 00:00"), ny("2026-12-01 17:00"), **more)

    def test_a_setup_tries_again_only_after_a_loss_and_only_when_allowed(self):
        lose = [5, -13, -13, -5, 5, 5, 5]                 # the first long is stopped; later candles signal again
        win = [5] + [12] * 5 + [-5, 5, 5]                 # the first long reaches its target
        self.assertEqual(len(self.run_both(script(ONLY_A), self.bars_for(lose))), 1)
        twice = self.run_both(script(ONLY_A, setup_tries_max=2), self.bars_for(lose))
        self.assertEqual([row["exit_signal"] == "Flat by" for row in twice], [False, True])
        self.assertEqual(len(self.run_both(script(ONLY_A, setup_tries_max=2), self.bars_for(win))), 1)
        # Another setup may trade after a win: it is a different kind of trade.
        after = self.run_both(script(FILL), self.bars_for(win))
        self.assertEqual([row["entry_signal"] for row in after][:2], ["Setup A: Kind a long", "Setup B: Kind b long"])

    def stop_of(self, level: str, points: list[float]) -> float:
        fill = setups(a=("close > open", "false", level, "float(na)", "false"), b=("false", "false", "float(na)", "float(na)", "false"))
        trade = self.run_both(script(fill), self.bars_for(points))[0]
        return -trade["pnl"]

    def test_the_stop_sits_at_the_level_between_a_quarter_and_the_whole_of_the_most_it_may_risk(self):
        fall = [5] + [-10] * 8
        self.assertAlmostEqual(self.stop_of("close - 15", fall), 300, delta=1)      # 15 points at $20
        self.assertAlmostEqual(self.stop_of("close - 90", fall), 500, delta=1)      # too far: the window's stop
        self.assertAlmostEqual(self.stop_of("float(na)", fall), 500, delta=1)       # none given: the window's stop
        self.assertAlmostEqual(self.stop_of("close - 1", fall), 125, delta=1)       # too close: a quarter of it
        self.assertAlmostEqual(self.stop_of("close + 40", fall), 125, delta=1)      # on the wrong side: the same

    def test_only_the_first_trade_of_window_1_risks_the_whole_stop(self):
        trades = self.run_both(script(FILL), self.bars_for([5, -13, -13, 16]))
        self.assertEqual([(row["entry_signal"], round(row["pnl"], -1)) for row in trades[:2]],
                         [("Setup A: Kind a long", -500), ("Setup B: Kind b short", -300)])

    def test_a_ride_has_no_target_and_ends_on_a_close_past_the_bands_middle(self):
        fill = setups(a=("close > open", "false", "float(na)", "float(na)", "true"), b=("false", "false", "float(na)", "float(na)", "false"))
        up = [20] * 12
        trade = self.run_both(script(fill), self.bars_for(up + [-20] * 12))[0]
        self.assertGreater(trade["pnl"], 1000)                         # past the 2-to-1 target of $1,000
        self.assertEqual(trade["exit_signal"], "Ride over: under the band's middle")

    def test_an_alert_tells_the_desk_the_trades_name_stop_and_target(self):
        source = script(FILL)
        self.assertIn('alert_message=desk_tell("Setup A: " + a_name + " long", trade_stop, trade_target)', source)
        self.assertIn('"signal=" + what + ";\\ndesk_stop="', source)

    def test_a_trade_is_never_carried_into_another_session(self):
        hold = setups(a=("close > open", "false", "float(na)", "float(na)", "false"), b=("false", "false", "float(na)", "float(na)", "false"))
        # An early close: nothing trades from 13:00 to 18:00, so the day's flat time never comes.
        plan = day_plan({"2026-11-30 09:30": 5, "2026-12-01 09:30": 5})
        bars = market_bars(plan, ny("2026-11-30 00:00"), ny("2026-12-01 17:00"), is_open=early_close("2026-11-30"))
        self.assertEqual([(row[0], row[2], row[3]) for row in brief(self.run_both(script(hold), bars))],
                         [("2026-11-30 09:30", "2026-12-01 09:25", "Out before the day session"), ("2026-12-01 09:30", "2026-12-01 15:55", "Flat by")])
        # Window 1 from 08:20, as gold's clock may put it: the night's trade is out when it opens, and its own trade stays past 09:30.
        plan = day_plan({"2026-11-30 23:55": 5, "2026-12-01 08:20": 5, "2026-12-01 08:25": 5})
        bars = market_bars(plan, ny("2026-11-30 12:00"), ny("2026-12-01 17:00"))
        self.assertEqual([(row[0], row[2], row[3]) for row in brief(self.run_both(script(hold, w1_start=820), bars))],
                         [("2026-11-30 23:55", "2026-12-01 08:20", "Out before window 1"), ("2026-12-01 08:25", "2026-12-01 15:55", "Flat by")])
        # Cattle: one day session, so every trade is out on its last candle.
        plan = day_plan({"2026-11-30 11:30": 0.1, "2026-12-01 11:30": 0.1})
        bars = market_bars(plan, ny("2026-11-30 00:00"), ny("2026-12-03 00:00"), is_open=cattle_open, price=180.0, pad=0.1)
        self.assertEqual([(row[0], row[2]) for row in brief(self.run_both(script(hold, root="LE"), bars, root="LE"))],
                         [("2026-11-30 11:30", "2026-11-30 14:00"), ("2026-12-01 11:30", "2026-12-01 14:00")])

    def test_a_switched_off_setup_does_not_trade_and_the_results_come_by_setup(self):
        bars = random_bars(4)
        trades = run_pine(script(FILL), bars, {}, root="NQ", timeframe="5m")
        by = setup_results(trades)
        self.assertEqual(list(by), ["Setup A: Kind a", "Setup B: Kind b", "Setup C: Kind c"])
        self.assertEqual(sum(cell[1] for cell in by.values()), len(trades))
        self.assertAlmostEqual(sum(cell[0] for cell in by.values()), sum(row["pnl"] for row in trades), delta=1)
        off = script(FILL).replace('a_on = input.bool(true', 'a_on = input.bool(false')
        self.assertNotIn("Setup A: Kind a", setup_results(run_pine(off, bars, {}, root="NQ", timeframe="5m")))
        self.assertEqual(setup_results([{"entry_signal": "W1", "pnl": 5.0}]), {})

    def test_no_window_1_trade_on_a_news_day_when_asked(self):
        plan = day_plan({"2026-12-09 09:30": 5})   # a Fed decision day
        self.assertIn(20261209, t.FED_DAYS)
        bars = market_bars(plan, ny("2026-12-09 00:00"), ny("2026-12-09 17:00"))
        self.assertEqual(len(self.run_both(script(ONLY_A), bars)), 1)
        self.assertEqual(self.run_both(script(ONLY_A).replace("news_skip = input.bool(false", "news_skip = input.bool(true"), bars), [])

    @unittest.skipUnless(NODE, "PineTS needs node")
    def test_the_labels_say_why_an_empty_window_did_not_trade(self):
        from futuresfund.pinets_engine import _candles

        bundle = pinets_bundle()
        self.assertIsNotNone(bundle, "the PineTS bundle is not installed")
        cases = {
            "no signal": (script(ONLY_A), day_plan({}), "No trade in window 1: no signal"),
            "the setup's reason": (script(ONLY_A + '\nif w1_in and close == open\n    why_no_trade := "flat candles"'), day_plan({}),
                                   "No trade in window 1: flat candles"),
        }
        for name, (source, plan, expected) in cases.items():
            with self.subTest(name):
                bars = market_bars(plan, ny("2026-12-01 00:00"), ny("2026-12-01 12:00"))
                request = {"bundle": str(bundle), "source": source, "symbol": "NQ", "timeframe": "5", "pointvalue": 20,
                           "mintick": 0.25, "candles": _candles(bars)}
                out = subprocess.run(["node", str(ROOT / "tests" / "creation_label_probe.mjs")], input=json.dumps(request),
                                     capture_output=True, text=True, timeout=300, cwd=str(ROOT))
                reply = json.loads(out.stdout)
                self.assertIsNone(reply.get("error"), reply)
                self.assertIn(("2026-12-01 10:30", expected),
                              [(bars[int(label["x"])].when.strftime("%Y-%m-%d %H:%M"), label["text"]) for label in reply["labels"]])


if __name__ == "__main__":
    unittest.main()

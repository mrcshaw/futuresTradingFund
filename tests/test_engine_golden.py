"""Both engines against their golden trade lists on one fixed window of NQ 5-minute bars.

The owner's five NQ scripts (the ones behind tests/tv_cases/tradingview_lists) run through PineTS and through the
desk's own runtime on tests/tv_cases/engine_golden/nq_5m_2026-08-11_to_2026-10-30.json: 58 Globex sessions of
TradingView export and Databento bars with no Yahoo fill and no hole. Each engine must give exactly the trades stored
beside the bars (tests/make_engine_golden.py makes them), prices to the tick and dollars to the cent, and must keep
at least the stored agreement with TradingView's own list after a 25-session cold-start margin. A golden that moved is
a change in an engine, intended or not; the top of the maker says how to regenerate when it is intended. The two
engines' goldens must hold the same trades, so a one-sided regeneration shows as a difference against the other.

A script the runtime refuses (PineUnsupported) has a golden without trades and is skipped here until the runtime
runs it; once it does, the golden must be regenerated and the test asserts the list. FUTURES_FAST_TESTS=1 leaves the
runtime half out. Only the PineTS class waits for PineTS (.tools/pinets/node_modules and node); the fixture checks
and the runtime are pure Python and run everywhere.
"""

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from tests.make_engine_golden import (
    BARS_FILES, BARS_NAME, CASES, ENGINE_FILES, ENGINES, FOLDER, LISTS, MARGIN_SESSIONS, REPO, SESSIONS, _commit,
    bars_series, bars_sha1, compare_from, day_session_holes, desk_version, epoch_of, golden_disagreements, golden_path,
    load_bars, make_bars, run_engine, session_date, stamp, tradingview_match, tradingview_rows,
)

PINETS = bool(shutil.which("node")) and (REPO / ".tools" / "pinets" / "node_modules").is_dir()
needs_pinets = unittest.skipUnless(PINETS, "PineTS is not installed here (.tools/pinets/node_modules is missing)")
FAST = os.environ.get("FUTURES_FAST_TESTS", "").strip() == "1"
_LOADED: dict = {}


def _fixture() -> tuple[dict, list]:
    """The bars file read once for the module."""
    if "bars" not in _LOADED:
        _LOADED["bars"] = load_bars(FOLDER)
    return _LOADED["bars"]


def _golden(test: unittest.TestCase, name: str, engine: str) -> dict:
    path = golden_path(FOLDER, name, engine)
    if not path.is_file():
        test.fail(f"{path.name} is missing: make it with tests/make_engine_golden.py golden --engine {engine} --case {name}")
    return json.loads(path.read_text(encoding="utf-8"))


def _difference(case: str, engine: str, got: list, golden: dict, source: str) -> str:
    """Where the engine's list first leaves the golden, with what changed around it."""
    expected = golden["trades"]
    first = next((k for k, (now, then) in enumerate(zip(got, expected)) if now != then), min(len(got), len(expected)))
    now = got[first] if first < len(got) else None
    then = expected[first] if first < len(expected) else None
    notes = []
    if engine == "pinets" and desk_version() != golden.get("desk_version"):
        notes.append(f"the desk patches are version {desk_version()} now, {golden.get('desk_version')} when the golden was made")
    if hashlib.sha1(source.encode("utf-8")).hexdigest() != golden.get("script_sha1"):
        notes.append("the script's text changed since the golden was made")
    return (
        f"{case} on {engine}: {len(got)} trades now, {len(expected)} in the golden"
        + ("; " + "; ".join(notes) if notes else "")
        + f". First difference at trade {first + 1}: now {now}, golden {then}. If an engine change is intended, regenerate "
        f"with tests/make_engine_golden.py golden --engine {engine} --case {case} and read the diff trade by trade."
    )


def _tradingview_check(test: unittest.TestCase, case, engine: str, trades: list, golden: dict) -> None:
    """The agreement with the owner's TradingView list is at least what the golden recorded."""
    stored = golden["tradingview"]
    now = tradingview_match(trades, tradingview_rows(LISTS / case.tradingview), stored["compare_from"], stored["compare_to"])
    note = (
        f"{case.name} on {engine} against {stored['list']} from {stored['compare_from']}: now {now['matched']} matched, "
        f"{now['tv_only']} TradingView only, {now['engine_only']} engine only; the golden had {stored['matched']}, "
        f"{stored['tv_only']} and {stored['engine_only']}. First TradingView-only trade now: "
        f"{now['tv_only_trades'][:1]}; first engine-only: {now['engine_only_trades'][:1]}."
    )
    test.assertGreaterEqual(now["matched"], stored["matched"], note)
    test.assertLessEqual(now["tv_only"], stored["tv_only"], note)
    test.assertLessEqual(now["engine_only"], stored["engine_only"], note)


def _engine_cases(test: unittest.TestCase, engine: str) -> None:
    fixture, bars = _fixture()
    for case in CASES:
        with test.subTest(case=case.name):
            golden = _golden(test, case.name, engine)
            source = (REPO / case.script).read_text(encoding="utf-8")
            trades, unsupported = run_engine(engine, source, bars, fixture["root"], fixture["timeframe"])
            if golden["trades"] is None:
                if unsupported is not None:
                    test.skipTest(f"the runtime does not take stop entries yet ({unsupported})")
                test.fail(
                    f"the {engine} now runs {case.name} ({len(trades)} trades) but its golden holds no trades: make it with "
                    f"tests/make_engine_golden.py golden --engine {engine} --case {case.name} and read the list trade by trade"
                )
            test.assertIsNone(unsupported, f"the {engine} no longer runs {case.name}: {unsupported}")
            test.assertEqual(trades, golden["trades"], _difference(case.name, engine, trades, golden, source))
            _tradingview_check(test, case, engine, trades, golden)


class FixtureTests(unittest.TestCase):
    """The bars file and the goldens are whole and belong together. Pure Python: no PineTS needed."""

    def test_the_bars_are_one_clean_window(self):
        fixture, bars = _fixture()
        epochs = [bar.epoch for bar in bars]
        self.assertEqual(len(bars), fixture["bars_count"])
        self.assertTrue(all(later > earlier for earlier, later in zip(epochs, epochs[1:])), "the bars are not in strict time order")
        self.assertEqual(stamp(epochs[0]), fixture["first_bar"])
        self.assertEqual(stamp(epochs[-1]), fixture["last_bar"])
        self.assertEqual(fixture["sessions"], SESSIONS, "the window holds 58 Globex sessions: 35 and 21 from the exports, 2 from Databento")
        self.assertEqual(len({session_date(epoch) for epoch in epochs}), SESSIONS)
        self.assertNotIn("yahoo", fixture["sources"], "a Yahoo-filled bar can differ from TradingView's by a tick")
        self.assertEqual(sum(fixture["sources"].values()), len(bars))
        holes, closures = day_session_holes(epochs, epoch_of(fixture["from"]), epoch_of(fixture["to"]))
        self.assertEqual(holes, [])
        self.assertEqual(fixture["day_session_holes"], 0)
        self.assertEqual([item["date"] for item in closures], ["2026-09-07"], "Labor Day's early close is the only closure")
        for bar in bars:
            self.assertTrue(bar.l <= min(bar.o, bar.c) <= max(bar.o, bar.c) <= bar.h, f"bar {stamp(bar.epoch)} is not a bar")
            self.assertGreaterEqual(bar.v, 0)

    def test_every_case_has_a_golden_for_each_engine_made_on_these_bars(self):
        fixture, _ = _fixture()
        identity = bars_sha1(fixture)
        since = compare_from(fixture)
        for case in CASES:
            self.assertTrue((REPO / case.script).is_file(), f"{case.script} is gone")
            self.assertTrue((LISTS / case.tradingview).is_file(), f"{case.tradingview} is gone")
            for engine in ENGINES:
                with self.subTest(case=case.name, engine=engine):
                    golden = _golden(self, case.name, engine)
                    self.assertEqual((golden["case"], golden["engine"], golden["script"]), (case.name, engine, case.script))
                    self.assertEqual(golden["bars"], BARS_NAME)
                    self.assertEqual(golden["bars_sha1"], identity, "the golden was made on other bars")
                    if golden["trades"] is None:
                        self.assertTrue(golden["unsupported"], "a golden without trades must say why the engine did not run the script")
                        self.assertIsNone(golden["tradingview"])
                    else:
                        self.assertIsNone(golden["unsupported"])
                        self.assertEqual(golden["tradingview"]["margin_sessions"], MARGIN_SESSIONS)
                        self.assertEqual(golden["tradingview"]["compare_from"], since)
                        self.assertEqual(golden["tradingview"]["compare_to"], fixture["last_bar"])
                        self.assertEqual(golden["tradingview"]["list"], f"tradingview_lists/{case.tradingview}")

    def test_both_engines_goldens_hold_the_same_trades(self):
        """A one-sided regeneration after an engine change shows as a difference against the other engine's golden."""
        self.assertEqual(golden_disagreements(FOLDER), [], "regenerate the other engine only when its change is intended too")
        compared = [
            case.name for case in CASES
            if all(json.loads(golden_path(FOLDER, case.name, engine).read_text(encoding="utf-8"))["trades"] is not None for engine in ENGINES)
        ]
        self.assertEqual(compared, [case.name for case in CASES], "every case has trades from both engines to compare")


@needs_pinets
class PineTSGoldenTests(unittest.TestCase):
    def test_every_script_takes_its_golden_trades_and_keeps_its_tradingview_agreement(self):
        _engine_cases(self, "pinets")


@unittest.skipIf(FAST, "FUTURES_FAST_TESTS=1 leaves the runtime half out")
class RuntimeGoldenTests(unittest.TestCase):
    def test_every_script_takes_its_golden_trades_and_keeps_its_tradingview_agreement(self):
        _engine_cases(self, "runtime")


class SkipGateTests(unittest.TestCase):
    def test_only_the_pinets_class_waits_for_pinets(self):
        """A checkout without Node still runs the fixture checks and the runtime golden; only PineTS skips."""
        with mock.patch("shutil.which", return_value=None), mock.patch.dict(os.environ, {"FUTURES_FAST_TESTS": ""}):
            spec = importlib.util.spec_from_file_location("tests.engine_golden_without_node", Path(__file__))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        self.assertFalse(module.PINETS)
        self.assertTrue(getattr(module.PineTSGoldenTests, "__unittest_skip__", False), "PineTS cannot run without node")
        for name in ("FixtureTests", "RuntimeGoldenTests"):
            self.assertFalse(getattr(getattr(module, name), "__unittest_skip__", False), f"{name} is pure Python and must run without PineTS")


class MakerTests(unittest.TestCase):
    """The maker's provenance, its cross-engine check and its choice of series."""

    def _checkout(self) -> tuple[Path, list[str]]:
        """A small git checkout with one committed engine file and one committed note."""
        folder = Path(tempfile.mkdtemp(prefix="engine-golden-commit-"))
        self.addCleanup(shutil.rmtree, folder, True)
        git = ["git", "-C", str(folder), "-c", "user.name=tests", "-c", "user.email=tests@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run([*git, "init", "-q"], check=True, capture_output=True, text=True, timeout=60)
        (folder / "futuresfund").mkdir()
        (folder / "futuresfund" / "engine.py").write_text("one\n", encoding="utf-8")
        (folder / "notes.md").write_text("notes\n", encoding="utf-8")
        subprocess.run([*git, "add", "."], check=True, capture_output=True, text=True, timeout=60)
        subprocess.run([*git, "commit", "-q", "-m", "one"], check=True, capture_output=True, text=True, timeout=60)
        return folder, git

    def test_the_commit_is_named_only_while_the_engine_files_are_committed(self):
        folder, git = self._checkout()
        sha = subprocess.run([*git, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=60).stdout.strip()
        self.assertTrue(sha)
        engine = ("futuresfund/engine.py",)
        self.assertEqual(_commit(folder, engine), sha)
        self.assertEqual(_commit(folder), sha, "without paths the bare commit is the answer")
        self.assertEqual(_commit(folder, ("futuresfund/not_here.py",)), sha, "a path the checkout lacks is ignored")
        (folder / "notes.md").write_text("changed notes\n", encoding="utf-8")
        self.assertEqual(_commit(folder, engine), sha, "a change outside the engine files leaves the commit true")
        (folder / "futuresfund" / "engine.py").write_text("two\n", encoding="utf-8")
        self.assertEqual(_commit(folder, engine), f"uncommitted work on {sha}")
        subprocess.run([*git, "checkout", "--", "futuresfund/engine.py"], check=True, capture_output=True, text=True, timeout=60)
        self.assertEqual(_commit(folder, engine), sha)
        (folder / "futuresfund" / "broker.py").write_text("new\n", encoding="utf-8")
        self.assertEqual(_commit(folder, ("futuresfund/engine.py", "futuresfund/broker.py")), f"uncommitted work on {sha}", "an untracked engine file is uncommitted work")
        outside = Path(tempfile.mkdtemp(prefix="engine-golden-no-git-"))
        self.addCleanup(shutil.rmtree, outside, True)
        self.assertEqual(_commit(outside, engine), "", "outside a checkout there is no commit to name")

    def test_the_engine_files_behind_each_stage_exist(self):
        for engine in ENGINES:
            self.assertIn(engine, ENGINE_FILES)
            for name in ENGINE_FILES[engine]:
                self.assertTrue((REPO / name).is_file(), f"{name} named for the {engine} goldens is gone")
        for name in BARS_FILES:
            self.assertTrue((REPO / name).is_file(), f"{name} named for the bars is gone")
        self.assertIn("futuresfund/pine_runtime.py", ENGINE_FILES["runtime"])
        self.assertIn("futuresfund/tv_broker.py", ENGINE_FILES["runtime"])
        self.assertIn("futuresfund/pinets_run.mjs", ENGINE_FILES["pinets"])
        self.assertIn("futuresfund/research_bars.py", BARS_FILES)

    def test_a_one_sided_golden_change_is_a_disagreement(self):
        folder = Path(tempfile.mkdtemp(prefix="engine-golden-copy-"))
        self.addCleanup(shutil.rmtree, folder, True)
        for case in CASES:
            for engine in ENGINES:
                shutil.copy(golden_path(FOLDER, case.name, engine), golden_path(folder, case.name, engine))
        self.assertEqual(golden_disagreements(folder), [])
        case = CASES[1]
        path = golden_path(folder, case.name, "runtime")
        golden = json.loads(path.read_text(encoding="utf-8"))
        golden["trades"][0]["exit_price"] = round(golden["trades"][0]["exit_price"] + 0.25, 2)
        path.write_text(json.dumps(golden), encoding="utf-8")
        found = golden_disagreements(folder)
        self.assertEqual(len(found), 1, found)
        self.assertIn(case.name, found[0])
        self.assertIn("first difference at trade 1", found[0])
        self.assertEqual(golden_disagreements(folder, names=(CASES[0].name,)), [], "another case alone still agrees")
        golden["trades"], golden["unsupported"] = None, "the runtime does not take stop entries"
        path.write_text(json.dumps(golden), encoding="utf-8")
        self.assertEqual(golden_disagreements(folder), [], "a golden without trades is left out of the comparison")

    def _series_rows(self, window: tuple[str, str]) -> list[dict]:
        start, end = epoch_of(window[0]), epoch_of(window[1])
        return [{"t": epoch, "o": 100.0, "h": 101.0, "l": 99.0, "c": 100.5, "v": 10, "source": "tradingview"} for epoch in range(start, end, 300)]

    def test_the_bars_come_from_full_series_where_the_checkout_has_it(self):
        import futuresfund
        import futuresfund.research_bars  # noqa: F401  (the package attribute the stub stands in for)

        window = ("2026-08-11 18:00", "2026-08-12 17:00")
        rows = self._series_rows(window)
        calls = []
        stub = types.SimpleNamespace(
            _WIDTH={"5m": 300},
            full_series=lambda root, timeframe, **kw: (calls.append(("full_series", root, timeframe, kw)) or list(rows)),
            research_series=lambda root, timeframe, **kw: (calls.append(("research_series", root, timeframe, kw)) or list(rows)),
        )
        self.assertEqual(bars_series(stub)[0], "full_series")
        folder = Path(tempfile.mkdtemp(prefix="engine-golden-bars-"))
        self.addCleanup(shutil.rmtree, folder, True)
        with mock.patch.object(futuresfund, "research_bars", stub), mock.patch("builtins.print"):
            fixture = make_bars(folder=folder, window=window)
        self.assertEqual([call[0] for call in calls], ["full_series"], "research_series is not read where full_series exists")
        self.assertEqual(calls[0][1:], ("NQ", "5m", {"include_live": True}))
        self.assertEqual(fixture["made_from"]["series"], "research_bars.full_series")
        self.assertEqual((fixture["bars_count"], fixture["sessions"], fixture["sources"]), (len(rows), 1, {"tradingview": len(rows)}))
        self.assertEqual(fixture["made_from"]["commit"], _commit(REPO, BARS_FILES))
        written = json.loads((folder / BARS_NAME).read_text(encoding="utf-8"))
        self.assertEqual(written["made_from"]["series"], "research_bars.full_series")

    def test_the_bars_fall_back_to_research_series_where_full_series_is_missing(self):
        import futuresfund
        import futuresfund.research_bars  # noqa: F401

        window = ("2026-08-11 18:00", "2026-08-12 17:00")
        rows = self._series_rows(window)
        calls = []
        stub = types.SimpleNamespace(
            _WIDTH={"5m": 300},
            research_series=lambda root, timeframe, **kw: (calls.append(("research_series", root, timeframe, kw)) or list(rows)),
        )
        self.assertEqual(bars_series(stub)[0], "research_series")
        folder = Path(tempfile.mkdtemp(prefix="engine-golden-bars-"))
        self.addCleanup(shutil.rmtree, folder, True)
        with mock.patch.object(futuresfund, "research_bars", stub), mock.patch("builtins.print"):
            fixture = make_bars(folder=folder, window=window)
        self.assertEqual([call[0] for call in calls], ["research_series"])
        self.assertEqual(fixture["made_from"]["series"], "research_bars.research_series")
        self.assertEqual(fixture["bars_count"], len(rows))

    def test_the_fixture_says_which_series_made_it(self):
        fixture, _ = _fixture()
        self.assertIn(fixture["made_from"].get("series"), ("research_bars.full_series", "research_bars.research_series"))
        self.assertTrue(fixture["made_from"].get("commit"), "the fixture names the commit of the checkout that made it")


if __name__ == "__main__":
    unittest.main()

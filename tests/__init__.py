"""The tests run in a home folder of their own, never the desk's.

The desk keeps its book, trades and settings in ~/.futuresfund, and the desk's container shares that folder with
this computer. Tests that wrote a book there replaced the live one, and the desk kept only the parts it changed
itself, so the acceptance numbers saved on the strategy library page were lost (owner, 2026-11-25: "the profit
target was set ... when it was suddenly set to 3000. this should never occur"). Every path the desk builds from
Path.home() now points into a fresh temporary folder for the whole test run.
"""

import atexit
import os
import shutil
import tempfile

_HOME = tempfile.mkdtemp(prefix="futuresfund-tests-home-")
for _name in ("HOME", "USERPROFILE"):
    os.environ[_name] = _HOME
atexit.register(shutil.rmtree, _HOME, True)

# The desk's built-in acceptance numbers are the owner's (owner, 2026-12-18: 43% won on a 2-to-1 bracket, 150 trades,
# the profit and profit factor boxes off, a $1,000 stop ceiling, an average win 1.7 times the average loss, and the
# shape of the trades; before that, 2026-11-26: $100,000, profit factor 1.3, 40% won, 100 trades, $5,000 risk,
# $25,000 drawdown, 4x the drawdown). The tests were written around the earlier numbers, so they keep those as their
# fixture, with the profit and profit factor boxes on and the one-shot boxes off; test_acceptance_guard checks the
# desk's own defaults and tests/test_acceptance_pass.py turns the one-shot boxes on for its own rows.
from futuresfund import book as _book  # noqa: E402
from futuresfund import instrument_round as _instrument_round  # noqa: E402
from futuresfund import yahoo_bars as _yahoo_bars  # noqa: E402

# The instrument round stamps every study start into researchNotes/instrument_round.json; a test run must not write
# the desk's notes, so the stamps go to the test home (a test that patches learn.NOTES still sees its own folder first).
_instrument_round.STAMP_DIR = _HOME
# The Yahoo 5-minute fill lives in chartData/<root>/yahoo_5m.json on the desk; a test's synthetic series must not be
# filled from it, so the store is read from the test home (empty) unless a test passes its own base folder.
_yahoo_bars.BASE_DIR = _HOME   # a str; yahoo_bars.path wraps it in a Path
# A test's chart is full of holes, and a running strategy asks Yahoo for the missing bars.
_yahoo_bars.fill_soon = lambda root: False

PRODUCTION_DEFAULTS = dict(_book.ACCEPTANCE_DEFAULTS)
_book.ACCEPTANCE_DEFAULTS.update({
    "min_profit": 3_000.0, "profit_factor": 1.1, "win_rate": 0.0, "min_trades": 50, "use_win_rate": False,
    "use_profit": True, "use_factor": True,
    "risk_cap": 500.0, "max_fall": 1000.0, "min_profit_micro": 300.0, "drawdown_times": 0.0,
    "use_bracket": False, "use_stop_cap": False, "use_realised": False, "use_shape": False, "use_active_days": False,
    "use_older": False,
})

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

# The desk's built-in acceptance numbers are the owner's (owner, 2026-11-26: $100,000, profit factor 1.3, 40% won,
# 100 trades, $5,000 risk, $25,000 drawdown, 4x the drawdown). The tests were written around the earlier numbers,
# so they keep those as their fixture; test_acceptance_guard checks the desk's own defaults.
from futuresfund import book as _book  # noqa: E402

PRODUCTION_DEFAULTS = dict(_book.ACCEPTANCE_DEFAULTS)
_book.ACCEPTANCE_DEFAULTS.update({
    "min_profit": 3_000.0, "profit_factor": 1.1, "win_rate": 0.0, "min_trades": 50, "use_win_rate": False,
    "risk_cap": 500.0, "max_fall": 1000.0, "min_profit_micro": 300.0, "drawdown_times": 0.0,
})

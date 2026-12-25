"""Futures floor. These are the only desks on this firm."""

from __future__ import annotations

ROSTER = [
    {
        "id": "quant_trader",
        "name": "Quantitative Trader",
        "team": "Core Trading",
        "role": "Systematic trader. Builds a futures rule, the engine tests it, and a proven rule can be armed. Executes the second active strategy started, on paper.",
        "responsibilities": [
            "Builds a futures rule and has the engine test it",
            "A proven rule can be armed",
            "Executes the second active strategy, on paper",
        ],
        "report": "strategy_report",
        "model": "desk-quant-trader",
    },
    {
        "id": "portfolio",
        "name": "Portfolio Manager",
        "team": "Core Trading",
        "role": "Weighs each desk's vote and recommends one rule that cleared the prop account. The user turns it live. Emails the address for viewing this desk on a phone, and emails the new address when the old one expires. Carries the researchers' questions to the owner: collects the open questions, adds them to one email (a digest when several wait), reads the replies, and passes each answer to the researcher who asked.",
        "responsibilities": [
            "Weighs each desk's vote",
            "Recommends one rule that cleared the prop account",
            "The user turns that rule live",
            "Emails the phone address, and a new one when the old one expires",
            "Emails the researchers' questions to the owner, at most one email a minute",
            "Reads the owner's replies and passes each answer to the researcher who asked",
        ],
        "report": "fund_meeting",
        "model": "desk-portfolio",
    },
    {
        "id": "ingestion",
        "name": "Ingestion",
        "team": "Core Trading",
        "role": "Accepts each TradingView alert and adds that bar to the chart. Does not place an order.",
        "responsibilities": [
            "Accepts each TradingView alert",
            "Adds that bar to the chart",
            "Does not place an order",
        ],
        "report": "ingestion_report",
        "model": "desk-ingestion",
        "votes": False,
    },
    {
        "id": "floor",
        "name": "Floor Trader",
        "team": "Core Trading",
        "role": "Executes the first active strategy started: runs its Pine script on each live candle from ingestion and takes its entries and exits on paper. While the owner's switch on the active page is on, the Windows program places that strategy's trades in TradingView on the owner's account instead. The stop stays in that script.",
        "responsibilities": [
            "Executes the first active strategy",
            "Runs its Pine script on each live candle",
            "Takes that script's entries and exits on paper while the account switch is off",
            "The stop stays in the script",
        ],
        "report": "trader_investment_plan",
        "model": "desk-floor",
    },
    {
        "id": "researcher",
        "name": "Chart researcher",
        "team": "Research",
        "role": "Reads every chart study and chooses the next setting. A script runs on the full-size chart (ES, GC, NQ, YM) for its signals, and its trades are counted on the micro at the most micros that keep the risk on one trade and the drawdown inside the limits on the strategy library page. The objective is the highest profit / drawdown: a change that raises it is continued; a change that lowers it is reversed. The 5-minute and 15-minute developers bring the results here. While researching a script it converts an ATR exit to the dollar stop, cuts the trades of a script over the trade cap, and writes the question for the owner when a script cannot go on (no compile, no entry rule, a PineTS stop, no trades, or too many trades after the cut). When the owner answers, it makes the change to the script and the chart developer reruns the backtests.",
        "responsibilities": [
            "Reads every chart study and chooses the next setting",
            "Keeps a change that raises profit / drawdown",
            "Reverses a change that lowers it",
            "The 5-minute and 15-minute developers bring the results here",
            "Converts an ATR exit to the dollar stop and cuts the trades of a script over the trade cap",
            "Writes the question for the owner when a script cannot go on, and applies the owner's answer",
        ],
        "report": "market_report",
        "model": "desk-researcher",
    },
    {
        "id": "card_keeper",
        "name": "Card keeper",
        "team": "Strategy creation",
        "role": "Turns each measured test change from the learning and learned studies into a card the chart strategy developers can read, the changes that raised profit / drawdown first.",
        "responsibilities": [
            "Turns each measured test change into a card",
            "Puts changes that raised profit / drawdown first",
            "The chart strategy developers read those cards",
        ],
        "report": "card_report",
        "model": "desk-card-keeper",
    },
    {
        "id": "strategy_developer_2",
        "name": "2min strategy developer",
        "team": "Strategy creation",
        "role": "Has no chart to write for: the desk studies the 5-minute and 15-minute charts only (owner, 2026-11-12). The 5-minute and 15-minute strategy developers write the new scripts.",
        "responsibilities": [
            "Has no chart to write for: the 2-minute chart is not studied",
            "The 5-minute and 15-minute strategy developers write the new scripts",
        ],
        "report": "created_script_2",
        "model": "desk-strategy-developer-2",
    },
    {
        "id": "strategy_developer_5",
        "name": "5 min strategy developer",
        "team": "Strategy creation",
        "role": "Writes new Pine scripts from scratch for the 5-minute chart the whole time research is running. Learns from new library strategies and from scripts this team already wrote. Engine 4 develops each script.",
        "responsibilities": [
            "Writes new Pine scripts from scratch for the 5-minute chart",
            "Keeps writing while research is running",
            "Learns from library strategies and from scripts this team already wrote",
            "Engine 4 develops each script",
        ],
        "report": "created_script_5",
        "model": "desk-strategy-developer-5",
    },
    {
        "id": "strategy_developer_15",
        "name": "15 min strategy developer",
        "team": "Strategy creation",
        "role": "Writes new Pine scripts from scratch for the 15-minute chart the whole time research is running. Learns from new library strategies and from scripts this team already wrote. Engine 4 develops each script.",
        "responsibilities": [
            "Writes new Pine scripts from scratch for the 15-minute chart",
            "Keeps writing while research is running",
            "Learns from library strategies and from scripts this team already wrote",
            "Engine 4 develops each script",
        ],
        "report": "created_script_15",
        "model": "desk-strategy-developer-15",
    },
    {
        "id": "script_checker",
        "name": "Script checker",
        "team": "Strategy creation",
        "role": "Checks that the new script has a version line, an entry, an exit, and a protective stop on every entry before engine 4 develops it. Checks the Trading Analyst's description of a script and sends it back when that description does not match the code.",
        "responsibilities": [
            "Checks the version line",
            "Checks the entry, the exit, and a protective stop on every entry",
            "Does this before engine 4 develops the script",
            "Checks the description of the script and sends it back when it does not match the code",
        ],
        "report": "script_check",
        "model": "desk-script-checker",
    },
    {
        "id": "creation_tester",
        "name": "Creation tester",
        "team": "Strategy creation",
        "role": "Develops each new script on engine 4. A run that clears the acceptance on the strategy library page is filed for the chart engines. Skip leaves the current script and takes the next one.",
        "responsibilities": [
            "Develops each new script on engine 4",
            "Files a run that clears the acceptance for the chart engines",
            "Skip leaves the current script and takes the next one",
        ],
        "report": "creation_test",
        "model": "desk-creation-tester",
    },
    {
        "id": "lesson_writer",
        "name": "Lesson writer",
        "team": "Strategy creation",
        "role": "Records every script a chart strategy developer files, what it was built from, and how the chart study turned out, so the next script learns from it.",
        "responsibilities": [
            "Records every script a chart strategy developer files",
            "Records what it was built from and how the study turned out",
            "The next script learns from that record",
        ],
        "report": "lesson_report",
        "model": "desk-lesson-writer",
    },
    {
        "id": "risk",
        "name": "Risk Manager",
        "team": "Research",
        "role": "Checks the Apex intraday trailing floor, the contract cap, and the daily loss limit before a rule can be discussed.",
        "responsibilities": [
            "Checks the Apex intraday trailing floor",
            "Checks the contract cap",
            "Checks the daily loss limit before a rule can be discussed",
        ],
        "report": "risk_report",
        "model": "desk-risk",
    },
    {
        "id": "analyst",
        "name": "Trading Analyst",
        "team": "Research",
        "role": "Confirms the fill with NinjaTrader and tells the floor trader to close when the halt or the drawdown can liquidate the account. Before a backtest, reads that script and describes how it works.",
        "responsibilities": [
            "Confirms the fill with NinjaTrader",
            "Tells the floor trader to close when the halt or the drawdown can liquidate the account",
            "Reads the script before the backtest and describes how that script works",
            "Describes an average cross only when the script enters on a cross",
        ],
        "report": "investment_plan",
        "model": "desk-analyst",
    },
    {
        "id": "developer",
        "name": "2min chart developer",
        "team": "Technology & Operations",
        "role": "Has no engine: the desk studies the 5-minute and 15-minute charts only (owner, 2026-11-12). The 5-minute and 15-minute chart developers run the chart engines.",
        "responsibilities": [
            "Has no engine: the 2-minute chart is not studied",
            "The 5-minute and 15-minute chart developers run the chart engines",
        ],
        "report": "engine_report",
        "model": "desk-developer",
    },
    {
        "id": "developer_2",
        "name": "5 min chart developer",
        "team": "Technology & Operations",
        "role": "Runs the 5-minute chart of ES, GC, NQ, YM, MNQ, MES, M2K, SI, CL, HG, MBT, PA, PL, NG, LE and GF, on engines 1, 3, 6, 8, 10, 12, 14, 23, 26, 29, 32, 35, 38, 41, 44 and 47, looking for the highest profit / drawdown with the trades counted on the micro. Adds a script's entry rule to the engine when that rule is missing.",
        "responsibilities": [
            "Runs the 5-minute chart of ES, GC, NQ, YM, MNQ, MES, M2K, SI, CL, HG, MBT, PA, PL, NG, LE and GF, on engines 1, 3, 6, 8, 10, 12, 14, 23, 26, 29, 32, 35, 38, 41, 44 and 47",
            "Looks for the highest profit / drawdown, with the trades counted on the micro",
            "Adds a script's entry rule when that rule is missing",
        ],
        "report": "engine_report_2",
        "model": "desk-developer-2",
    },
    {
        "id": "developer_15",
        "name": "15 min chart developer",
        "team": "Technology & Operations",
        "role": "Runs the 15-minute chart of ES, GC, NQ, YM, MNQ, MES, M2K, SI, CL, HG, MBT, PA, PL, NG, LE and GF, on engines 2, 5, 7, 9, 11, 13, 15, 24, 27, 30, 33, 36, 39, 42, 45 and 48, looking for the highest profit / drawdown with the trades counted on the micro. Adds a script's entry rule to the engine when that rule is missing.",
        "responsibilities": [
            "Runs the 15-minute chart of ES, GC, NQ, YM, MNQ, MES, M2K, SI, CL, HG, MBT, PA, PL, NG, LE and GF, on engines 2, 5, 7, 9, 11, 13, 15, 24, 27, 30, 33, 36, 39, 42, 45 and 48",
            "Looks for the highest profit / drawdown, with the trades counted on the micro",
            "Adds a script's entry rule when that rule is missing",
        ],
        "report": "engine_report_15",
        "model": "desk-developer-15",
    },
    {
        "id": "developer_1h",
        "name": "1 hour chart developer",
        "team": "Technology & Operations",
        "role": "Runs the 1-hour chart of ES, GC, NQ, YM, MNQ, MES, M2K, SI, CL, HG, MBT, PA, PL, NG, LE and GF, on engines 16 to 22, 25, 28, 31, 34, 37, 40, 43, 46 and 49, looking for the highest profit / drawdown with the trades counted on the micro. Adds a script's entry rule to the engine when that rule is missing.",
        "responsibilities": [
            "Runs the 1-hour chart of ES, GC, NQ, YM, MNQ, MES, M2K, SI, CL, HG, MBT, PA, PL, NG, LE and GF, on engines 16 to 22, 25, 28, 31, 34, 37, 40, 43, 46 and 49",
            "Looks for the highest profit / drawdown, with the trades counted on the micro",
            "Adds a script's entry rule when that rule is missing",
        ],
        "report": "engine_report_1h",
        "model": "desk-developer-1h",
    },
    {
        "id": "blend_researcher",
        "name": "Blend researcher",
        "team": "Research",
        "role": "Runs the weekly blends on its own, apart from research, every two hours: reruns every strategy the desk backtested on a year that made money, tries every blend of 2 to 4 instruments with one strategy on each, keeps the ones that made money in every 2-week stretch, tries the near misses again at other size mixes, sizes the most consistent for the 100k and 50k accounts, and reports at 5:00pm. Consistency comes first.",
        "responsibilities": [
            "Runs the weekly blends on its own, every two hours, apart from research",
            "Reruns every profitable backtested strategy and keeps its trades",
            "Tries every blend of 2 to 4 instruments, one strategy on each, and keeps those up in every 2-week stretch",
            "Tries the near misses again at other size mixes",
            "Ranks consistency first and sizes the blends for the 100k and 50k accounts",
        ],
        "report": "blend_report",
        "model": "desk-blend-researcher",
        # Its table is measured, not argued: it does not vote in the meetings.
        "votes": False,
    },
    {
        "id": "evaluation_researcher",
        "name": "Evaluation researcher",
        "team": "Research",
        "role": "Researches the strategies for a 100k evaluation on its own, every two hours: +$6,000 within 30 days of any start day without touching a $3,500 trail, or better a $3,000 trail. Screens every blend of 1 to 4 instruments, one strategy on each, from the profitable backtested strategies, sizes the best inside the 100k contract limit, and ranks them by the start days that pass. The weekly blends stay for the accounts already passed.",
        "responsibilities": [
            "Researches the strategies for the 30-day evaluation on its own, every two hours",
            "Screens every blend of 1 to 4 instruments, one strategy on each, for speed against the trail",
            "Sizes the best for a $3,500 trail and a $3,000 trail inside the 100k contract limit",
            "Tries every start day: +$6,000 within 30 days passes, the trail first fails, neither runs out of time",
            "Ranks by the start days passed, then the fewest breached, then the fewest days",
        ],
        "report": "evaluation_report",
        "model": "desk-evaluation-researcher",
        "votes": False,
    },
    {
        "id": "streak_researcher",
        "name": "Streak researcher",
        "team": "Research",
        "role": "Finds, on each instrument, the strategies that won every trade for the most weeks in a row back from the newest bars, at least 2 trades every week, from 4 weeks up. Starts from the best versions in the Weekly strategies, searches their values one input at a time, and lists the top two on each instrument with how long the streak ran and its trades, every four hours.",
        "responsibilities": [
            "Reads every kept version's streak: weeks in a row with every trade won and at least 2 trades",
            "Searches the values of each instrument's best four, one input at a time, values only",
            "Reruns what it found on the whole year and lists the top two on each instrument from 4 weeks up",
            "Shows each streak's weeks, days, trades and start, with the year's profit and drawdown beside it",
        ],
        "report": "streak_report",
        "model": "desk-streak-researcher",
        "votes": False,
    },
    {
        "id": "confluence_researcher",
        "name": "Confluence researcher",
        "team": "Research",
        "role": "Builds confluence checklists (owner, 2026-12-14): on each chart, reads every library strategy's entry signal bar by bar, searches for two to four strategies whose signals agree, and writes one script that enters only when enough of them agree within a few bars. A checklist is found on the 90 days before the last four weeks and then judged on the weeks the search never saw.",
        "responsibilities": [
            "Reads each library strategy's entry signal on every bar, with the strategy run as if it holds no trade",
            "Searches sets of two to four different strategies, how many must agree, and for how many bars",
            "Writes each checklist as one script on the desk's own skeleton, with the dollar stop and take profit",
            "Judges every checklist on the bars the search never saw, started cold as TradingView's date range does",
            "Follows the kept checklists and lists them by win rate, with the trade count beside every percentage",
        ],
        "report": "confluence_report",
        "model": "desk-confluence-researcher",
        "votes": False,
    },
    {
        "id": "trend_researcher",
        "name": "Trend researcher",
        "team": "Research",
        "role": "Reads each instrument's trend on the 1-hour chart or higher and blends the strategies that trade with it: shorts while an instrument trends down, longs while it trends up, both while it ranges. Reruns every profitable backtested strategy on its latest bars with each trade's side, reports longs against shorts over the last 2, 4 and 8 weeks and the year, and scores which trend indicator would have helped the desk's own trades most.",
        "responsibilities": [
            "Reruns every profitable backtested strategy on its latest bars, keeping each trade's side",
            "Reports longs against shorts for each strategy and each top blend over 2, 4 and 8 weeks and the year",
            "Reads each instrument's trend on the 1-hour, 4-hour or daily chart with the owner's indicator",
            "Scores each trend indicator on the desk's own trades, in both halves of the year",
            "Blends 1 to 4 instruments that trade with the trend, judged on the recent weeks and the year",
            "Runs each strategy on a trending instrument as its trend-side-only copy (shorts only in a down trend) and "
            "checks the blend week by week: no losing week in the last 4, ranked by the 4 weeks' profit and a very high "
            "win rate, all-trend-side blends first",
        ],
        "report": "trend_report",
        "model": "desk-trend-researcher",
        "votes": False,
    },
    {
        "id": "systems",
        "name": "Systems Administrator",
        "team": "Technology & Operations",
        "role": "Serves requests made of the desk, including the strategy library, and handles prop-firm mail about the account. Answers why an engine is not running and fixes it. When the learning folder is empty and the engines have no file, moves created strategies into the learning folder, or presses Make new strategies when that folder is empty too, and emails what happened. Keeps the error journal: every error raised while the workflow runs is written down, and the daily error report goes to the Portfolio Manager to email.",
        "responsibilities": [
            "Serves desk requests, including the strategy library",
            "Handles prop-firm mail about the account",
            "Answers why an engine is not running and fixes it",
            "Moves created strategies into the learning folder when that folder is empty and the engines have no file",
            "Presses Make new strategies when created strategies is empty too, and emails what happened",
            "Keeps the error journal and sends the daily error report to the Portfolio Manager",
        ],
        "report": "systems_report",
        "model": "desk-systems",
    },
    {
        "id": "compliance",
        "name": "Compliance & Operations",
        "team": "Technology & Operations",
        "role": "Enforces the trailing drawdown, any daily loss limit the prop firm has stated, and the 4:45pm ET flatten, with the systems administrator.",
        "responsibilities": [
            "Enforces the trailing drawdown",
            "Enforces any daily loss limit the prop firm has stated",
            "Enforces the 4:45pm ET flatten, with the systems administrator",
        ],
        "report": "compliance_report",
        "model": "desk-compliance",
    },
]

CHART_RESEARCHER = "Chart researcher"
CHART_DESKS = (
    {"timeframe": "5m", "label": "5-minute", "developer": "5 min chart developer", "strategy_developer": "5 min strategy developer", "researcher": CHART_RESEARCHER, "engine": 1},
    {"timeframe": "15m", "label": "15-minute", "developer": "15 min chart developer", "strategy_developer": "15 min strategy developer", "researcher": CHART_RESEARCHER, "engine": 2},
    # The 1-hour chart (owner, 2026-11-15: "add the one hour time frame to the engines and test the strategies
    # over that time frame as well"). It researches only: no strategy developer writes 1-hour scripts, so
    # creates is False and its strategy_developer is the 15-minute one, who hears its notes.
    {"timeframe": "1h", "label": "1-hour", "developer": "1 hour chart developer", "strategy_developer": "15 min strategy developer", "researcher": CHART_RESEARCHER, "engine": 16, "creates": False},
)


def creation_desks() -> tuple[dict, ...]:
    """The chart desks whose strategy developer writes new scripts for that chart (the 5- and 15-minute)."""
    return tuple(desk for desk in CHART_DESKS if desk.get("creates", True))

# The charts the desk studies, each with its own two chart engines (5m, 15m): the four full-size charts
# (owner, 2026-11-12) and the micro charts MNQ, MES and M2K, studied on their own chart data (owner,
# 2026-11-14: "we should be researching mnq as well ... add them back"). A micro chart's stop and take
# profit are a tenth of the full-size dollars (research_rules.MICRO_SCALE). The micros come after YM,
# so the engine numbers of the first four never shift.
# Silver, crude and natural gas joined on 2026-11-17 (owner: "i have added si, cl, and ng to the chartData
# folders for us to start back testing against"). Each takes its own block of three engines, 5m, 15m and
# 1h, after engine 22 (ENGINE_ADDED_ROOTS), so no engine number in use shifts.
ENGINE_FIRST_ROOTS = ("ES", "GC", "NQ", "YM", "MNQ", "MES", "M2K")
# Micro bitcoin (MBT) joined on 2026-11-18 with engines 32-34. Live cattle (LE) and feeder cattle (GF) joined on
# 2026-11-30 (owner: "add LE and GF to the desk") with engines 35-37 and 38-40. On 2026-12-02 (owner: "remove cattle,
# feeder cattle and natural gas. our scripts do not work on them") copper (HG) took natural gas's engines 29-31,
# palladium (PA) live cattle's 35-37 and platinum (PL) feeder cattle's 38-40, so no other engine number shifts.
# On 2026-12-18 the owner's one-shot 2-to-1 plan put every chartData root back in the instrument round
# (instrument_round): natural gas (NG) returned with engines 41-43, live cattle (LE) 44-46 and feeder cattle (GF)
# 47-49, after the last number, so every engine in use keeps its number.
ENGINE_ADDED_ROOTS = ("SI", "CL", "HG", "MBT", "PA", "PL", "NG", "LE", "GF")
ENGINE_ROOTS = ENGINE_FIRST_ROOTS + ENGINE_ADDED_ROOTS
# The 5- and 15-minute engines alternate per instrument (1-15); a chart added later gets its own block after
# them (ENGINE_LATER_TIMEFRAMES: the 1-hour chart on 16-22), so no engine number in use ever shifts.
ENGINE_PAIRED_TIMEFRAMES = ("5m", "15m")
ENGINE_LATER_TIMEFRAMES = ("1h",)
ENGINE_TIMEFRAMES = ENGINE_PAIRED_TIMEFRAMES + ENGINE_LATER_TIMEFRAMES
# The creation engine keeps id 4 (slot 3). Chart engines 1-2 are ES, 3 and 5 are GC; NQ and YM follow from 6.
CREATION_ENGINE_ID = 4
CREATION_DEVELOPER = "Creation tester"


def _engine_table() -> tuple[dict, ...]:
    rows = []
    number = 1
    order = [(root, timeframe) for root in ENGINE_FIRST_ROOTS for timeframe in ENGINE_PAIRED_TIMEFRAMES]
    order += [(root, timeframe) for timeframe in ENGINE_LATER_TIMEFRAMES for root in ENGINE_FIRST_ROOTS]
    order += [(root, timeframe) for root in ENGINE_ADDED_ROOTS for timeframe in ENGINE_TIMEFRAMES]
    for root, timeframe in order:
        if number == CREATION_ENGINE_ID:
            number += 1
        desk = next(item for item in CHART_DESKS if item["timeframe"] == timeframe)
        rows.append({**desk, "root": root, "engine": number})
        number += 1
    return tuple(rows)


# One row per chart engine: 30 today. Each chart developer keeps its timeframe and owns one engine per instrument.
ENGINE_DESKS = _engine_table()
ENGINE_COUNT = len(ENGINE_DESKS) + 1


def chart_engine(engine_id: int) -> dict | None:
    """The chart engine with this number: its instrument, chart and developer. None for the creation engine."""
    try:
        number = int(engine_id)
    except (TypeError, ValueError):
        return None
    return next((item for item in ENGINE_DESKS if item["engine"] == number), None)


def engine_for(root: str, timeframe: str) -> dict | None:
    """The chart engine that runs this instrument's chart."""
    root = str(root or "").upper()
    return next((item for item in ENGINE_DESKS if item["root"] == root and item["timeframe"] == timeframe), None)


def engine_name(engine_id: int) -> str:
    """'Engine 6 (NQ 5m)', or 'Engine 4 (creation)'."""
    desk = chart_engine(engine_id)
    if desk is not None:
        return f"Engine {desk['engine']} ({desk['root']} {desk['timeframe']})"
    if int(engine_id) == CREATION_ENGINE_ID:
        return f"Engine {CREATION_ENGINE_ID} (creation)"
    return f"Engine {engine_id}"


def engines_of(developer: str) -> list[int]:
    """The chart engine numbers one chart developer owns."""
    return [item["engine"] for item in ENGINE_DESKS if item["developer"] == developer]


def engine_layout() -> str:
    """The engine layout in one sentence, for the desk's posts and the page."""
    parts = []
    for root in ENGINE_ROOTS:
        numbers = [str(item["engine"]) for item in ENGINE_DESKS if item["root"] == root]
        parts.append(f"{_and(numbers)} are {root}")
    labels = _and([desk["label"] for desk in CHART_DESKS])
    return (
        f"Each instrument has {len(CHART_DESKS)} chart engines, the {labels} charts: "
        f"engines {', '.join(parts)}. "
        f"Engine {CREATION_ENGINE_ID} is the creation engine."
    )


def _and(words: list[str]) -> str:
    """'a', 'a and b', or 'a, b and c'."""
    words = [str(word) for word in words]
    return " and ".join(words) if len(words) < 3 else ", ".join(words[:-1]) + " and " + words[-1]


def chart_desk(timeframe: str) -> dict:
    """The researcher and developer who own this chart."""
    found = next((item for item in CHART_DESKS if item["timeframe"] == timeframe), None)
    if found is None:
        return CHART_DESKS[0]
    return found


TASKS = {
    "Quantitative Trader": "Proposing a rule the engine can backtest",
    "Portfolio Manager": "Choosing which proven rule to arm, and emailing the researchers' questions",
    "Ingestion": "Adding the TradingView alert to the chart",
    "Floor Trader": "Placing and managing the armed order",
    "Chart researcher": "Reading the 5-minute, 15-minute and 1-hour studies, and asking the owner when a script cannot go on",
    "Card keeper": "Writing a card from each measured change",
    "2min strategy developer": "Idle: the 2-minute chart is not studied",
    "5 min strategy developer": "Writing a new Pine script from scratch for engine 4",
    "15 min strategy developer": "Writing a new Pine script from scratch for engine 4",
    "Script checker": "Checking the script and whether its description matches the code",
    "Creation tester": "Developing the next script on engine 4",
    "Lesson writer": "Recording how the created script did so the next one learns from it",
    "Risk Manager": "Checking drawdown against the account",
    "Trading Analyst": "Reading the script before the backtest, then confirming the fill",
    "2min chart developer": "Idle: the 2-minute chart is not studied",
    "5 min chart developer": "Adding the entry rule, then running every instrument's 5-minute chart on its own engine",
    "15 min chart developer": "Adding the entry rule, then running every instrument's 15-minute chart on its own engine",
    "1 hour chart developer": "Adding the entry rule, then running every instrument's 1-hour chart on its own engine",
    "Blend researcher": "Blending the profitable backtested strategies, the most consistent first, every two hours",
    "Evaluation researcher": "Finding the blends that make +$6,000 within 30 days without touching the trail, every two hours",
    "Streak researcher": "Searching values for the longest run of weeks with every trade won, every four hours",
    "Confluence researcher": "Finding checklists where several strategies' signals agree, and following the kept ones",
    "Trend researcher": "Reading the market trend and blending the strategies that trade with it, every hour",
    "Systems Administrator": "Serving desk requests and keeping the error journal",
    "Compliance & Operations": "Enforcing the prop-account rules",
}

REPORT_OWNER = {agent["report"]: agent["name"] for agent in ROSTER}

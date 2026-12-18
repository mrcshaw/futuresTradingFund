# Engine goldens

One fixed window of NQ 5-minute bars and, for each of the owner's five NQ scripts, the trades each engine takes on it. tests/test_engine_golden.py asks PineTS and the desk's own runtime for exactly these trades; tests/make_engine_golden.py makes the files, and the commands are at the top of that file.

- nq_5m_2026-08-11_to_2026-10-30.json: 15,960 bars in 58 Globex sessions, 2026-08-11 18:00 to 2026-10-30 16:55 New York, as [epoch, o, h, l, c, v]. TradingView export bars, except 2026-09-29 05:25 to 2026-10-02 00:35 between the two exports, which is the Databento front month. No Yahoo-filled bar and no day-session hole; Labor Day's 13:00 early close is the one closure. The header says where the bars came from: the checkout, its commit, the series read (research_bars.full_series where the checkout has it, else research_series) and the data files.
- case.pinets.json and case.runtime.json: the case, its script and the script's sha1, the trades (entry time, side, entry price, exit time, exit price, pnl for one contract after the script's own commission and slippage), and the comparison with the owner's TradingView list from 2026-09-15 18:00, 25 sessions after the cold start: matched, TradingView only, engine only, with the unmatched trades listed. A runtime golden with "trades": null carries the runtime's refusal under "unsupported"; the test skips that case until the runtime runs it. The two engines' goldens must hold the same trades for every case; the test fails where they differ, so a change in one engine shows against the other too.
- made_from.commit in every file names the checkout's commit only while the files behind it (the engines, their broker and helpers, the maker; research_bars for the bars) are committed as they are. Otherwise it reads "uncommitted work on <commit>": the commit alone would point a reader at code that did not make the file.

The test needs PineTS (node and .tools/pinets/node_modules) only for the PineTS class; the fixture checks and the runtime golden are pure Python and run everywhere.

The cases and their scripts in strategy_picks/NQ:

| Case | Script | TradingView list |
|---|---|---|
| final_5m | Final NQ Open ROC+Band Re-entry Any Chart bar-close guard 5m.pine | final_nq_open_roc_band_reentry_5m.json |
| evening_2to1_5m | NQ Evening Pull to the Day High-Low 2 to 1 1m.pine, run on the 5-minute bars as the owner did | nq_evening_pull_2to1_5m.json |
| evening_1to1_5m | NQ Evening Pull to the Day High-Low 5m.pine | nq_evening_pull_1to1_5m.json |
| final_plus_evening_combined_5m | Final NQ Open + Evening Pull 2 to 1 Combined 5m.pine | final_plus_evening_combined_5m.json |
| broad_plus_evening_combined_5m | Broad market NQ Open + Evening Pull 2 to 1 Combined 5m.pine | broad_market_plus_evening_combined_5m.json |

A golden that moved is a change in an engine, intended or not. Regenerate only when the change is intended, and read the diff trade by trade before committing it.

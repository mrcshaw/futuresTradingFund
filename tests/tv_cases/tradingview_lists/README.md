# The owner's TradingView trade lists

Each file is one script's Strategy Tester list of trades as the owner exported it, with the script, the chart and the span. The engine tests compare the desk's engines against these trade by trade. Prices are in points, pnl in dollars for one contract after TradingView's commission and slippage.

- final_nq_open_roc_band_reentry_5m.json: 233 trades, 2025-12-17 09:30 to 2026-12-15 09:30, net 54,087
- nq_evening_pull_2to1_5m.json: 77 trades, 2025-12-17 18:50 to 2026-12-15 18:15, net 21,018
- nq_evening_pull_1to1_5m.json: 80 trades, 2025-12-17 18:25 to 2026-12-09 20:45, net 30,290
- final_plus_evening_combined_5m.json: 310 trades, 2025-12-17 09:30 to 2026-12-15 18:15, net 75,105
- broad_market_plus_evening_combined_5m.json: 284 trades, 2025-12-17 09:30 to 2026-12-15 18:15, net 76,826

tests/test_engine_golden.py reads them: each list is paired with its script in strategy_picks/NQ and run on the bars in ../engine_golden (2026-08-11 18:00 to 2026-10-30 17:00 New York), and the engines' trades are compared with the list from 2026-09-15 18:00 on, 25 sessions after the cold start. The pairs are in ../engine_golden/README.md. The lists are TradingView "Last 365 days" runs, started cold at 2025-12-16/17 00:00 New York, exported 2026-12-17 from the owner's chart.

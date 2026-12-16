# Stocks for the desk's strategies (backtest research, 2026-12-07)

The owner asked which stocks have the best chance of being profitable with the desk's existing strategies, and
then asked for TQQQ and the other leveraged ETFs to be included. This is backtest research on past bars. It is
not investment advice, it says nothing about future returns, and nothing here was traded. The live desk was not
changed: no repo code, no notes, no settings and no restart.

## Short answer

The evidence is thin. The desk has no stock data of its own, so stock bars only go back 60 trading days at
5 minutes. Over that window a strategy–symbol pair that made money in the first 54 days was no more likely to
make money in the last 30 days than any other pair: 52% against a 52% base rate. Treat every 84-day result
below as a lead to check, not as proof.

With that said, ranked by how much of the evidence agrees:

1. **QQQ** has the most support. On a one-year stand-in (NQ futures cut to the stock market's 9:30–16:00
   session), 5 strategies made money at 7, then 30, then 90, then 365 days, more than any other symbol. The
   Noise Band Trend Breakout was one of them: +$6,160 over the year on $100k a trade, a 39% win rate, which
   matches its NQ history. QQQ is also the cheapest symbol to trade per dollar (0.5 bp a round trip). On real
   QQQ bars over 84 days, 9 of the 17 day-session strategies made money (sum +$9,974).
2. **TQQQ**, but only with the strategies that held up on QQQ. A day trade on a 3× ETF moves about 3× the
   index, so the Noise Band made +$10,303 over the year, with a $16,440 drawdown. Across the whole strategy set,
   TQQQ lost at 90 and 365 days (−$15,659 and −$16,913), because leverage makes the losers three times bigger too.
3. **IWM / TNA**, with one strategy only. Day shift BOS Profitable 23k Delta Volume Breakout (SI 5m) passed
   every stage on the Russell stand-in: +$6,360 a year on IWM and +$15,413 on TNA. It was not tuned on the
   Russell. The rest of the set lost on IWM (−$17,136 a year), which agrees with the Noise Band losing on the
   Russell micro.
4. **APP, HOOD, GOOGL and MSFT** had the most strategies that made money at 7, 30 and 84 days on their own bars:
   APP 7 (sum +$46,804, and positive in both halves of the window), HOOD 6, GOOGL 6 and MSFT 6. No single stock
   can be tested over 90 or 365 days at 5 minutes without buying data, so these stay provisional.

Weaker or mixed:
- **SPY, SPXL and UPRO.** 5 or 6 strategies made money on the 84-day bars, but the one-year ES stand-in lost
  overall (−$10,444 on SPY).
- **GLD.** Positive on the 84-day bars, but the one-year GC stand-in lost overall.
- **LLY.** Both 1 hour strategies made money at every stage over 365 days on LLY's own bars, but the 5 and
  15 minute strategies lost on it.

Avoid low-priced names: MARA, SOFI, RIVN, TSLL, NVDL, SPXS and FNGU. Per-share costs there run 10–60 basis
points a round trip, and these were the biggest losers (TSLL −$148,790 and MARA −$97,183 over 84 days, summed
across strategies). TSLA, PLTR, ORCL, INTC, TLT and USO were mostly negative too.

**The desk's acceptance bar.** The bar is a 55% win rate and $120,000 a year for one futures contract. One NQ
contract is about $563k of notional and one ES about $379k, so the bar comes to roughly $21k–32k a year for each
$100k of stock. No stock or ETF pair cleared both the win rate and the dollars on a full year. The closest were
SLV with Volume-Trend Order Block Engine (+$19,632, 61% wins) and USO with Day shift BOS Profitable 17k
(+$13,715, 85% wins). Both strategies were tuned on the same market (SI and CL), so those two results are
in-sample.

**Traits.** Of the traits measured, the cost per share mattered most: names with a higher share price, and so
a lower cost per trade, did better (rank correlation −0.44 between cost and 84-day result). Clean openings
helped a little: an opening-range break that held into the close (+0.24) and a smooth trend through the day
(+0.22). Volatility alone did not help (ATR −0.12, day range −0.07).

## 1. What stock data the desk can get

| Source in the repo | What it holds | Stocks? |
|---|---|---|
| Databento (`historical_bars.py`, `chartData/<root>/`) | GLBX.MDP3 (CME Globex) ohlcv-1m batch files, downloaded by hand: ES, NQ, GC, MNQ, MES, M2K, YM, SI, CL, HG, MBT, PA, PL, 2021-10-04 to 2026-10-03 | No. CME futures only. There is no Databento API key in `.env`, so the desk cannot pull anything new by itself. |
| TradingView exports (`chartData/<root>/*.csv`, `charts.chart_exports`) | Strategy Tester / chart exports per futures root | No stock exports. |
| TradingView alert candles (`chart_feed.py`, `ingestion.py`) | 1-minute candles each alert carries, archived per root | No. The root comes from `contracts.root_of`, which knows futures roots only. A stock alert gets no root, or worse: a ticker that starts with a futures root is filed under that root (checked with `chart_feed._root`: PLTR → PL platinum, PANW → PA palladium, SIRI → SI silver, LEN → LE cattle, HGV → HG copper, ZS → ZS soybeans, ESTC → ES, CLSK → CL; AAPL, SPY and QQQ get no root). Pointing stock alerts at the desk today would mix stock candles into futures charts. |
| `research_bars.research_series` | The Databento series, then TradingView exports, then alert candles | Futures only, for the reasons above. Yahoo is deliberately not used. |

So the desk has **no stock bars of its own**. For this study the bars came from Yahoo Finance's public chart
endpoint, kept in a scratch folder outside the repo (nothing was added to the desk):

- 5 minute and 15 minute bars, regular hours: 60 trading days, 2026-09-11 to 2026-12-04 (84 calendar days).
  Yahoo also prints a zero-length 16:00 bar; it was dropped.
- 1 hour bars, regular hours: 2024-01-09 to 2026-12-04 (about 2.9 years).
- Daily bars: 2 years.

Yahoo is free and needs no account, but it has no 5 minute history past 60 days and no terms that allow
redistribution. It is fine for a screen like this, not for the desk's research
loop.

What a proper feed would need:

| Feed | History | Cost | Notes |
|---|---|---|---|
| Databento (the desk's current vendor) | US equities datasets with ohlcv-1m (e.g. EQUS.MINI, Nasdaq-only XNAS.ITCH) | Billed per GB of data; new accounts get $125 of credit (expires after 6 months). The exact price for ~50 symbols × 5 years of 1-minute bars needs Databento's cost estimator; 1-minute bars are small, so it is likely well inside that credit, but this was not confirmed. | Same batch download the desk already reads; `historical_bars.organize` and `contracts` would need stock roots, a 9:30–16:00 session, a $0.01 tick and a point value of 1 per share. |
| Alpaca Markets | Since 2016 | Basic plan free (historical bars up to 15 minutes ago, 200 calls/min); Algo Trader Plus $99/month | Needs an account the owner opens. Whether free historical bars are consolidated (SIP) or IEX-only was not confirmed. |
| Polygon.io (now Massive) | 20+ years | Stocks Advanced $199/month (the free tier's depth was not on the page) | |

Prices come from the vendors' pages read on 2026-12-06; Databento's per-GB rate and its equities history start
dates were not on the pages and are unconfirmed.

## 2. Picking candidates by measurable traits

62 liquid US stocks and ETFs were screened: the index and sector ETFs, the most traded large caps, high-beta
names, and, at the owner's request, the main leveraged ETFs (TQQQ, SQQQ, SOXL, SOXS, SPXL, SPXS, UPRO, TNA,
TZA, LABU, TECL, FNGU, NVDL and TSLL; all of them have Yahoo data). Each trait matches something the desk's
day-session strategies need:

- **Liquidity**: median dollar volume over the last 60 days. Below $150M a day a name is marked *thin*.
- **Movement**: daily ATR as a share of price (one year), and the average 9:30–16:00 range.
- **Day efficiency**: |close − open| ÷ the sum of the 5 minute moves, averaged over the 60 days. A higher value
  means a cleaner trend through the day, which is what the breakout and trend scripts need.
- **Opening range**: the share of days on which the first close outside the 9:30–10:00 range was still beyond
  that edge at 16:00, and the average follow-through, measured in opening-range widths.
- **Cost**: $0.03 a share for a round trip, as basis points of the price. Low-priced shares cost more per
  dollar traded.

The trait score is the average percentile rank of day range, day efficiency, opening-range hold,
opening-range follow-through and dollar volume. All 62 symbols were then backtested anyway, so the traits
could be checked against the results. The trait score's rank correlation with the 84-day result was +0.28;
cost alone was −0.44.

## 3. How the backtests were run

**Strategies (21).** Every distinct strategy in the weekly blends table (both accounts, 12 strategies). To
those were added the top of the one-year list by net profit (8 more), skipping Night Shift scripts and any
strategy already included. The 21st is the owner's Noise Band Trend Breakout. The filed library
(`library_index.json`) is empty right now, so the one-year list stands in for it.
- Each script is the copy the desk measures (`weekly_blend.measure_text`): its settings filled in, the desk
  session and the 16:00 daily close added.
- Values only: no exit was changed and no entry filter was added.
- Every strategy traded both sides as written, including those that sit in the weekly table as one-side
  copies, because a futures trend side does not carry over to a stock.
- The Noise Band ran in its original ATR version (2× ATR stop, 3.5× ATR trail). The desk's dollar-stop
  conversion did worse on NQ, and an ATR stop scales to any price by itself.

Four of the 21 could not be tested on stocks:
- Two copies of *MNQ 2min 450 stop Day Shift Delta Volume Breakout Redesign 1* (NQ 15m and SI 1h) trade a
  23:01–9:00 ET session. Outside market hours there are no stock bars. `pine_runtime` also stops on them over
  a short history (line 120, an NaN bin index before the profile lookback has filled). PineTS ran them, but
  they took 0 trades on day-session bars.
- *Multi-Distribution Volume Profile* trades 18:00–8:00 ET, so it took 0 trades everywhere.
- *AI SuperTrend KNN* took 0 trades on the 60-day stock series. It did trade on the one-year stand-ins. Its
  1,000-bar learning and normalizing windows seem to need more history than 60 days gives.

That leaves 15 strategies trading at 5 and 15 minutes, and 2 at 1 hour.

**Engine.** `pine_runtime.run_pine` on `backtrader_engine._bars_from` bars, with `root` and `timeframe` set
to where each script was tuned.

**Stock prices on the futures scale.** The desk's scripts set stops in points or in dollars per contract.
Each stock series was multiplied by one constant: the tuning contract's latest price divided by the
stock's latest price (for example NQ 28,139 ÷ QQQ 654). A stop or target then sits the same share of price
away as on the futures chart. Volume was left as it is. Results are read as percent moves, so the scaling
changes no result.

**Costs and size.** In the run copy, the script's futures commission and slippage were set to 0. Each trade
was then charged stock costs: $100,000 of shares at the entry price, $0.005 a share commission and $0.01 a
share slippage on each side, so $0.03 a share for a round trip. SEC and FINRA sell fees are under 0.3 bp
and were left out.

**Windows (proving stages).** Each strategy ran on all the bars it had, so indicators were warm. A trade
counts in a window by its entry time.
- 5 and 15 minute strategies on stock bars: 7, 30 and 84 days, ending 2026-12-04. The 84-day window, all
  the data there is, stands in for the 90-day stage. There is no 365-day stage at 5 minutes.
- 1 hour strategies on stock bars: 7, 30, 90 and 365 days.
- One-year stand-ins for the ETFs that track a futures market: the desk's own futures series cut to bars
  that open 9:30–15:55 ET on weekdays, the last 400 days, run at 7, 30, 90 and 365 days. The pairs are
  SPY↔ES, QQQ↔NQ, DIA↔YM, IWM↔M2K, GLD↔GC, SLV↔SI and USO↔CL. TQQQ, UPRO and TNA are the QQQ, SPY and IWM
  trades with 3× the move, costed at the ETF's own price. This works because the strategies are flat by 16:00,
  and a 3× ETF resets daily.
- A pair "passes" a stage when it made money in that window and in every shorter one, as the desk does.

**Hindsight check.** The 84 days were split into the first 54 days and the last 30, and the question was
whether the first part predicted the second:
- Strategy–symbol pairs: of the 402 pairs that made money in the first 54 days, 52.2% made money in the last
  30. The base rate over all 868 pairs with trades in both parts was 51.6%. So past results did not predict
  at the pair level.
- Symbols, summed over the strategies: the rank correlation between the two parts was +0.10. The 10 best
  symbols of the first 54 days made +$72,694 in the last 30, and the 10 worst lost −$87,057. That gap comes
  mostly from a few volatile names.
- Strategies, summed over the symbols: +0.36. The strategies carry over better than the symbols do.

## 4. Results

All dollars are per $100,000 position per trade, after stock costs. "Sum" adds every strategy's result on that symbol, as if each traded it on its own. *(lev.)* is a leveraged ETF; *(thin)* trades under $150M a day.

### Ranked on stock bars: 7 → 30 → 84 days (5 and 15 minute strategies)

Ranked by the number of strategies positive at all three windows, then the 84-day sum. "First 54 d" is the first part of the hindsight split.

| Rank | Symbol | Strategies positive at 7, 30 and 84 days | Profitable at 84 days | Sum 7 d | Sum 30 d | Sum 84 d | First 54 d | Win % | Best strategy (84 d net, win %, trades) |
|---|---|---|---|---|---|---|---|---|---|
| 1 | APP | 7 | 12 | $9,458 | $19,300 | $46,804 | $27,505 | 52.8 | Deviation Trend Profile (NQ 15m): $15,878, 54.8%, 31 |
| 2 | UPRO (lev.) | 6 | 11 | $1,908 | $39,287 | $44,102 | $4,814 | 50.0 | Day shift BOS Profitable 23k DVB NQ 2min rev (SI 5m): $14,306, 46.9%, 32 |
| 3 | HOOD | 6 | 9 | $8,683 | $9,186 | $33,374 | $24,190 | 50.3 | Day shift BOS Profitable 23k DVB NQ 2min rev (SI 5m): $9,728, 54.5%, 33 |
| 4 | GOOGL | 6 | 13 | $7,373 | $40,573 | $30,782 | −$9,788 | 47.0 | Deviation Trend Profile (NQ 15m): $8,653, 62.5%, 32 |
| 5 | MSFT | 6 | 9 | $1,113 | $8,815 | $7,219 | −$1,596 | 54.9 | Day shift BOS Profitable 23k DVB NQ 2min rev (SI 5m): $8,025, 52.9%, 34 |
| 6 | COIN | 6 | 7 | −$4,014 | −$11,152 | −$10,482 | $673 | 46.0 | Volume-Trend Order Block Engine (SI 5m): $9,102, 56.0%, 25 |
| 7 | LABU (lev.) (thin) | 5 | 8 | −$8,490 | $44,321 | $76,747 | $32,425 | 46.9 | EMA BB Mean Reversion NQ (SI 15m): $28,225, 40.0%, 60 |
| 8 | SPXL (lev.) | 5 | 12 | −$960 | $48,426 | $43,009 | −$5,417 | 51.1 | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m): $12,977, 40.6%, 32 |
| 9 | SPY | 5 | 12 | −$2,305 | $16,783 | $16,865 | $83 | 47.2 | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m): $4,594, 42.9%, 35 |
| 10 | GLD | 5 | 11 | −$841 | $8,265 | $10,292 | $2,027 | 52.9 | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m): $4,623, 43.8%, 32 |
| 11 | XOM | 5 | 9 | $3,531 | $9,574 | $5,664 | −$3,913 | 51.9 | Smart Trail + POC Delta Combined (CL 5m): $2,147, 62.1%, 29 |
| 12 | EEM | 5 | 7 | −$386 | $667 | −$14,393 | −$15,060 | 44.7 | Alpha Signal Engine (MNQ 15m): $1,867, 50.0%, 12 |
| 13 | NFLX | 4 | 8 | $3,146 | $8,519 | $13,673 | $5,157 | 50.5 | Deviation Trend Profile (NQ 15m): $10,026, 62.5%, 32 |
| 14 | JPM | 4 | 8 | $1,263 | $8,288 | $4,728 | −$3,561 | 52.6 | Smart Trail + POC Delta Combined (CL 5m): $8,243, 65.6%, 32 |
| 15 | XLK | 4 | 9 | −$3,532 | −$6,399 | −$692 | $5,704 | 48.9 | Squeeze Momentum + ADX + WMA 120 (SI 15m): $4,446, 61.1%, 18 |
| 16 | COST | 4 | 8 | $3,666 | −$3,176 | −$2,972 | $203 | 52.5 | Deviation Trend Profile (NQ 15m): $6,030, 70.6%, 34 |
| 17 | CAT | 3 | 9 | −$379 | $24,157 | $15,876 | −$8,281 | 48.8 | Volume Delta Pivot Matrix (CL 5m): $8,110, 51.6%, 31 |
| 18 | SMCI | 3 | 7 | −$11,021 | −$3,882 | $9,040 | $12,922 | 48.7 | Day shift BOS Profitable 23k DVB NQ 2min rev (SI 5m): $21,788, 54.1%, 37 |
| 19 | DIA | 3 | 10 | −$3,437 | $6,856 | $6,283 | −$572 | 47.5 | Deviation Trend Profile (NQ 15m): $5,541, 43.8%, 32 |
| 20 | UNH | 3 | 9 | −$6,139 | $7,926 | $2,848 | −$5,079 | 47.8 | EMA BB Mean Reversion NQ (SI 15m): $15,851, 57.4%, 47 |
| 21 | XLE | 3 | 7 | −$1,584 | $4,655 | $2,023 | −$2,632 | 53.1 | Day shift BOS Profitable 23k DVB NQ 2min rev (SI 5m): $3,207, 51.4%, 37 |
| 22 | SOXL (lev.) | 3 | 8 | −$13,085 | $11,806 | $1,761 | −$10,047 | 42.0 | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m): $15,828, 42.4%, 33 |
| 23 | SMH | 3 | 7 | −$7,331 | $10,040 | $756 | −$9,284 | 47.6 | Squeeze Momentum + ADX + WMA 120 (SI 15m): $10,743, 76.2%, 21 |
| 24 | GS | 3 | 9 | −$3,242 | $21,607 | −$2,673 | −$24,278 | 47.7 | Deviation Trend Profile (NQ 15m): $12,881, 55.6%, 36 |
| 25 | TZA (lev.) | 3 | 6 | −$11,165 | $11,327 | −$2,843 | −$14,170 | 47.4 | Smart Trail + POC Delta Combined (CL 5m): $16,678, 77.8%, 18 |
| 26 | LLY | 3 | 5 | −$7,051 | −$2,360 | −$6,910 | −$4,551 | 50.0 | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m): $6,412, 50.0%, 22 |
| 27 | AAPL | 3 | 5 | −$3,916 | −$2,750 | −$16,269 | −$13,517 | 46.4 | EMA BB Mean Reversion NQ (SI 15m): $3,804, 53.8%, 52 |
| 28 | SHOP | 2 | 7 | −$6,212 | $23,210 | $54,502 | $31,289 | 50.8 | Smart Trail + POC Delta Combined (CL 5m): $23,430, 73.3%, 30 |
| 29 | MU | 2 | 9 | −$5,893 | $15,711 | $44,502 | $28,790 | 53.3 | Volume-Trend Order Block Engine (SI 5m): $14,605, 73.3%, 15 |
| 30 | CRWD | 2 | 10 | $5,035 | $3,179 | $43,956 | $40,776 | 50.1 | Day shift BOS Profitable 23k DVB NQ 2min rev (SI 5m): $17,341, 52.9%, 34 |
| 31 | AVGO | 2 | 9 | −$1,437 | $29,935 | $17,859 | −$12,076 | 49.2 | Alpha Signal Engine (MNQ 15m): $10,702, 46.2%, 13 |
| 32 | ARKK | 2 | 9 | −$2,835 | −$17,193 | $13,914 | $31,108 | 50.8 | Smart Trail + POC Delta Combined (CL 5m): $8,080, 71.9%, 32 |
| 33 | UBER | 2 | 8 | −$8,732 | −$9,076 | $12,712 | $21,787 | 48.9 | Range Breakout (GC 15m): $9,148, 66.7%, 9 |
| 34 | MSTR | 2 | 8 | −$13,033 | $6,405 | $2,944 | −$3,461 | 42.5 | Deviation Trend Profile (NQ 15m): $6,163, 31.6%, 38 |
| 35 | CRM | 2 | 6 | −$514 | $13,731 | −$3,503 | −$17,236 | 47.4 | Range Breakout (GC 15m): $5,939, 66.7%, 12 |
| 36 | XLF | 2 | 6 | −$3,546 | $1,009 | −$6,564 | −$7,572 | 44.2 | Squeeze Momentum + ADX + WMA 120 (SI 15m): $4,359, 57.9%, 19 |
| 37 | TECL (lev.) (thin) | 2 | 7 | −$19,330 | −$40,607 | −$9,107 | $31,500 | 44.4 | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m): $7,066, 32.4%, 37 |
| 38 | BA | 2 | 5 | $206 | −$7,737 | −$14,230 | −$6,492 | 46.0 | Volume-Trend Order Block Engine (SI 5m): $8,899, 64.7%, 17 |
| 39 | SLV | 2 | 7 | −$7,300 | −$1,708 | −$14,766 | −$13,060 | 49.5 | Volume-Trend Order Block Engine (SI 5m): $4,269, 60.0%, 15 |
| 40 | SOXS (lev.) | 2 | 6 | −$13,598 | $2,040 | −$18,886 | −$20,926 | 44.9 | Smart Trail + POC Delta Combined (CL 5m): $14,511, 100.0%, 17 |
| 41 | INTC | 2 | 6 | −$11,585 | −$13,037 | −$27,161 | −$14,124 | 47.4 | Alpha Signal Engine (MNQ 15m): $6,508, 33.3%, 12 |
| 42 | ORCL | 2 | 7 | −$2,587 | −$34,625 | −$35,868 | −$1,247 | 43.7 | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m): $9,592, 48.6%, 35 |
| 43 | PLTR | 2 | 5 | −$5,089 | −$29,409 | −$38,265 | −$8,855 | 47.3 | Range Breakout (GC 15m): $947, 70.0%, 10 |
| 44 | TSLA | 2 | 2 | −$579 | −$2,010 | −$40,565 | −$38,556 | 43.7 | ES Trend Breakout safe V2 (GC 15m): $5,078, 100.0%, 2 |
| 45 | AMD | 1 | 11 | −$1,207 | $24,663 | $47,054 | $22,391 | 48.4 | Day shift BOS Profitable 17k DVB (CL 5m): $12,468, 86.7%, 15 |
| 46 | AMZN | 1 | 6 | −$12,810 | $3,408 | $18,167 | $14,757 | 53.0 | Day shift BOS Profitable 23k DVB NQ 2min rev (SI 5m): $11,002, 54.8%, 31 |
| 47 | QQQ | 1 | 9 | −$3,262 | $10,299 | $9,974 | −$324 | 49.5 | Alpha Signal Engine (MNQ 15m): $5,819, 50.0%, 14 |
| 48 | NVDA | 1 | 6 | −$14,264 | −$3,193 | $1,118 | $4,311 | 45.5 | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m): $5,883, 37.5%, 32 |
| 49 | TQQQ (lev.) | 1 | 8 | −$10,318 | −$9,398 | −$3,006 | $6,392 | 49.1 | Day shift BOS Profitable 23k DVB NQ 2min rev (SI 5m): $13,050, 57.6%, 33 |
| 50 | META | 1 | 5 | $5,453 | $10,588 | −$3,464 | −$14,051 | 48.0 | Deviation Trend Profile (NQ 15m): $7,122, 40.0%, 35 |
| 51 | NVDL (lev.) | 1 | 5 | −$10,297 | $4,062 | −$4,172 | −$8,235 | 39.7 | Smart Trail + POC Delta Combined (CL 5m): $9,631, 69.6%, 23 |
| 52 | IWM | 1 | 5 | −$5,232 | $5,075 | −$4,657 | −$9,732 | 46.3 | Smart Trail + POC Delta Combined (CL 5m): $3,286, 50.0%, 28 |
| 53 | TNA (lev.) | 1 | 6 | −$11,171 | $12,104 | −$8,426 | −$20,534 | 45.8 | Squeeze Momentum + ADX + WMA 120 (SI 15m): $6,327, 68.8%, 16 |
| 54 | TLT | 1 | 4 | −$1,431 | −$5,214 | −$11,687 | −$6,473 | 45.3 | EMA BB Mean Reversion NQ (SI 15m): $3,065, 62.0%, 50 |
| 55 | SPXS (lev.) | 1 | 3 | −$12,588 | $7,264 | −$18,646 | −$25,911 | 46.9 | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m): $7,296, 34.3%, 35 |
| 56 | USO | 1 | 3 | −$2,459 | −$10,851 | −$31,257 | −$20,408 | 43.8 | Volume-Trend Order Block Engine (SI 5m): $9,513, 75.0%, 12 |
| 57 | FNGU (lev.) (thin) | 1 | 5 | −$22,980 | −$37,643 | −$38,548 | −$903 | 40.0 | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m): $16,041, 46.3%, 41 |
| 58 | MARA (thin) | 1 | 3 | −$30,577 | −$36,988 | −$97,183 | −$60,194 | 26.4 | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m): $13,413, 35.5%, 31 |
| 59 | TSLL (lev.) | 1 | 1 | −$4,394 | −$47,997 | −$148,790 | −$100,793 | 34.5 | ES Trend Breakout safe V2 (GC 15m): $3,078, 50.0%, 4 |
| 60 | SQQQ (lev.) | 0 | 7 | −$6,131 | −$4,374 | $11,049 | $15,423 | 50.2 | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m): $20,345, 51.6%, 31 |
| 61 | SOFI | 0 | 3 | −$681 | −$6,571 | −$43,498 | −$36,927 | 40.4 | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m): $6,960, 46.4%, 28 |
| 62 | RIVN | 0 | 2 | −$15,498 | −$25,655 | −$67,066 | −$41,412 | 41.3 | EMA BB Mean Reversion NQ (SI 15m): $5,013, 46.0%, 50 |

### One year for the ETFs that track a futures market (stand-ins, 7 → 30 → 90 → 365 days)

| Symbol | Stand-in | Strategies through all four stages | Sum 7 d | Sum 30 d | Sum 90 d | Sum 365 d |
|---|---|---|---|---|---|---|
| QQQ | NQ | 5 | $1,242 | $3,727 | $1,955 | $22,807 |
| SPY | ES | 2 | −$447 | $6,344 | $7,040 | −$10,444 |
| DIA | YM | 2 | $580 | −$2,966 | −$7,255 | −$12,171 |
| TQQQ | 3× NQ | 2 | $1,896 | $4,039 | −$15,659 | −$16,913 |
| USO | CL | 2 | $426 | −$10,741 | −$30,247 | −$19,565 |
| UPRO | 3× ES | 2 | −$1,898 | $17,069 | $15,323 | −$54,377 |
| SLV | SI | 2 | $4,616 | −$6,856 | −$26,983 | −$64,362 |
| IWM | M2K | 1 | −$1,299 | −$409 | $10,779 | −$17,136 |
| GLD | GC | 1 | $4,553 | $2,221 | $17,173 | −$17,342 |
| TNA | 3× M2K | 1 | −$4,748 | −$4,938 | $21,561 | −$96,994 |

Pairs that passed every stage on the one-year stand-ins:

| Symbol | Strategy | 7 d | 30 d | 90 d | 365 d | Win % (365 d) | Trades | PF | Max DD | Tuned on this market? |
|---|---|---|---|---|---|---|---|---|---|---|
| SLV | Volume-Trend Order Block Engine (SI 5m) | $519 | $86 | $4,550 | $19,632 | 61.0 | 59 | 2.73 | $2,337 | yes |
| TNA | Day shift BOS Profitable 23k DVB NQ 2min rev (SI 5m) | $3,225 | $5,899 | $9,683 | $15,413 | 52.2 | 159 | 1.13 | $14,665 | no |
| USO | Day shift BOS Profitable 17k DVB (CL 5m) | $159 | $1,564 | $2,326 | $13,715 | 85.1 | 87 | 2.1 | $3,991 | yes |
| USO | Volume Delta Pivot Matrix (CL 5m) | $98 | $2,543 | $3,223 | $10,483 | 47.9 | 140 | 1.21 | $8,142 | yes |
| TQQQ | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m) | $1,420 | $5,277 | $8,903 | $10,303 | 37.4 | 174 | 1.1 | $16,440 | yes |
| SLV | Squeeze Momentum + ADX + WMA 120 (SI 15m) | $2,018 | $2,670 | $4,780 | $9,485 | 53.7 | 95 | 1.35 | $6,006 | yes |
| IWM | Day shift BOS Profitable 23k DVB NQ 2min rev (SI 5m) | $1,090 | $2,059 | $3,466 | $6,360 | 52.2 | 159 | 1.17 | $4,804 | no |
| TQQQ | Day Shift DVB colored Back ground Good Copy (PA 5m) | $208 | $186 | $3,709 | $6,184 | 49.1 | 55 | 1.26 | $6,686 | no |
| QQQ | Noise Band Trend Breakout (ATR stop + trail) (NQ 5m) | $567 | $2,041 | $3,563 | $6,160 | 39.1 | 174 | 1.19 | $4,612 | yes |
| UPRO | Volume Delta Pivot Matrix (CL 5m) | $372 | $4,789 | $6,046 | $3,861 | 49.6 | 137 | 1.08 | $11,334 | no |
| GLD | Squeeze Momentum + ADX + WMA 120 (SI 15m) | $995 | $2,073 | $4,959 | $3,237 | 50.0 | 94 | 1.14 | $7,114 | no |
| QQQ | Day Shift DVB colored Back ground Good Copy (PA 5m) | $101 | $109 | $1,424 | $2,923 | 52.7 | 55 | 1.39 | $2,119 | no |
| SPY | Volume Delta Pivot Matrix (CL 5m) | $136 | $1,641 | $2,142 | $1,847 | 49.6 | 137 | 1.12 | $3,566 | no |
| UPRO | Day shift BOS Profitable 17k DVB (CL 5m) | $911 | $2,333 | $3,018 | $1,841 | 60.6 | 71 | 1.09 | $7,465 | no |
| QQQ | Day Shift 9k Smart Trail + POC Delta Combine (ES 15m) | $184 | $551 | $1,365 | $954 | 56.2 | 64 | 1.18 | $2,868 | no |
| SPY | Day shift BOS Profitable 17k DVB (CL 5m) | $312 | $806 | $1,071 | $904 | 60.6 | 71 | 1.14 | $2,349 | no |
| DIA | Day shift BOS Profitable 17k DVB (CL 5m) | $288 | $191 | $1,235 | $737 | 53.7 | 67 | 1.12 | $1,994 | no |
| QQQ | Day shift BOS Profitable 17k DVB (CL 5m) | $182 | $624 | $1,164 | $712 | 70.1 | 67 | 1.09 | $2,852 | no |
| DIA | AI SuperTrend KNN (NQ 5m) | $215 | $1,022 | $1,943 | $211 | 43.8 | 267 | 1.01 | $3,943 | no |
| QQQ | AI SuperTrend KNN (NQ 5m) | $1,697 | $2,115 | $1,816 | $33 | 40.4 | 235 | 1.0 | $5,999 | yes |

### One year on stock bars: the 1 hour strategies (7 → 30 → 90 → 365 days)

Every stock where a 1 hour strategy passed all four stages. Across all 62 symbols, EMA BB Mean Reversion (GC 1h) made money on 25 of them over 365 days, and Volume Order Blocks (SI 1h) on 13.

| Symbol | Strategy | 7 d | 30 d | 90 d | 365 d | Win % (365 d) | Trades | PF | Max DD |
|---|---|---|---|---|---|---|---|---|---|
| FNGU (lev.) (thin) | EMA BB Mean Reversion NQ (GC 1h) | $681 | $2,917 | $9,269 | $9,400 | 49.1 | 55 | 1.36 | $8,829 |
| LLY | Volume Order Blocks (SI 1h) | $1,864 | $1,402 | $2,313 | $9,276 | 50.0 | 80 | 1.45 | $3,942 |
| UPRO (lev.) | EMA BB Mean Reversion NQ (GC 1h) | $491 | $5,240 | $8,386 | $7,460 | 47.2 | 53 | 1.38 | $6,064 |
| LLY | EMA BB Mean Reversion NQ (GC 1h) | $610 | $702 | $3,152 | $7,338 | 66.7 | 54 | 1.67 | $3,726 |
| GLD | EMA BB Mean Reversion NQ (GC 1h) | $200 | $1,915 | $1,669 | $6,338 | 51.9 | 54 | 1.97 | $3,110 |
| MSTR | Volume Order Blocks (SI 1h) | $3,749 | $4,015 | $6,153 | $5,713 | 41.5 | 118 | 1.09 | $13,641 |
| SHOP | EMA BB Mean Reversion NQ (GC 1h) | $78 | $1,077 | $2,668 | $3,726 | 52.1 | 48 | 1.22 | $4,642 |
| SPY | EMA BB Mean Reversion NQ (GC 1h) | $169 | $1,785 | $2,741 | $2,443 | 53.6 | 56 | 1.36 | $2,056 |
| JPM | EMA BB Mean Reversion NQ (GC 1h) | $689 | $1,161 | $4,115 | $1,914 | 54.9 | 51 | 1.17 | $4,850 |
| MSTR | EMA BB Mean Reversion NQ (GC 1h) | $1,076 | $3,283 | $555 | $1,679 | 37.0 | 54 | 1.08 | $5,940 |

### Which strategies carry over to stocks

Smart Trail + POC Delta Combined (CL 5m) carried over most often on the 84-day bars (20 symbols positive at 7, 30 and 84 days), often above 55% wins. On the one-year stand-ins it was mixed: GLD +$6,487 and IWM +$4,767, but QQQ −$177, SPY −$1,468 and USO −$21,992. The Noise Band made money on the most symbols at 84 days (41 of 62).

| Strategy | Source | Symbols positive at every stage | Profitable at the last window | Median net, last window |
|---|---|---|---|---|
| Smart Trail + POC Delta Combined (CL 5m) | weekly | 20 of 62 | 37 of 62 | $469 (84 d) |
| Day Shift DVB colored Back ground Good Copy (PA 5m) | weekly | 15 of 62 | 33 of 62 | $168 (84 d) |
| Volume-Trend Order Block Engine (SI 5m) | one-year list | 15 of 62 | 35 of 62 | $739 (84 d) |
| Deviation Trend Profile (NQ 15m) | one-year list | 15 of 62 | 29 of 62 | −$104 (84 d) |
| DVB (NQ 5m) | weekly | 14 of 62 | 25 of 62 | −$394 (84 d) |
| Day shift BOS Profitable 23k DVB NQ 2min rev (SI 5m) | one-year list | 14 of 62 | 34 of 62 | $702 (84 d) |
| Range Breakout (GC 15m) | one-year list | 14 of 62 | 36 of 62 | $800 (84 d) |
| Day shift BOS Profitable 17k DVB (CL 5m) | weekly | 11 of 62 | 30 of 62 | −$46 (84 d) |
| Day Shift 9k Smart Trail + POC Delta Combine (ES 15m) | weekly | 9 of 62 | 23 of 62 | −$250 (84 d) |
| EMA BB Mean Reversion NQ (GC 1h) | weekly | 8 of 62 | 25 of 62 | −$1,335 (365 d) |
| Alpha Signal Engine (MNQ 15m) | weekly | 7 of 62 | 29 of 62 | −$156 (84 d) |
| EMA BB Mean Reversion NQ (SI 15m) | one-year list | 7 of 62 | 24 of 62 | −$2,180 (84 d) |
| Noise Band Trend Breakout (ATR stop + trail) (NQ 5m) | owner's strategy | 7 of 62 | 41 of 62 | $2,266 (84 d) |
| Squeeze Momentum + ADX + WMA 120 (SI 15m) | weekly | 6 of 62 | 28 of 62 | −$278 (84 d) |
| ES Trend Breakout safe V2 (GC 15m) | one-year list | 6 of 62 | 20 of 62 | −$1,540 (84 d) |
| Volume Delta Pivot Matrix (CL 5m) | weekly | 5 of 62 | 20 of 62 | −$1,740 (84 d) |
| Volume Order Blocks (SI 1h) | one-year list | 2 of 62 | 13 of 62 | −$6,040 (365 d) |
| Multi-Distribution Volume Profile 1min (ES 15m) | weekly | 0 of 62 | 0 of 62 | $0 (84 d) |
| AI SuperTrend KNN (NQ 5m) | one-year list | 0 of 62 | 0 of 62 | $0 (84 d) |

### Strongest single pairs on stock bars

| Symbol | Strategy | 7 d | 30 d | 84 d | Win % | Trades | PF | Max DD | First 54 d |
|---|---|---|---|---|---|---|---|---|---|
| LABU (lev.) (thin) | Day shift BOS Profitable 23k DVB NQ 2min rev (SI 5m) | $416 | $22,443 | $27,453 | 60.0 | 35 | 2.12 | $10,991 | $5,010 |
| SHOP | Smart Trail + POC Delta Combined (CL 5m) | $519 | $12,686 | $23,430 | 73.3 | 30 | 4.55 | $2,896 | $10,744 |
| LABU (lev.) (thin) | Smart Trail + POC Delta Combined (CL 5m) | $448 | $1,990 | $13,766 | 65.5 | 29 | 1.78 | $12,517 | $11,776 |
| SOXL (lev.) | Smart Trail + POC Delta Combined (CL 5m) | $410 | $15,309 | $13,115 | 81.8 | 22 | 2.45 | $8,942 | −$2,194 |
| GS | Deviation Trend Profile (NQ 15m) | $505 | $10,334 | $12,881 | 55.6 | 36 | 2.28 | $4,512 | $2,547 |
| SMH | Squeeze Momentum + ADX + WMA 120 (SI 15m) | $2,094 | $7,419 | $10,743 | 76.2 | 21 | 4.22 | $1,189 | $3,325 |
| MU | Squeeze Momentum + ADX + WMA 120 (SI 15m) | $2,152 | $3,378 | $10,130 | 72.0 | 25 | 2.84 | $3,007 | $6,751 |
| NFLX | Deviation Trend Profile (NQ 15m) | $3,097 | $5,168 | $10,026 | 62.5 | 32 | 2.11 | $2,745 | $4,858 |
| COIN | Volume-Trend Order Block Engine (SI 5m) | $2,910 | $6,138 | $9,102 | 56.0 | 25 | 1.91 | $3,458 | $2,964 |
| GOOGL | Deviation Trend Profile (NQ 15m) | $314 | $7,343 | $8,653 | 62.5 | 32 | 1.92 | $3,135 | $1,310 |
| SPXL (lev.) | Smart Trail + POC Delta Combined (CL 5m) | $468 | $1,755 | $8,367 | 91.3 | 23 | 19.07 | $286 | $6,612 |
| JPM | Smart Trail + POC Delta Combined (CL 5m) | $233 | $1,353 | $8,243 | 65.6 | 32 | 5.14 | $581 | $6,890 |
| APP | Smart Trail + POC Delta Combined (CL 5m) | $275 | $3,305 | $6,138 | 76.2 | 21 | 2.08 | $4,857 | $2,833 |
| COST | Deviation Trend Profile (NQ 15m) | $1,287 | $2,752 | $6,030 | 70.6 | 34 | 2.52 | $1,584 | $3,279 |
| UPRO (lev.) | Smart Trail + POC Delta Combined (CL 5m) | $589 | $1,852 | $5,823 | 85.7 | 21 | 7.42 | $778 | $3,971 |
| CRM | Volume-Trend Order Block Engine (SI 5m) | $698 | $5,686 | $5,628 | 60.0 | 20 | 2.11 | $1,304 | −$59 |
| TECL (lev.) (thin) | Smart Trail + POC Delta Combined (CL 5m) | $242 | $8,307 | $5,623 | 80.0 | 20 | 2.22 | $4,487 | −$2,684 |
| HOOD | Smart Trail + POC Delta Combined (CL 5m) | $211 | $1,640 | $5,250 | 100.0 | 21 | no losses | $0 | $3,610 |
| NVDA | Smart Trail + POC Delta Combined (CL 5m) | $238 | $5,058 | $4,998 | 80.0 | 25 | 2.37 | $1,891 | −$60 |
| TECL (lev.) (thin) | DVB (NQ 5m) | $945 | $3,170 | $4,985 | 88.0 | 25 | 3.31 | $1,236 | $1,816 |

42 of 1054 stock pairs met that bar.

### Trait screen

Day efficiency and opening-range values come from the 60 days of 5 minute bars; ATR from one year of daily bars.

| Symbol | Price | $ volume/day | Daily ATR | Day range | Day efficiency | OR break holds | Cost (bp round trip) | Trait score |
|---|---|---|---|---|---|---|---|---|
| MU | $727.08 | $24,155M | 7.0% | 5.2% | 0.157 | 62% | 0.4 | 84 |
| AMD | $451.14 | $13,842M | 5.9% | 5.4% | 0.147 | 58% | 0.7 | 74 |
| NFLX | $57.98 | $2,425M | 3.0% | 2.6% | 0.161 | 66% | 5.2 | 73 |
| CRWD | $267.31 | $2,310M | 5.0% | 5.3% | 0.156 | 58% | 1.1 | 73 |
| ARKK | $71.99 | $404M | 3.3% | 3.1% | 0.157 | 71% | 4.2 | 70 |
| XLF | $56.45 | $1,991M | 1.4% | 1.4% | 0.152 | 65% | 5.3 | 68 |
| APP | $387.49 | $1,287M | 6.2% | 5.1% | 0.157 | 59% | 0.8 | 67 |
| MSFT | $450.00 | $11,567M | 2.6% | 2.4% | 0.138 | 63% | 0.7 | 66 |
| GOOGL | $285.39 | $9,144M | 2.9% | 2.7% | 0.147 | 58% | 1.1 | 66 |
| SOFI | $12.94 | $716M | 5.0% | 4.3% | 0.148 | 60% | 23.2 | 65 |
| MSTR | $64.40 | $2,567M | 7.0% | 6.2% | 0.131 | 55% | 4.7 | 64 |
| AMZN | $254.52 | $9,534M | 2.9% | 2.7% | 0.132 | 59% | 1.2 | 63 |
| TQQQ (lev.) | $49.39 | $4,444M | 5.4% | 5.1% | 0.137 | 56% | 6.1 | 62 |
| AVGO | $317.18 | $8,458M | 4.2% | 3.5% | 0.136 | 58% | 0.9 | 62 |
| NVDA | $138.81 | $27,482M | 3.6% | 3.5% | 0.136 | 58% | 2.2 | 62 |
| COIN | $91.32 | $1,265M | 6.2% | 5.7% | 0.134 | 59% | 3.3 | 61 |
| SOXL (lev.) | $38.20 | $10,243M | 12.6% | 11.0% | 0.137 | 54% | 7.8 | 60 |
| XLE | $62.91 | $2,027M | 2.2% | 2.0% | 0.136 | 62% | 4.8 | 59 |
| SHOP | $141.67 | $1,126M | 5.2% | 4.7% | 0.137 | 55% | 2.1 | 59 |
| SOXS (lev.) | $46.41 | $3,739M | 12.6% | 10.9% | 0.138 | 54% | 6.5 | 59 |
| SQQQ (lev.) | $44.74 | $2,075M | 5.4% | 5.1% | 0.136 | 56% | 6.7 | 58 |
| SMH | $440.79 | $4,504M | 3.6% | 3.2% | 0.138 | 61% | 0.7 | 58 |
| NVDL (lev.) | $11.58 | $364M | 7.2% | 7.1% | 0.139 | 58% | 25.9 | 56 |
| USO | $138.58 | $694M | 4.0% | 2.8% | 0.134 | 64% | 2.2 | 55 |
| BA | $169.49 | $1,240M | 2.9% | 2.9% | 0.140 | 58% | 1.8 | 55 |
| META | $625.70 | $11,711M | 3.4% | 3.3% | 0.150 | 55% | 0.5 | 54 |
| ORCL | $97.52 | $3,849M | 5.3% | 5.0% | 0.157 | 54% | 3.1 | 53 |
| TECL (lev.) (thin) | $111.90 | $124M | 7.4% | 6.5% | 0.131 | 61% | 2.7 | 52 |
| QQQ | $654.41 | $26,720M | 1.8% | 1.7% | 0.136 | 56% | 0.5 | 52 |
| FNGU (lev.) (thin) | $19.46 | $72M | 6.3% | 5.9% | 0.129 | 55% | 15.4 | 51 |
| COST | $1,105.04 | $2,243M | 1.9% | 1.6% | 0.138 | 56% | 0.3 | 50 |
| MARA (thin) | $5.08 | $298M | 8.4% | 8.0% | 0.133 | 53% | 59.1 | 50 |
| EEM | $59.13 | $1,432M | 2.1% | 1.4% | 0.119 | 67% | 5.1 | 48 |
| XOM | $162.30 | $2,070M | 2.5% | 2.1% | 0.137 | 60% | 1.9 | 48 |
| TZA (lev.) | $47.25 | $197M | 5.1% | 4.3% | 0.131 | 55% | 6.3 | 48 |
| HOOD | $69.06 | $1,762M | 6.0% | 5.0% | 0.129 | 57% | 4.3 | 46 |
| LABU (lev.) (thin) | $271.86 | $81M | 8.1% | 8.7% | 0.135 | 55% | 1.1 | 46 |
| TSLA | $410.65 | $12,691M | 4.0% | 3.4% | 0.134 | 49% | 0.7 | 46 |
| JPM | $317.85 | $2,297M | 2.1% | 2.0% | 0.129 | 60% | 0.9 | 46 |
| INTC | $58.51 | $9,362M | 6.8% | 5.2% | 0.128 | 56% | 5.1 | 46 |
| SMCI | $24.53 | $1,211M | 7.1% | 6.0% | 0.142 | 49% | 12.2 | 45 |
| CAT | $586.44 | $1,955M | 3.7% | 3.2% | 0.128 | 60% | 0.5 | 44 |
| TNA (lev.) | $53.86 | $281M | 5.0% | 4.3% | 0.132 | 54% | 5.6 | 44 |
| IWM | $275.80 | $6,824M | 1.7% | 1.4% | 0.132 | 54% | 1.1 | 44 |
| PLTR | $177.92 | $3,926M | 4.8% | 4.2% | 0.133 | 54% | 1.7 | 43 |
| XLK | $160.81 | $1,774M | 2.5% | 2.2% | 0.132 | 59% | 1.9 | 43 |
| AAPL | $345.87 | $13,122M | 2.3% | 1.9% | 0.123 | 54% | 0.9 | 42 |
| UNH | $362.16 | $2,075M | 2.9% | 2.9% | 0.144 | 50% | 0.8 | 42 |
| SPY | $728.08 | $34,243M | 1.2% | 1.2% | 0.121 | 54% | 0.4 | 41 |
| CRM | $180.23 | $1,814M | 4.1% | 3.6% | 0.133 | 55% | 1.7 | 39 |
| DIA | $507.56 | $1,646M | 1.2% | 1.1% | 0.134 | 52% | 0.6 | 37 |
| UPRO (lev.) | $121.89 | $314M | 3.5% | 3.4% | 0.121 | 54% | 2.5 | 36 |
| SPXL (lev.) | $233.27 | $487M | 3.5% | 3.4% | 0.121 | 54% | 1.3 | 36 |
| SPXS (lev.) | $27.72 | $335M | 3.5% | 3.4% | 0.121 | 54% | 10.8 | 36 |
| TSLL (lev.) | $11.13 | $500M | 7.9% | 6.8% | 0.130 | 48% | 26.9 | 34 |
| TLT | $80.51 | $3,073M | 0.8% | 0.8% | 0.122 | 53% | 3.7 | 30 |
| LLY | $1,424.07 | $3,235M | 3.1% | 2.9% | 0.129 | 43% | 0.2 | 25 |
| RIVN | $12.31 | $323M | 5.5% | 4.3% | 0.116 | 52% | 24.4 | 24 |
| GLD | $346.91 | $3,093M | 2.1% | 1.3% | 0.130 | 48% | 0.9 | 22 |
| UBER | $64.56 | $1,178M | 3.2% | 2.7% | 0.129 | 45% | 4.7 | 20 |
| SLV | $41.72 | $906M | 4.5% | 2.1% | 0.117 | 51% | 7.2 | 20 |
| GS | $819.50 | $1,929M | 3.0% | 2.7% | 0.115 | 48% | 0.4 | 17 |


## 5. Leveraged ETFs

- A leveraged ETF resets to its multiple at each close. Held for days, it drifts away from 3× the index
  (volatility decay), and inverse ETFs lose value over time in sideways markets. The desk's strategies are
  flat by 16:00, so a trade never holds through a reset. For them a 3× ETF is close to 3× the index's move
  from entry to exit. That is why the TQQQ, UPRO and TNA stand-ins could be built from the index trades.
- Leverage multiplies the losing trades and the drawdowns as much as the winners. Over the year on the
  stand-ins, TQQQ's best strategy made more than QQQ's (+$10,303 against +$6,160 for the Noise Band), but the
  whole set lost more (−$16,913 against +$22,807). UPRO lost −$54,377 against SPY's −$10,444, and TNA −$96,994
  against IWM's −$17,136.
- Inverse ETFs (SQQQ, SOXS, SPXS, TZA) draw the index upside down. A both-sides strategy on them is not the
  same as the strategy on the index, because the indicators see a different chart. They did no better.
- Thin or low-priced leveraged ETFs paid the most in costs: FNGU (≈$72M a day), LABU, TECL, NVDL ($11.58)
  and TSLL ($11.13). LABU's strong 84-day result (+$76,747, summed) comes from a $81M-a-day ETF where $0.01
  slippage is optimistic.
- During fast markets the intraday tracking can slip from the 3× figure; the stand-ins assume it is exact.

## 6. Caveats

- **Short history.** The stock tests at 5 and 15 minutes cover 60 sessions, and the hindsight check showed
  that this period did not predict itself. The ranking is a screen, not proof.
- **Many tries.** 1,054 strategy–stock pairs were run at 5 and 15 minutes. About half would make money over 84
  days by chance. The 42 pairs that cleared positive at 7, 30 and 84 days, ≥ 55% wins and ≥ 20 trades should
  be expected to shrink when tested on more data.
- **In-sample stand-ins.** Running a strategy on a stand-in for the market it was tuned on (an SI script on
  SLV, an NQ script on QQQ, a CL script on USO) repeats the futures backtest it was chosen on. The tables mark
  those rows. They say the hours cut and the stock costs did not erase the result, and nothing more.
- **Stand-ins are not the ETF.** Futures carry a basis, ETFs pay dividends and have fees, and futures volume
  is not ETF volume. Delta and volume-profile scripts see futures volume on the stand-ins.
- **Data source.** Yahoo bars are unofficial. They have no 5 minute history past 60 days, and a 16:00 bar
  that was dropped. Volume is consolidated share volume. The scripts' volume rules (delta, POC) were tuned on
  futures contract volume, so they compare volume with its own average, which works, but any fixed threshold
  in them would not.
- **Engine.** The desk measures its weekly-table strategies with PineTS (`run_pinets`). This study used
  `pine_runtime.run_pine`, as asked. The two engines were not cross-checked on these runs.
- **The 7-day window** (2026-11-27 to 12-04) starts on the day after Thanksgiving, a half session.
- **Sides.** Short sales need a borrow, some names are hard to borrow (MARA, SOFI, RIVN), and the short-sale
  rule applies after a 10% drop. None of that was modelled.
- **Account rules.** Day-trading stocks needs a margin account with at least $25,000 (the pattern day trader
  rule). A $100k position needs $25k at 4:1 intraday buying power. The desk's prop futures accounts and its
  CrossTrade → NinjaTrader order path do not trade stocks.

## 7. What adding stocks would take (not done)

1. Data: a stock minute-bar feed. Databento equities fits the existing `historical_bars` batch format
   (check the price for ~20 symbols × 5 years with their estimator against the $125 new-account credit).
   Alpaca's free plan is the cheapest alternative, but it needs an account the owner opens.
2. `contracts.py`: stock roots with a $0.01 tick, a point value of 1 a share (or a fixed share count), a
   9:30–16:00 day session in `DAY_SESSION`, and the stock cost model in place of $5.50 a side + 1 tick.
3. Alert intake: stop `root_of` from matching a ticker by its first letters (PLTR → PL, PANW → PA, SIRI → SI)
   before any stock alert is pointed at the desk.
4. Then run the normal proving stages (7 → 30 → 90 → 365) on 5 years of bars for the short list: QQQ,
   TQQQ, IWM/TNA, APP, HOOD, GOOGL, MSFT, SPY and GLD.

## Reproducing

The study scripts (`fetch.py`, `traits.py`, `strats.py`, `run_all.py`, `analyze.py`, `tables.py`) and their
outputs are kept outside the repo, in the session notes folder `stocks_study_2026-12-07`. The bars were
fetched on 2026-12-06 and 07. Run with `.venv-speech` and a temporary HOME, as the desk's tests do.

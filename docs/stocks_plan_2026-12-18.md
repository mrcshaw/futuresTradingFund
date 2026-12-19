# Trading stocks with the Final and Broad market strategies: the plan

18 December 2026. A plan only: no code is changed. The owner wants to trade stocks (QQQ first) with the logic of the
Final and the Broad market opening strategies, sized by position and moved by percentages, with orders sent from
TradingView alerts through webhooks to an Interactive Brokers account.

## 1. Why QQQ first, and what its TradingView trade list gives us

QQQ holds the same 100 stocks as the Nasdaq-100 future (NQ), so it moves with NQ minute by minute, at about a
fortieth of NQ's price. The Final and the Broad market script were found on NQ, so QQQ is the stock where their logic
has the best chance of carrying over unchanged.

Your TradingView list of trades for the scripts run on a QQQ chart helps in three ways:

- **It is the check on the desk's engine for stocks.** The desk matched your NQ lists trade by trade (233 trades,
  223 in common). A QQQ list does the same for stock bars, stock costs and percentage exits. Without it the desk's
  stock results cannot be trusted.
- **It shows whether the signals carry over.** The same day on NQ and QQQ should give the same side most of the time.
  Where they differ (QQQ's opening candle, its thinner premarket) shows what has to change.
- **It becomes a permanent engine test**, the way your five NQ lists now are, so a later change that breaks stock
  trading is caught.

## 2. What changes between a futures contract and a stock

| | NQ future | QQQ |
|---|---|---|
| Price per point | $20 a point a contract | $1 a point a share |
| Size | contracts (1, 2, 3) | shares (any number), or dollars |
| Stop and target | dollars a contract ($1,000 / $2,000) | a percent of the entry price |
| Hours | 18:00 to 17:00 next day | 09:30 to 16:00; premarket 04:00 to 09:30 and after hours 16:00 to 20:00 are thin |
| Evening session | yes, the 18:00 open | no real evening; IBKR's overnight session (20:00 to 03:50) is thin |
| Costs | $5.50 a side and one tick | about $0.005 a share at IBKR and a one-cent spread |
| Account rule | none | the pattern day trader rule and its $25,000 minimum ended on 4 June 2026 (FINRA Rule 4210 amendment, Regulatory Notice 26-10); margin accounts now follow intraday margin rules, with FINRA's $2,000 margin minimum and any higher minimum the broker sets |
| Shorting | always | needs a margin account; QQQ is easy to borrow |

**The percent conversion.** The Final's $1,000 stop is 50 NQ points. At NQ near 26,000 that is about 0.19% of the
price, and its $2,000 target about 0.38%. On QQQ at about $630 that is a stop of about $1.20 a share and a target of
about $2.40. So the Final becomes: stop 0.2% below the entry, target 0.4% above it, and the 2-to-1 rule holds in
percent exactly as it does in dollars.

**Position size.** Two ways, an input chooses:

- A fixed dollar position: for example $50,000 of QQQ, about 79 shares. The stop loses about $95, the target makes
  about $190.
- Risk-based: the account risks a set percent a trade. With $100,000 and 0.5% risked, $500 at risk over a 0.2% stop
  buys $250,000 of QQQ, which needs margin. The desk would cap the position at the account's buying power.

The Final's other rules are already relative and carry over as they are: the opening candle against the average of
its 20 candles, the premarket seller and buyer candles against the average premarket candle, the quiet-night skip
against the 20-day range, the Bollinger re-entry and the 90-minute exit.

**The premarket.** QQQ's premarket is thin, and the Final's seller and buyer levels come from 08:00 to 09:30 candles.
Two choices, to be tested:

1. Read the levels from NQ while trading QQQ. TradingView can do this in a QQQ script with request.security on
   NQ1!: the signal comes from NQ's busy premarket, the order goes to QQQ. This is the closest to the strategy you
   trust.
2. Read them from QQQ's own extended-hours bars.

**The evening part does not carry over** for now. The 18:00 pull to the day's high or low relies on futures trading
at 18:00. QQQ trades after hours and overnight at IBKR only thinly. It stays a futures-only part until it is tested
on IBKR's overnight session.

## 3. The plan, in order

### Phase 1. Data (1 to 2 days)

Decided 18 December: the owner is buying five years of QQQ 1-minute bars from Databento.

The desk needs two years of QQQ 1-minute bars with volume, the same depth it has for NQ:

- Databento's US equities data (the desk already reads Databento files for futures). This is the best match and has a
  cost.
- Polygon.io (paid, simple).
- TradingView's own chart export: free, but it reaches back only as far as the chart loads.
- Yahoo: free, but 5-minute bars for 60 days only. Fine to fill holes, not for research.

The bars go into chartData/qqq the way the futures exports do, regular hours and extended hours both, marked so the
desk can tell them apart.

### Phase 2. The desk learns what a stock is (3 to 4 days)

These parts assume futures today and need a stock version beside the futures one:

- **Contracts** (`futuresfund/contracts.py` POINT_VALUE): a stock is $1 a point a share, sized in shares.
- **Market hours** (`research_bars._market_open`): 09:30 to 16:00, with extended hours as an option; stock holidays.
- **Costs** (`ensure_costs`): IBKR's per-share commission and a one-cent spread instead of $5.50 a side.
- **The desk daily close** (`strategy_team.add_daily_close`): flat by 15:55 for a stock, instead of 16:00 to 18:00.
- **Exits in percent** (`research_rules`): the stop_pct and tp_pct names already exist; the pair ladder gets a
  percent version (stops of 0.1% to 0.5%, targets 2, 2.5 and 3 times), and the cap is a percent of the price, not
  $1,000.
- **Sizing** (`micro_account`): shares from a dollar position or a risk percent, capped by buying power.
- **The pass** (`objective`): profit and drawdown as a percent of the account, so a stock and a future compare; 43%
  won, 2-to-1, trades on 2 of every 5 days, as now.
- **The engines and the round** (`roster`): a QQQ engine on 5-minute and 15-minute charts. The volume clock already
  works on any instrument.

### Phase 3. The stock versions of the scripts (2 days)

Two new files, Pine version 5, the Final's and the Broad market script's logic unchanged apart from:

- Inputs: stop % and target % instead of dollars; position size in dollars or risk %; no point value.
- An input for where the premarket levels come from: NQ (request.security) or the stock itself.
- Flat by 15:55; no evening part.
- The alert message carries the shares and the symbol.

Your existing NQ files stay as they are.

### Phase 4. Check against TradingView (1 day, needs your lists)

You run both stock scripts on a QQQ 5-minute chart and export the list of trades. The desk compares trade by trade, as
it did for NQ, and the lists become engine tests. Then the desk compares the QQQ trades with the NQ trades day by day.

### Phase 5. Research on the last 365 days (engine time, about a week)

The Final's and the Broad market script's inputs are searched on QQQ, percent stops and targets, under the same pass.
The result goes on the Not tested on full data set list, and your full-data button reads the older years later, as for
futures.

### Phase 6. Orders through Interactive Brokers (2 to 3 days, paper first)

TradingView alerts cannot place IBKR orders on their own; something in between has to. Two ways:

- **A bridge service** such as TradersPost, PickMyTrade or SignalStack: TradingView's webhook goes to the service, the
  service places the IBKR order. Quickest to start, a monthly fee, and your orders pass through a third party.
- **The desk itself** (recommended): the desk already receives your TradingView webhooks through its tunnel and sends
  futures orders to CrossTrade. It gets a second route to IBKR through IB Gateway, IBKR's own program, running logged
  in on your computer. Your orders stay between your machine and IBKR. It needs IB Gateway kept running and logged in.

Either way it starts on an IBKR paper account until the fills match the TradingView list for two weeks.

### Phase 7. More stocks (later)

The same scripts on other liquid stocks and ETFs (SPY with ES's logic, then large single stocks), each with its own
volume clock, its own check against TradingView, and its own place in the round.

## 4. What only you can decide

1. **Account size.** The pattern day trader rule no longer limits day trades (ended 4 June 2026). What matters now is
   IBKR's own intraday margin and minimum for the account, and the buying power the position size needs. Brokers may
   phase the change in until October 2027, so confirm IBKR's current rule for your account.
2. **The data purchase:** Databento equities, Polygon, or start with TradingView exports.
3. **The order route:** a bridge service, or the desk through IB Gateway.
4. **Position sizing:** a fixed dollar position, or a risk percent of the account.
5. **Extended hours:** trade QQQ only 09:30 to 16:00 (recommended to start), or the premarket too.
6. **Where the premarket levels come from:** NQ (recommended) or QQQ's own bars.

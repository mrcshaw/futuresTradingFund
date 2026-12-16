# Noise Band Trend Breakout (2026-12-06)

The owner's strategy, written in the desk's script style. It uses 5 minute bars on New York time,
trades the day session only, and is always flat at 15:55.

Rules (shorts are the mirror image):
- The close is above a rising 16-bar SMA.
- The close breaks the high of the previous 8 bars.
- The 20-bar efficiency ratio is above 0.40.
- The close is outside the noise band. The band is the average move from the 9:30 open at this time
  of day over the last 14 sessions (Zarattini, Aziz & Barbon, "Beat the Market", 2024). This script
  measures the band from the 9:30 open only, without the paper's gap adjustment.
- Entries are taken between 9:40 and 15:00.
- The stop is 2x ATR(14) from the entry. The trailing stop is 3.5x ATR(14) from the best price since
  the entry, and it only moves in the trade's favor. The `Use trailing stop` input turns it off, which
  leaves the initial stop and the 15:55 exit.

The script passes `pine_problems` and runs on `pine_runtime`.

## Desk engine results (5 min research series, 1 contract, $5.50 a side + 1 tick)

R is each trade's initial risk (2x ATR(14) on the entry bar).

| Chart | Exit | Trades | Win | Net | R | PF | Max DD | Last 365 days |
|---|---|---|---|---|---|---|---|---|
| NQ (Oct 2021 – Dec 2026) | trail 3.5 ATR | 1,058 | 38.8% | $216,107 | +215R | 1.32 | $38,059 | +$32,834 (+34R) |
| NQ | stop + 15:55 only | 1,019 | 39.0% | $251,731 | +275R | 1.33 | $33,714 | +$10,326 (+25R) |
| ES (Oct 2021 – Dec 2026) | trail | 1,077 | 37.0% | $51,128 | +102R | 1.13 | $22,053 | +$13,290 |
| ES | stop + 15:55 only | 1,044 | 35.9% | $68,404 | +144R | 1.15 | $24,268 | +$15,342 |
| YM (Nov 2024 – Dec 2026) | trail | 414 | 34.3% | $18,796 | +20R | 1.16 | $15,706 | −$4,377 |
| M2K (Nov 2024 – Dec 2026) | trail | 457 | 26.9% | −$7,744 | −189R | 0.49 | $7,810 | −$3,998 |

NQ by year, with the trail: 2021 +0.2R, 2022 +73R, 2023 +24R, 2024 +59R, 2025 +28R and 2026 +31R. Every
year is positive. The median trade is −0.47R, and without the best 5% of trades the total is −63R.

These results agree with the description we were given. That test gave NQ +197R with the trail and +270R
with the stop and 15:55 exit only; S&P and Dow were positive and Russell was negative. Here NQ is
strongest, ES and YM are weaker, and the Russell loses.

NQ with the trail, by proving window: 7 days +$3,834 (1 trade), 30 days +$11,592, 90 days +$32,882 and
365 days +$32,834 at a 37% win rate. The win rate is about 39%, below the desk's 55% bar. The edge
comes from a few large winners.

## The desk's ATR conversion

Before every backtest the desk's `prepare_backtest` swaps an ATR exit for a fixed dollar stop. Here that
means the 2x ATR stop and the 3.5x ATR trail both become `stop_dollars / pv`. That copy on NQ, over the
same 5 years:

| Dollar stop | Trades | Win | Net | Last 365 days |
|---|---|---|---|---|
| $100 (the desk's NQ opening value) | 2,914 | 18.9% | −$70,984 | −$8,591 |
| $600 | 1,752 | 37.8% | $3,748 | −$18,842 |
| $1,200 | 1,284 | 39.6% | $50,616 | +$1,852 |
| $2,000 | 1,054 | 43.7% | $149,801 | +$10,177 |

The ATR stop is part of this strategy's edge. The converted copy does worse at every stop size.

## Filed for research (2026-12-06)

The owner chose the desk's standard stop. `futuresfund/learningStrategies/noise_band_trend_breakout.pine` is the
version below with the ATR stop and trail converted to `stop_dollars / pv`. Research searches the stop size per
chart. It is first in `researchNotes/queue_first.json`.

## Script (original ATR version)

```pine
//@version=6
// Noise Band Trend Breakout. Day session, 5 min chart, New York time.
// Rules: price on the right side of a rising (falling) 16 SMA, close breaks the prior 8 bars' high (low),
// 20-bar efficiency ratio above 0.40, close outside the noise band, entries 9:40-15:00.
// Noise band: the average move from the 9:30 open at this time of day over the last 14 sessions
// (Zarattini, Aziz & Barbon, "Beat the Market", 2024).
// Exit: stop 2x ATR(14) from the entry, trailing stop 3.5x ATR(14) from the best high (low) since entry, flat at 15:55.
strategy("Noise Band Trend Breakout", overlay=true, default_qty_type=strategy.fixed, default_qty_value=1,
     initial_capital=50000, process_orders_on_close=true,
     commission_type=strategy.commission.cash_per_contract, commission_value=5.5, slippage=1)

// Inputs
sma_len = input.int(16, "Trend SMA length", minval=2, maxval=200)
brk_len = input.int(8, "Breakout lookback (bars)", minval=1, maxval=100)
er_len = input.int(20, "Efficiency ratio length", minval=2, maxval=200)
er_min = input.float(0.40, "Efficiency ratio minimum", minval=0.0, maxval=1.0, step=0.05)
noise_days = input.int(14, "Noise band sessions", minval=1, maxval=30)
atr_len = input.int(14, "ATR length", minval=1, maxval=100)
stop_atr = input.float(2.0, "Stop (x ATR)", minval=0.1, maxval=10.0, step=0.1)
trail_atr = input.float(3.5, "Trailing stop (x ATR)", minval=0.1, maxval=10.0, step=0.1)
use_trail = input.bool(true, "Use trailing stop")
entry_start = input.int(940, "First entry (HHMM)", minval=930, maxval=1555)
entry_end = input.int(1500, "Last entry (HHMM)", minval=930, maxval=1555)
flat_at = input.int(1555, "Flat at (HHMM)", minval=935, maxval=1600)

tz = "America/New_York"
open_hm = hour(time, tz) * 100 + minute(time, tz)
close_hm = hour(time_close, tz) * 100 + minute(time_close, tz)
day_bar = open_hm >= 930 and open_hm < 1600
session_ended = close_hm >= flat_at or not day_bar

// Indicators
sma = ta.sma(close, sma_len)
atr = ta.atr(atr_len)
prior_high = ta.highest(high, brk_len)[1]
prior_low = ta.lowest(low, brk_len)[1]
path = math.sum(math.abs(close - close[1]), er_len)
er = path > 0 ? math.abs(close - close[er_len]) / path : 0.0

// Noise band: one slot per bar of the day session, a ring of the last noise_days sessions per slot
SLOTS = 400
var float day_open = na
var int day_count = 0
var moves = array.new_float(SLOTS * 30, 0.0)
var sums = array.new_float(SLOTS, 0.0)
var counts = array.new_int(SLOTS, 0)
float upper = na
float lower = na
if day_bar
    if open_hm == 930 or na(day_open) or (day_bar and not day_bar[1])
        day_open := open
        day_count += 1
    bar_minutes = timeframe.in_seconds() / 60
    slot = math.min(SLOTS - 1, int(((hour(time, tz) * 60 + minute(time, tz)) - 570) / bar_minutes))
    if array.get(counts, slot) >= noise_days
        sigma = array.get(sums, slot) / noise_days
        upper := day_open * (1 + sigma)
        lower := day_open * (1 - sigma)
    // Today's move joins the average only after it is read, so the band uses the last noise_days sessions
    ring = day_count % noise_days
    cell = ring * SLOTS + slot
    move = math.abs(close / day_open - 1)
    if array.get(counts, slot) >= noise_days
        array.set(sums, slot, array.get(sums, slot) - array.get(moves, cell))
    else
        array.set(counts, slot, array.get(counts, slot) + 1)
    array.set(moves, cell, move)
    array.set(sums, slot, array.get(sums, slot) + move)

// Entry conditions
in_window = close_hm >= entry_start and close_hm <= entry_end
long_cond = in_window and close > sma and sma > sma[1] and close > prior_high and er > er_min and not na(upper) and close > upper
short_cond = in_window and close < sma and sma < sma[1] and close < prior_low and er > er_min and not na(lower) and close < lower

// Execution
var float stop_price = na
var float best = na
if strategy.position_size == 0 and not session_ended
    if long_cond
        strategy.entry("Long", strategy.long)
        stop_price := close - stop_atr * atr
        best := high
    else if short_cond
        strategy.entry("Short", strategy.short)
        stop_price := close + stop_atr * atr
        best := low

// Trailing stop from the best price since the entry; it only moves in the trade's favor
if strategy.position_size > 0 and not na(stop_price)
    best := math.max(best, high)
    if use_trail
        stop_price := math.max(stop_price, best - trail_atr * atr)
if strategy.position_size < 0 and not na(stop_price)
    best := math.min(best, low)
    if use_trail
        stop_price := math.min(stop_price, best + trail_atr * atr)

if not na(stop_price)
    strategy.exit("Long stop", "Long", stop=stop_price)
    strategy.exit("Short stop", "Short", stop=stop_price)

// Always flat at 15:55
if session_ended
    strategy.close_all("15:55 flat")
if strategy.position_size == 0 and session_ended
    stop_price := na
    best := na

plot(sma, "Trend SMA", color=color.orange)
plot(upper, "Noise band upper", color=color.green, style=plot.style_linebr)
plot(lower, "Noise band lower", color=color.red, style=plot.style_linebr)
```

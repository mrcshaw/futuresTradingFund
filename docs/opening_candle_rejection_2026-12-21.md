# Opening candle rejection at a premarket level (2026-12-21)

**The question (owner, 2026-12-21, the chart of that morning):** the premarket had a clear ceiling the market could not get
above; the first 5-minute candle rejected it with a long upper wick; the premarket buyer and seller candles were the same size
(44 points each), so the level logic had nothing to say; the evidence said short, the script went long on the candle's colour
and was stopped on the next candle. Does the Order Flow v2 Final (No Evening Ride) improve if it takes that into account?

**Script:** `strategy_picks/NQ/Order Flow v2 Final NQ Open + Evening Pull 2 to 1 + Rides No Evening Ride Rejection 5m.pine`,
the owner's No Evening Ride script of 2026-12-20 with one input group added, "Opening candle rejection". With `rej_mode` Off
it takes exactly the parent's trades.

## That morning, from Yahoo's one-minute NQ=F bars folded to five minutes (New York time)

The premarket candles match the labels on the owner's chart: the buyer candle is 08:00 (open 28226.75, 44 points green) and
the seller candle 08:45 (open 28228.75, 44 points red). Premarket 08:00-09:30: high 28274.25, low 28186.75, average candle
25.8 points. The ceiling was reached by 08:05 (28272.25), 09:20 (28271.00) and 09:25 (28274.25).

| candle | open | high | low | close | range | body | upper wick | lower wick |
|---|---|---|---|---|---|---|---|---|
| 09:30 | 28264.00 | 28332.50 | 28200.25 | 28271.00 | 132.25 (5.3x) | +7.00 | 61.50 (47%) | 63.75 (48%) |
| 09:35 | 28271.50 | 28282.00 | 28128.00 | 28140.75 | 154.00 | -130.75 | 10.50 | 12.75 |

The opening candle spiked 58 points through the ceiling and closed 3 points under it. It is a doji: the lower wick is as
long as the upper one, so the script's own long-wick rule ("Away from the longer wick", `doji_pct`, off in this script)
would also have bought it. The parent reads a 3.5x-or-bigger candle by its colour alone, green, so it bought at 28271 and
was stopped at 28220.5 on the 09:35 candle.

## The rule

On a big opening candle (3.5x or more, the ones that trade on their colour), when the candle reached a level the premarket
had already tested at least `rej_touches` times (its highest high or lowest low, "reached" meaning within `rej_tol` percent
of an average premarket candle) and closed back from it with a wick of at least `rej_wick` percent of its range on that
side, the side is the rejection's: a rejected ceiling sells, a rejected floor buys, whatever the colour. When both levels
were rejected the longer wick decides. `rej_mode` "Skip the day" takes no opening trade instead. `rej_window` can read the
overnight 18:00-09:30 high and low instead of the premarket's. `rej_scope` "Every opening trade" also applies it to the
small-candle days whose side comes from the premarket seller-buyer level. The premarket order-flow gate (25% one-sided,
either way) still applies after it.

## Measured

The owner's tester's way (`tvrun`, a copy of the losing-trade study's harness on branch `claude/final-broad-es-cfe35f`:
the script re-runs inside the bar after a fill, one-minute bars under the 5-minute chart), NQ 5-minute bars, one contract,
$5.50 a side and one tick, each year 18 December to 18 December. The parent's run reproduces its header exactly
(190 trades, 50.53%, +$72,435, drawdown $6,852 on 2025-26).

| year | parent | this script (premarket, 2 touches, 25% tolerance, 35% wick) |
|---|---|---|
| 2025-26 | 190 trades, 50.53% won, +$72,435, dd $6,852 | 189 trades, 50.79% won, +$73,456, dd $6,852 |
| 2024-25 | 154 trades, 50.00% won, +$37,341, dd $9,656 | 153 trades, 49.67% won, +$37,632, dd $8,751 |
| 2023-24 | 112 trades, 47.32% won, +$17,503, dd $8,998 | 112 trades, 49.11% won, +$24,633, dd $8,067 |

The days it changed (six in three years; the whole day's result, parent -> rule):

| day | parent | rule | day |
|---|---|---|---|
| 2026-12-11 | Open long 26080.25, stopped -$1,021 | Open short, target +$1,984 | +$963 -> +$1,984 |
| 2025-10-27 | Open long 25823.50, time exit +$1,089 | Open short, stopped -$1,021 | +$1,089 -> -$1,021 |
| 2025-08-25 | Open short 23469.50, stopped -$1,011 | Open long, target +$1,984 | +$492 -> +$2,893 |
| 2024-07-30 | no trade (paper, paused after six losses) | Open short 19278.25, target +$1,984 | $0 -> +$1,984 |
| 2024-07-22 | Open short 19910.25, stopped -$1,021 | Open long, target +$1,984 | -$2,042 -> +$1,984 |
| 2024-02-20 | Open long 17684.25, stopped -$1,021 | Open short, target +$1,984 | +$123 -> +$1,243 |

2024-07-30 is a knock-on: 2024-07-22's win ended the parent's losing run, so the script was not paused that day.

The sweep, 72 settings (trade or skip; premarket or overnight level; tolerance 25% or 50%; 1, 2 or 3 touches; wick 25%,
35% or 50%), change in net against the parent, 2025-26 / 2024-25 / 2023-24:

- trade, premarket, tol 50, 2 touches, wick 25: +$0 / +$6,246 / +$2,815 (drawdown -$4,560 in 2024-25). Also sells 2026-12-21.
- trade, premarket, tol 25, 2 touches, wick 35 (the file's defaults): +$1,021 / +$291 / +$7,130.
- trade, premarket, tol 25, 2 touches, wick 25: +$0 / +$362 / +$5,820.
- trade, premarket, 1 touch (any level): mixed, -$3,331 in 2024-25 at wick 35.
- trade, premarket, 3 touches: +$0 to +$2,401, rarely fires.
- trade, overnight level: never better than +$291 in a year; -$5,410 to -$6,720 in 2023-24 at wick 25.
- skip the day: drops 10 to 20 opening trades a year, most of them winners; the best is +$4,266 / -$2,285 / +$3,829
  (premarket, 1 touch, wick 35); most settings lose.
- every opening trade (small-candle days too), trade mode: -$3,005 / -$11,262 / +$5,820 at the file's wick and tolerance;
  skip mode: -$2,725 to -$6,890 in 2025-26 and -$8,206 to -$13,714 in 2024-25.

## A doji opening candle deferred to the next candle (owner, 2026-12-21, second question)

"If the first candle is a doji, treat the next candle like the first candle, and the doji like one of the premarket
candles." Built in the study copy as `doji_next` (body under this % of the range) and `doji_big_only` (only a 3.5x-or-bigger
doji is deferred; a small one still goes to the seller-buyer level logic): the doji's size, zone and high/low join the
premarket arrays and the 09:35 candle is read as the opening candle, its size against the 20 candles before it (the doji
among them). Change in net against the parent, 2025-26 / 2024-25 / 2023-24, with the rejection rule off:

| deferred dojis | body under | trades a year | net change | drawdown change |
|---|---|---|---|---|
| every doji | 10% | +15 / +9 / +17 | -$1,755 / -$4,864 / +$323 | $0 / +$2,042 / +$1,617 |
| every doji | 20% | +24 / +16 / +28 | +$2,341 / -$7,216 / -$7,088 | +$1,021 / +$206 / +$1,190 |
| every doji | 30% | +43 / +35 / +44 | -$5,168 / -$27,890 / -$4,354 | +$4,364 / +$5,568 / +$1,778 |
| big dojis only | 10% | +5 / -1 / +5 | -$4,430 / +$1,021 / -$350 | +$386 / $0 / $0 |
| big dojis only | 20% | +8 / +4 / +7 | -$3,233 / -$2,354 / -$2,392 | $0 / -$1,836 / $0 |
| big dojis only | 30% | +5 / +11 / +8 | -$11,875 / -$10,726 / -$798 | +$1,249 / +$2,492 / +$1,021 |

With the rejection rule on as well, the same picture plus the rejection rule's own gain. The win rate falls in every
setting (50.5% to 46-49% on the year). What happens: most doji days had no opening trade in the parent (a small doji that
reached no level); deferring them makes the 09:35 candle trade, and those added trades are stopped more often than they
reach the target. On the big dojis the deferred 09:35 trade also loses more than it wins (2026-10-19 and 2026-12-15 turn
a won 09:30 short into a stopped 09:35 one). Not adopted; the script file does not carry it.

## What the next candle after a doji says (owner, 2026-12-21, third question, three charts)

Three readings of the candle after a doji opening candle, each as a switch in the study copy, the doji still joining the
premarket and the next candle read as the opening candle (`dj_*` inputs; "flow" is the premarket order-flow gate, 25%
one-sided, kept or bypassed for these trades):

- **big next candle** (chart 2, 2026-12-21: a doji then a 154-point red candle): the next candle trades its colour when
  it is at least 3.5x or 5x the average candle;
- **rejection off the premarket level** (chart 3: "small candle 3x, no premarket level reached", then a red candle off
  the premarket ceiling): the next candle that reaches the premarket ceiling (floor) and closes back from it, red (green)
  or with a 35% wick, sells (buys);
- **band-middle hold** (chart 1: a doji on the band middle, then up): the doji or the next candle touched the middle and
  the next candle closed above it, green, buys; the mirror sells.

Change against the parent, 2025-26 / 2024-25 / 2023-24 (doji = body under 10%; under 20% in brackets):

| reading | flow | trades a year | net | win rate on the year |
|---|---|---|---|---|
| big next 5x | kept | -7 / -3 / -1 | -$4,873 / -$1,352 / -$664 (-$4,523 / -$4,584 / +$5,670) | 50.27% |
| big next 3.5x | kept | -3 / +1 / -1 | -$2,947 / -$2,431 / -$664 (-$613 / -$4,929 / +$4,649) | 50.27% |
| big next 3.5x | bypassed | 0 / +3 / -1 | +$10 / -$4,473 / -$664 (+$2,344 / -$8,223 / +$4,649) | 50.53% |
| rejection off the level | kept | +9 / +3 / 0 | -$8,314 / -$3,733 / +$215 (-$9,033 / -$7,016 / +$12,216) | 48.24% |
| band-middle hold | kept | +11 / +7 / +13 | +$6,944 / -$5,827 / -$4,533 (+$6,099 / -$5,413 / +$2,324) | 50.25% |
| all three, big 5x | kept | +15 / +10 / +13 | -$8,935 / -$9,410 / -$2,733 (-$12,833 / -$11,533 / +$5,483) | 47.80% |

Bypassing the flow gate makes each of them worse on the year. The big-candle reading loses trades because the doji days
that used to trade on the 09:30 candle no longer do and the 09:35 candle rarely clears 5x; the rejection reading is the
worst on the year (the 09:35 rejections lose 2026-12-18 and friends); the band-middle hold is the only one up on the
year (+$6,944) and it gives it back in both earlier years. None of the three holds in all three years. Not adopted.

## The days the opening trade lost (owner, 2026-12-21, fourth question)

202 opening trades in the three years on the parent's run: 108 lost, 94 won.

How they lose: 105 of the 108 on the stop (two time exits, one dollar stop). 34 were stopped on the very next candle and
77 within 20 minutes; only 6 lasted over an hour. 64 of the 108 never got 10 points in their favour; 55 of the 94
winners got 50 points or more. The loss is immediate: the trade enters at the close of a big opening candle, at its
extreme, and the first pullback is 50 points. Nothing known at the entry separates the losers: big candle 72% of losers
against 68% of winners, premarket flow with the trade 58% against 61%, flow strength the same split, candle size the
same split, shorts 56% of both, Monday and Tuesday a little heavier among losers (50% against 39%). Full-bodied candles
(body 70%+ of range) are 28% of losers and 36% of winners, the only lean, and it was already known.

After the stop the market is a coin flip: 30 minutes later 54 had kept going against the trade and 54 had come back;
at the 15:55 close 52 and 56 (median +15 points back the trade's way). 39 of the 108 kept going 50+ points by the
close. So the stop is neither "right" nor "wrong" more often than chance: the losing days are not days the side was
wrong, they are days the spike pulled back first.

What follows a loss now: the re-entry (close back inside the band, same side) fired on 62 of the 108 losing days and
won 35, lost 27: about +$42,000 over the three years, the best after-loss trade available. The day as a whole ended
down on 60 of the 108, down more than $1,500 on 25, and up on 23.

Settings swept by value, change against the parent 2025-26 / 2024-25 / 2023-24 (`out/after_loss.json`):

| setting | net | trades a year | win rate on the year (50.53%) |
|---|---|---|---|
| re-entry last at 14:00 (now 15:30) | +$88 / +$218 / +$2,247 | -3 / -8 / -2 | 50.27% |
| re-entry only once up $500 | +$2,228 / -$464 / -$475 | -3 / -1 / -5 | 51.34% |
| stop $1,500 / target $2,000 | +$2,976 / -$3,538 / +$5,326, dd +$1,542 / -$222 / +$3,732 | +4 / -2 / +4 | 56.19% |
| direction: colour and ROC agree | +$2,818 / -$4,731 / +$3,041 | -38 / -39 / -31 | 54.61% |
| re-entry last at 13:00 | -$689 / -$1,307 / +$1,976 | | 50.54% |
| re-entry flow drop off / at 35% | -$2,042 / +$1,118 / -$79 and -$2,881 / -$516 / $0 | | |
| time exit 30 or 45 min, losing only | +$194 / -$2,300 / -$382 and -$1,270 / +$460 / -$588 | | 48% |
| no retry against a run-away; ride instead | -$4,722 / -$1,527 / $0 (both) | | |
| pause after 3 losses | -$15,887 / +$1,744 / +$1,851 | | |
| re-entry Back through first entry | -$6,973 / -$11,900 / -$1,930 | | |
| re-entry Flip at once | -$2,760 / -$19,013 / +$700 | | 48.57% |
| re-entry Flip on band close | -$9,157 / -$16,832 / +$316 | | |
| re-entry Band close outside | -$8,109 / -$16,408 / +$2,203 | | |
| no re-entry | -$7,493 / -$14,886 / +$441 | | |
| re-entry middle filter off | -$11,966 / -$7,460 / -$4,300 | | |
| opening candle at least 4.5x | -$9,962 / -$12,995 / -$3,123 | | |
| stop $750 / target $2,000 | -$4,734 / -$12,342 / -$6,180 | | 46.56% |
| stop $750 / target $1,500 | -$19,421 / -$14,033 / -$3,194 | | |
| stop $500 / target $1,000 | -$28,761 / -$23,920 / -$3,561 | | |
| 15-minute opening candle | -$38,644 / -$7,704 / +$891 | | 41.00% |
| 10-minute opening candle | +$6,803 / +$7,780 / +$15,975, dd +$3,926 / -$2,398 / +$3,836 | +102 / +75 / +120 | 43.84% |

Reading: every tighter stop loses heavily (the losers come back half the time, and the 50-point stop is already inside
one opening candle); time exits on losing trades lose; every other re-entry mode and no re-entry lose $20,000 or more
over the three years against the current close-back-inside-band re-entry, which is the one thing after a loss that
pays. Three small positives (last re-entry 14:00, re-entry once up $500, the $1,500 stop) are a few trades and not in
every year; the $1,500 stop lifts the win rate to 56% at the cost of a deeper drawdown in two years. The 10-minute
opening candle is a different strategy, not a fix: it nearly doubles the opening trades (the 3.5x test on 10-minute
candles passes far more often) at a 44% win rate, with the re-entries turning negative in two years. Not adopted.

## The level retest: the opening candle tests the level, the next candle confirms (owner, 2026-12-21, fifth question)

"Touches" in the rejection rule means premarket 5-minute candles (08:00-09:30) whose high came within the tolerance
(25% of an average premarket candle) of the premarket high, the candle that set the high included; 2 means at least one
more candle reached it before the open. On 2026-12-21 it was 3 (08:05, 09:20, 09:25).

The owner's reading: when the opening candle tests such a level (reaches it and closes back from it, doji or not, no
wick requirement), do not decide on that candle; look for the NEXT candle to reject the same level, and enter on that,
from the price action, not the wick. Built as `lv_mode` / `lv_wait` in the study copy: the test arms a watch; a
following candle (within `lv_wait` candles) that reaches the level again and closes back from it, red for a ceiling or
green for a floor, trades away from it with the usual stop and target, the premarket-flow gate still applied. Two
scopes: only days where the script took no opening trade (adds trades, the rest untouched), or also in place of a 09:30
trade INTO the tested level. Change against the parent, 2025-26 / 2024-25 / 2023-24:

| scope | wait | touches | trades a year | net | win rate on the year (50.53%) |
|---|---|---|---|---|---|
| no-trade days | 1 | 2 | +11 / +7 / +10 | +$3,804 / -$3,527 / +$7,450 | 50.25% / 48.45% / 48.36% |
| no-trade days | 2 | 2 | +14 / +14 / +13 | +$2,546 / +$561 / +$5,432 (dd +$1,531 / +$1,201 in the earlier years) | 50.00% |
| no-trade days | 3 | 2 | +17 / +15 / +13 | +$1,058 / -$460 / +$5,432 | 49.76% |
| no-trade days | 1-3 | 1 | +17 to +25 | -$3,672 / -$4,187 / +$4,207 at wait 1; similar | 48.3-48.6% |
| also instead of a trade into it | 1 | 2 | +6 / +2 / +5 | +$2,899 / -$11,797 / +$12,980 | 50.51% |
| also instead of a trade into it | 2 | 2 | +11 / +10 / +8 | -$401 / -$8,730 / +$10,962 | 49.75% |
| also instead of a trade into it | 1-3 | 1 | | -$6,787 / -$1,140 / +$5,850 and worse | 47.6-48.7% |

The added trades on the no-trade days (touches 2, wait 1) are 28 in three years, about half of them to the target and
half to the stop: positive at 2 to 1, but no better than the script's other trades, so the win rate does not rise and
the drawdown does not fall (it is unchanged in two years and $817 lower in the third). Replacing trades into the level
loses in 2024-25 every way. Not adopted; the parent and the rejection script are unchanged.

## The tested level as the trade's ceiling or floor: the probabilities (owner, 2026-12-21, sixth question)

"Price did not have the momentum to break it; if it comes back there during the open and does not get through, that
level is the ceiling or floor of the trade. Play the probabilities." Measured directly, outside the script
(`levels.py` in the session scratchpad): every first return after 09:30 (until 11:00) to a premarket high or low reached
by 2+ candles, the candle closing back inside, walked on one-minute bars to 15:55, stop and target in one minute
counted as the stop, $21 of costs a trade. 334 such events in three years (about 110 a year); 234 of them first poked
through the level.

- **Fading every return is a coin flip.** Stop just beyond the level, 1R: 56% / 44% / 46% won; 2R: 41% / 31% / 32%;
  net positive in 2025-26 and negative in both earlier years in almost every stop and target. Three touches instead
  of two: the same. One touch: worse.
- **Trading the break instead** (first close through the level, stop back inside): 46-53% at 1R, 30-39% at 2R,
  no year-on-year edge either way.
- **The one subset with an edge in all three years: the sweep.** The candle went THROUGH the level and closed back
  inside (the morning's rejection idea), stop at that candle's high (low). On days the script had no opening trade
  (180 events): 1R with the stop a quarter of an average premarket candle beyond the sweep won 61% / 56% / 57%,
  +$16,192 / +$1,585 / +$2,708; 2R won 41% / 36% / 37%, +$18,989 / +$1,871 / +$8,710. A return that did not get
  through ("held below") loses in 2024-25 (21% at 2R). On the days the script already trades, the sweep trade loses.

Added to the script as a "Level" trade on days with no opening trade (`sw_*` inputs; first return only, one a day,
the level dead once a candle closes beyond it), the tester's way, against the parent:

| setting | win rate on the year (50.53 / 50.00 / 47.32%) | net change | drawdown change | Level trades won |
|---|---|---|---|---|
| 1R, stop +0.25 avg candle | 53.66 / 51.92 / 51.19% | +$17,909 / +$3,486 / +$3,769 | +$6,603 / +$1,493 / +$1,773 | 36/56, 31/54, 33/56 |
| 1R, stop at the sweep high/low | 53.25 / 49.52 / 51.79% | +$15,899 / -$2,339 / +$5,384 | +$5,994 / +$1,891 / +$1,468 | |
| 1.5R, stop +0.25 | 50.41 / 49.04 / 45.83% | +$15,834 / +$7,401 / +$4,534 | +$5,138 / +$2,574 / +$2,093 | |
| 2R, stop +0.25 | 48.78 / 47.12 / 45.83% | +$14,379 / +$3,566 / +$12,934 | +$3,904 / +$1,784 / +$2,093 | 24/56, 21/54, 24/56 |
| 1R, +0.25, stop at most $700 | 52.00 / 50.27 / 51.77% | +$2,085 / -$634 / +$2,866 | -$244 / -$494 / -$580 | 8/10, 15/29, 20/29 |
| 1R, +0.25, stop at most $1,000 | 51.20 / 51.83 / 50.61% | -$459 / +$3,758 / -$197 | -$215 / -$1,020 / +$2,852 | |

Reading: the 1R sweep trade is the most probable outcome found today (57-64% of them win) and it lifts the whole
script's win rate 2 to 4 points and its profit in every year, but the drawdown rises in every year, because the edge is
in the wide sweeps: the median stop is about 66 points ($1,300) in 2025-26, bigger than the Final's $1,000. Capping
the stop removes the drawdown and the profit with it. The 2R version makes the most over three years (+$30,879) for the
least added drawdown, at a slightly lower win rate. On MNQ or with half size on these trades the drawdown cost would
shrink in proportion. Not written into a script file yet.

## The Level trade's losses, and the filed script (owner, 2026-12-21, seventh question)

The 1R sweep (both levels) on top of the rejection script: 53.88% / 51.69% / 52.69% won, +$91,365 / +$41,118 /
+$28,948, drawdown $13,456 / $11,532 / $11,022. Its 165 Level trades: 100 won (+$92,345), 65 lost (-$66,635).

How they lose: fast and for real. 27 of the 65 were stopped on the next candle, 43 within 10 minutes; 45 never got
0.5R in profit; after the stop the market ran on through the level, a median 6 average premarket candles by 15:55. A
losing sweep is a real breakout, not noise around the level.

What separates them:
- **Side.** Ceiling sweeps (shorts) 88 trades, 67% won, +$21,767, positive every year (68% / 62% / 71%). Floor sweeps
  (longs) 77 trades, 53% won, +$3,943, losing in 2024-25 (-$1,918) and 2023-24 (-$3,096). The same weakness as the
  script's buyer-level longs.
- Fridays 48% won (-$536); every other weekday 53-68%.
- Order flow with the trade 71% won against 55%, but as a filter it costs money (below).
- Time, candle size, how far the candle swept past the level, how big the stop is, the move since 09:30, the overnight
  drift: no split holds in all three years.

Mitigations, whole script, the tester's way (win rate, net, drawdown, 2025-26 / 2024-25 / 2023-24):

| version | win rate | net | drawdown |
|---|---|---|---|
| rejection script, no Level trade | 50.79 / 49.67 / 49.11% | $73,456 / $37,632 / $24,633 | $6,852 / $8,751 / $8,067 |
| Level sweep, both levels | 53.88 / 51.69 / 52.69% | $91,365 / $41,118 / $28,948 | $13,456 / $11,532 / $11,022 |
| **ceilings only (filed)** | **53.00 / 51.40 / 54.11%** | **$82,408 / $43,036 / $32,044** | **$10,438 / $7,566 / $7,552** |
| ceilings only, not on Fridays | 53.74 / 51.15 / 55.40% | $85,746 / $41,806 / $34,651 | $9,632 / $9,194 / $7,096 |
| not on Fridays | 54.24 / 51.28 / 53.50% | $90,614 / $40,755 / $30,598 | $11,776 / $10,716 / $10,566 |
| break-even at 0.75R | 52.65 / 50.24 / 50.90% | $93,205 / $38,673 / $27,033 | $14,620 / $11,532 / $11,432 |
| break-even at 0.5R | 50.61 / 47.34 / 47.90% | $85,810 / $35,118 / $24,778 | $13,206 / $12,268 / $12,148 |
| flow with the trade | 51.34 / 51.16 / 48.23% | $78,321 / $38,268 / $21,419 | $14,892 / $11,124 / $11,194 |
| ceilings only + flow | 51.20 / 51.55 / 50.77% | $77,646 / $41,639 / $27,425 | $10,688 / $6,918 / $8,308 |

Filed: `strategy_picks/NQ/Order Flow v2 Final NQ Open + Evening Pull 2 to 1 + Rides No Evening Ride Rejection Level Sweep 5m.pine`,
ceilings only. Against the rejection script: win rate +2.2 / +1.7 / +5.0 points, net +$8,952 / +$5,404 / +$7,411,
drawdown +$3,586 / -$1,185 / -$516. The break-even stop cuts winners that come back to the entry before the target; the
flow filter drops more winners than losers. Not on Fridays is an input, off: it helps two years out of three and the
Friday sample is 31 trades.

## ES and YM (owner, 2026-12-21: "the strategy is outstanding, try the same approach on ES" and YM)

The owner's TradingView list of the NQ Level Sweep script (2026-09-22 to 2026-12-21, 65 trades, +$45,275) has 9 Level
trades, 8 won; the one loss, 2026-11-04, was -$3,036 on a sweep whose stop was 150 points away: the wide-stop tail.

Ported to the owner's ES No Friday and YM Losers Out Smoothed scripts with the same inputs (`port_level.py` in the
session scratchpad). On these scripts the Level trade is kept out of the losing streak and the day's win that arms the
ride, and the time exit and dollar stop are not its; on ES it keeps to the no-Friday rule. YM has two years of data.

| market / version | win rate | net | drawdown | Level trades |
|---|---|---|---|---|
| ES No Friday (parent) | 52.63 / 44.68 / 41.67% | $31,608 / $8,404 / $2,952 | $2,534 / $3,256 / $3,716 | |
| **ES + ceiling sweep (filed)** | **54.42 / 47.79 / 44.30%** | **$35,170 / $9,782 / $3,056** | **$2,418 / $3,420 / $2,445** | 33 (20 won), 19 (12), 19 (10) |
| ES + both levels | 52.76 / 49.26 / 48.54% | $34,670 / $9,492 / $4,667 | $2,418 / $4,111 / $2,382 | |
| ES + ceiling sweep, flow with it | 53.49 / 45.92 / 47.22% | $34,444 / $9,272 / $4,046 | $2,144 / $3,420 / $2,372 | |
| ES + ceiling sweep 1.5R | 53.06 / 42.48 / 43.04% | $36,570 / $7,032 / $4,131 | | |
| YM Losers Out Smoothed (parent) | 53.57 / 42.75% | $45,552 / $1,214 | $5,932 / $9,082 | |
| YM + ceiling sweep | 52.41 / 46.00% | $43,823 / $2,245 | $6,428 / $8,536 | 19 (9 won), 19 (13) |
| YM + ceiling sweep, not Fridays | 53.85 / 45.21% | $45,593 / $2,294 | $5,812 / $8,536 | |
| YM + both levels | 51.44 / 44.25% | $42,317 / -$2,104 | $6,300 / $9,912 | |

The rows above have the rejection rule off. Switched on, it loses on both: ES -$2,688 / -$4,252 / $0 against the parent
(51.33 / 40.86 / 41.67% won), YM -$1,115 / -$4,748; "Skip the day" instead: ES -$3,572 / -$806 / +$372, YM +$1,264 /
-$2,052. So the ES file carries it OFF and YM is unchanged. On ES the ceiling sweep adds 2 to 3 points of win rate and
some profit every year with the drawdown about the same; the dollars are small because ES sweeps are small. On YM it
loses money in the last year in every form, so the YM script is unchanged. Filed:
`strategy_picks/ES/Broad market ES Open Order Flow + Trend Ride 5m No Friday Level Sweep.pine`.

## Stop cap (owner, 2026-12-21: no trade may lose more than the stop he set)

The Level trade's stop is now never further than the script's own stop ($1,000 NQ, $450 ES); a wider sweep stop is
pulled in to it and the target stays where the sweep put it. Both files carry it. Three ways were measured:

| NQ (2025-26 / 2024-25 / 2023-24) | win rate | net | drawdown | worst Level trade |
|---|---|---|---|---|
| uncapped (the file before) | 53.00 / 51.40 / 54.11% | $82,408 / $43,036 / $32,044 | $10,438 / $7,566 / $7,552 | -$3,036 / -$1,676 / -$921 |
| **cap, target where the sweep put it (filed)** | **52.07 / 51.40 / 54.11%** | **$82,988 / $43,691 / $32,044** | **$7,438 / $7,566 / $7,552** | **-$1,021 / -$1,021 / -$921** |
| cap, 1R of the capped risk | 52.53 / 51.40 / 54.11% | $78,323 / $42,181 / $30,739 | $7,438 / $7,782 / $7,552 | -$1,021 |
| skip a sweep wider than $1,000 | 52.02 / 50.57 / 53.79% | $75,667 / $39,266 / $29,755 | $6,608 / $8,766 / $7,552 | -$806 / -$636 / -$921 |

ES, capped the same way at $450: 54.42 / 47.79 / 44.30% won, $35,696 / $9,782 / $3,156, drawdown $2,137 / $3,420 /
$2,445, worst Level trade -$486.

The trend ride could also lose more than the stop (NQ 2024-11-05 -$1,106; ES nine rides from -$499 to -$686), because
its stop was a price computed from the bar's close while the tester fills it earlier in the bar. Fixed the same day in
both files: the ride's exit is `loss=` in ticks, measured from its own fill. Now no trade in either file loses more than
the stop plus costs in any of the three years (worst -$1,021 NQ, -$486 ES). Results, the tester's way:

| | 2025-26 | 2024-25 | 2023-24 |
|---|---|---|---|
| NQ | 52.07%, +$83,013, dd $7,438 | 51.40%, +$43,646, dd $7,566 | 54.11%, +$32,149, dd $7,552 |
| ES | 54.42%, +$47,046, dd $2,195 | 49.11%, +$10,856, dd $3,358 | 44.30%, +$3,044, dd $2,445 |

On ES the rides' profit rose from +$11,734 to +$23,960 in 2025-26: rides that the close-based stop had put behind the
market (stopped at once) now hold. That is what TradingView does with `loss=`, but it is a large change and should be
checked against a TradingView export.

## Verdict

Yes, by a little, and from very few trades. With the file's defaults the rule changes about two opening trades a year; five
of the six went from a stop to a target, one went from a +$1,089 time exit to a stop. Net +$8,442 over three years, positive
in each (+$1,021, +$291, +$7,130), the drawdown unchanged or lower. Six trades is not enough to call it an edge; it is a
rule that costs nothing on the measured years and would have sold 2026-12-21. The wider readings of the idea (any level,
the overnight level, skipping the day, the small-candle days) lose.

# One account traded through the TradingView window

24 December 2026. Built and tested against a stand-in for TradingView. Not committed. The first press in the real
window is still to come, on TradingView's own Paper Trading account, and the owner makes it.

**NQV5's own TradingView alert goes to the desk. A small Windows program hears of it at once and presses Buy or Sell in the
TradingView window, with the stop and the target set. TradingView's own account panel says what became of the order.** Nothing
goes through CrossTrade. NinjaTrader is only asked whether it sees the same trades. Copying them to other
accounts is the owner's copier in NinjaTrader.

## How to use it

1. Give the chart of the contract (NQ1! or MNQ1!) a TradingView window of its own. Other windows may cover it, but it
   must not be minimised. Sign in to the account there.
2. Double-click `Start account trader.cmd` in the project folder and leave its black window open.
3. On the desk's Active page choose the account, the strategy, the contract and how many, and save.
4. Press On. "Try one small trade" buys one contract and closes it again about 20 seconds later, to see every step work.
5. Press Off to stop. The strategy then trades on the desk's own paper from its next entry. "Close the trade and turn
   off" also closes what is open.

While the switch is on, in that TradingView window:
- do not type or click. A click on a line of the account panel changes the chart to the dated contract (NQH2027), and the
  program then no longer finds its chart. It says so, and takes no new trade until the chart is back on NQ1!.
- leave the panel at the bottom at a normal height. Dragged down to a few lines, TradingView stops drawing its tables.
- keep one chart in the window, with its Sell and Buy buttons showing (the chart's settings, Trading, "Buy/sell buttons").
  The program reads the price there when TradingView leaves it standing still in the window's title.

Before a real account: switch off every TradingView alert that sends orders to the same account, or each trade goes in
twice. Keep the one-minute candle alert on; the desk gets its candles from it.

## The alerts (since 24 December, afternoon)

"Signals from" on the Active page chooses between TradingView's alerts (the default) and the desk's own run.

- The alert goes to the desk's `/hooks/trades/` address with the owner's order message. `market_position` and
  `prev_market_position` say what to do: enter, close, or close and turn.
- The script `strategy_picks/NQ/NQV5 Smart Risk Alerts 5m.pine` is NQV5 with one addition: the last line of the message,
  `{{strategy.order.alert_message}}`, becomes the entry's name, stop and target. Its trades are those of NQV5 (compared over
  14 December 2025 to 24 December 2026).
- An alert without a stop gets the one the desk's own run knows for that order. Without that it gets the script's widest
  stop ($1,000 on one NQ, $100 on one MNQ, less two points), and the trade is closed at the script's own stop as soon as the
  desk's run shows it.
- The account in the message has to be the one on the page. With the paper account chosen, the name beside it is the one the
  alerts carry. The contract in the message has to be the same market. The smaller of the two numbers of contracts is traded.
- The same alert twice counts once. An entry more than 30 seconds old is let go. An exit that overtakes its entry ends it.
- When the desk's own run is out of the trade and no exit alert came, the trade is closed 30 seconds later. When the desk's
  run enters and no alert came, nothing is traded and the owner gets a mail.
- In the rehearsal the button was pressed 0.3 to 0.6 seconds after the alert reached the desk.

## From signal to order

The table is for the desk's own run. With alerts the same presses follow TradingView's message.

| NQV5 says | The program does |
|---|---|
| Enter now, at the 5-minute close | Sets the ticket and presses, up to 30 seconds after the close |
| Wait for a price | Sets the ticket ahead of time and presses when that price trades. Lets it go when the script cancels it |
| A buy and a sell price both wait | Sets the ticket for the nearer one and changes it when the price moves toward the other |
| The target or the stop moves | The first stop and target stay at the broker. The program closes the trade when the price reaches the moved one |
| Any exit of the script (first candle, middle of the band, 12:00, 12:55, 15:55, 08:25) | Closes the position |

An entry is let go when the price is more than a tenth of the way to its stop worse than the script's price, when the
price has almost reached its stop, or when the news of it came too late. The price is looked at once more just before the
press. A ticket that is busy is tried again for as long as the entry stands. The page says why a trade was not taken, and
one that was tried and missed is mailed.

## What keeps the account safe

1. One press for one entry. It is written to disk before the press, so a restart cannot press it again.
2. The ticket is read back whole before the press: side, contracts, market order, stop, target, account. Anything else
   on the screen sends nothing.
3. A trade whose stop is not seen working at the broker eight seconds after the fill is closed.
4. A trade never risks more than the script's own dollar stop, counted from the price it is likely to get.
5. It never touches a position it did not open, and takes no new trade while there is one. After a restart it knows its
   own trade by the account's orders and by what it cost.
6. After a refusal, an order without an answer, or a stop that is not where it should be, it takes no new trade until the
   owner presses Try again on the page. An open trade is still followed to its exit.
7. The price in the window has to agree with the desk's candles, and must have moved in the last 30 seconds. On 24
   December the price in the window's title stood still for hours while the chart went on, on every tab at once. The
   program then takes it from the bid and the ask on the chart's own Sell and Buy buttons. With a real broker those are
   the broker's own prices, so they count only after they have agreed with a title that moved.
   An order goes out only when the title has just moved or those buttons say about the same price, and never on a price
   looked at more than 0.3 seconds before the press. A passed stop or target closes a trade under the same rule, so an
   old price after a look at another tab closes nothing.
8. A close that TradingView refuses is told at once and pressed again, five times. An order that went out twice is
   noticed and closed. So is a close that the broker still carries out after the stop has filled, up to ten seconds after
   the press: it would leave a trade the other way without a stop. TradingView's question about closing another contract
   is never answered.
9. An open trade is watched and ended in time also while the desk is away, and after the program or the PC was started
   again.
10. When the switch is on and nothing can be traded for two minutes (the program is closed, the window is minimised,
    TradingView is signed out, no candles arrive), or an open trade cannot be followed that long, the owner gets one mail,
    and one when it is over. It then goes on by itself: before each trade the account has to be seen flat.
11. Only this PC can turn the switch on or change the script of the strategy that trades the account. Through the public
    address the page shows both and changes neither. A script changed after Save has to be saved again before On.

Off leaves an open trade to the owner: the program then only looks up at what price it ended, and whether its stop and
its target are gone. It does not close it at the end of the day.

NinjaTrader never stops a trade. When it shows something else than TradingView for 30 seconds, the owner gets one mail.

## The parts

| File | What it does |
|---|---|
| `desktop/trader.py` | Decides, presses, follows the trade, and keeps a journal in `~/.futuresfund/account_trader.sqlite` |
| `desktop/tv_window.py` | The TradingView window: price, order ticket, presses |
| `desktop/tv_account.py` | The account panel at the bottom of that window: positions, orders, their stops |
| `desktop/uia.py` | Reads and presses Windows controls. Needs the package `comtypes` in `.venv-speech` (installed) |
| `desktop/nt_log.py` | Reads NinjaTrader's log, only to compare |
| `futuresfund/account_trader.py` | The desk side: settings, the switch, the plan, the events |
| `futuresfund/live_trading.py` | Runs the strategy on each candle and hands over its plan |
| `futuresfund/exchange_days.py` | The exchange's holidays and short days, checked against five years of candles |
| `futuresfund/server.py`, `session.py`, `chart_feed.py` | A traded chart's candle goes to the strategy before the other contracts' candles are stored |

What was on the screen at each fill, exit and problem is written to `~/.futuresfund/account_trader_screens.txt`, and every
press and event to `account_trader_program.log` and `account_trader_log.jsonl` beside it.

Tests: `tests/test_desktop_trader.py`, `tests/test_tv_window.py` (a page that behaves like TradingView, in hidden
Chrome windows), `tests/test_nt_log.py`, `tests/test_account_trader.py`, `tests/test_live_candles.py`,
`tests/test_exchange_days.py`, `tests/test_alert_answer.py`.

## What is known and what is not

NQV5 was replayed over the 60 days to 24 December through the real program, second by second, with a broker made up for it.
- With every candle ten seconds late it took all 53 of the script's trades and no other: +$30,087 against the script's
  +$29,497, one NQ. The difference is no gain: inside a minute the replay draws the price as a straight line.
- With the delays the desk had in the night to 24 December it took 49 of 53: +$25,041. The four it missed were openings
  at 9:35 whose candle came late, when the price was already far away or the trade was over.

Most of that delay was the desk's own. It stored the candles of all thirteen contracts one after the other, about 4 seconds
each, and NQ's was there 5 to 50 seconds after its minute. Since 24 December, 9:17 the candle of the traded chart goes to the
strategy first, and storing one takes about a second. In a copy of the desk under the same load the strategy's orders were
ready 4 seconds after TradingView's alert at a new five-minute bar, and 1.5 seconds after it in between. The alert itself
comes 0 to 5 seconds after the minute.

The opening of 24 December was watched in the real window with the switch Off. The order was ready 10 seconds after the
9:35 candle closed, and 17 seconds later the program would have bought at 28,263.75. The script's own price was 28,265.50.

Not seen yet, because nothing has been pressed in the real window:
- a filled order, a position and an order history in the owner's own TradingView window. What they look like is taken
  from TradingView's own program code.
- how long a press takes to become a fill, and how soon the stop shows.
- whether closing by the button also takes away the stop and the target. The program looks for that and says so if not.
- anything on a Tradovate account in TradingView, and the comparison with NinjaTrader on a real trade.
- whether the copier copies the stop and the target to the other accounts.
- a locked PC.

## Order of checking

1. TradingView's Paper Trading account: the small trial first, then NQV5's own trades for a few days.
2. One MNQ on the prop account, with NinjaTrader connected. Look at what the copier does with the stop and the target.
3. Full size and the copied accounts.

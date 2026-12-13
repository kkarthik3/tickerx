---
id: technical-indicators
title: Moving averages, trend and scanners
track: stocks
order: 4
pages: /markets/chart, /research/scanner
related: candlestick-charts, rsi-overbought-oversold, smart-money-structure
summary: Moving averages, VWAP and ATR, the multi-timeframe read, and how the Scanner scores stocks.
---
**Technical indicators** are calculations on price and volume. They summarise what has happened; none of them knows what happens next.

## Common ones
- **Simple moving average (SMA)**: the average close over N bars. The **200-day** average is a widely watched long-term trend line; the **50-day**, a medium one.
- **Exponential moving average (EMA)**: like an SMA but weights recent bars more, so it reacts faster. EMA 20 and EMA 50 are common.
- **VWAP**: the average price of the day, weighted by volume. Intraday traders treat price above VWAP as buyers in control for the day.
- **ATR (average true range)**: the typical size of a bar's range. Used to set stops that fit the stock's normal swing.
- **RSI**: covered in its own lesson.

Price above a rising 200-day average is the simplest definition of an uptrend.

## Multi-timeframe read
The Chart page scores four timeframes (15 minutes, 1 hour, 1 day, 1 week) from −1 to +1. Each score is half **structure** (higher highs and lows, or lower), 30% **EMA 20 against EMA 50**, and 20% **RSI**. They combine with more weight on daily and weekly. When one timeframe is clearly bullish and another clearly bearish, the read is flagged **conflicted**: common, and worth knowing before you act.

## The Scanner
The Scanner checks a list of stocks against weighted conditions (order blocks and liquidity sweeps are explained in [Market structure and smart money](lesson:smart-money-structure)):

| Condition | Rule | Weight |
|---|---|---|
| Unusual volume | Last bar's volume at least 2× its 20-bar average | 2 |
| Breakout | Close above the previous 20-bar high | 2 |
| Breakdown | Close below the previous 20-bar low | 2 |
| All timeframes agree | All four with a clear score in one direction | 2 |
| Near a fresh order block | Within one ATR | 1.5 |
| Liquidity sweep | In the last 3 bars | 1.5 |
| News reaction | | 1.5 |
| Relative strength | 20-bar return 5 points above the benchmark | 1 |
| Relative weakness | 20-bar return 5 points below the benchmark | 1 |

**Score** = 100 × weight matched ÷ weight of the conditions that could be checked. Conditions without data are listed and left out, so a stock checked on only two conditions can score high on little evidence. Opposite pairs (breakout and breakdown, strength and weakness) can never both match, so even a perfect stock scores well under 100. Look at what matched, not just the number.

> Running scans needs the trader role. Scores count matched conditions; they are not forecasts.

## Check yourself
? What does VWAP weight each price by?
- Time
+ The volume traded at it
- The day's high
> VWAP is the volume-weighted average price.
? Two stocks both score 80 on the Scanner. Why might they differ in strength?
+ One may have had far fewer conditions checked
- The score includes the price
- Scores are random
> The score only counts conditions that could be evaluated.

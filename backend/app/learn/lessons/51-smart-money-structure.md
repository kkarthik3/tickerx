---
id: smart-money-structure
title: Market structure and smart money
track: tools
order: 2
pages: /trading/smart-money, /markets/chart, /strategies/backtests
related: order-flow, technical-indicators, spikes-relative-volume
summary: Swing highs and lows, breaks of structure, order blocks and fair value gaps, and what "displacement" measures.
---
"Smart money" is a name for large, informed traders such as institutions. Their size leaves footprints in price. A family of ideas tries to read those footprints. The terms are popular; the edge is debated.

## Structure
A rising market makes **higher highs and higher lows**; a falling one, lower highs and lower lows.

- **Break of structure (BOS)**: the price breaks the last swing high in an uptrend (or low in a downtrend). The trend continues.
- **Change of character (CHoCH)**: the price breaks the other way, the first sign the trend may be turning.

## Zones
- **Order block (OB)**: the last opposite-coloured candle before a strong move, read as an area where large orders were placed. Prices often come back to test it.
- **Fair value gap (FVG)**: a three-candle pattern where the middle candle moved so fast that the first and third candles' wicks do not overlap. The gap is often partly filled later.
- **Liquidity sweep**: a quick push beyond an obvious high or low (where stop orders sit), then a reversal.

On the Chart page the **SMC** layer draws these only once they are **confirmed**, so they do not repaint. Many indicators look perfect on old data because they quietly redraw.

## The Smart Money page
During market hours it shows the indices' structure, and **Bulls** and **Bears** tables of the strongest stocks.

**Displacement** = move since the open (%) ÷ the stock's average daily range (%). The range is (high − low) ÷ close, averaged over 20 days. A displacement of 2 means the stock has already moved twice its normal day. A big move on a stock that usually barely moves stands out more than the same move on a volatile one.

Each row shows the day's path, the structure read and the rupee value traded. The data is Yahoo's 1-minute prices and NSE, or a live broker feed when connected. While the market is open, the index tiles warn when their data is more than 2 minutes old. **Replay** rebuilds a past session from 5-minute bars.

## Healthy scepticism
- The same chart can be labelled in different ways; definitions vary between traders.
- Back-test a zone rule before trusting it: the Backtests page tests order-block retests against random entries.

## Check yourself
? In an uptrend the price breaks below the last higher low. What is that called?
- Break of structure
+ Change of character
- Fair value gap
> A break against the trend is a change of character.
? A stock is up 3% today; its average daily range is 1.5%. What is its displacement?
+ 2
- 4.5
- 0.5
> 3 ÷ 1.5 = 2: twice its normal day.

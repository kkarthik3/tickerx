---
id: order-flow
title: Order flow: VWAP, CVD and the order book
track: tools
order: 3
pages: /trading/order-flow, /strategies/edge
related: smart-money-structure, honest-backtests, spikes-relative-volume
summary: Who is buying more aggressively, read from trades and the order book, and how Order Flow scores it.
---
Every trade has a buyer and a seller. **Order flow** asks which side was more **aggressive**: the buyer paying the asking price, or the seller hitting the bid.

## The measures
- **Buy %**: the share of volume traded at the ask (aggressive buying).
- **CVD (cumulative volume delta)**: buy volume minus sell volume, added up through the day. Rising CVD means buyers have been the aggressors.
- **VWAP**: the volume-weighted average price. Price above it means the average buyer today is in profit.
- **POC (point of control)**: the price where most volume traded today.
- **Book imbalance**: bids against offers waiting in the order book.

## The five checks
Order Flow tests each stock:

1. Price above VWAP
2. Price above POC
3. Buy % above 50
4. CVD above zero
5. Book imbalance above zero (net rupee flow above zero when there is no order-book data)

Each has a small neutral band so tiny differences do not count. The **Flow** column = bullish checks minus bearish checks. **Strength** (0–100) adds how many checks agree, the buying edge, the rupee flow (CVD × price), order-book depth and distance from VWAP, each compared with the rest of the stocks.

## The edge report
An alert is only useful if alerts like it worked before. The **Edge Report** follows every live alert to the close: the share that moved the right way, the average return after 15 and 60 minutes and at the close, the best and worst move along the way, and whether the target or the stop traded first. Groups with fewer than 20 alerts are dimmed as too few to judge.

## Limits
- The order book can change in a moment; large players hide size.
- Classifying trades as buys or sells is an estimate.
- Strong flow can reverse without warning, especially near the close.

> The data comes from the Tredye feed with broker quotes. Alerts are for manual review; the platform never places orders.

## Check yourself
? CVD has been rising all morning. What does that say?
+ Aggressive buying has outweighed aggressive selling
- The price must rise
- There are more buyers than sellers
> Every trade has both; CVD measures which side initiated more volume.
? Why does the Edge Report dim groups with fewer than 20 alerts?
- They lost money
+ Too few results to judge whether the alerts work
- The data is missing
> Small samples can look good or bad by chance.

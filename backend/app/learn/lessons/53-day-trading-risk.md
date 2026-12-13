---
id: day-trading-risk
title: Day trading: rules before trades
track: tools
order: 4
pages: /trading/day-trade
related: position-sizing, honest-backtests, paper-trading
summary: Daily loss limits, the opening-range breakout, costs, and how the Day Trade Desk sizes a trade.
---
**Day trading** means opening and closing positions within the same session. It is the hardest way to make money in markets: costs are high, moves are noisy and decisions are fast. The Day Trade Desk is built around **rules you set before the market opens**.

## Default limits
| Rule | Default |
|---|---|
| Budget | ₹5,00,000 |
| Cash kept aside | 10% |
| Largest position (delivery trades) | 15% of budget |
| Largest order | ₹1,00,000 |
| Most you can lose on one trade | ₹1,000 |
| Most you can lose in a day | ₹3,000 |
| Trades a day | 3 |
| Minimum reward : risk | 1.5 |
| New entries | 09:30 to 14:45 |
| All closed by | 15:10 |

Change them to fit you. The **daily loss limit** matters most: it stops a bad morning becoming a disaster.

## The opening-range breakout
The **opening range** is the high and low of the first 5, 15, 30 or 60 minutes. A breakout is the first 5-minute bar that **closes** above the range high. The desk offers stops at a % below entry, a price you choose, the range low, or the middle of the range.

## How a trade is sized
Quantity is the smallest of:

- max loss per trade ÷ risk per share;
- the largest order;
- cash after the buffer;
- the position cap (delivery trades only).

Then it trims shares until the loss at the stop, **including charges**, fits your limit. The daily loss check adds up the planned loss at the stop of every trade logged today. Every rule is checked and shown. A trade whose reward is under 1.5× its risk is flagged.

## Costs
Brokerage, STT, exchange and SEBI fees, stamp duty and GST are charged on every trade. The desk estimates them (close to a typical discount broker's rates). On a small target they can take a large bite.

## The ticket
The order ticket is **text to copy** into your broker. The platform does not place orders.

> Practise the same plan on paper first. If it does not work there, after costs, it will not work with money.

## Check yourself
? Max loss per trade is ₹1,000; entry 500, stop 495. Before charges, how many shares does the risk rule allow?
- 2,000
+ 200
- 1,000
> ₹1,000 ÷ ₹5 risk a share = 200. The desk then trims a few shares so that charges fit inside the ₹1,000 too, and the order and cash limits also apply.
? You hit your daily loss limit at 11:00. What do the rules say?
+ Stop trading for the day
- Double the next trade to recover
- Switch to options
> The daily limit exists to stop losses compounding.

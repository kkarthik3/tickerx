---
id: option-strategies
title: Strategies and payoff charts
track: derivatives
order: 7
pages: /trading/options-tools, /trading/options
related: option-greeks, straddle-expected-move, position-sizing
summary: Spreads, condors and straddles: reading a payoff chart, max profit and loss, breakevens and chance of profit.
---
A **strategy** combines option legs (and sometimes the shares) so the payoff fits a view: up, down, sideways or a big move.

## Reading a payoff chart
The strategy builder draws two lines:

- **At expiry** (solid): profit or loss for every closing price on expiry day, shaded green above zero and red below.
- **Today** (dashed): the value if you closed the position now, with each leg's IV unchanged.

**Breakevens** are where the expiry line crosses zero.

## Defined and undefined risk
| Strategy | View | Max loss |
|---|---|---|
| Bull call spread (buy call, sell higher call) | Moderately up | The premium paid |
| Bear put spread | Moderately down | The premium paid |
| Iron condor (sell a put and a call, buy further ones as protection) | Sideways | Width of a wing minus the credit |
| Short straddle or strangle | Sideways | **Unlimited** |
| Long straddle or strangle | Big move | The premium paid |

Spreads cap both the profit and the loss. Selling options without a protective leg leaves the loss open. The builder says "Unlimited", or "Max loss (if the price fell to 0)" when the worst case is the underlying going to zero, as with a naked put or shares.

## Chance of profit
The **chance of profit** is the probability, under the option market's own expected move, that the strategy ends above zero at expiry. A high chance often comes with a small profit and a large possible loss, as in an iron condor. Weigh it against the reward/risk ratio, never alone.

## What the numbers leave out
Brokerage, taxes, slippage and **margin** (which the platform cannot estimate without the exchange's margin files) all change the real outcome. Most strategies also need watching before expiry.

> On the platform: each **Options Radar** strategy card has **Open in builder**, where you can change strikes and lots and watch the numbers update. Nothing is ever placed.

## Check yourself
? Which strategy has an unlimited maximum loss?
- Bull call spread
- Iron condor
+ Short strangle
> Selling a call without a protective call above leaves the upside loss open.
? An iron condor shows a 70% chance of profit. What else should you check?
+ The maximum loss compared with the maximum profit
- Nothing, 70% is good enough
- The stock's dividend
> High-probability trades often risk much more than they can make.

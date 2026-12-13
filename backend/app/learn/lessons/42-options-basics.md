---
id: options-basics
title: Calls, puts and strikes
track: derivatives
order: 3
pages: /trading/options, /trading/options-tools
related: futures-basics, implied-volatility, option-greeks
summary: The right to buy or sell at a strike, what you pay for it, and what in, at and out of the money mean.
---
An **option** gives its buyer a right, not an obligation:

- A **call** is the right to buy the underlying at the **strike** price.
- A **put** is the right to sell it at the strike.

Indian options are **European**: the right is used only at expiry, though you can sell the option itself at any time before. In-the-money **stock** options are settled by delivery of the shares.

The buyer pays a **premium**. The **seller** (writer) receives it and takes on the obligation. A buyer can lose at most the premium; a seller's loss can be far larger.

## In, at and out of the money
With NIFTY at 25,900:

- The **25,900** call and put are **at the money (ATM)**.
- A **25,700 call** is **in the money**: it already has 200 points of value. A 26,100 call is **out of the money**: it is worth something only if NIFTY rises past 26,100 by expiry.
- For puts it is the other way round.

## What a premium is made of
Premium = **intrinsic value** (what it is worth if exercised now, never below zero) + **time value** (the chance it becomes worth more before expiry). Time value melts as expiry nears, fastest in the last days. That is why sellers like time and buyers fight it.

## Expiry and lots
NIFTY options have weekly and monthly expiries; other index options and all stock options on NSE are monthly. Options trade in the same lots as futures, so a premium of 112 on a lot of, say, 65 costs ₹7,280. The platform reads current lot sizes from NSE.

> On the platform: **Options Radar** reads NSE's live option chain and suggests strategies for the market view. **Options Tools** shows a straddle through the day, the IV smile, OI by strike, and a strategy builder.

## Check yourself
? NIFTY is at 25,900. Which option is in the money?
- 26,100 call
+ 25,700 call
- 25,700 put
> A call is in the money when the strike is below the price: 25,700 is 200 points in.
? What is the most an option buyer can lose?
+ The premium paid
- Unlimited
- The strike price
> A buyer's loss is capped at the premium: an option that ends out of the money simply expires worthless.

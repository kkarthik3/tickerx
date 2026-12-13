---
id: straddle-expected-move
title: The straddle and the expected move
track: derivatives
order: 5
pages: /trading/options-tools, /trading/options
related: implied-volatility, option-strategies
summary: The price of the at-the-money call plus put is the market's estimate of the move to expiry.
---
A **straddle** is the call and the put of the same strike and expiry, bought (or sold) together. At the money, it is the cleanest single number for "how much movement is priced in".

## The expected move
If NIFTY is at 25,900 and the 25,900 straddle costs 280 points, a buyer needs NIFTY to finish more than 280 points away from 25,900, either way, to profit at expiry. So the market is roughly pricing a move of **±280 points, about ±1.1%**, by expiry. That is a typical size, not a safe range: prices finish outside it often, roughly four times in ten.

Options Radar calls this the **expected move** and uses it for its chance-of-profit estimates. The strategy builder uses the same figure, so the two agree.

## Watching it through the day
**Options Tools → Straddle** plots the straddle minute by minute from NSE's contract prices, with the IV solved from it:

- **Falling straddle, steady market**: time value melting, and calm. Good for sellers, bad for buyers.
- **Rising straddle**: a big move, or rising fear (IV up), or both.
- **Falling IV with a falling straddle**: the market is relaxing, often after an event has passed.

Below it, the same straddle at each session's close shows how much value bled out day by day as expiry came closer.

## Two sides of the trade
- **Long straddle**: pay both premiums, profit from a large move in either direction. Loses if the market sits still.
- **Short straddle**: collect both premiums, profit if the market stays near the strike. The loss is open-ended if it moves a lot. This is a high-risk trade, not income.

> Expiry-week straddles fall fast in the last days, so a falling line near expiry is mostly the clock, not a signal.

## Check yourself
? The ATM straddle on a 20,000 index costs 400. Roughly what move is priced in to expiry?
- ±4%
+ ±2%
- ±0.4%
> 400 ÷ 20,000 = 2%, either way.
? A short straddle loses money when…
- the market stays still
+ the market moves far from the strike
- IV falls
> The seller keeps the premiums only if the price stays near the strike; big moves cause the loss.

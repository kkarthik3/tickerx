---
id: option-greeks
title: The Greeks: delta, gamma, theta, vega
track: derivatives
order: 6
pages: /trading/options-tools, /trading/options
related: options-basics, option-strategies
summary: Four numbers that say how an option's price reacts to the market, time and volatility.
---
The **Greeks** measure how an option's premium changes when one thing changes and everything else stays put. The platform works them out with the Black-Scholes model at a 7% interest rate.

| Greek | Measures | Example |
|---|---|---|
| **Delta** | Premium change for a 1-point move in the underlying | A call with delta 0.5 gains about 0.5 when NIFTY rises 1 point |
| **Gamma** | How fast delta itself changes | High near the money and near expiry |
| **Theta** | Premium lost per day to time | −12 means about ₹12 a unit a day |
| **Vega** | Premium change for a 1-point change in IV | Vega 8: IV up 1 point adds about 8 |

## Reading them
- **Delta** runs from 0 to 1 for calls and 0 to −1 for puts. At the money it is about ±0.5. It is also a rough sense of how likely the option is to finish in the money.
- **Theta** is negative for buyers and positive for sellers: time works for the seller.
- **Vega** is positive for buyers: rising IV helps them even if the price does not move.
- **Gamma** is the risk for sellers: near expiry, a small move can swing delta, and the position, quickly.

## For a whole strategy
Add the Greeks of each leg, times the quantity, and you get the position's Greeks. The strategy builder shows them for the whole position: delta in shares, theta in ₹ a day, vega in ₹ per IV point. A short straddle has positive theta (earns with time), negative vega (hurt by rising IV) and negative gamma (hurt by big moves).

> The Greeks are snapshots. They change as the price, time and IV move, so they are a guide to sensitivity, not a forecast.

## Check yourself
? You sold an option. Is your theta positive or negative?
+ Positive: time decay works for you
- Negative
- Zero
> Sellers collect time value as it melts.
? Which Greek tells you what happens if IV rises 1 point?
- Delta
- Theta
+ Vega
> Vega is the sensitivity to implied volatility.

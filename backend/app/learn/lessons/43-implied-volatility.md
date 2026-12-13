---
id: implied-volatility
title: Implied volatility, smile and term structure
track: derivatives
order: 4
pages: /trading/options-tools, /research/screeners, /markets/pulse
related: options-basics, straddle-expected-move
summary: IV is the move the option market is pricing in; how to read it across strikes, expiries and time.
---
**Implied volatility (IV)** is the yearly price swing that today's option premiums imply. It comes from a pricing model (Black-Scholes): plug in the premium, solve for volatility. Higher IV means more expensive options and a bigger move expected.

## IV against realised volatility
**Realised (historical) volatility** is how much the price actually moved, for example over the last 20 sessions. If IV is well above it, options are pricing in more movement than has been happening: often before results or events. **Screeners → Implied volatility** shows IV ÷ realised for every F&O stock.

## IV percentile
Is 25% IV high? Depends on the stock. **IV percentile** = the share of past days with lower IV. The platform records each scan's IV and shows the percentile once it has 20 days.

## The smile
Plotting IV by strike rarely gives a flat line. In Indian indices, out-of-the-money **puts** usually carry higher IV than calls: protection against a fall is in demand. That tilt is the **skew**; the curve is the **smile**. Options Tools draws it from NSE's chain, using the out-of-the-money side, where prices are most traded.

## Term structure
ATM IV for each expiry, near to far. Normally it rises gently with time. When the nearest expiry is well above later ones, an event (results, a policy decision, an election) is usually priced in.

## India VIX
**India VIX** is NSE's index of expected NIFTY volatility over the next 30 days, built from NIFTY options. Rising VIX means option buyers are paying more for protection. Pulse uses its change as one part of the market mood.

## Check yourself
? IV is 40% and the last 20 days' realised volatility is 20%. What does that suggest?
+ Options are pricing in more movement than has been happening
- The stock is about to fall
- Options are cheap
> IV twice realised means premiums are rich relative to recent moves; it says nothing about direction.
? The nearest expiry's ATM IV is far above the next ones. A common reason?
- Low trading volume
+ An event before that expiry is priced in
- The strike is wrong
> A near-term bump in the term structure usually marks an expected event.

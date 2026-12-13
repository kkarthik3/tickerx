---
id: futures-basics
title: Futures: lots, expiry and basis
track: derivatives
order: 1
pages: /research/screeners, /trading/oi-flow
related: open-interest, options-basics
summary: What a futures contract is, why it trades above or below the stock, and what "basis" tells you.
---
A **futures contract** is an agreement to buy or sell an index or a stock at a fixed price on a future date, the **expiry**. On NSE, stock and index futures expire on the last Tuesday of the month (a day earlier if that is a holiday), and three months trade at a time: near, next and far.

## Lots and leverage
Futures trade in **lots** set by the exchange, not single shares. The platform reads the official lot size from NSE's daily F&O file. You put up only a **margin**, a fraction of the contract's value, so a small move in the price is a large move in your money, both ways.

## Basis: future against the stock
The future rarely equals the stock price.

- **Premium**: future above the stock. Normal, because holding the future instead of the shares saves money until expiry (roughly an interest rate).
- **Discount**: future below the stock. Often around dividends, or when many traders are shorting the stock through futures.

**Basis** = future − underlying. To compare contracts with different days left, the platform **annualises** it: basis % × 365 ÷ days to expiry. An index future at an annualised 5–7% is close to a normal interest rate; a stock at +25% or −12% stands out.

> On the platform: **Screeners → Futures basis** lists every stock and index future from NSE's end-of-day file, biggest premium and discount first. During market hours the most active contracts switch to live prices and are marked "live".

## Expiry and rollover
On expiry day the future settles at a final price the exchange sets from the underlying's trading near the close, and the basis shrinks to zero. **Stock** futures and options are **physically settled**: a stock future still open at expiry becomes a delivery of the actual shares, and you must pay for them or hand them over. Index contracts settle in cash. Traders who want to stay in a position **roll over**: close this month's contract and open next month's.

## Check yourself
? A stock trades at 1,000 and its future, with 30 days left, at 1,006. What is the basis, annualised?
- 0.6%
+ About 7.3%
- 6%
> Basis is 6, or 0.6%. Annualised: 0.6% × 365 ÷ 30 ≈ 7.3%.
? What happens to the basis as expiry approaches?
- It grows
+ It shrinks towards zero
- It stays the same
> At expiry the future settles at the underlying's price, so the gap closes.

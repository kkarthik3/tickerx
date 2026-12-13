---
id: open-interest
title: Open interest and the four buildups
track: derivatives
order: 2
pages: /trading/oi-flow, /trading/spikes, /trading/options-tools
related: futures-basics, options-basics
summary: Open interest counts open positions; read together with price, it tells who is adding or leaving.
---
**Open interest (OI)** is the number of futures or options contracts that are still open: someone bought, someone sold, and neither has closed yet. Volume counts trades during the day; OI counts positions that are still standing.

## Why OI matters
Price alone says where the market went. OI says whether **new money** came in behind the move or old positions were being closed. Each trade has a buyer and a seller, so OI rising does not mean "more buyers". It means more positions.

## The four buildups
Read price change and OI change together:

| Price | OI | Name | What it suggests |
|---|---|---|---|
| Up | Up | **Long buildup** | New buyers are paying up |
| Down | Up | **Short buildup** | New sellers are pushing down |
| Up | Down | **Short covering** | Sellers are buying back to exit |
| Down | Down | **Long unwinding** | Buyers are selling to exit |

The platform calls long buildup and short covering **bullish**, and short buildup and long unwinding **bearish**. An OI change smaller than 2% of OI (or 100 contracts, whichever is larger) counts as no buildup: too small to read.

> On the platform: **OI Flow** classifies every F&O stock this way from NSE's live OI, which adds futures and options together, and maps them by price and OI change. The classic reading uses **futures** OI alone: rising option OI while the price rises can just as well be call writing, which is bearish. So treat these labels as a rough guide. **Spike Radar** flags OI jumps of 3% in 15 minutes or 10% in a day. **Options Tools → Multi-strike OI** shows OI strike by strike.

## Options OI by strike
In options, a strike with a lot of call OI above the price is often watched as a ceiling (call sellers defend it), and heavy put OI below as a floor. These are tendencies, not walls: they move as positions change.

## Check yourself
? A stock rises 2% and its OI rises 8%. Which buildup is it?
+ Long buildup
- Short covering
- Short buildup
> Price up and OI up: new long positions.
? Price falls while OI falls. What is happening?
- New sellers are entering
+ Holders are closing long positions
- Nothing: OI and price are unrelated
> Falling price with falling OI is long unwinding: existing buyers leaving.

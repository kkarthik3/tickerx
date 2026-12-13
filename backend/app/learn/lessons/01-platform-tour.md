---
id: platform-tour
title: A tour of the platform
track: start
order: 1
pages: /, /portfolio/watchlists
related: stock-market-basics, data-sources-and-jobs, tips-scams-sebi
summary: What each section is for, where the data comes from, and what the platform will never do.
---
This platform brings market data, research, trading tools and back-tests into one place. It is for **learning and analysis**: it never places orders, and nothing in it is investment advice.

## The sections
| Section | What it is for |
|---|---|
| **Markets** | The day at a glance: mood, indices, sectors, breadth, big players, IPOs, news and charts |
| **Research** | One stock in depth, ideas by company size, scanners, screeners, the Time Machine and mutual funds |
| **Trading** | Intraday and F&O tools: smart money, order flow, OI flow, spikes, options and the day-trade desk |
| **Strategies** | Back-tested strategy libraries, saved runs and the edge report |
| **Portfolio** | Your holdings, paper trades, watchlists and alerts |
| **Settings** | Your profile, background jobs and the scheduler; for admins, users, data sources, credentials and the audit log |

Most pages have a **📘 Learn** link under the title, to the lesson that explains them.

## Where the data comes from
Every price shows its **mode**:

- **live**: a real-time broker feed (Upstox, Angel One or Zerodha), when an admin has connected one;
- **delayed**: Yahoo Finance, free but unofficial and a few minutes behind;
- **demo**: made-up numbers for trying the platform.

During market hours a quote older than about a minute (plus the source's normal delay) is marked **stale**. If the source is down, charts fall back to saved candles, marked **cache**. NSE provides indices, F&O, deals, IPOs and filings; Screener.in provides fundamentals; AMFI provides mutual fund NAVs.

## Start with a watchlist
**Watchlists** keep the stocks you follow, with live prices and a note per symbol. Several pages, such as News and Market Today, put your watchlist stocks first.

## What it will not do
- Place, change or cancel orders. Order tickets are text to copy into your broker.
- Tell you what to buy or sell. Scores and signals describe data and rules; they are not forecasts.

> The footer of every page repeats this: education and tooling, not investment advice.

## Check yourself
? A price shows the mode "delayed". Where is it most likely from?
+ Yahoo Finance
- A live broker feed
- Made-up demo data
> Yahoo is free but unofficial and runs a few minutes behind.
? Can the platform place an order with your broker?
- Yes, from the Day Trade Desk
+ No: tickets are text to copy into your broker
- Only for paper trades
> The platform never places, changes or cancels orders.

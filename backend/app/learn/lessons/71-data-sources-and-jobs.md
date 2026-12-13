---
id: data-sources-and-jobs
title: Data sources, jobs and the scheduler
track: platform
order: 2
pages: /settings/data-sources, /settings/jobs, /settings/scheduler, /markets/universe
related: platform-tour, accounts-roles-security
summary: Live, delayed and demo data, why some pages run as background jobs, and what the scheduler does.
---
Market data is the platform's raw material, so it helps to know where it comes from and when it updates.

## Data sources
An admin chooses one **active provider** for prices and candles:

| Provider | Mode |
|---|---|
| Upstox, Angel One SmartAPI, Zerodha Kite Connect | **live**: real-time prices (Kite Connect is polled rather than streamed), needs your broker API keys |
| Zerodha Kite (MCP) | **live**, read-only |
| Yahoo Finance | **delayed**: free and unofficial, no key |
| Demo | **demo**: made-up data for trying things |

Some data always comes from its owner, whatever the provider: NSE for indices, F&O, deals, IPOs and filings; Screener.in for fundamentals; AMFI for funds. Each page names its sources.

Admins can test a connection, and refresh the holiday calendar and the stock list.

## The stock list
**All Stocks** lists every NSE and BSE share and ETF, built daily from NSE's lists and Zerodha's public instrument files (which supply the BSE side). NSE and BSE entries are matched by symbol and then by company name, so the counts are close but not exact.

## Background jobs
Some work takes longer than a page should wait: analysing a stock, ranking 100 ideas, a back-test, a scan. These run as **jobs** with a progress bar. You can leave the page and come back.

The **Background Jobs** page shows the 15 most recent: state, progress, start time and any error. Asking for the same thing twice joins the job already running instead of starting another.

## The scheduler
The **scheduler** runs regular tasks, such as:

- sector prices every 15 seconds while the market is open;
- Smart Money prices every few seconds;
- alert price checks every 30 seconds;
- the holiday calendar and stock list once a day.

Many tasks run only while the market is open, or only while someone has used the page recently, to avoid needless requests to NSE and other sites. Everyone can see the scheduler; only admins can pause, re-time or run tasks.

## Check yourself
? You open the Ideas page twice for the same list while it is still running. What happens?
+ The second request joins the job already running
- Two jobs run
- The first job is cancelled
> Duplicate requests join the running job.
? With Yahoo as the active provider, what mode do prices show?
- live
+ delayed
- demo
> Yahoo is unofficial and a few minutes behind.

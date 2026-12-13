---
id: honest-backtests
title: Back-tests you can trust
track: tools
order: 5
pages: /strategies/library, /strategies/backtests, /strategies/edge
related: day-trading-risk, order-flow, paper-trading
summary: Costs, out-of-sample tests, random controls and sample size: how to tell a real edge from a lucky curve.
---
A **back-test** runs a trading rule over past data to see how it would have done. It is easy to make one look brilliant and hard to make one honest.

## The measures
| Measure | Meaning |
|---|---|
| **Win %** | Share of trades that made money |
| **Average R** | Average result in units of the risk taken |
| **Profit factor (PF)** | Gross profit ÷ gross loss; above 1 makes money |
| **Max drawdown** | The worst fall from a peak |
| **CAGR / Sharpe** | Yearly growth; return per unit of volatility |

A 40% win rate can be profitable if winners are much larger than losers. A 90% win rate can lose money if one loss wipes out many wins.

## Traps
- **Costs ignored.** Brokerage, taxes and slippage turn many intraday systems negative. The Library shows gross R, cost R and net R, and leaves out setups whose costs exceed 0.2R.
- **Overfitting.** Try enough settings and one will fit the past by chance. Test on data the rule never saw: the **out-of-sample** period. The swing lab drops strategies that failed to beat buy-and-hold out of sample.
- **No baseline.** Would random entries have done as well? The order-block back-test compares against **random-entry control trades**.
- **Too few trades.** Twenty trades prove little. The Edge Report dims groups under 20 alerts.
- **Look-ahead.** Using information not available at the time, such as an indicator that repaints.
- **One market phase.** A rule tested only in a bull market. Look at results by year, and the "halves" split before and after a date.

## The libraries
- **Intraday lab**: 39 strategies with trend filters and exits on 5-minute and 1-hour bars, after costs.
- **Swing lab**: 23 daily strategies with a model portfolio against Nifty.
- **PyneCore**: hundreds of community TradingView strategies, each with its author's licence, run on your chosen data.

History is limited: 60 days of 5-minute bars and 2 years of hourly ones from Yahoo, five years of daily.

> A good back-test is permission to paper-trade a rule, not to bet on it.

## Check yourself
? A rule wins 85% of the time but has a profit factor of 0.8. Does it make money?
- Yes, it wins most trades
+ No: losses are bigger in total than profits
- It depends on the day
> PF below 1 means gross losses exceed gross profits.
? Why test a strategy on an out-of-sample period?
+ To check it was not just fitted to the data it was built on
- To get more trades
- Because recent data is better
> Results on unseen data are the honest test of an edge.

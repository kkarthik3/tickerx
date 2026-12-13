---
id: rsi-overbought-oversold
title: RSI: overbought and oversold
track: stocks
order: 3
pages: /research/screeners
related: technical-indicators, implied-volatility, futures-basics
summary: What the Relative Strength Index measures, why 70 and 30, and why "overbought" is not "about to fall".
---
The **Relative Strength Index (RSI)** compares the size of recent up days with recent down days, on a scale from 0 to 100. The usual setting looks back **14 periods**, here 14 daily closes.

## How it is worked out
1. For each day, the gain (if the close rose) or loss (if it fell).
2. Average gain and average loss, smoothed so that each new day counts for 1/14 (**Wilder's smoothing**, as J. Welles Wilder defined RSI).
3. RS = average gain ÷ average loss, and **RSI = 100 − 100 ÷ (1 + RS)**.

All up days → RSI near 100. All down days → near 0. Equal ups and downs → 50.

## The bands
- **70 and above: overbought.** The stock has risen strongly and steadily.
- **30 and below: oversold.** It has fallen strongly and steadily.

"Overbought" describes the past, not the future. In a strong uptrend RSI can stay above 70 for weeks. Many traders watch instead for a **cross**: RSI moving back below 70 or back above 30, a sign the run is losing pace.

## "Now" against "last close"
The RSI screener shows two figures:

- **RSI now** treats today's live price as today's close, so it moves during the day.
- **Last close** is the RSI at the end of the previous session.

A stock that crossed a band between the two is tagged, for example "into overbought" or "out of oversold".

## Using it with other things
- Check the **trend** on the chart first: RSI 30 in a downtrend is common, not a bargain sign.
- Look for **divergence**: price makes a new high but RSI does not. A weakening move, sometimes.
- Combine with volume, news and the market's mood rather than using RSI alone.

> On the platform: **Screeners → RSI** shows every F&O stock, sorted by RSI, with a 0–100 track and the day's band crosses.

## Check yourself
? A stock's RSI is 78. What does that tell you for sure?
- It will fall soon
+ Its recent gains have been much larger than its recent losses
- It is a good buy
> RSI compares the size of recent gains with recent losses; it does not predict the next move, or even say how big the rise was.
? Ups and downs over 14 days were equal in size. Roughly what is RSI?
- 0
+ 50
- 100
> Equal average gains and losses give RS = 1, so RSI = 50.

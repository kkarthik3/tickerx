---
id: market-mood
title: Market mood: the Pulse score
track: market
order: 1
pages: /markets/pulse
related: breadth-and-indices, sectors-and-rotation, open-interest
summary: How the platform turns breadth, NIFTY, sectors, VIX and F&O positioning into one 0–100 reading.
---
One index can hide a lot. NIFTY can rise on three heavy stocks while most of the market falls. The **Pulse** page combines five readings into one **mood score** from 0 to 100, and shows each part, so you can see why.

## The five parts
Each part is scaled from −1 (very weak) to +1 (very strong):

1. **Breadth**: in NIFTY 500, (advances − declines) ÷ (advances + declines).
2. **NIFTY**: the day's change, where ±1% counts as fully weak or fully strong.
3. **Sectors**: sector indices up minus down, as a share of all sectors.
4. **India VIX**: a falling VIX counts as calm (positive), rising as nervous; a 5% change counts in full.
5. **F&O lean**: from OI Flow, (bullish − bearish) ÷ (bullish + bearish) F&O stocks, counting long buildup and short covering as bullish (see [Open interest and the four buildups](lesson:open-interest)).

The score is the average, moved onto 0–100: (average + 1) × 50. It needs at least three parts to show.

| Score | Label |
|---|---|
| Below 20 | Strongly negative |
| 20 to 39 | Negative |
| 40 to 59 | Mixed |
| 60 to 79 | Positive |
| 80 and above | Strongly positive |

## Using it well
- Look at the parts. A score of 55 with strong breadth and a weak NIFTY is a different market from 55 the other way round.
- It describes **today so far**. It is not a forecast.
- Extreme readings after long runs can mean a crowded market as much as a strong one.

> On the platform: **Pulse** shows the gauge, the five readings, sector tiles, F&O positioning, movers and FII/DII flows on one screen.

## Check yourself
? All five parts are at 0. What is the score?
- 0
+ 50
- 100
> (0 + 1) × 50 = 50: mixed.
? NIFTY is up but the mood score is 35. What is a likely reason?
+ Most stocks and sectors fell while a few heavy stocks lifted NIFTY
- The score is broken
- VIX has no effect
> Breadth and sectors can be weak even when the index rises.

# Phase 13 report: options tools

_Completed 2026-12-13. Fifth step of the UI and feature roadmap agreed after Phase 8. Next: Phase 14, Learn._

## Delivered

### Options Tools (Trading → Options Tools)
One page with four tabs, for any NSE index or F&O stock. Symbol, expiry, strike and tab live in the address, so every
view can be bookmarked or shared.

| Tab | What it shows | Data |
|---|---|---|
| **Straddle** | The call + put of one strike (default at the money), minute by minute through the session, with its implied volatility; open, now, high/low, change, cost of one lot. Below, the same straddle at the close of each of the last 10 sessions, with IV | NSE contract charts (call, put and the month's future); NSE F&O bhavcopy |
| **Implied volatility** | IV smile by strike (out-of-the-money side, or calls and puts separately), term structure of ATM IV across the next five expiries, and ATM IV at the close of the last 10 sessions | NSE option chain; NSE F&O bhavcopy |
| **Multi-strike OI** | Pick up to 12 strikes (7 around the money by default): calls and puts OI and today's change in contracts, with bars and the selected strikes' put-call ratio; OI by strike today (recorded) and over the last 10 sessions | NSE option chain; recorded samples; NSE F&O bhavcopy |
| **Strategy builder** | Up to 8 legs (call, put, or the underlying itself), lots, optional own price. Six starting templates. Premium, max profit / loss, breakevens, chance of profit, reward/risk, Greeks for the position, P&L if closed now, and a payoff chart at expiry and today | NSE option chain; options-strategy-radar's Black-Scholes |

- **Reuse, not rewrite.** The radar's Black-Scholes (`bs_greeks`), 7% rate and leg pricing are used unchanged: buys at the ask, sells at the bid. Chance of profit uses the radar's expected move, so the builder and the radar agree.
- **From the radar.** Each Options Radar strategy card has **Open in builder →**, which brings its legs, plus the shares of a covered call or protective put, into the builder to change strikes and lots.
- **Nothing is placed or stored.** The builder only calculates, which is why viewers can use it.
- **Margin is not estimated** and the page says so: it needs the exchange's SPAN files.

### Data sources added
- **NSE F&O bhavcopy for every contract.**
  - Phase 12 used NSE's official end-of-day F&O file only for futures. It also carries every option strike: close, OI and its change, volume, the underlying's close and the exchange lot size.
  - The new shared module `market_data/fobhav.py` downloads each day's file once (about 1.3 MB) and keeps 45 days on disk. The basis screener now reads through it too.
  - The point: daily straddle, IV and OI history go back as far as wanted with no recording of our own.
- **NSE contract charts** (`/api/chart-databyindex`): minute-level prices of one option or future for the session. Probed live: about 2,230 points for the NIFTY 26000 call, and the same for the put and the future.
- **Intraday OI by strike is not published by NSE**, so the platform records it:
  - every 3 minutes, while the market is open, for chains someone opened in the last 30 minutes (at most 6, one NSE request each);
  - kept per day in `data/optools`.

### How the numbers are worked out
- **IV from a price:** bisection on the radar's Black-Scholes, solving for the straddle or a single option.
- **Spot for intraday IV:** index options have no traded spot in the chart data, so it is the month's future discounted at 7%. At Friday's close this gave **12.91%** for the NIFTY 25,900 straddle, against NSE's own ATM IV of **12.73%**.
- **Time to expiry:** 15:30 on expiry day, to the minute.
- **OI units:** the live chain counts contracts and the bhavcopy counts shares (158,325 × 65 = 10,291,125 for the NIFTY 26000 call). The tools show contracts throughout.
- **Builder maths:** the payoff is exact, with corners at the strikes.
  - Max profit / loss come from those corners plus the slope beyond the highest strike ("Unlimited" when it keeps rising or falling).
  - A loss that is reached only if the price fell to zero (naked puts, the shares) is labelled that way.
  - Breakevens are the exact roots.
  - Chance of profit adds both tails under the radar's expected move.

### Fixed on the way
- **Lot sizes.**
  - The radar took lots from its own table, which still said **NIFTY 75**; NSE's file says **65**. Its rupee figures for NIFTY were about 15% too high, and the paper "＋ Track" sizing likewise.
  - The radar now takes the exchange lot from the bhavcopy when the file is on disk. "Lot source" says which, and the table remains the fallback.
  - The tools always use the exchange lot.
- **Chain caching when the market is closed.** The tools keep a closed market's chain for 10 minutes instead of 30 s (it cannot change), so moving between tabs doesn't wait on NSE again. While the market is open it stays 30 s, as the radar. `radar.chain` gained an optional `ttl` (default unchanged).

## Validation

| Check | Result |
|---|---|
| New backend tests (`tests/test_phase13_optools.py`) | **8 passed**, listed below |
| Full backend suite | **228 passed**, 10 skipped (live tests, need `UTP_LIVE_TESTS=1`); the module-status guard now allows modules up to Phase 13 (`optools` integrated) |
| Role matrix | 5 new endpoints, all viewer (GET chain / straddle / iv / oi, POST builder: a calculation only); 180 endpoints; 2 scheduled tasks (OI recorder, bhavcopy warm-up) |
| Frontend | **28 unit tests** pass (8 new: legs in the address, radar card to legs, templates, strike selection, chart scale, OI since the first sample, rupees, navigation); `tsc` and the production build pass |
| Browser, live NSE data | listed below |
| Original projects | git status clean in all six |

**The eight new backend tests:**
- IV round trip for a call, a put and a straddle;
- NSE chart points to minutes (session clipping, last price per minute, carrying legs forward);
- contract identifiers, including "&" escaping;
- builder maths: a spread, a short straddle (unlimited loss), a covered call (loss at zero), POP;
- **the builder gives the radar's breakevens, max profit / loss, POP and delta for four of its strategies;**
- daily straddle, ATM IV and OI in contracts from bhavcopy rows;
- exchange lot sizes;
- all endpoints, with roles and validation, including recording a sample.

**Browser checks** on live NSE data (Friday 11 December's session; it is the weekend):
- **Straddle:** 376 minutes of NIFTY 15-Dec 25,900, from 412.5 at the open to 281.45 (−31.8%), IV 15.7% → 12.9%. Ten sessions at the close: 660.25 on 30 Nov to 281.85 on 11 Dec.
- **IV:** smile with the spot marked; term structure 12.73% (2 days), 14.14%, 13.82%, 14.01%, 14.2% (30 days); ten sessions of ATM IV.
- **Multi-strike OI:** 7 strikes, PCR 1.075; adding a strike updates the table, the charts and the address.
- **Builder:**
  - the radar's Bull Call Spread opened via its link shows the same ₹5,915 paid, ₹7,085 max profit, 25,991 breakeven and ~40% chance;
  - templates and lot changes recalculate;
  - a naked put shows "Max loss (if NIFTY fell to 0)".
- **Themes:** light and dark; the charts now follow a theme switch without a reload. That was found and fixed during the check: the payoff line was invisible after switching to dark.
- **Phone:** no sideways overflow; the legs table scrolls inside its card.
- **Console:** no errors from this phase's page loads; the only errors logged were dropped connections during server restarts.
- **One layout fix:** the OI table was squeezed to a third of the card.

**Not covered and caveats:**
- **Not seen live:** the intraday OI recorder and the straddle's one-minute live refresh need market hours. Both are covered by tests: the recorder test takes a sample and reads it back.
- **NSE response times:** NSE was slow today. It refused the cookie warm-up, and some chain requests took two 10-second tries. The tools' own work takes about 10 ms. The first visit also downloads 10 days of bhavcopy (about 20 s, once). After that the files are on disk and an hourly task keeps them current, once the tools have been used.
- **Small differences between fetches:** NSE's chart data are sampled ticks, so the last minute's value differed by about 2 points between two fetches.
- **Deep in-the-money IVs** in NSE's chain can be extreme; the smile therefore defaults to the out-of-the-money side.

## Next phase (roadmap)

| Phase | Scope |
|---|---|
| 14 | Learn: short lessons linked from each page |

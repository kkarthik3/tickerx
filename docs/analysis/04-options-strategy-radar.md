# Analysis: options-strategy-radar

Source: `D:/Projects/Trading/options-strategy-radar` (read-only reference).

## Stack
- Python, Flask + `requests` (no requirements file). Port 8642. `app.py` (651 lines) + `static/index.html` (vanilla JS, Canvas payoff/OI charts).
- No auth, logging, tests, CI or persistence beyond browser `localStorage`.

## Routes
| Path | Params | Notes |
|---|---|---|
| `GET /` | – | serves `static/index.html` |
| `GET /api/analyze` | `symbol` (default NIFTY), `expiry` (DD-Mon-YYYY), `force=1` | 60 s cache keyed `symbol|expiry`; errors returned as `{ok:false}` with HTTP 200 |
| `GET /api/screener` | `force=1` | 300 s cache; 20 symbols analysed sequentially in "lite" mode |

Analyze payload: `symbol, spot, expiry, dte, expiry_dates[≤12], timestamp, pcr, pcr_chg, tot_ce_oi, tot_pe_oi, support, support2, resistance, resistance2, atm, atm_iv, term_iv, straddle_pts, em_pct, trend{close,ema20,ema50,rsi14,chg1d}, view, view_label, dir_score, dir_norm, vol_score, event, confidence, reasons[], lot, step, strategies[], oi_view[], errors[], all_prices[[strike,ce_mid,pe_mid]]`.

## Data sources
- NSE option chain: `/api/option-chain-contract-info?symbol=` (expiries) and `/api/option-chain-v3?type=Indices|equities&symbol=&expiry=`. Session warmed via homepage GET; reset on 401/403/302/307; 2 attempts, 25 s timeout.
  - **Host in source is `www.nseindia.in`, not `nseindia.com`** — treated as a bug; the platform uses the official `www.nseindia.com`.
- Yahoo daily closes (6 mo) for trend: `^NSEI`, `^NSEBANK`, `^BSESN`, else `SYM.NS` (FINNIFTY/MIDCPNIFTY/NIFTYNXT50 have no valid ticker → trend unavailable).
- Index symbols: NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX, NIFTYNXT50. Lot fallback table: NIFTY 75, BANKNIFTY 35, FINNIFTY 65, MIDCPNIFTY 120, RELIANCE 500, HDFCBANK 550, INFY 300, TCS 175, ICICIBANK 700, else 75.
- Screener list (20): NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, RELIANCE, HDFCBANK, ICICIBANK, INFY, TCS, SBIN, ITC, LT, AXISBANK, KOTAKBANK, BHARTIARTL, MARUTI, TATAMOTORS, ADANIENT, SUNPHARMA, BAJFINANCE.
- Expiry: requested if valid else nearest; `dte=max(days,0)`, `T=max(dte,1)/365`. Monthly expiry = last expiry of each month, first ≥ 6 days away (used for term IV).

## Market-view logic (app.py:213-358)
- `pcr = ΣPE_OI/ΣCE_OI`; `pcr_chg = ΣPE ΔOI / ΣCE ΔOI`.
- Walls: support = max PE OI strike; resistance = max CE OI strike; support2 = max PE OI below support; resistance2 = *min* CE OI above resistance (**bug: should be max**).
- ATM = nearest strike; `atm_iv` = mean(CE IV, PE IV); expected move = ask(ATM CE)+ask(ATM PE); `em_frac = straddle/spot`.
- Trend: EMA20/50 (SMA-seeded), Wilder RSI14, 1-day change (today's close detection with 0.15% tolerance).
- Direction score: PCR ≥1.30 +2, ≥1.10 +1, ≤0.70 −2, ≤0.90 −1; wall position >0.82 −1, <0.18 +1; price>ema20>ema50 +2, price<ema20<ema50 −2, else ±1 vs ema50; RSI ≥68 −0.5, ≥55 +0.5, ≤32 +0.5, ≤45 −0.5; 1-day ≤−1% −1.5, ≤−0.4% −1, ≥1% +1.5, ≥0.4% +1.
- Vol score: IV>16.5 +1.5; IV<12.5 −1; atm_iv > term_iv×1.12 → +1.5 & event; pcr_chg>2 +0.5; dte≤1 → event.
- View order: iv_low & |dir|≤1.5 → volatile; dir≥1.8 bullish; dir≤−1.8 bearish; iv_high → neutral (rich premiums); dir>0.4 mildly bullish; dir<−0.4 mildly bearish; else neutral.
- `dir_norm = clamp(dir/4.5,±1)`; confidence = volatile ? min(vol/3,1)·100 : min(|dir|/4.5,1)·100.
- Buildup label: |ΔOI| < max(2%·OI,100) → "—"; ΔOI>0 & pct≥0 Long Buildup, ΔOI>0 & pct<0 Short Buildup; ΔOI<0 & pct≥0 Short Covering, else Long Unwinding (pct key `PChange` — verify vs `pChange`). OI view = strikes within ±2.2% of spot, ≤31 rows.
- Lite mode (screener): no term IV, no trend.

## 12 strategies (app.py:360-552)
`step` = min strike gap within ±2% of spot; `off = max(step, round(0.0075·s/step)·step)`; `wing = max(step, round(0.6·em_pts/step)·step)`. BUY legs priced at ask, SELL legs at bid (fallback LTP, mid).

| # | Key | Legs | Max P / Max L / BE |
|---|---|---|---|
| 1 | bull_call_spread | +CE ATM, −CE ATM+off | width−debit / debit / K1+debit |
| 2 | long_call | +CE ATM | unlimited / debit / K+debit |
| 3 | covered_call | −CE ≈ s+off (no stock leg) | credit+max(0,K−s) / opportunity / s−credit |
| 4 | bear_put_spread | +PE ATM, −PE ATM−off | width−debit / debit / K1−debit |
| 5 | bear_call_spread | −CE ≈ s+wing, +CE +off | credit / width−credit / K+credit |
| 6 | protective_put | +PE ≈ s−wing | (labelled unlimited – bug) / debit / K−debit |
| 7 | iron_condor | +PE, −PE s−wing, −CE s+wing, +CE | credit / max wing − credit / two BEs |
| 8 | short_strangle | −PE s−wing, −CE s+wing | credit / unlimited |
| 9 | iron_butterfly | +PE atm−off, −PE atm, −CE atm, +CE atm+off | credit / off−credit / atm±credit |
| 10 | short_straddle | −CE, −PE ATM | credit / unlimited |
| 11 | long_straddle | +CE, +PE ATM | unlimited / debit |
| 12 | long_strangle | +PE s−wing, +CE s+wing | unlimited / debit |

- POP: `z = ln(BE/s)/em_frac` normal CDF, no drift; long-vol `2·(1−N(ln(BE2/s)/em_frac))`.
- Greeks: Black-Scholes, r = 7%, no dividends, theta per calendar day, vega per vol point; signed sum of legs per unit.
- Ranking: sellable = ATM IV ≥ 13.5. Primary group = view → RECOMMENDED (CAUTION for naked short straddle/strangle when not sellable, or long call/straddle when IV high). Secondary (neutral for directional views) → VIABLE. Opposite direction → AVOID. Neutral group in volatile view → AVOID. Else VIABLE.

## Client-side features
- Alerts: browser Notification when view flips or event turns on (in-memory only).
- Paper positions: `localStorage['radar_pos']`, live P&L from chain mids.
- PDF export: `window.print()` with print CSS.
- Payoff chart: spot ± max(3·straddle, 2%), 140 points.
- Playbook bug: group lists mix keys and display names so 4 strategies never show.

## Known bugs to fix during consolidation
nseindia.in host; SENSEX from NSE; invalid Yahoo tickers for some indices; hard-coded lot sizes; absolute IV thresholds for stocks; resistance2 min→max; PChange key; POP σ approximation; covered call/protective put payoffs without stock leg; `pick_strike` on empty list crashes; unbounded cache; sequential screener; XSS via innerHTML.

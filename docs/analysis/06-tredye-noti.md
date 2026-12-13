# Analysis: tredye-noti ("Tredye Flow Alerts" — Order Block & Order-Flow Terminal)

Source: `D:/Projects/Trading/tredye-noti` (read-only reference). ≈18k lines JS. 56 `node:test` tests.

## Stack
Node ≥22.5 (CommonJS), Express 5, `ws`, `protobufjs`, `node:sqlite`; optional Next 16 shell (unused at runtime). 127.0.0.1:4600. Modes: `--demo` (sample fixture), `--dry-run` (one cycle, CLI summary), live.

## Routes
`GET /api/events` (SSE: state, alert, upstox_tick), `GET /api/state`, `GET /api/ob/live/snapshot` & `/api/ob/sample/snapshot` (`sector`, `side`, `sort`=MAX_GAINS|SETUP_SCORE|FLOW_SCORE), `GET /api/stock/:symbol`, `POST /api/poll`, `POST /api/settings`, `GET /api/upstox/status`, `POST /api/upstox/config`, `POST /api/upstox/token`, `GET /api/upstox/login`, `GET /api/upstox/callback`, `POST /api/upstox/disconnect`, `GET /api/edge-report?days&demo`. Pages: `/app/orderblock`, `/app/edge`, `/app/settings`.

## Engine (pure, portable)
- **flow.js** 5-check confluence (VWAP, POC, buy%, CVD, book imbalance; neutral bands 0.03%, 1 pt, 0.1% of volume, 2%) → side/agree; `strengthScore` 0–100 = confluence 40 + buy dominance 20 + rupee CVD 15 + imbalance 10 + VWAP distance in ATR units 15, scaled by universe P90; ranks, topBull/topBear, sector aggregation.
- **orderblocks.js** `detectOrderBlocks` (opposite candle, next-3 extreme close beyond prior 7-bar range, move ≥1.8× trailing avg range), mitigation/invalidation, `OB_RULES` quality penalties (thin/wide zone, stale/aging, extreme/strong impulse, against VWAP, after 14:30), `locateActionableOB` statuses IN_ZONE / UNTESTED / RETESTED_HELD / MITIGATED, reference plan (invalidation bot−0.5 ATR, T1/T2 from levels).
- **orderblock-ranking.js** `computeSetupScore` = strength·0.6 + min(1,|chg|/5)·20 + OB points·quality; 3 sort modes; `buildOrderBlockRealData` tile heuristic.
- **signals.js** SignalEngine: IN_ZONE (HIGH), APPROACHING_OB (MEDIUM), NEW_STRONG_FLOW (NORMAL, confirmPolls streak), FLOW_FLIP (HIGH); cooldown per (symbol,type); caution downgrades.
- **outcomes.js** alert outcome tracking (5/15/30/60 m & close returns, MFE/MAE, stop vs T1 first) and Edge Report grouped by agree, OB status, strength, time of day, type, side, sector.
- **ob-backtest.js** causal OB retest backtest (wick/body zones, zone25/atr50 stops, 1/1.5/2R, random control) + `scripts/backtest-ob.js` runner on Upstox 3-min history.
- **aggressor.js** tick-level buy/sell classification and volume-at-price; **live-path.js** 1-min tape from ticks + backfill, persisted daily; **tape-flow.js** POC/CVD/buy% from 1-min bars.

## Orchestration (flow-service.js)
Poll loop (default 60 s): Tredye orderflow → Upstox quotes merge → shards/candles → tape flow → score & rank → locate OBs → market-hours gate → flow snapshots → signals → alerts + outcome seeds → advance outcomes → SSE broadcast. WebSocket ticks batched every 900 ms.

## External clients
- **Upstox**: analytics token (1-year), daily OAuth (code exchange, extended token fallback), quotes (≤400 keys), intraday/historical candles v3, instruments gz (18 h cache), WebSocket V3 protobuf feed (full mode, 5-level depth).
- **Tredye**: `data.tredye.com/data/orderflow.json`, `flow.json`, shards; legacy cookie login with email/password; checked-in snapshot fallback.

## SQLite (`data/tredye-alerts.db`)
alerts, reminders (unused), snoozes, settings, tracker_positions (unused), journal_entries (unused), alert_outcomes, flow_snapshots (60-day retention).

## Config
`pollIntervalSec 60, topN 5, minAgree 4, confirmPolls 2, obProximityPct 0.5, cooldownMinutes 20, minPrice 0, sectors, watchlist, ignoreSymbols, pollAlways`. `.env`: PORT, UPSTOX_API_KEY/SECRET/REDIRECT_URI/ACCESS_TOKEN/EXTENDED_TOKEN, TREDYE_EMAIL/PASSWORD/COOKIE, POLL_ALWAYS.

## Frontend
Order Block terminal (canvas 5-stage funnel, volume-at-price tiles with aggressor split, tickets, hover inspector, mobile stack, light/dark), Edge Report, Settings.

## Known issues
`pollAlways` defaults to 24/7 polling; `hasCredentials()` always true; `side` filter not applied; alert SSE unconsumed; unescaped OAuth error HTML; 2026-only holidays; tile vs alert OB heuristics differ; OB retests negative net of costs per its own backtest.

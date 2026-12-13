# Unified Trading Platform

One application that consolidates six Indian-market trading tools into a single backend, a single web UI, one database, one login and one set of background workers:

| Original project | What it brings |
|---|---|
| `dalal-street-dashboard` | NSE+BSE investing & day-trade dashboard, Kite (read-only), Time Machine, Bull vs Bear |
| `market-intelligence-terminal` | Provider abstraction (Angel/Kite/Yahoo), SMC, multi-timeframe, fundamentals scoring, news impact, alerts |
| `market-lab` | Smart Money tape & replay, Sector Map, 39 intraday + 23 swing strategy backtests, research notes |
| `options-strategy-radar` | Option-chain market view, 12 strategies with payoff/Greeks/POP, F&O screener |
| `pynecore-strategies` | 449 strategies / 471 indicators compiled from Pine Script (PyneCore) |
| `tredye-noti` | Order-flow funnel, order-block detection, flow alerts, edge report, Upstox live feed |

The originals stay untouched in `D:/Projects/Trading/<name>` as reference implementations and fallbacks.

> Education and tooling, not investment advice. The platform reads and analyses market data; it **never places orders**.

## Status

Delivered phase by phase (see [docs/ASSESSMENT.md](docs/ASSESSMENT.md) §4). The live feature checklist is [docs/FEATURE_MAP.md](docs/FEATURE_MAP.md).

| Phase | Scope | Status |
|---|---|---|
| 1 | Foundation: config, logging, errors, DB + migrations, auth & roles, keyring secrets, audit, jobs, scheduler, real-time hub, UI shell | **Done** ([report](docs/reports/PHASE_1_REPORT.md)) |
| 2 | Market data: providers, NSE client, universe, candles + bar store, live quotes, watchlists, ticker | **Done** ([report](docs/reports/PHASE_2_REPORT.md)) |
| 3 | Analytics & markets: SMC (MIT + market-lab), MTF, scanner, breadth, Market Today, Sector Map, Big Players, IPOs, news with impact tagging, chart overlays | **Done** ([report](docs/reports/PHASE_3_REPORT.md)) |
| 4 | Research & fundamentals: Stock Analysis, fundamentals score and importers, Business Analysis (EN/Hinglish), summary, research note, Ideas, Time Machine, mutual funds, Bull vs Bear (off) | **Done** ([report](docs/reports/PHASE_4_REPORT.md)) |
| 5 | Trading desks: Options Radar, Smart Money (live + replay), Order Flow (tredye engine, alerts, funnel, Edge Report), Day Trade desk and risk settings | **Done** ([report](docs/reports/PHASE_5_REPORT.md)) |
| 6 | Strategies & backtesting: market-lab's intraday (39) and swing (23) labs with the swing radar, chart trade layers, tredye's order-block retest backtest, the PyneCore catalogue (449 strategies, 471 indicators), runner, results and indicator overlays, run history | **Done** ([report](docs/reports/PHASE_6_REPORT.md)) |
| 7 | Portfolio & alerts: holdings with signals, edit lock and Kite import; server-side alerts (price, move, news, results, radar view) with bell, pop-ups and desktop notifications; radar paper positions; market-lab's ORB journal and history import | **Done** ([report](docs/reports/PHASE_7_REPORT.md)) |
| 8 | Validation & final docs: role matrix for every endpoint and job, per-role walk-through, clean install, fixes (Docker ignore file, NSE connect stalls, sources on the desks), security doc, final report | **Done** ([report](docs/reports/PHASE_8_REPORT.md), [final report](docs/reports/FINAL_REPORT.md)) |
| 9 | UI/UX and motion foundation: design system v2, page transitions, live price flashes, loading placeholders, Ctrl K command palette, slide-out menu on narrow screens | **Done** ([report](docs/reports/PHASE_9_REPORT.md)) |
| 10 | Order Flow upgrade: tredye-noti's animated view, Tredye / market-lab block switch, "both agree" badge | **Done** ([report](docs/reports/PHASE_10_REPORT.md)) |
| 11 | Pulse and OI Flow | **Done** ([report](docs/reports/PHASE_11_REPORT.md)) |
| 12 | Spike radar and IV / RSI / futures-basis screeners | **Done** ([report](docs/reports/PHASE_12_REPORT.md)) |
| 13 | Options tools: straddle and IV charts, multi-strike OI, strategy builder | **Done** ([report](docs/reports/PHASE_13_REPORT.md)) |
| 14 | Learn: lessons linked from each page | **Done** ([report](docs/reports/PHASE_14_REPORT.md)) |

## Quick start (Windows)

Requirements: Python 3.12 (python.org build), [uv](https://docs.astral.sh/uv/), Node.js 22+.

```powershell
.\scripts\run.ps1
```

Opens http://127.0.0.1:8800. On first launch you create the administrator account. Details: [docs/SETUP.md](docs/SETUP.md).

## Documentation

| Topic | File |
|---|---|
| Assessment, feature inventory, architecture decision | [docs/ASSESSMENT.md](docs/ASSESSMENT.md) |
| Original projects (deep dives) | [docs/analysis/](docs/analysis/) |
| System architecture & module responsibilities | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| API | [docs/API.md](docs/API.md) (live OpenAPI at `/api/v1/docs`) |
| Database schema & migrations | [docs/DATABASE.md](docs/DATABASE.md) |
| Environment variables & configuration | [docs/CONFIGURATION.md](docs/CONFIGURATION.md) |
| Installation & local development | [docs/SETUP.md](docs/SETUP.md) |
| Deployment | [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) |
| Testing | [docs/TESTING.md](docs/TESTING.md) |
| Security: roles, role matrix, credentials | [docs/SECURITY.md](docs/SECURITY.md) |
| Final report and what is left for you | [docs/reports/FINAL_REPORT.md](docs/reports/FINAL_REPORT.md) |
| Feature map (original → platform) | [docs/FEATURE_MAP.md](docs/FEATURE_MAP.md) |
| Phase reports | [docs/reports/](docs/reports/) |

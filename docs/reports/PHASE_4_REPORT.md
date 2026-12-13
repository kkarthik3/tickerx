# Phase 4 report: Research & fundamentals

_Completed 2026-12-12. Status per feature: [FEATURE_MAP.md](../FEATURE_MAP.md)._

## Delivered

### Fundamentals (`backend/app/fundamentals/`, `backend/app/research/fundamentals.py`) — market-intelligence-terminal
- **MIT's eleven fundamentals modules copied unchanged** (metrics, scoring, red flags, strategies, simple, XBRL, Screener export, NSE feed, official, Yahoo client, service). Only two import lines changed.
- **Score /100**: six weighted components with sector rule sets (industrial, bank, NBFC, insurer), confidence, missing metrics, and redistributed weights. Admins can change the weights (`PUT /research/score-weights`, settings scope `research`).
- **Also shown**:
  - red flags;
  - seven strategy fits;
  - the metric table;
  - valuation;
  - score history: "quality only" for each fiscal year, plus every full score saved in `score_history`.
- **Importers**:
  - automatic Yahoo fundamentals for NSE stocks;
  - MIT JSON;
  - Screener.in Excel upload;
  - a watcher that imports Screener exports saved to Downloads;
  - NSE/BSE XBRL upload (409 when the filing is for another company);
  - the NSE results-filing feed, checked every 15 minutes;
  - a business description.

  The source order is the same as MIT's: official filings override imports, and imports override Yahoo.
- **Business Analysis /10** (eight area cards, verdict, warnings, who it suits) and the **10-question summary**, both in **English and Hinglish**.

### Stock research (`backend/app/research/stock.py`) — dalal-street-dashboard
- dalal's `analytics`, `screener`, `mf` and `prices` modules are copied unchanged. Their networking goes through `_net.py`, a thin adapter over the platform HTTP client.
- **Stock Analysis** (job):
  - quote, rule score with the reason and source for each rule, decision checks, technicals, levels to watch;
  - Screener pros and cons;
  - shareholding from Screener and from NSE;
  - bulk and block deals, corporate actions, news and filings, outside links.
- **Ideas by size** (job): NIFTY 100, MIDCAP 150 or SMALLCAP 250, ranked by the rule score, paged, with a "worth watching" list.
- **Time Machine** (job):
  - a lump sum with dividends against the Nifty 50 and Sensex;
  - SIP XIRR;
  - how often each holding period made money;
  - worst fall, calendar-year returns, the range of outcomes, dividends.
- **Day-trade replay** is part of dalal's Time Machine, so it moved forward from Phase 5. It replays the last 60 days of 5-minute bars and runs a simulation, squaring off at 15:10.
- **Mutual funds**: search, fund analysis with a keep/review signal and NAV chart, and each user's own holdings (table `mf_holdings`, which replaces dalal's single `mutual_funds.json`) with a portfolio check.
- **Bull vs Bear**: same prompt, CLI flags and JSON contract as dalal. **It is off by default.** See "Needs your decision" below.

### Research note (`backend/app/research/note.py`) — market-lab
- market-lab's `build` and its helpers (`peers`, `clip`, `lin`) are spliced in verbatim. The data loaders are re-pointed to platform sources: NSE filings, the Sector Map data, the bar store, and Yahoo macro.
- The note has a plain-English summary, seven weighted scores, a SWOT, economy drivers with headwind/tailwind, the last quarterly results, sector strength and NSE peers. It is cached for 12 hours under `data/research/`.

### Big Players: Screener split (D13 completed)
- For one stock, Big Players now shows **promoters / FIIs / DIIs / retail** from Screener.in, with QoQ and YoY changes and the source named. When Screener has no split it falls back to NSE's promoter/public pattern and labels it.

### Database, API, UI
- Migration `0004`: tables `fundamentals`, `official_filings`, `score_history`, `mf_holdings` ([DATABASE.md](../DATABASE.md)).
- 25 endpoints and 6 jobs ([API.md](../API.md)), plus 2 scheduled tasks (NSE filings feed every 15 min; Screener watcher every 10 s).
- **New settings** ([CONFIGURATION.md](../CONFIGURATION.md)): `UTP_AUTO_FUNDAMENTALS`, `UTP_NSE_FILINGS_FEED`, `UTP_SCREENER_WATCH`, `UTP_SCREENER_IMPORT_DIR`, `UTP_DEBATE_ENABLED`, `UTP_CLAUDE_CLI`.
- **Pages**:
  - **Stock Analysis**, with eight tabs: Overview, Fundamentals with importers, Business /10, 10 questions, Research note, Ownership & deals, News, Bull vs Bear;
  - **Ideas by size**;
  - **Time Machine** (buy-and-hold and day-trade replay);
  - **Mutual Funds**.
- **New dependencies**: `defusedxml` and `openpyxl`, both pure Python and both used by MIT's XBRL and Screener importers.

### Fixes and workarounds found during validation
- **MIT summary crash**: the summary read `tone` from news items that carry `impact`, raising `KeyError`. Fixed in the platform and covered by a test. The original is unchanged.
- **Yahoo upstream change**: Yahoo's fundamentals-timeseries no longer returns total revenue, EPS, P/E, P/B or market cap for Indian stocks (checked for TCS, INFY and AAPL). `yahoo_compat.py` subclasses MIT's client to use operating revenue and net income ÷ shares, and fills valuation from NSE's quote page. The copied MIT code is unchanged. Live result: TCS scores 88/100 at 73 % confidence.
- **Sector type**: banks and NBFCs are now recognised from NSE's basic-industry field as well as MIT's lists, so HDFCBANK gets the bank rule set.

## Validation

| Check | Result |
|---|---|
| Backend tests | **134 passed**, 6 skipped (live tests, opt-in) |
| Phase 4 parity (`tests/test_parity_phase4.py`) | **23 passed**. 16 copied files are identical to their originals line by line, except imports. The originals run read-only on the same inputs and agree on: MIT report (default and custom weights), XBRL and Screener importers, summary EN/Hinglish; dalal technicals, rule score, decisions, beta, returns, worst fall, odds, fan, hold simulation, replay, Time Machine helpers, fund analysis; market-lab research note |
| Phase 4 API (`tests/test_phase4_api.py`) | **14 passed**: import / score / weights / history, XBRL + description + official, Screener upload and Downloads watcher, NSE filings feed, Yahoo fallbacks, sector type, summary, stock job, ideas job, Time Machine hold + replay, per-user funds, Bull vs Bear disabled → enabled with a fake CLI, research note caching, Big Players split |
| Live smoke (`UTP_LIVE_TESTS=1`) | **6 passed**, including the new Phase 4 sources test (Yahoo fundamentals, Screener, mfapi.in, NSE) |
| Frontend | `npm run build` passes (type-check and production build) |
| Browser walk-through (Saturday, real data) | Stock Analysis TCS: all eight tabs (rule score 79, fundamentals 88/100, Business 8.3/10 in English and Hinglish, summary, research note 68/100 with NSE peers, Screener + NSE shareholding, deals, corporate actions, news; Bull vs Bear shows the disabled notice). Time Machine INFY: buy-and-hold and replay. Mutual Funds: search → fund → add → units saved → portfolio check. Ideas: 10 mid caps ranked. Big Players HDFCBANK: 4-way split from Screener (no promoter group, which is correct) |
| Originals unchanged | All six projects checked with `git status` after the work: no changes |

## Needs your decision

- **Bull vs Bear needs organisational approval.** It sends a stock's public facts to the local Claude Code CLI, which is an AI tool. Under Valuehealth's rules that needs prior approval. The feature is built and tested with a fake CLI, but it stays **off** (`UTP_DEBATE_ENABLED=false`, 403 `feature_disabled`) and has **not** been run against the real CLI. After approval, an admin sets `UTP_DEBATE_ENABLED=true`.

## Not done or not validated in Phase 4

- **Screener's peer table** now returns HTTP 405. This is an upstream change, and dalal's original is affected the same way. Stock Analysis says so; the research note lists NSE peers instead.
- **Wikipedia blurb in the research note**: Wikipedia refuses the platform's HTTP client (403), so the blurb is omitted. I did not work around the block.
- **Yahoo valuation history** is no longer returned. So "P/E vs its 5-year median" and the Business Analysis price verdict show "unknown" for auto-fetched stocks unless a Screener export or filings are imported.
- **No UI yet for the score-weights editor or a manual Screener-folder scan.** Both are available through the API (admin) and are covered by tests. The NSE feed has a "Check now" button.
- **Not seen with real files**:
  - XBRL and Screener imports were validated with test fixtures and live Yahoo data, not with a real NSE XBRL download or a real Screener export (none on this PC);
  - the Downloads watcher is tested with a temporary folder;
  - the NSE results feed was polled live with no new filings for stored companies.
- **"Results filed" alerts** (MIT notified when the feed imported new results) arrive with alerts in Phase 7. The feed's events are listed on the Fundamentals tab.
- **The DemoCo fixture** from MIT is used by tests only and is not loaded into the app.
- **Stock Analysis reruns its job on each page load**, as in dalal; nothing is cached between visits. A first analysis takes about 20–30 s, and Ideas takes about a minute per 25 stocks.

## Next: Phase 5 (Trading desks)

- Options radar: chain, market view, 12 strategies with payoff, Greeks and POP, OI buildup, F&O screener.
- Smart Money live tape and session replay (market-lab).
- Order flow: tredye's confluence, order blocks, signals, outcomes and Edge Report, ported to Python.
- Day Trade desk with risk settings.

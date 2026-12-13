# Phase 14 report: Learn

_Completed 2026-12-13. Sixth and last step of the UI and feature roadmap agreed after Phase 8._

## Delivered

### Learn (Overview → Learn)
34 short lessons in 7 tracks, each a 2-minute read ending with a two-question check. Every page of the platform has a
**📘 Learn** link under its title to the lesson that explains it ("1 more" when several do).

| Track | Lessons |
|---|---|
| **Start here** | A tour of the platform · How the Indian stock market works · Reading a candlestick chart · Breadth |
| **Reading the market** | Market mood (the Pulse score) · Sectors and rotation · FIIs, DIIs, promoters and big deals · News, filings and events · IPOs |
| **Stocks and funds** | Reading fundamentals · Large, mid and small caps · Moving averages, trend and scanners · RSI · Compounding and the Time Machine · Mutual funds |
| **Futures and options** | Futures and basis · Open interest and the four buildups · Calls, puts and strikes · Implied volatility · The straddle and the expected move · The Greeks · Strategies and payoff charts |
| **Trading tools** | Spikes and relative volume · Market structure and smart money · Order flow · Day trading: rules before trades · Back-tests you can trust |
| **Money and risk** | Position sizing · Paper trading · Diversification and portfolio signals · Alerts · Tips, scams and staying safe |
| **Using the platform** | Accounts, roles and credentials · Data sources, jobs and the scheduler |

- **About the platform's own pages.** Each lesson explains a market idea, then how the platform measures it: its thresholds, formulas, sources and caveats. Examples: the Spike Radar's five rules, the Pulse score's five parts, the Scanner's weights, the Day Trade Desk's default limits, the Holdings signals. It ends with **Try it** links to the pages.
- **Original writing.** The lessons are written for this platform. Nothing is copied from tredye.com or any other site.
- **Education, not advice.** It is stated on the Learn page and in lessons such as "Tips, scams and staying safe". That lesson also covers SEBI registration and SEBI's finding that about nine in ten individual F&O traders lost money.
- **No numbers that go stale.** Lot sizes and other figures that change are not hard-coded. A lesson that needs one points to where the platform reads it live.
- **The lesson list:**
  - progress bar;
  - **Start / Continue** opens the first lesson not yet done;
  - lessons for one page via `/learn?page=…`.
- **The lesson view:**
  - track and reading time;
  - **Try it** buttons;
  - the quiz, which shows the right answer and why after each choice;
  - **Mark as done**, with the score;
  - previous and next lessons, related lessons, and where the lesson applies on the platform.

### How it works
- **The lesson files:**
  - **Lessons are files.** Each is a Markdown file in `backend/app/learn/lessons` with a small header: id, title, track, order, pages, related lessons and summary. A `## Check yourself` section holds the quiz: `?` for the question, `-` for wrong answers, `+` for the right one, `>` for the reason.
  - **Checked when loaded.** The server refuses to start with a broken lesson. A broken lesson means:
    - an unknown track or bad id;
    - a duplicate;
    - a related lesson that does not exist;
    - a question without exactly one right answer and a reason;
    - more than 650 words.
- **Progress.** Kept per user in the existing settings table (scope `learn`), so it needs no new table or migration. Three endpoints, all for signed-in users (see [API.md](../API.md#learn-phase-14)).
- **Rendering:**
  - **Safe rendering.** A small Markdown parser of our own (headings, paragraphs, lists, notes, tables, bold, italic, code, links) turns lessons into data that React renders. No HTML is ever injected. Links go only to app pages, other lessons, or http(s) addresses. No new dependency.
  - **The page link.** `PageHeader` shows the link using one cached request for the lesson index. It needs no change to any page.

### Fixed on the way
- **Market Today's events card.** It was titled "next two weeks" but fetched only 7 days. It now fetches 14 days, as dalal-street-dashboard did.
- **Checking the lessons against the code.** Writing the lessons meant checking every figure against the code. Three of my own drafts were corrected before publishing:
  - the Spike Radar's volume profile is measured, not fixed;
  - OI Flow's "no buildup" band is 2% of OI or 100 contracts;
  - the Pulse breadth and F&O parts divide by advancers plus decliners, not by all stocks.

### Independent review (after delivery)
Two reviewers that had not seen my checks read all 34 lessons. One checked market facts, the maths and the quizzes; the other checked every claim about the platform against the code. I checked each finding before changing anything. 60 edits across 30 lessons:

- **Market facts:**
  - Indian options are European: they can be exercised only at expiry.
  - Stock futures and options are settled by **delivery of shares**.
  - Settlement and closing-session wording no longer depends on NSE's December 2026 closing-auction details. Those were reported only by secondary sources, so the lessons describe them generally.
  - Other definitions corrected:
    - a bulk deal is one client's total trading in a day;
    - price bands include 2%, and F&O stocks have no fixed band;
    - ROCE uses operating profit, ROE net profit;
    - the gap between direct and regular plans is smaller for index and debt funds.
  - "Promoters" in the pump-and-dump example became "the people behind the tip".
  - The live OI Flow labels now carry a caveat: NSE's live OI adds futures and options together, while the classic reading uses futures OI.
  - Quizzes and explanations tightened:
    - "For sure" in the RSI quiz removed.
    - The expected move is described as a typical size, not a safe range.
    - The 10%-risk losing streak now says it wipes out about two-thirds of the account, rather than "ends" it.
- **Platform claims:**
  - **Day Trade Desk:** the position cap applies only to delivery trades, and the desk trims the size so that charges fit within the loss limit. The quiz now asks for the size before charges.
  - **Paper Trading:** describes the option strategies and the index system's journal, not your own stock trades.
  - **Scanner:** breakouts, breakdowns, strength and weakness are listed as four rows. Opposite conditions can never both match, so even a perfect stock scores well under 100.
  - **Time Machine:** the holding period you choose drives both the odds table and the fan.
  - **Other pages:**
    - All Stocks has no sector column.
    - SME issues can appear among open and upcoming IPOs.
    - "cache" applies to saved candles, not to quotes.
    - Kite Connect prices are polled, not streamed.
    - News "why" shows the rule that matched.
    - Exact page labels used: Check signals, Flow, Screeners → Implied volatility.
  - **Page links:** Smart Money now also links to Backtests, and Breadth to the Sector Map. Market mood no longer links to Market Today, which has no mood score.
- **Loader:** it now also refuses a page or related lesson listed twice. A test covers this.
- **Confirmed correct:** every worked example and quiz answer, and every page and tab name. The lesson renderer handles everything the lessons use.

## Validation
- **Backend:** 240 passed, 10 skipped (12 new in `tests/test_phase14_learn.py`).
  - parsing, including the quiz;
  - eight kinds of malformed lesson refused;
  - duplicate ids and broken related links refused;
  - **every page in `nav.ts` has a lesson and every lesson points at a real page;**
  - all tracks used, every lesson has a quiz;
  - endpoints need sign-in;
  - progress round trip, per-user isolation, undo, 404 and 422.
  - The role matrix was regenerated: 3 new viewer endpoints, 183 in all. The module-status guard now covers Phase 14.
- **Frontend:** 34 tests pass (6 new); `tsc` and the production build are clean.
  - inline and block Markdown;
  - `<script>` stays text;
  - `javascript:` links are refused;
  - quiz scoring;
  - Learn in navigation.
- **Browser** (local server):
  - Learn list: 34 lessons, progress 0 then 1.
  - A lesson with its table.
  - Quiz: right and wrong answers, with explanations; score 1/2.
  - **Mark as done:** saved, shown in the list as "quiz 1/2", and the button changed from **Start** to **Continue**.
  - Header links on Options Tools and Pulse ("1 more").
  - Lessons filtered by page.
  - Light and dark themes; a phone width with no sideways overflow.
  - No console errors from this phase.
  - Lesson tables needed cell padding, which was added.
- **Originals:** not modified. The only access was a read of dalal-street-dashboard to confirm its 14-day events window.

## Roadmap status
Phase 14 completes the UI and feature roadmap (Phases 9–14) agreed after the eight consolidation phases. Nothing further is planned.

**Still waiting on decisions:**
- **Bull vs Bear** (local Claude CLI) stays off until organisational approval is confirmed.
- **Live orders** remain out of scope.

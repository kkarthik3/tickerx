# Phase 9 report: UI/UX and motion foundation

_Completed 2026-12-13. First step of the UI and feature roadmap agreed after Phase 8 (inspired by tredye.com's feel; nothing copied from it). Next: Phase 10, the Order Flow upgrade._

## Delivered

### Design system v2 (`frontend/src/styles.css`, "Phase 9" section)
- **Tokens**:
  - deeper dark palette and a cleaner light palette;
  - a third panel shade and a stronger border;
  - three shadow levels, three radii, and a brand gradient (the new logo mark).
- **Controls**:
  - smooth hover and press feedback (buttons shrink slightly when pressed);
  - a focus glow on inputs and visible keyboard focus everywhere;
  - a gradient primary button.
- **Shell**:
  - a translucent sticky top bar;
  - an animated indicator bar on the active menu item;
  - cards that lift on hover and highlighted table rows;
  - a pulsing "live link" dot.

### Motion (`app/motion.ts`, `components/fx.tsx`)
- **Page transitions**: each page fades in and its cards rise one after another. They start at 40% opacity, so a browser that pauses animations still shows the page.
- **Live price flashes** (`<Flash>`): a value briefly turns green when it rises and red when it falls. Used in the ticker, watchlists and the chart's price.
- **Count-up numbers** (`<AnimatedNumber>`), ready for the coming Pulse page.
- **Theme switch** cross-fades where the browser supports it.
- **Toasts** slide in, and the alert count pops.
- **Animations on/off**: under **My Profile → Display**, or from the palette. Kept per device. Until you choose, it follows Windows' "reduce motion" setting. Off sets every animation and transition to 0 s.

### Loading states
- Every "Loading…" or "Reading…" message became shimmering placeholder rows with the same explanation underneath: 23 places in 17 page files. Market Today now shows them too; it previously showed nothing while loading.

### Ctrl K command palette (`app/CommandPalette.tsx`, `app/palette.ts`)
- **Opening it**: `Ctrl K` (or `⌘K`) anywhere, or the **Search** button in the top bar.
- **What it finds**:
  - every page your role may open (searchable by name, group or original project, e.g. "tredye");
  - actions: theme, animations, alerts, sign out;
  - any NSE/BSE stock, offering to open its chart or its stock analysis.
- **Ranking**: close name matches first, then stocks, then loose matches. Recent picks appear first when the box is empty.
- **Keyboard**: ↑ ↓ to move, Enter to open, Esc to close. Screen readers get a dialog with a list of options.

### Narrow screens
- Under 860 px the sidebar becomes a slide-out menu (☰), and the page closes it when you navigate.
- The top bar keeps its labels on one line, and hides the read-only label and your name when space runs out.

## Validation

| Check | Result |
|---|---|
| Frontend unit tests (new: `npm test`, `src/__tests__/phase9.test.ts`) | **9 passed**: palette matching and ranking, role filtering of pages, stocks above loose matches, recent list, symbol links, flash direction, easing |
| `tsc` + production build | pass, no warnings |
| Browser, admin, fresh install | every one of the 32 pages opens with the transition, with no console errors and no error notes |
| Palette | "reli" lists RELIANCE first; Enter opened its chart |
| Flashes | Demo provider: 82 green and red flashes in 15 s across the ticker and watchlist |
| Animations off | page transition 0.42 s → 0 s; the pulsing dot plays once |
| Light theme, narrow-screen menu, Display setting | checked in the browser |
| Backend | unchanged in this phase (197 tests from Phase 8 still apply) |

`scripts/test.ps1` now runs the frontend tests too.

## Found, not fixed

- On this weekend, the ticker showed NIFTY 50 at −0.16% (Yahoo quote) while Market Today showed +0.79% (NSE). The two take the previous close from different sources outside market hours. This existed before Phase 9; worth a look with the Pulse page (Phase 11).

## Next phases (roadmap)

| Phase | Scope |
|---|---|
| 10 | Order Flow upgrade: tredye-noti's animated order-block view inside the platform, the Tredye / market-lab / Both block switch, the "both agree" badge and filter |
| 11 | Pulse (one-screen market read with mood and drill-down) and OI Flow (build-up classes for all F&O stocks) |
| 12 | Spike radar (price, volume, breakout, OI jumps) and IV / RSI / futures-basis screeners |
| 13 | Options tools: straddle and IV charts, multi-strike OI, strategy builder |
| 14 | Learn: short lessons linked from each page |

// Single navigation tree for every integrated module (docs/ASSESSMENT.md §3.4).
// `module` links an entry to the backend module registry; entries whose module is still
// "planned" render an honest placeholder instead of a fake page.

export interface NavItem {
  path: string;
  label: string;
  module: string;
  sources: string[];
  minRole?: "viewer" | "trader" | "admin";
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

const D = "dalal-street-dashboard";
const M = "market-intelligence-terminal";
const L = "market-lab";
const O = "options-strategy-radar";
const P = "pynecore-strategies";
const T = "tredye-noti";

export const NAV: NavGroup[] = [
  { label: "Overview", items: [
    { path: "/", label: "Dashboard", module: "core", sources: [D, M, L, T] },
    { path: "/learn", label: "Learn", module: "learn", sources: [] },
  ] },
  {
    label: "Markets",
    items: [
      { path: "/markets/pulse", label: "Pulse", module: "markets", sources: [D, L, O] },
      { path: "/markets/today", label: "Market Today", module: "markets", sources: [D] },
      { path: "/markets/sectors", label: "Sector Map", module: "markets", sources: [L] },
      { path: "/markets/breadth", label: "Breadth & Indices", module: "analytics", sources: [M, D] },
      { path: "/markets/big-players", label: "Big Players", module: "markets", sources: [D] },
      { path: "/markets/ipos", label: "IPOs", module: "markets", sources: [D] },
      { path: "/markets/news", label: "News", module: "markets", sources: [D, M, L] },
      { path: "/markets/chart", label: "Chart", module: "market_data", sources: [M, L] },
      { path: "/markets/universe", label: "All Stocks", module: "market_data", sources: [D] },
    ],
  },
  {
    label: "Research",
    items: [
      { path: "/research/stock", label: "Stock Analysis", module: "research", sources: [D, M, L] },
      { path: "/research/ideas", label: "Ideas by Size", module: "research", sources: [D] },
      { path: "/research/scanner", label: "Scanner", module: "analytics", sources: [M] },
      { path: "/research/screeners", label: "Screeners", module: "scan", sources: [O, D] },
      { path: "/research/time-machine", label: "Time Machine", module: "research", sources: [D] },
      { path: "/research/mutual-funds", label: "Mutual Funds", module: "research", sources: [D] },
    ],
  },
  {
    label: "Trading",
    items: [
      { path: "/trading/smart-money", label: "Smart Money", module: "flow", sources: [L] },
      { path: "/trading/order-flow", label: "Order Flow", module: "flow", sources: [T] },
      { path: "/trading/oi-flow", label: "OI Flow", module: "markets", sources: [O] },
      { path: "/trading/spikes", label: "Spike Radar", module: "scan", sources: [L, D] },
      { path: "/trading/options", label: "Options Radar", module: "options", sources: [O] },
      { path: "/trading/options-tools", label: "Options Tools", module: "optools", sources: [O] },
      { path: "/trading/day-trade", label: "Day Trade Desk", module: "daytrade", sources: [D], minRole: "trader" },
    ],
  },
  {
    label: "Strategies",
    items: [
      { path: "/strategies/library", label: "Strategy Library", module: "strategies", sources: [L, P] },
      { path: "/strategies/backtests", label: "Backtests", module: "strategies", sources: [L, T, P] },
      { path: "/strategies/edge", label: "Edge Report", module: "flow", sources: [T] },
    ],
  },
  {
    label: "Portfolio",
    items: [
      { path: "/portfolio/holdings", label: "Holdings", module: "portfolio", sources: [D] },
      { path: "/portfolio/paper", label: "Paper Trading", module: "portfolio", sources: [O, L] },
      { path: "/portfolio/watchlists", label: "Watchlists", module: "market_data", sources: [D, M] },
      { path: "/portfolio/alerts", label: "Alerts", module: "alerts", sources: [M, T, O] },
    ],
  },
  {
    label: "Settings",
    items: [
      { path: "/settings/profile", label: "My Profile", module: "core", sources: [] },
      { path: "/settings/jobs", label: "Background Jobs", module: "core", sources: [D] },
      { path: "/settings/scheduler", label: "Scheduler", module: "core", sources: [L, M, T] },
      { path: "/settings/users", label: "Users & Roles", module: "core", sources: [], minRole: "admin" },
      { path: "/settings/data-sources", label: "Data Sources", module: "market_data", sources: [M, D, L, T], minRole: "admin" },
      { path: "/settings/secrets", label: "Credentials", module: "core", sources: [M], minRole: "admin" },
      { path: "/settings/audit", label: "Audit Log", module: "core", sources: [D], minRole: "admin" },
    ],
  },
];

export const ROLE_RANK = { viewer: 0, trader: 1, admin: 2 } as const;

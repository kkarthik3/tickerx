import { lazy, Suspense, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./app/auth";
import Layout from "./app/Layout";
import { ModulesProvider } from "./app/modules";
import { NAV } from "./app/nav";
import { LoginPage, SetupPage } from "./modules/core/AuthPages";
import DashboardPage from "./modules/core/DashboardPage";
import PlannedPage from "./modules/core/PlannedPage";
const ChartPage = lazy(() => import("./modules/market/ChartPage"));
const DataSourcesPage = lazy(() => import("./modules/market/DataSourcesPage"));
const UniversePage = lazy(() => import("./modules/market/UniversePage"));
const WatchlistsPage = lazy(() => import("./modules/market/WatchlistsPage"));
const BigPlayersPage = lazy(() => import("./modules/markets/BigPlayersPage"));
const BreadthPage = lazy(() => import("./modules/markets/BreadthPage"));
const IposPage = lazy(() => import("./modules/markets/IposPage"));
const MarketTodayPage = lazy(() => import("./modules/markets/MarketTodayPage"));
const PulsePage = lazy(() => import("./modules/markets/PulsePage"));
const OiFlowPage = lazy(() => import("./modules/markets/OiFlowPage"));
const SpikeRadarPage = lazy(() => import("./modules/scan/SpikeRadarPage"));
const ScreenersPage = lazy(() => import("./modules/scan/ScreenersPage"));
const NewsPage = lazy(() => import("./modules/markets/NewsPage"));
const ScannerPage = lazy(() => import("./modules/markets/ScannerPage"));
const SectorMapPage = lazy(() => import("./modules/markets/SectorMapPage"));
const IdeasPage = lazy(() => import("./modules/research/IdeasPage"));
const MutualFundsPage = lazy(() => import("./modules/research/MutualFundsPage"));
const StockAnalysisPage = lazy(() => import("./modules/research/StockAnalysisPage"));
const TimeMachinePage = lazy(() => import("./modules/research/TimeMachinePage"));
const DayTradePage = lazy(() => import("./modules/trading/DayTradePage"));
const OptionsRadarPage = lazy(() => import("./modules/trading/OptionsRadarPage"));
const OptionsToolsPage = lazy(() => import("./modules/options/OptionsToolsPage"));
const OrderFlowPage = lazy(() => import("./modules/trading/OrderFlowPage"));
const SmartMoneyPage = lazy(() => import("./modules/trading/SmartMoneyPage"));
const BacktestsPage = lazy(() => import("./modules/strategies/BacktestsPage"));
const LibraryPage = lazy(() => import("./modules/strategies/LibraryPage"));
const LearnPage = lazy(() => import("./modules/learn/LearnPage"));
const AlertsPage = lazy(() => import("./modules/portfolio/AlertsPage"));
const HoldingsPage = lazy(() => import("./modules/portfolio/HoldingsPage"));
const PaperPage = lazy(() => import("./modules/portfolio/PaperPage"));
const settings = () => import("./modules/core/SettingsPages");
const AuditPage = lazy(() => settings().then((m) => ({ default: m.AuditPage })));
const JobsPage = lazy(() => settings().then((m) => ({ default: m.JobsPage })));
const ProfilePage = lazy(() => settings().then((m) => ({ default: m.ProfilePage })));
const SchedulerPage = lazy(() => settings().then((m) => ({ default: m.SchedulerPage })));
const SecretsPage = lazy(() => settings().then((m) => ({ default: m.SecretsPage })));
const UsersPage = lazy(() => settings().then((m) => ({ default: m.UsersPage })));

// Integrated pages by route. Any NAV entry not listed here renders PlannedPage.
const PAGES: Record<string, ReactNode> = {
  "/": <DashboardPage />,
  "/learn": <LearnPage />,
  "/settings/profile": <ProfilePage />,
  "/settings/jobs": <JobsPage />,
  "/settings/scheduler": <SchedulerPage />,
  "/settings/users": <UsersPage />,
  "/settings/secrets": <SecretsPage />,
  "/settings/audit": <AuditPage />,
  "/settings/data-sources": <DataSourcesPage />,
  "/markets/chart": <ChartPage />,
  "/markets/universe": <UniversePage />,
  "/portfolio/watchlists": <WatchlistsPage />,
  "/portfolio/holdings": <HoldingsPage />,
  "/portfolio/paper": <PaperPage />,
  "/portfolio/alerts": <AlertsPage />,
  "/markets/pulse": <PulsePage />,
  "/markets/today": <MarketTodayPage />,
  "/markets/sectors": <SectorMapPage />,
  "/markets/breadth": <BreadthPage />,
  "/markets/big-players": <BigPlayersPage />,
  "/markets/ipos": <IposPage />,
  "/markets/news": <NewsPage />,
  "/research/scanner": <ScannerPage />,
  "/research/stock": <StockAnalysisPage />,
  "/research/ideas": <IdeasPage />,
  "/research/time-machine": <TimeMachinePage />,
  "/research/mutual-funds": <MutualFundsPage />,
  "/trading/smart-money": <SmartMoneyPage />,
  "/trading/order-flow": <OrderFlowPage />,
  "/trading/oi-flow": <OiFlowPage />,
  "/trading/spikes": <SpikeRadarPage />,
  "/research/screeners": <ScreenersPage />,
  "/trading/options": <OptionsRadarPage />,
  "/trading/options-tools": <OptionsToolsPage />,
  "/trading/day-trade": <DayTradePage />,
  "/strategies/library": <LibraryPage />,
  "/strategies/backtests": <BacktestsPage />,
  "/strategies/edge": <OrderFlowPage key="edge" initialTab="edge" />,
};

// A page above the user's role (reached by typing its address) explains itself instead of failing on its API calls.
function RoleGate({ minRole, children }: { minRole?: "viewer" | "trader" | "admin"; children: ReactNode }) {
  const { can } = useAuth();
  if (minRole && !can(minRole)) {
    return <div className="note">This page needs the <b>{minRole}</b> role. Ask an administrator if you need access.</div>;
  }
  return <>{children}</>;
}

function Protected({ children }: { children: ReactNode }) {
  const { user, ready, setupRequired } = useAuth();
  if (!ready) return <div className="auth-screen muted">Loading…</div>;
  if (setupRequired) return <Navigate to="/setup" replace />;
  if (!user) return <Navigate to="/login" replace />;
  return <ModulesProvider>{children}</ModulesProvider>;
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/setup" element={<SetupPage />} />
          <Route element={<Protected><Layout /></Protected>}>
            {NAV.flatMap((g) => g.items).map((i) => (
              <Route key={i.path} path={i.path} element={<RoleGate minRole={i.minRole}><Suspense fallback={<div className="muted">Loading…</div>}>{PAGES[i.path] ?? <PlannedPage />}</Suspense></RoleGate>} />
            ))}
            <Route path="/learn/:id" element={<Suspense fallback={<div className="muted">Loading…</div>}><LearnPage /></Suspense>} />
            <Route path="*" element={<PlannedPage />} />
          </Route>
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  );
}

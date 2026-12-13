"""Module registry.

Each trading capability is an independent module that contributes API routers, background jobs
and scheduled tasks. A module is reported as ``integrated`` only once its code is registered here
(and validated by its tests); everything else is reported as ``planned`` with its phase, so the UI
never presents an unfinished feature as working.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Awaitable, Callable

from fastapi import APIRouter, FastAPI


@dataclass
class Module:
    key: str
    title: str
    phase: int
    sources: list[str]
    register: Callable[[FastAPI, APIRouter], None] | None = None
    notes: str = ""
    nav_group: str = ""
    extra: dict = field(default_factory=dict)


def _register_core(app: FastAPI, api: APIRouter) -> None:
    from app.api.v1 import admin, auth, system, ws
    from app.jobs import maintenance
    from app.jobs.runner import runner
    from app.jobs.scheduler import SCHEDULER

    api.include_router(auth.router)
    api.include_router(admin.router)
    api.include_router(system.router)
    app.include_router(ws.router)
    runner().register("maintenance.prune", maintenance.prune, "Housekeeping", min_role="admin")
    SCHEDULER.register("maintenance.prune", maintenance.prune, 6 * 3600,
                       "Remove expired sessions and job history older than 30 days")


def _register_market_data(app: FastAPI, api: APIRouter) -> None:
    import asyncio

    from app.api.v1 import market
    from app.core.config import get_settings
    from app.core.logging import get_logger
    from app.core.secrets import on_secret_change
    from app.jobs.runner import runner
    from app.jobs.scheduler import SCHEDULER
    from app.market_data import calendar, universe
    from app.market_data.quote_hub import QUOTES
    from app.market_data.registry import REGISTRY, secret_changed

    log = get_logger("app.market_data")
    api.include_router(market.router)
    runner().register("market_data.universe_refresh", universe.refresh_job, "Refresh NSE + BSE stock list",
                      min_role="trader")
    runner().register("market_data.holidays_refresh", calendar.refresh, "Refresh NSE holiday calendar",
                      min_role="admin")
    SCHEDULER.register("market_data.holidays_refresh", calendar.refresh, 24 * 3600,
                       "Fetch NSE's trading-holiday list (replaces the hard-coded 2026 lists)")
    SCHEDULER.register("market_data.universe_refresh", universe.refresh_job, 24 * 3600,
                       "Rebuild the NSE + BSE stock list from Kite's public dumps and NSE's equity lists")

    on_secret_change(secret_changed)

    async def startup() -> None:
        REGISTRY.clear()
        settings = get_settings()
        if not calendar.load_stored() and settings.nse_holidays_on_start and not settings.is_test:
            async def fetch() -> None:
                try:
                    await asyncio.to_thread(calendar.refresh)
                except Exception as e:  # offline start: the fallback list stays active
                    log.warning("NSE holiday fetch failed: %s", e)
            asyncio.get_running_loop().create_task(fetch())
        if settings.quote_hub_enabled:
            await QUOTES.start()

    async def shutdown() -> None:
        await QUOTES.stop()
        inst = REGISTRY._instance
        if inst is not None:
            await inst.aclose()

    STARTUP.append(startup)
    SHUTDOWN.append(shutdown)


def _register_analytics(app: FastAPI, api: APIRouter) -> None:
    from app.analytics import service
    from app.api.v1 import analytics
    from app.jobs.runner import runner

    api.include_router(analytics.router)
    runner().register("analytics.scan", service.scan_job, "Scanner", min_role="trader", label_param="label")
    STARTUP.append(_async(service.clear_cache))


def _register_markets(app: FastAPI, api: APIRouter) -> None:
    from app.api.v1 import markets
    from app.jobs.runner import runner
    from app.jobs.scheduler import SCHEDULER
    from app.markets import sectors
    from app.news import service as news

    api.include_router(markets.router)
    runner().register("markets.sector_build", sectors.build_job, "Sector Map: stock list, classification, history",
                      min_role="admin")
    runner().register("news.nse_announcements", news.poll_nse_announcements, "Fetch NSE announcements",
                      min_role="admin")
    SCHEDULER.register("markets.sector_live", sectors.live_task, 15,
                       "Sector Map live data: NSE indices and Nifty 500 prices (15 s while open, 5 min when closed; idle when unused)")
    SCHEDULER.register("markets.sector_news", sectors.news_task, 900,
                       "Sector Map headlines for the 20 sectors (only while the map is in use)")
    SCHEDULER.register("markets.sector_build", sectors.scheduled_build, 24 * 3600,
                       "Sector Map: refresh daily price history (and NSE classification weekly) once the map has been used")
    SCHEDULER.register("news.nse_announcements", news.poll_nse_announcements, 300,
                       "Save NSE's official announcements for stocks in the universe (market-intelligence-terminal poller)")
    STARTUP.append(_async(sectors.reset))



def _register_scan(app: FastAPI, api: APIRouter) -> None:
    from app.api.v1 import scan
    from app.jobs.runner import runner
    from app.jobs.scheduler import SCHEDULER
    from app.scan import daily, screens, spikes

    api.include_router(scan.router)
    runner().register("scan.daily", daily.build_job, "Spike radar and screeners: daily statistics of the F&O stocks",
                      min_role="admin")
    runner().register("scan.iv", screens.iv_job, "IV screener: option chain of every F&O stock", min_role="trader")
    SCHEDULER.register("scan.spikes", spikes.live_task, 30,
                       "Spike radar: sample F&O prices and open interest every 30 s (market open, radar used in the last 30 minutes)")
    SCHEDULER.register("scan.daily", daily.scheduled_build, 3600,
                       "Spike radar and screeners: rebuild the F&O daily statistics once a day, once they have been used")

def _register_optools(app: FastAPI, api: APIRouter) -> None:
    from app.api.v1 import optools
    from app.jobs.scheduler import SCHEDULER
    from app.options import tools

    api.include_router(optools.router)
    SCHEDULER.register("optools.oi", tools.record_tick, tools.REC_EVERY_S,
                       "Options tools: record per-strike open interest every 3 minutes (market open, chain opened in the last 30 minutes)")
    SCHEDULER.register("optools.history", tools.warm_history, 3600,
                       "Options tools: keep the last 10 sessions of NSE's F&O bhavcopy on disk, once the tools have been used")


def _register_learn(app: FastAPI, api: APIRouter) -> None:
    from app.api.v1 import learn
    from app.learn import catalog

    catalog.catalog()          # a broken lesson file fails at start-up, not when someone opens it
    api.include_router(learn.router)


def _register_research(app: FastAPI, api: APIRouter) -> None:
    from app.api.v1 import research
    from app.jobs.runner import runner
    from app.jobs.scheduler import SCHEDULER
    from app.research import fundamentals, stock

    api.include_router(research.router)
    r = runner()
    r.register("research.stock", stock.stock, "Stock analysis", label_param="symbol")
    r.register("research.ideas", stock.ideas, "Ranking ideas", label_param="bucket")
    r.register("research.time_machine", stock.time_machine_job, "Time Machine", label_param="symbol")
    r.register("research.mf_portfolio", stock.mf_portfolio, "Fund analysis", per_user=True)
    r.register("research.debate", stock.debate, "Bull vs Bear", min_role="trader", label_param="symbol")
    r.register("research.nse_filings", fundamentals.run_nse_poll, "Import NSE results filings", min_role="admin")
    SCHEDULER.register("research.nse_filings", fundamentals.scheduled_nse_poll, fundamentals.NSE_POLL_SECONDS,
                       "Import official results (XBRL) from NSE's Integrated Filing feed (market-intelligence-terminal)")
    SCHEDULER.register("research.screener_watch", fundamentals.scheduled_scan, 10,
                       "Import Screener.in Excel exports saved to the import folder (market-intelligence-terminal)")


def _register_options(app: FastAPI, api: APIRouter) -> None:
    from app.api.v1 import options
    from app.jobs.runner import runner
    from app.options import service

    api.include_router(options.router)
    runner().register("options.screener", service.screener_job, "Options F&O screener")


def _register_flow(app: FastAPI, api: APIRouter) -> None:
    from app.api.v1 import smartmoney
    from app.jobs.runner import runner
    from app.jobs.scheduler import SCHEDULER
    from app.smartmoney import feed, replay

    api.include_router(smartmoney.router)
    runner().register("smartmoney.bars", replay.extend_bars, "Smart Money: save bar history", min_role="trader")
    SCHEDULER.register("smartmoney.tape", feed.tick, 4,
                       "Smart Money live tape: F&O prices and structure while the page is open (market-lab sm/feed.py)")
    SCHEDULER.register("smartmoney.bars", replay.scheduled_extend, 1800,
                       "Save the day's 5-minute and daily bars for Smart Money replay, once each evening after 16:00 IST")
    STARTUP.append(_async(feed.reset))

    from app.api.v1 import orderflow
    from app.flow import service as flow

    api.include_router(orderflow.router)
    SCHEDULER.register("orderflow.poll", flow.SERVICE.tick, 15,
                       "Order flow: rank the F&O universe, locate order blocks, raise alerts and track outcomes "
                       "every pollIntervalSec while NSE trades or the desk is open (tredye-noti flow-service.js)")
    SCHEDULER.register("orderflow.tape", flow.SERVICE.tape_task, 60,
                       "Order flow: backfill today's 1-minute candles from the broker every 15 minutes per stock")
    STARTUP.append(_async(flow.reset))


def _register_daytrade(app: FastAPI, api: APIRouter) -> None:
    from app.api.v1 import daytrade

    api.include_router(daytrade.router)


def _register_strategies(app: FastAPI, api: APIRouter) -> None:
    from app.api.v1 import strategies
    from app.flow import ob_backtest
    from app.jobs.runner import runner
    from app.jobs.scheduler import SCHEDULER
    from app.strategies import lab_service as lab
    from app.strategies import pyne

    api.include_router(strategies.router)
    r = runner()
    r.register("lab.data", lab.data_job, "Download lab history", min_role="trader")
    r.register("lab.swing", lab.swing_run, "Swing lab backtest", min_role="trader")
    r.register("lab.intraday", lab.intraday_run, "Intraday strategy research", min_role="trader")
    r.register("orderflow.ob_backtest", ob_backtest.job, "Order-block retest backtest", min_role="trader")
    r.register("pyne.run", pyne.run, "PyneCore run", min_role="trader", label_param="script")
    r.register("pyne.catalog", pyne.build_catalog, "Index the PyneCore library", min_role="admin")
    SCHEDULER.register("lab.swing_scan", lab.scheduled_scan, 300,
                       "Swing radar: today's signals, forming setups and open positions, after a start and once each "
                       "evening after 16:00 IST, once the swing lab has been run (market-lab swing_live.run)")
    STARTUP.append(_async(pyne.startup_catalog))
    r.register("lab.import", lab.import_marketlab, "Import market-lab's saved bars", min_role="admin")
    SCHEDULER.register("lab.paper", lab.scheduled_paper, 60,
                       "Index ORB paper journal: the intraday system's trades on NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY "
                       "and SENSEX every minute from 09:15 to 15:35 IST (market-lab live.paper_tick)")
    SCHEDULER.register("lab.extend", lab.scheduled_extend, 600,
                       "Extend the lab's 5-minute, 1-hour and daily history once each trading-day evening after "
                       "16:00 IST, once the lab has history (market-lab live.run)")


def _register_portfolio(app: FastAPI, api: APIRouter) -> None:
    from app.api.v1 import portfolio
    from app.jobs.runner import runner
    from app.portfolio import holdings

    api.include_router(portfolio.router)
    runner().register("portfolio.signals", holdings.signals_job, "Portfolio signals", per_user=True)


def _register_alerts(app: FastAPI, api: APIRouter) -> None:
    from app.alerts import engine
    from app.api.v1 import alerts
    from app.jobs.scheduler import SCHEDULER
    from app.market_data.quote_hub import QUOTES
    from app.research import fundamentals

    api.include_router(alerts.router)
    if engine.check_quotes not in QUOTES.listeners:
        QUOTES.listeners.append(engine.check_quotes)
    if engine.on_results not in fundamentals.RESULT_LISTENERS:
        fundamentals.RESULT_LISTENERS.append(engine.on_results)
    SCHEDULER.register("alerts.quotes", engine.scheduled_quotes, 30,
                       "Price and move alerts: price the symbols with active rules that no open window is watching, "
                       "while NSE trades (market-intelligence-terminal checked only symbols on screen)")
    SCHEDULER.register("alerts.news", engine.scheduled_news, 300,
                       "Strong-news alerts: each watched symbol's news, rated for impact (market-intelligence-terminal "
                       "news_alert_loop)")
    SCHEDULER.register("alerts.options", engine.scheduled_options, 120,
                       "Options view-change alerts: the radar's market view for each watched F&O symbol, while NSE "
                       "trades (options-strategy-radar maybeAlert)")


def _async(fn: Callable[[], object]) -> Callable[[], Awaitable[None]]:
    async def run() -> None:
        fn()
    return run


MODULES: list[Module] = [
    Module("core", "Platform core (auth, roles, settings, secrets, audit, jobs, scheduler, realtime)", 1,
           ["dalal-street-dashboard", "market-intelligence-terminal", "market-lab", "tredye-noti"],
           _register_core, nav_group="Settings"),
    Module("market_data", "Market data providers, universe, candles, quotes, watchlists", 2,
           ["market-intelligence-terminal", "dalal-street-dashboard", "market-lab", "tredye-noti"],
           _register_market_data, nav_group="Markets"),
    Module("analytics", "Indicators, SMC engines, multi-timeframe, scanner, breadth", 3,
           ["market-intelligence-terminal", "market-lab"], _register_analytics, nav_group="Research",
           notes="tredye-noti's order-block engine arrives with the order-flow desk (Phase 5)"),
    Module("markets", "Market Today, Sector Map, Big Players, IPOs, news", 3,
           ["dalal-street-dashboard", "market-lab", "market-intelligence-terminal"], _register_markets, nav_group="Markets"),
    Module("research", "Stock analysis, fundamentals, research notes, ideas, Time Machine, debate, mutual funds", 4,
           ["dalal-street-dashboard", "market-intelligence-terminal", "market-lab"], _register_research, nav_group="Research",
           notes="Bull vs Bear (local Claude CLI) is off until the organisation approves AI tools"),
    Module("options", "Options Strategy Radar: chain, market view, 12 strategies, OI ladder, screener", 5,
           ["options-strategy-radar"], _register_options, nav_group="Trading",
           notes="View-flip alerts and paper positions arrive with alerts and portfolio (Phase 7)"),
    Module("flow", "Smart Money tape & replay, order-flow terminal, edge report", 5,
           ["market-lab", "tredye-noti"], _register_flow, nav_group="Trading"),
    Module("daytrade", "Day-trade desk: ORB, plan, sizing, risk check, ticket, day log, risk settings", 5,
           ["dalal-street-dashboard"], _register_daytrade, nav_group="Trading",
           notes="Display only: the platform never places orders. The intraday replay lives in Time Machine (Phase 4)"),
    Module("strategies", "Strategy library and backtesting (intraday, swing, order block, PyneCore)", 6,
           ["market-lab", "tredye-noti", "pynecore-strategies"], _register_strategies, nav_group="Strategies"),
    Module("portfolio", "Portfolio, signals, paper trading, journal, broker import", 7,
           ["dalal-street-dashboard", "options-strategy-radar", "market-lab"], _register_portfolio, nav_group="Portfolio"),
    Module("scan", "Spike radar; RSI, IV and futures-basis screeners", 12,
           ["options-strategy-radar", "market-lab", "dalal-street-dashboard"], _register_scan, nav_group="Trading"),
    Module("optools", "Options tools: straddle and IV charts, multi-strike OI, strategy builder", 13,
           ["options-strategy-radar"], _register_optools, nav_group="Trading"),
    Module("learn", "Learn: short lessons linked from each page, with progress", 14,
           [], _register_learn, nav_group="Overview",
           notes="New in the platform: lessons written for its pages (no original project had lessons)."),
    Module("alerts", "Unified alerts and delivery", 7,
           ["market-intelligence-terminal", "tredye-noti", "options-strategy-radar"], _register_alerts, nav_group="Alerts"),
]


# Async hooks run by the app lifespan (after the event loop exists / before it closes).
STARTUP: list[Callable[[], Awaitable[None]]] = []
SHUTDOWN: list[Callable[[], Awaitable[None]]] = []


def register_all(app: FastAPI, api: APIRouter) -> None:
    STARTUP.clear()
    SHUTDOWN.clear()
    for m in MODULES:
        if m.register is not None:
            m.register(app, api)


def module_status() -> list[dict]:
    return [{"key": m.key, "title": m.title, "phase": m.phase, "sources": m.sources,
             "status": "integrated" if m.register is not None else "planned",
             "nav_group": m.nav_group} for m in MODULES]

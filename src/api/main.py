"""FastAPI application entry point."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

# Import route modules
from src.api.routes import auth as auth_routes
from src.api.routes import status as status_routes
from src.api.routes import trading as trading_routes
from src.api.websocket import dashboard as dashboard_ws
from src.api.middleware.ratelimit import RateLimitMiddleware

from src.config import settings
from src.logger import setup_logging, get_logger
from src.db.redis_client import redis_client
from src.db.database import async_session_factory
from src.db.seed import seed_database

# Global services
mt5_service = None
mode_manager = None
system_state_provider = None
pipeline = None

logger = get_logger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan — startup and shutdown."""
    # Startup
    setup_logging()
    logger.info(f"Starting {settings.app_name}")

    # Connect Redis
    try:
        await redis_client.connect()
        logger.info("Redis connected")
    except Exception as e:
        logger.error(f"Redis connection failed: {e}")

    # Create database tables if they don't exist (idempotent)
    try:
        from src.db.models import Base
        from src.db.database import engine
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("Database tables ready")
    except Exception as e:
        logger.error(f"Database table creation failed: {e}")

    # Seed database
    try:
        async with async_session_factory() as session:
            await seed_database(session)
            logger.info("Database seeded")
    except Exception as e:
        logger.error(f"Database seeding failed: {e}")

    # Initialize mode manager — restore last persisted mode from Redis
    from src.core.mode_manager import ModeManager, OperationMode
    global mode_manager
    persisted_mode = await redis_client.get_mode()
    if persisted_mode:
        try:
            initial_mode = OperationMode(persisted_mode)
            logger.info(f"Restoring mode from Redis: {persisted_mode}")
        except ValueError:
            initial_mode = OperationMode.DEMO
    else:
        initial_mode = OperationMode.DEMO
    mode_manager = ModeManager(initial_mode=initial_mode)
    # Set mode manager reference for trading routes (FR-015)
    trading_routes.set_mode_manager(mode_manager)

    # Build market data provider — OANDA / Twelve Data (real-time) or yfinance (15-min delay)
    from src.data.factory import build_provider, AUDIT_SYMBOLS, AUDIT_TIMEFRAMES
    from src.data.provider import audit_data_freshness
    data_provider = build_provider()

    # Validate credentials for providers that support it
    inner = getattr(data_provider, "_inner", None)
    if inner and hasattr(inner, "validate_credentials"):
        asyncio.create_task(inner.validate_credentials())

    # Initialize MT5 service — use PaperConnector if bridge unreachable
    from src.mt5.connector import MT5Connector
    from src.mt5.paper_connector import PaperConnector
    from src.mt5.service import MT5Service
    from src.mt5.compat import _mt5_module as _mt5

    # Check if the mt5 module is the real thing or a stub
    _is_stub = type(_mt5).__name__ == "_StubMT5"
    if _is_stub:
        logger.info(f"MT5 bridge unreachable — starting in Paper Trading mode ({data_provider.name})")
        connector = PaperConnector(data_provider=data_provider)
    else:
        connector = MT5Connector()

    global mt5_service
    mt5_service = MT5Service(connector, session_factory=async_session_factory)
    trading_routes.set_mt5_service(mt5_service)

    # Start MT5 connection in background
    asyncio.create_task(_start_mt5_background())

    # Initialize system state provider
    from src.core.system_state import SystemStateProvider
    global system_state_provider
    system_state_provider = SystemStateProvider(
        redis=redis_client,
        mode_manager=mode_manager,
        get_session_callable=async_session_factory,
        mt5_service=mt5_service,
    )

    # Initialize pipeline
    from src.core.pipeline import ValidationPipeline
    global pipeline
    pipeline = ValidationPipeline(
        mode_manager=mode_manager,
        system_state=system_state_provider,
        mt5_service=mt5_service,
    )

    # Initialize trailing stop manager
    from src.core.trailing_stop import TrailingStopManager
    trailing_stop_mgr = TrailingStopManager(
        mt5_service=mt5_service,
        session_factory=async_session_factory,
        check_interval=5.0,
    )
    asyncio.create_task(trailing_stop_mgr.start())

    # Run data freshness audit in background — surfaces delay issues early in logs
    async def _audit_data():
        try:
            await audit_data_freshness(data_provider, AUDIT_SYMBOLS, AUDIT_TIMEFRAMES)
        except Exception as e:
            logger.warning(f"Data freshness audit failed: {e}")
    asyncio.create_task(_audit_data())

    # Start the trading engine — the core signal-scan loop that drives strategy execution
    from src.core.trading_engine import TradingEngine
    trading_engine = TradingEngine(
        mt5_service=mt5_service,
        pipeline=pipeline,
        session_factory=async_session_factory,
        mode_manager=mode_manager,
    )
    asyncio.create_task(trading_engine.start(interval=60))
    logger.info("Trading engine started (60s scan interval)")

    # Start the economic calendar scraper — populates news_events table every 4h
    from src.core.news_scraper import CalendarScheduler
    calendar_scheduler = CalendarScheduler(interval_hours=4)
    asyncio.create_task(calendar_scheduler.start())
    logger.info("Calendar scheduler started (4h interval)")

    yield

    # Shutdown
    logger.info("Shutting down...")
    if mt5_service:
        await mt5_service.stop()
    await redis_client.disconnect()


async def _start_mt5_background():
    """Start MT5 connection in background (non-blocking startup)."""
    global mt5_service
    if mt5_service:
        try:
            await mt5_service.start()
            logger.info("MT5 service started in background")
        except Exception as e:
            logger.error(f"MT5 background start failed: {e}")


# Create FastAPI app
app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/api/v1/docs",
    redoc_url="/api/v1/redoc",
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Rate limiting
app.add_middleware(RateLimitMiddleware)

# Register routers
app.include_router(auth_routes.router)
app.include_router(status_routes.router)
app.include_router(trading_routes.router)
app.include_router(dashboard_ws.router)


# Prometheus metrics endpoint
@app.get("/metrics")
async def metrics():
    """Prometheus metrics endpoint — exposes all registered metrics in text format."""
    from prometheus_client import generate_latest, REGISTRY
    data = generate_latest(REGISTRY)
    return Response(
        content=data,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Type": "text/plain; charset=utf-8"},
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Global unhandled exception handler."""
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Internal server error",
            "path": request.url.path,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )

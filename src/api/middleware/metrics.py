"""Prometheus metrics instrumentation."""

from prometheus_client import Counter, Histogram, Gauge, generate_latest, REGISTRY
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
import time

from src.logger import get_logger

logger = get_logger("metrics")

# --- Prometheus Metrics ---

# HTTP request metrics
http_requests_total = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["method", "endpoint", "status"],
)

http_request_duration_seconds = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

# Trading metrics
orders_executed_total = Counter(
    "orders_executed_total",
    "Total orders executed",
    ["symbol", "direction"],
)

signals_generated_total = Counter(
    "signals_generated_total",
    "Total signals generated",
    ["strategy"],
)

pipeline_latency_seconds = Histogram(
    "pipeline_latency_seconds",
    "Pipeline validation latency in seconds",
    ["stage"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
)

# System state gauges
mt5_connected_gauge = Gauge("mt5_connected", "MT5 connection status (1=connected, 0=disconnected)")
account_balance_gauge = Gauge("account_balance", "Current account balance")
account_equity_gauge = Gauge("account_equity", "Current account equity")
open_positions_gauge = Gauge("open_positions", "Number of open positions")
daily_drawdown_gauge = Gauge("daily_drawdown_pct", "Current daily drawdown percentage")
weekly_drawdown_gauge = Gauge("weekly_drawdown_pct", "Current weekly drawdown percentage")


class PrometheusMiddleware(BaseHTTPMiddleware):
    """Middleware to collect HTTP request metrics."""

    async def dispatch(self, request: Request, call_next):
        start_time = time.time()

        response = await call_next(request)

        duration = time.time() - start_time
        endpoint = request.url.path
        method = request.method
        status = str(response.status_code)

        http_requests_total.labels(method=method, endpoint=endpoint, status=status).inc()
        http_request_duration_seconds.labels(method=method, endpoint=endpoint).observe(duration)

        return response


def update_system_metrics(
    mt5_connected: bool = False,
    balance: float = 0.0,
    equity: float = 0.0,
    open_positions: int = 0,
    daily_dd: float = 0.0,
    weekly_dd: float = 0.0,
):
    """Update system state gauges."""
    mt5_connected_gauge.set(1 if mt5_connected else 0)
    account_balance_gauge.set(balance)
    account_equity_gauge.set(equity)
    open_positions_gauge.set(open_positions)
    daily_drawdown_gauge.set(daily_dd)
    weekly_drawdown_gauge.set(weekly_dd)


def record_order(symbol: str, direction: str):
    """Record an executed order."""
    orders_executed_total.labels(symbol=symbol, direction=direction).inc()


def record_signal(strategy: str):
    """Record a generated signal."""
    signals_generated_total.labels(strategy=strategy).inc()


def record_pipeline_latency(stage: str, duration: float):
    """Record pipeline stage latency."""
    pipeline_latency_seconds.labels(stage=stage).observe(duration)

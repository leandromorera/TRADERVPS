"""Tick latency monitor for FR-002 compliance.

Measures end-to-end latency from MT5 tick generation to system receipt
to ensure the 50ms maximum latency requirement is met.

Latency = received_at (Python time) - tick.time (MT5 server time)

Latency metrics are exposed via Prometheus and logged periodically.
"""

import time
import statistics
from collections import deque
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from src.logger import get_logger

logger = get_logger("latency_monitor")

# Prometheus metrics
try:
    from prometheus_client import Histogram, Gauge
    TICK_LATENCY_HISTOGRAM = Histogram(
        "mt5_tick_latency_milliseconds",
        "Tick latency from MT5 to system receipt (ms)",
        buckets=[1, 5, 10, 20, 30, 40, 50, 75, 100, 200, 500],
    )
    TICK_LATENCY_MAX = Gauge(
        "mt5_tick_latency_max_milliseconds",
        "Maximum tick latency in current window (ms)",
    )
    TICK_LATENCY_P50 = Gauge(
        "mt5_tick_latency_p50_milliseconds",
        "50th percentile tick latency (ms)",
    )
    TICK_LATENCY_P99 = Gauge(
        "mt5_tick_latency_p99_milliseconds",
        "99th percentile tick latency (ms)",
    )
    TICK_LATENCY_SLA_BREACHES = Gauge(
        "mt5_tick_latency_sla_breaches_total",
        "Total number of ticks exceeding 50ms SLA",
    )
except ImportError:
    TICK_LATENCY_HISTOGRAM = None
    TICK_LATENCY_MAX = None
    TICK_LATENCY_P50 = None
    TICK_LATENCY_P99 = None
    TICK_LATENCY_SLA_BREACHES = None


class TickLatencyMonitor:
    """
    Monitors tick latency to ensure the 50ms SLA (FR-002).
    Uses a sliding window of recent measurements to compute statistics.
    """

    def __init__(self, window_size: int = 1000):
        self._window: deque = deque(maxlen=window_size)
        self._sla_breaches: int = 0
        self._sla_threshold_ms: float = 50.0

    def measure_latency(self, tick_data: dict, received_at: Optional[datetime] = None) -> float:
        """
        Measure tick latency in milliseconds.
        latency = time when we received it - time MT5 generated it

        Returns latency in milliseconds. Returns 0 if tick time is not available.
        """
        tick_time = tick_data.get("time")
        if not tick_time:
            return 0.0

        if received_at is None:
            received_at = datetime.now(timezone.utc)

        # Both should be timezone-aware UTC datetimes
        if isinstance(tick_time, datetime) and isinstance(received_at, datetime):
            latency_s = (received_at - tick_time).total_seconds()
            latency_ms = latency_s * 1000
        else:
            latency_ms = 0.0

        # Record in sliding window
        self._window.append(latency_ms)

        # Check SLA breach
        if latency_ms > self._sla_threshold_ms:
            self._sla_breaches += 1
            logger.warning(
                f"TICK LATENCY SLA BREACHED: {latency_ms:.1f}ms > {self._sla_threshold_ms}ms "
                f"(symbol={tick_data.get('symbol', 'unknown')})"
            )

        # Update Prometheus metrics
        if TICK_LATENCY_HISTOGRAM:
            TICK_LATENCY_HISTOGRAM.observe(latency_ms)

        return latency_ms

    def get_stats(self) -> Dict[str, float]:
        """Get latency statistics from the current window."""
        if not self._window:
            return {
                "min_ms": 0,
                "max_ms": 0,
                "avg_ms": 0,
                "p50_ms": 0,
                "p99_ms": 0,
                "sla_breaches": self._sla_breaches,
                "sla_threshold_ms": self._sla_threshold_ms,
                "samples": 0,
            }

        sorted_window = sorted(self._window)
        n = len(sorted_window)

        stats = {
            "min_ms": min(self._window),
            "max_ms": max(self._window),
            "avg_ms": statistics.mean(self._window),
            "p50_ms": sorted_window[int(n * 0.50)],
            "p99_ms": sorted_window[int(n * 0.99)],
            "sla_breaches": self._sla_breaches,
            "sla_threshold_ms": self._sla_threshold_ms,
            "samples": n,
        }

        # Update Prometheus gauges
        if TICK_LATENCY_MAX:
            TICK_LATENCY_MAX.set(stats["max_ms"])
        if TICK_LATENCY_P50:
            TICK_LATENCY_P50.set(stats["p50_ms"])
        if TICK_LATENCY_P99:
            TICK_LATENCY_P99.set(stats["p99_ms"])
        if TICK_LATENCY_SLA_BREACHES:
            TICK_LATENCY_SLA_BREACHES.set(self._sla_breaches)

        return stats

    def log_stats(self):
        """Log current latency statistics."""
        stats = self.get_stats()
        if stats["samples"] > 0:
            logger.info(
                f"Tick latency stats (last {stats['samples']} ticks): "
                f"avg={stats['avg_ms']:.1f}ms, "
                f"p50={stats['p50_ms']:.1f}ms, "
                f"p99={stats['p99_ms']:.1f}ms, "
                f"max={stats['max_ms']:.1f}ms, "
                f"SLA breaches={stats['sla_breaches']} (>={stats['sla_threshold_ms']}ms)"
            )
            if stats["max_ms"] > stats["sla_threshold_ms"]:
                logger.warning(
                    f"LATENCY SLA NOT MET: Max latency {stats['max_ms']:.1f}ms "
                    f"exceeds {stats['sla_threshold_ms']}ms threshold (FR-002)"
                )
            else:
                logger.info(
                    f"LATENCY SLA MET: Max latency {stats['max_ms']:.1f}ms "
                    f"within {stats['sla_threshold_ms']}ms threshold (FR-002)"
                )

    @property
    def sla_breaches(self) -> int:
        return self._sla_breaches

    @property
    def sla_threshold_ms(self) -> float:
        return self._sla_threshold_ms

    @property
    def current_max_latency_ms(self) -> float:
        return max(self._window) if self._window else 0.0


# Global singleton
latency_monitor = TickLatencyMonitor()

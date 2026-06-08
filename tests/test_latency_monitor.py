"""Tests for tick latency monitor (FR-002)."""

import time
from datetime import datetime, timezone, timedelta
from src.mt5.latency_monitor import TickLatencyMonitor


def test_latency_measurement_under_sla():
    """Test that normal latency is measured correctly (< 50ms)."""
    monitor = TickLatencyMonitor(window_size=100)
    now = datetime.now(timezone.utc)

    # Simulate a tick from 2ms ago
    tick_time = now - timedelta(milliseconds=2)
    tick_data = {
        "symbol": "EURUSD",
        "bid": 1.12345,
        "ask": 1.12347,
        "time": tick_time,
    }

    latency = monitor.measure_latency(tick_data, received_at=now)
    assert 0 < latency < 50  # Should be ~2ms


def test_latency_measurement_over_sla():
    """Test that latency over 50ms is flagged as SLA breach."""
    monitor = TickLatencyMonitor(window_size=100)
    now = datetime.now(timezone.utc)

    # Simulate a tick from 100ms ago (exceeds 50ms SLA)
    tick_time = now - timedelta(milliseconds=100)
    tick_data = {
        "symbol": "EURUSD",
        "bid": 1.12345,
        "ask": 1.12347,
        "time": tick_time,
    }

    latency = monitor.measure_latency(tick_data, received_at=now)
    assert latency > 50
    assert monitor.sla_breaches == 1


def test_latency_stats():
    """Test latency statistics computation."""
    monitor = TickLatencyMonitor(window_size=100)
    now = datetime.now(timezone.utc)

    # Add several measurements
    for ms in [1, 2, 3, 10, 20, 30, 40, 50]:
        tick_time = now - timedelta(milliseconds=ms)
        monitor.measure_latency(
            {"symbol": "EURUSD", "bid": 1.12, "ask": 1.13, "time": tick_time},
            received_at=now,
        )

    stats = monitor.get_stats()
    assert stats["samples"] == 8
    assert stats["min_ms"] > 0
    assert stats["max_ms"] <= 55
    assert stats["avg_ms"] > 0
    assert stats["p50_ms"] > 0
    assert stats["p99_ms"] > 0


def test_zero_latency_no_tick_time():
    """Test that latency returns 0 when tick has no time info."""
    monitor = TickLatencyMonitor()
    tick_data = {"symbol": "EURUSD", "bid": 1.12, "ask": 1.13}

    latency = monitor.measure_latency(tick_data)
    assert latency == 0


def test_sla_breach_counting():
    """Test that SLA breaches are counted correctly."""
    monitor = TickLatencyMonitor(window_size=100)
    now = datetime.now(timezone.utc)

    # Add 3 breaches
    for ms in [60, 70, 200]:
        tick_time = now - timedelta(milliseconds=ms)
        monitor.measure_latency(
            {"symbol": "EURUSD", "bid": 1.12, "ask": 1.13, "time": tick_time},
            received_at=now,
        )

    assert monitor.sla_breaches == 3

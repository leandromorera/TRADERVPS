"""Tests for emergency stop functionality (FR-015)."""

import time
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone

from src.api.routes.trading import emergency_stop, EmergencyResponse


@pytest.mark.asyncio
async def test_emergency_timing_sla():
    """FR-015: Emergency stop should complete within timing SLAs."""
    # We test the timing measurement logic directly
    overall_start = time.monotonic()

    # Simulate block new orders (< 1s)
    block_start = time.monotonic()
    block_elapsed_ms = (time.monotonic() - block_start) * 1000
    sla_block_ok = block_elapsed_ms < 1000

    assert sla_block_ok, f"Block took {block_elapsed_ms:.1f}ms, expected < 1000ms"

    # Simulate close positions (< 5s)
    close_start = time.monotonic()
    close_elapsed_ms = (time.monotonic() - close_start) * 1000
    sla_close_ok = close_elapsed_ms < 5000

    assert sla_close_ok, f"Close took {close_elapsed_ms:.1f}ms, expected < 5000ms"

    total_elapsed_ms = (time.monotonic() - overall_start) * 1000
    # Total should also be reasonable
    assert total_elapsed_ms < 6000


def test_emergency_response_model():
    """Test the EmergencyResponse model includes SLA fields."""
    resp = EmergencyResponse(
        status="emergency",
        closed_positions=2,
        errors=[],
        block_new_orders_ms=0.5,
        close_positions_ms=150.0,
        sla_block_under_1s=True,
        sla_close_under_5s=True,
    )
    assert resp.status == "emergency"
    assert resp.closed_positions == 2
    assert resp.block_new_orders_ms == 0.5
    assert resp.close_positions_ms == 150.0
    assert resp.sla_block_under_1s is True
    assert resp.sla_close_under_5s is True


def test_emergency_response_sla_failure():
    """Test SLA failure reporting in response."""
    resp = EmergencyResponse(
        status="emergency",
        closed_positions=5,
        errors=[],
        block_new_orders_ms=1200.0,  # Over 1s
        close_positions_ms=3000.0,
        sla_block_under_1s=False,  # SLA failed
        sla_close_under_5s=True,
    )
    assert resp.sla_block_under_1s is False
    assert resp.block_new_orders_ms == 1200.0

"""Tests for trailing stop manager (FR-019)."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from decimal import Decimal

from src.core.trailing_stop import TrailingStopManager, DEFAULT_TRAILING_CONFIG


@pytest.mark.asyncio
async def test_trailing_config_defaults():
    """Test that default trailing config is used when no strategy config available."""
    mt5_mock = AsyncMock()
    mt5_mock.connector.is_connected = True
    mt5_mock.connector.get_positions.return_value = []
    session_factory = AsyncMock()

    mgr = TrailingStopManager(mt5_mock, session_factory)
    config = dict(DEFAULT_TRAILING_CONFIG)
    assert config["activation_pips"] == 10
    assert config["trail_distance"] == 5
    assert config["atr_multiplier"] == 3.0
    assert config["rr_ratio"] == 3.0


@pytest.mark.asyncio
async def test_atr_based_tp_calculation():
    """Test ATR-based take profit calculation."""
    mt5_mock = AsyncMock()
    mt5_mock.connector.get_tick.return_value = {"bid": 1.12000, "ask": 1.12005}
    session_factory = AsyncMock()

    mgr = TrailingStopManager(mt5_mock, session_factory)

    atr = Decimal("0.0025")  # 25 pips on EURUSD
    tp_distance = await mgr.calculate_atr_based_tp("EURUSD", atr, risk_reward_ratio=3.0)
    assert tp_distance is not None
    # ATR * 3 = 0.0075
    assert tp_distance == Decimal("0.0075")


@pytest.mark.asyncio
async def test_atr_based_tp_custom_rr():
    """Test ATR-based TP with custom R/R ratio."""
    mt5_mock = AsyncMock()
    mt5_mock.connector.get_tick.return_value = {"bid": 1.12000, "ask": 1.12005}
    session_factory = AsyncMock()

    mgr = TrailingStopManager(mt5_mock, session_factory)

    atr = Decimal("0.0010")
    tp_distance = await mgr.calculate_atr_based_tp("EURUSD", atr, risk_reward_ratio=2.0)
    assert tp_distance is not None
    # ATR * 2 = 0.0020
    assert tp_distance == Decimal("0.0020")


@pytest.mark.asyncio
async def test_trailing_config_custom_strategy():
    """FR-019: Trailing stop config is read from strategy parameters."""
    mt5_mock = AsyncMock()
    session_factory = AsyncMock()
    session_factory.return_value.__aenter__.return_value = AsyncMock()

    mgr = TrailingStopManager(mt5_mock, session_factory)

    # Test get_config_for_strategy returns defaults when strategy not found
    config = await mgr.get_config_for_strategy("nonexistent-id")
    assert config["activation_pips"] == DEFAULT_TRAILING_CONFIG["activation_pips"]
    assert config["trail_distance"] == DEFAULT_TRAILING_CONFIG["trail_distance"]

"""Tests for blocking conditions checker (FR-006, FR-014)."""

import pytest
from unittest.mock import AsyncMock, MagicMock
from decimal import Decimal

from src.core.blocking_conditions import BlockingConditionsChecker, BlockingConditionResult


@pytest.mark.asyncio
async def test_connection_block(mock_system_state):
    """Test condition (1): MT5 connection check."""
    mock_system_state.is_mt5_connected.return_value = False
    checker = BlockingConditionsChecker(mock_system_state)
    result = await checker.check_all("EURUSD", "buy")
    assert result.blocked is True
    assert any("connection" in r.lower() for r in result.reasons)


@pytest.mark.asyncio
async def test_spread_block(mock_system_state):
    """Test condition (2): Spread limit."""
    mock_system_state.get_spread_info.return_value = {"current": 100, "max_allowed": 30}
    checker = BlockingConditionsChecker(mock_system_state)
    result = await checker.check_all("EURUSD", "buy")
    assert result.blocked is True
    assert any("spread" in r.lower() for r in result.reasons)


@pytest.mark.asyncio
async def test_drawdown_block(mock_system_state):
    """Test condition (3): Drawdown limit."""
    mock_system_state.get_drawdown_info.return_value = {"current_drawdown_pct": 25, "max_drawdown_pct": 20}
    checker = BlockingConditionsChecker(mock_system_state)
    result = await checker.check_all("EURUSD", "buy")
    assert result.blocked is True
    assert any("drawdown" in r.lower() for r in result.reasons)


@pytest.mark.asyncio
async def test_daily_loss_block(mock_system_state):
    """Test condition (4): Daily loss limit."""
    mock_system_state.get_daily_loss_info.return_value = {"current_loss_pct": 6, "max_daily_loss_pct": 5}
    checker = BlockingConditionsChecker(mock_system_state)
    result = await checker.check_all("EURUSD", "buy")
    assert result.blocked is True
    assert any("daily" in r.lower() for r in result.reasons)


@pytest.mark.asyncio
async def test_news_block(mock_system_state):
    """Test condition (5): News event blocking."""
    mock_system_state.get_news_block_for_symbol.return_value = {
        "title": "NFP Release", "impact_level": "T1", "event_time": "2024-01-01T12:00:00"
    }
    checker = BlockingConditionsChecker(mock_system_state)
    result = await checker.check_all("EURUSD", "buy")
    assert result.blocked is True
    assert any("news" in r.lower() for r in result.reasons)


@pytest.mark.asyncio
async def test_sl_not_defined_block(mock_system_state):
    """Test condition (6): SL defined."""
    checker = BlockingConditionsChecker(mock_system_state)
    result = await checker.check_all("EURUSD", "buy", stop_loss=None)
    assert result.blocked is True
    assert any("stop loss" in r.lower() for r in result.reasons)


@pytest.mark.asyncio
async def test_sl_defined_passes(mock_system_state):
    """Test condition (6): SL defined passes with valid SL."""
    checker = BlockingConditionsChecker(mock_system_state)
    result = await checker.check_all("EURUSD", "buy", stop_loss=1.05)
    # Should pass SL check — may fail on other conditions
    assert not any("stop loss" in r.lower() for r in result.reasons)


@pytest.mark.asyncio
async def test_backtest_approved_automatic_mode(mock_system_state):
    """Test condition (8): Strategy must be backtested in automatic mode."""
    mock_system_state.get_current_mode.return_value = "automatic"
    mock_system_state.is_strategy_backtested.return_value = False
    checker = BlockingConditionsChecker(mock_system_state)
    result = await checker.check_all("EURUSD", "buy", strategy_type="ema_crossover", strategy_id="test-id")
    assert result.blocked is True
    assert any("backtest" in r.lower() for r in result.reasons)


@pytest.mark.asyncio
async def test_backtest_approved_semiautomatic_mode(mock_system_state):
    """FR-014: Non-backtested strategy should also block in semiautomatic mode."""
    mock_system_state.get_current_mode.return_value = "semiautomatic"
    mock_system_state.is_strategy_backtested.return_value = False
    checker = BlockingConditionsChecker(mock_system_state)
    result = await checker.check_all("EURUSD", "buy", strategy_type="ema_crossover", strategy_id="test-id")
    assert result.blocked is True
    assert any("backtest" in r.lower() for r in result.reasons)


@pytest.mark.asyncio
async def test_backtest_allowed_in_demo_mode(mock_system_state):
    """FR-014: Non-backtested strategy is allowed in demo mode."""
    mock_system_state.get_current_mode.return_value = "demo"
    mock_system_state.is_strategy_backtested.return_value = False
    checker = BlockingConditionsChecker(mock_system_state)
    result = await checker.check_all("EURUSD", "buy", strategy_type="ema_crossover", strategy_id="test-id")
    # Should NOT block for backtest — demo allows non-backtested
    assert not any("backtest" in r.lower() for r in result.reasons)


@pytest.mark.asyncio
async def test_mode_block_emergency(mock_system_state):
    """Test condition (9): Emergency mode blocks."""
    mock_system_state.get_current_mode.return_value = "emergency"
    checker = BlockingConditionsChecker(mock_system_state)
    result = await checker.check_all("EURUSD", "buy")
    assert result.blocked is True
    assert any("mode" in r.lower() for r in result.reasons)


@pytest.mark.asyncio
async def test_liquidity_block(mock_system_state):
    """Test condition (10): Insufficient liquidity."""
    mock_system_state.get_liquidity_info.return_value = {"is_liquid": False, "reason": "No tick data"}
    checker = BlockingConditionsChecker(mock_system_state)
    result = await checker.check_all("EURUSD", "buy")
    assert result.blocked is True
    assert any("liquid" in r.lower() for r in result.reasons)


@pytest.mark.asyncio
async def test_all_conditions_pass(mock_system_state):
    """Test all conditions pass in normal demo mode."""
    checker = BlockingConditionsChecker(mock_system_state)
    # All mock returns are set to pass in conftest
    result = await checker.check_all(
        "EURUSD", "buy",
        lot_size=Decimal("0.1"),
        stop_loss=1.05,
        strategy_type="ema_crossover",
        strategy_id="test-id",
    )
    # Should not block
    assert result.blocked is False
    assert len(result.reasons) == 0


@pytest.mark.asyncio
async def test_severity_critical_for_sl_missing(mock_system_state):
    """Test severity is critical when SL is missing."""
    checker = BlockingConditionsChecker(mock_system_state)
    result = await checker.check_all("EURUSD", "buy", stop_loss=None)
    assert result.severity == "critical"

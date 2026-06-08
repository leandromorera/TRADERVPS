"""Tests for Risk Agent (FR-003, FR-005, FR-006)."""

import uuid
import pytest
from decimal import Decimal
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

from src.agents.risk import RiskAgent
from src.core.blocking_conditions import BlockingConditionResult, BlockingConditionsChecker
from src.core.mode_manager import ModeManager, OperationMode
from src.strategies.base import SignalResult


@pytest.fixture
def sample_signal():
    """Create a sample valid signal for testing."""
    return SignalResult(
        strategy_id=str(uuid.uuid4()),
        strategy_name="EMA Crossover 20/50",
        symbol="EURUSD",
        direction="buy",
        entry_price=Decimal("1.12345"),
        stop_loss=Decimal("1.11845"),
        take_profit=Decimal("1.13345"),
        confidence=0.75,
        lot_size=Decimal("0.1"),
    )


@pytest.mark.asyncio
async def test_risk_agent_approves_valid_signal(mock_system_state, sample_signal):
    """Test risk agent approves a valid signal with SL."""
    mode_manager = ModeManager()
    agent = RiskAgent(mock_system_state, mode_manager)
    blocking_result = BlockingConditionResult()

    result = await agent.validate(
        signal_result=sample_signal,
        blocking_result=blocking_result,
        account_balance=Decimal("100000.00"),
    )

    assert result["decision"] == "approved"


@pytest.mark.asyncio
async def test_risk_agent_rejects_no_sl(mock_system_state, sample_signal):
    """FR-005: Risk agent rejects signal without SL with CRITICAL severity."""
    sample_signal.stop_loss = Decimal("0")
    mode_manager = ModeManager()
    agent = RiskAgent(mock_system_state, mode_manager)
    blocking_result = BlockingConditionResult()

    result = await agent.validate(
        signal_result=sample_signal,
        blocking_result=blocking_result,
        account_balance=Decimal("100000.00"),
    )

    assert result["decision"] == "rejected"
    assert "stop loss" in result["reason"].lower()
    assert result["metadata"].get("severity") == "CRITICAL"


@pytest.mark.asyncio
async def test_risk_agent_rejects_blocking_conditions(mock_system_state, sample_signal):
    """Test risk agent passes through blocking condition rejections."""
    mode_manager = ModeManager()
    agent = RiskAgent(mock_system_state, mode_manager)

    blocking_result = BlockingConditionResult()
    blocking_result.add_block("MT5 connection is not active", "critical")

    result = await agent.validate(
        signal_result=sample_signal,
        blocking_result=blocking_result,
        account_balance=Decimal("100000.00"),
    )

    assert result["decision"] in ("rejected", "blocked")
    assert any("mt5" in r.lower() for r in blocking_result.reasons)


@pytest.mark.asyncio
async def test_risk_agent_checks_daily_loss(mock_system_state, sample_signal):
    """Test daily loss limit check."""
    mock_system_state.get_daily_loss_info.return_value = {
        "current_loss_pct": 5.5,
        "max_daily_loss_pct": 5.0,
    }
    mode_manager = ModeManager()
    agent = RiskAgent(mock_system_state, mode_manager)
    blocking_result = BlockingConditionResult()

    result = await agent.validate(
        signal_result=sample_signal,
        blocking_result=blocking_result,
        account_balance=Decimal("100000.00"),
    )

    assert result["decision"] == "rejected"
    assert "daily" in result["reason"].lower()


@pytest.mark.asyncio
async def test_risk_agent_checks_weekly_loss(mock_system_state, sample_signal):
    """Test weekly loss limit check."""
    mock_system_state.get_weekly_loss_info.return_value = {
        "current_loss_pct": 11.0,
        "max_weekly_loss_pct": 10.0,
    }
    mode_manager = ModeManager()
    agent = RiskAgent(mock_system_state, mode_manager)
    blocking_result = BlockingConditionResult()

    result = await agent.validate(
        signal_result=sample_signal,
        blocking_result=blocking_result,
        account_balance=Decimal("100000.00"),
    )

    assert result["decision"] == "rejected"
    assert "weekly" in result["reason"].lower()

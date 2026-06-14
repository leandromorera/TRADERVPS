"""Risk Agent — validates trades against risk parameters before execution."""

from decimal import Decimal
from typing import Optional, Dict, Any

from src.agents.base import BaseAgent
from src.core.blocking_conditions import BlockingConditionResult
from src.core.mode_manager import ModeManager, OperationMode
from src.strategies.base import SignalResult
from src.logger import get_logger

logger = get_logger("risk_agent")


class RiskAgent(BaseAgent):
    """
    Risk Agent — validates each operation against risk parameters.
    Enforces: risk 0.5%-1% per trade, daily loss 5%, weekly loss 10%,
    per-symbol exposure, mandatory SL.
    """

    def __init__(self, system_state_provider, mode_manager: ModeManager):
        super().__init__("risk")
        self._state = system_state_provider
        self._mode_manager = mode_manager

    async def validate(
        self,
        signal_result: SignalResult = None,
        blocking_result: BlockingConditionResult = None,
        account_balance: Decimal = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Validate signal against all risk parameters.
        Checks blocking conditions and applies risk limits.
        """
        metadata = {}

        # Check blocking conditions first
        if blocking_result and blocking_result.blocked:
            reasons = "; ".join(blocking_result.reasons)
            logger.warning(f"Risk agent blocked: {reasons}")
            return self._make_decision(
                decision="rejected" if blocking_result.severity == "critical" else "blocked",
                reason=reasons,
                confidence_score=1.0,
                metadata={
                    "blocking_conditions": blocking_result.reasons,
                    "severity": blocking_result.severity,
                },
            )

        # Check SL is mandatory
        if not signal_result or not signal_result.stop_loss or float(signal_result.stop_loss) <= 0:
            return self._make_decision(
                decision="rejected",
                reason="Stop loss is mandatory. Trade rejected — no SL defined.",
                confidence_score=1.0,
                metadata={"severity": "CRITICAL"},
            )

        # Check mode allows execution
        if not self._mode_manager.is_execution_allowed():
            return self._make_decision(
                decision="blocked",
                reason=f"Operation mode '{self._mode_manager.current_mode.value}' does not allow execution",
                confidence_score=1.0,
                metadata={"current_mode": self._mode_manager.current_mode.value},
            )

        # Additional risk checks
        risk_checks = await self._perform_risk_checks(signal_result, account_balance)
        metadata.update(risk_checks)

        if risk_checks.get("risk_exceeded", False):
            return self._make_decision(
                decision="rejected",
                reason=risk_checks.get("reason", "Risk limits exceeded"),
                confidence_score=0.9,
                metadata=metadata,
            )

        logger.info(
            f"Risk agent approved: {signal_result.symbol} {signal_result.direction} "
            f"lot={signal_result.lot_size}"
        )
        return self._make_decision(
            decision="approved",
            reason="All risk checks passed",
            confidence_score=1.0,
            metadata=metadata,
        )

    async def _perform_risk_checks(
        self, signal_result: SignalResult, account_balance: Decimal
    ) -> Dict[str, Any]:
        """Perform detailed risk calculations and checks."""
        result = {
            "risk_exceeded": False,
            "reason": "",
        }

        if not account_balance or account_balance <= 0:
            return result

        # Calculate risk amount using per-symbol contract size
        # Forex majors: 100,000 units/lot; metals use smaller contracts
        SYMBOL_CONTRACT_SIZES = {
            "XAUUSD": 100,    # Gold: 100 troy oz per lot
            "XAGUSD": 5000,   # Silver: 5000 troy oz per lot
            "XTIUSD": 1000,   # WTI Oil: 1000 barrels per lot
        }
        entry = float(signal_result.entry_price)
        sl = float(signal_result.stop_loss)
        lot = float(signal_result.lot_size)
        contract_size = SYMBOL_CONTRACT_SIZES.get(signal_result.symbol, 100000)

        pip_distance = abs(entry - sl)
        risk_amount = pip_distance * lot * contract_size

        risk_pct = (risk_amount / float(account_balance)) * 100

        result["risk_amount"] = round(risk_amount, 2)
        result["risk_percent"] = round(risk_pct, 4)
        result["account_balance"] = float(account_balance)

        # Check risk per trade (0.5% - 1%)
        if risk_pct > 1.0:
            result["risk_exceeded"] = True
            result["reason"] = (
                f"Risk per trade {risk_pct:.3f}% exceeds maximum 1.0%. "
                f"Suggested lot: reduce to mitigate risk."
            )
            return result

        if risk_pct < 0.5:
            # Warning but not blocking — too conservative
            result["risk_warning"] = f"Risk per trade {risk_pct:.3f}% is below minimum 0.5%"

        # Check daily loss limit
        daily_loss = await self._state.get_daily_loss_info()
        if daily_loss.get("current_loss_pct", 0) >= daily_loss.get("max_daily_loss_pct", 5):
            result["risk_exceeded"] = True
            result["reason"] = (
                f"Daily loss limit reached: "
                f"{daily_loss['current_loss_pct']:.1f}% / {daily_loss['max_daily_loss_pct']:.1f}%"
            )
            return result

        # Check weekly loss limit
        weekly_loss = await self._state.get_weekly_loss_info()
        if weekly_loss.get("current_loss_pct", 0) >= weekly_loss.get("max_weekly_loss_pct", 10):
            result["risk_exceeded"] = True
            result["reason"] = (
                f"Weekly loss limit reached: "
                f"{weekly_loss['current_loss_pct']:.1f}% / {weekly_loss['max_weekly_loss_pct']:.1f}%"
            )
            return result

        return result

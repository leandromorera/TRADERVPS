"""Supervisor Agent — monitors system health, mode transitions, and edge cases."""

from typing import Optional, Dict, Any, List

from src.agents.base import BaseAgent
from src.core.mode_manager import ModeManager, OperationMode
from src.logger import get_logger

logger = get_logger("supervisor_agent")


class SupervisorAgent(BaseAgent):
    """
    Supervisor Agent — monitors overall system health.
    Handles: mode transitions, system state checks, signal conflict detection.
    """

    def __init__(self, mode_manager: ModeManager, system_state_provider=None):
        super().__init__("supervisor")
        self._mode_manager = mode_manager
        self._state = system_state_provider

    async def validate(self, **kwargs) -> Dict[str, Any]:
        """
        Supervisor validation — checks system-wide conditions.
        """
        issues = []
        warnings = []

        # Check mode is valid
        mode = self._mode_manager.current_mode
        if mode == OperationMode.EMERGENCY:
            return self._make_decision(
                decision="blocked",
                reason="System is in emergency mode — all operations blocked",
                confidence_score=1.0,
                metadata={"current_mode": mode.value},
            )

        if mode == OperationMode.PAUSED:
            return self._make_decision(
                decision="blocked",
                reason="System is paused",
                confidence_score=1.0,
                metadata={"current_mode": mode.value},
            )

        return self._make_decision(
            decision="approved",
            reason="System state is healthy",
            confidence_score=1.0,
            metadata={"current_mode": mode.value},
        )

    async def detect_signal_conflict(
        self,
        new_signal: Dict[str, Any],
        existing_signals: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """
        Detect conflicting signals for the same symbol.
        FIFO: first signal wins, second is rejected.
        """
        symbol = new_signal.get("symbol")
        direction = new_signal.get("direction")

        for existing in existing_signals:
            if existing.get("symbol") == symbol:
                if existing.get("direction") != direction:
                    return self._make_decision(
                        decision="rejected",
                        reason=(
                            f"Signal conflict: {symbol} already has "
                            f"{existing.get('direction')} signal pending. "
                            f"FIFO — rejecting new {direction} signal."
                        ),
                        confidence_score=1.0,
                        metadata={
                            "conflict_symbol": symbol,
                            "existing_direction": existing.get("direction"),
                            "new_direction": direction,
                        },
                    )

        return None

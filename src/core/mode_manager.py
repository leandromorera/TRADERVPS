"""Operation mode state machine with controlled transitions."""

from enum import Enum
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List


class OperationMode(str, Enum):
    DEMO = "demo"
    PAPER_TRADING = "paper_trading"
    SEMIAUTOMATIC = "semiautomatic"
    AUTOMATIC = "automatic"
    EMERGENCY = "emergency"
    PAUSED = "paused"


# Allowed transitions: {current_mode: [list_of_allowed_next_modes]}
ALLOWED_TRANSITIONS = {
    OperationMode.DEMO: [
        OperationMode.PAPER_TRADING,
        OperationMode.SEMIAUTOMATIC,
        OperationMode.AUTOMATIC,
        OperationMode.EMERGENCY,
        OperationMode.PAUSED,
    ],
    OperationMode.PAPER_TRADING: [
        OperationMode.DEMO,
        OperationMode.SEMIAUTOMATIC,
        OperationMode.AUTOMATIC,
        OperationMode.EMERGENCY,
        OperationMode.PAUSED,
    ],
    OperationMode.SEMIAUTOMATIC: [
        OperationMode.DEMO,
        OperationMode.PAPER_TRADING,
        OperationMode.AUTOMATIC,
        OperationMode.EMERGENCY,
        OperationMode.PAUSED,
    ],
    OperationMode.AUTOMATIC: [
        OperationMode.SEMIAUTOMATIC,
        OperationMode.DEMO,
        OperationMode.PAPER_TRADING,
        OperationMode.EMERGENCY,
        OperationMode.PAUSED,
    ],
    OperationMode.EMERGENCY: [
        OperationMode.PAUSED,
        OperationMode.DEMO,
    ],
    OperationMode.PAUSED: [
        OperationMode.DEMO,
        OperationMode.PAPER_TRADING,
        OperationMode.SEMIAUTOMATIC,
        OperationMode.EMERGENCY,
    ],
}


class ModeManager:
    """Manages operation mode transitions and enforces allowed transitions."""

    def __init__(self, initial_mode: OperationMode = OperationMode.DEMO):
        self._current_mode = initial_mode
        self._mode_history: List[Dict[str, Any]] = []
        self._log_callback = None

    @property
    def current_mode(self) -> OperationMode:
        return self._current_mode

    @property
    def mode_history(self) -> List[Dict[str, Any]]:
        return list(self._mode_history)

    def set_log_callback(self, callback):
        """Set callback for logging mode transitions."""
        self._log_callback = callback

    def can_transition_to(self, target_mode: OperationMode) -> bool:
        """Check if transition to target mode is allowed."""
        allowed = ALLOWED_TRANSITIONS.get(self._current_mode, [])
        return target_mode in allowed

    async def switch_mode(
        self,
        target_mode: OperationMode,
        reason: str = "",
        user: str = "system",
    ) -> bool:
        """Switch to a new mode if transition is allowed."""
        if not self.can_transition_to(target_mode):
            raise ValueError(
                f"Transition from {self._current_mode.value} to {target_mode.value} is not allowed"
            )

        previous_mode = self._current_mode
        self._current_mode = target_mode

        transition_record = {
            "from_mode": previous_mode.value,
            "to_mode": target_mode.value,
            "timestamp": datetime.now(timezone.utc),
            "reason": reason,
            "user": user,
        }
        self._mode_history.append(transition_record)

        # Log transition via callback if set
        if self._log_callback:
            await self._log_callback(
                level="INFO",
                module="mode_manager",
                message=f"Mode transition: {previous_mode.value} → {target_mode.value}",
                metadata={
                    "from_mode": previous_mode.value,
                    "to_mode": target_mode.value,
                    "reason": reason,
                    "user": user,
                },
            )

        return True

    def is_execution_allowed(self) -> bool:
        """Check if order execution is allowed in current mode."""
        return self._current_mode in [
            OperationMode.DEMO,
            OperationMode.PAPER_TRADING,
            OperationMode.SEMIAUTOMATIC,
            OperationMode.AUTOMATIC,
        ]

    def is_automatic_allowed(self) -> bool:
        """Check if automatic execution is allowed."""
        return self._current_mode in [
            OperationMode.AUTOMATIC,
            OperationMode.SEMIAUTOMATIC,
        ]

    def requires_approval(self) -> bool:
        """Check if signals require manual approval."""
        return self._current_mode == OperationMode.SEMIAUTOMATIC

    def get_available_modes(self) -> List[str]:
        """Get list of modes that can be transitioned to."""
        allowed = ALLOWED_TRANSITIONS.get(self._current_mode, [])
        return [m.value for m in allowed]

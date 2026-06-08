"""Base agent class for all AI agents."""

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List


class BaseAgent(ABC):
    """Base class for all AI agents in the pipeline."""

    def __init__(self, agent_type: str):
        self.agent_type = agent_type
        self._name = f"{agent_type}_agent"

    @property
    def name(self) -> str:
        return self._name

    @abstractmethod
    async def validate(self, **kwargs) -> Dict[str, Any]:
        """
        Validate a signal or condition.
        Returns a decision dict with keys:
        - decision: str (approved/rejected/blocked/pending)
        - reason: str
        - confidence_score: float (0.0 to 1.0)
        - metadata: dict
        """
        pass

    def _make_decision(
        self,
        decision: str,
        reason: str = "",
        confidence_score: float = 1.0,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Create a standardized decision record."""
        return {
            "decision": decision,
            "reason": reason,
            "confidence_score": confidence_score,
            "metadata": metadata or {},
            "agent_type": self.agent_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

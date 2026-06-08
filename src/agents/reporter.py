"""Reporter Agent — generates periodic reports and summaries."""

from typing import Optional, Dict, Any, List
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession

from src.agents.base import BaseAgent
from src.reporting.generator import ReportGenerator
from src.logger import get_logger

logger = get_logger("reporter_agent")


class ReporterAgent(BaseAgent):
    """
    Reporter Agent — generates periodic reports (daily, weekly, monthly).
    Integrates with the ReportGenerator for PDF/HTML/JSON output.
    """

    def __init__(self):
        super().__init__("reporter")
        self._generator = ReportGenerator()

    async def validate(self, **kwargs) -> Dict[str, Any]:
        """Agent simply reports its availability."""
        return self._make_decision(
            decision="approved",
            reason="Reporter agent available",
            confidence_score=1.0,
            metadata={"available_generators": ["daily", "weekly", "monthly"]},
        )

    async def generate_report(
        self,
        report_type: str,
        session: AsyncSession,
        formats: List[str] = None,
    ) -> Dict[str, Any]:
        """Generate a report and return results."""
        formats = formats or ["json", "html"]
        try:
            result = await self._generator.generate_report(report_type, session, formats)
            logger.info(f"Report generated: {result}")
            return self._make_decision(
                decision="approved",
                reason=f"{report_type.title()} report generated successfully",
                confidence_score=1.0,
                metadata={"files": result, "formats": formats},
            )
        except Exception as e:
            logger.error(f"Report generation failed: {e}")
            return self._make_decision(
                decision="rejected",
                reason=f"Report generation failed: {str(e)}",
                confidence_score=0.0,
                metadata={"error": str(e)},
            )

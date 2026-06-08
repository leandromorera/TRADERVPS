"""News Agent — analyzes economic calendar events and classifies by impact.

FR-016 compliance:
- T1 (critical): ±30min block around scheduled event
- T2 (high): ±15min block around scheduled event
- T3 (medium): advisory only, no block
- Surprise events: unscheduled T1 events trigger automatic 60min pause
"""

from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, List

from src.agents.base import BaseAgent
from src.db.repositories import NewsEventRepository
from src.db.database import async_session_factory
from src.logger import get_logger

logger = get_logger("news_agent")

# Impact level blocking windows
IMPACT_WINDOWS = {
    "T1": 30,  # ±30 minutes block
    "T2": 15,  # ±15 minutes block
    "T3": 0,   # No block, just advisory
}

# Surprise event pause duration (minutes)
SURPRISE_PAUSE_MINUTES = 60


class NewsAgent(BaseAgent):
    """
    News Agent — classifies economic events by impact level (T1/T2/T3)
    and blocks trading during high-impact news windows.

    Also detects surprise (unscheduled T1) events and triggers auto-pause.
    """

    def __init__(self, system_state_provider=None):
        super().__init__("news")
        self._state = system_state_provider

    async def validate(self, symbol: str = "", direction: str = "", **kwargs) -> Dict[str, Any]:
        """
        Check if any news events block trading for the given symbol.
        Returns approved/blocked decision.
        """
        if not self._state:
            return self._make_decision(
                decision="approved",
                reason="No news provider available",
                confidence_score=1.0,
                metadata={"note": "System state provider not configured"},
            )

        # Get news block for this symbol
        news_block = await self._state.get_news_block_for_symbol(symbol)

        if news_block:
            impact = news_block.get("impact_level", "T3")
            window = IMPACT_WINDOWS.get(impact, 0)

            if window > 0:
                logger.warning(
                    f"News block: {news_block.get('title')} ({impact}) "
                    f"blocking {symbol} for ±{window}min"
                )
                return self._make_decision(
                    decision="blocked",
                    reason=(
                        f"High impact news '{news_block.get('title')}' "
                        f"(impact={impact}) active within ±{window}min window. "
                        f"Trading blocked for {symbol}."
                    ),
                    confidence_score=1.0,
                    metadata={
                        "news_title": news_block.get("title"),
                        "impact_level": impact,
                        "block_window_minutes": window,
                        "currency": news_block.get("currency"),
                        "event_time": news_block.get("event_time"),
                    },
                )
            else:
                # T3 — advisory only
                logger.info(f"News advisory: {news_block.get('title')} (T3) — no block")
                return self._make_decision(
                    decision="approved",
                    reason=f"News event '{news_block.get('title')}' is T3 (advisory only)",
                    confidence_score=0.9,
                    metadata={"news_title": news_block.get("title"), "impact_level": impact},
                )

        return self._make_decision(
            decision="approved",
            reason=f"No blocking news events for {symbol}",
            confidence_score=1.0,
            metadata={"symbol": symbol},
        )

    async def check_surprise_events(self) -> Optional[Dict[str, Any]]:
        """
        Check for unscheduled (surprise) news events.
        Returns blocking decision if a surprise T1 event is detected,
        triggering an automatic 60-minute pause (FR-016).

        A surprise event is an unscheduled T1-impact news item that
        was not on the economic calendar (is_scheduled=False).
        """
        if not self._state:
            return None

        # Check recent unscheduled events via DB
        async with async_session_factory() as session:
            repo = NewsEventRepository(session)
            surprises = await repo.get_recent_surprise(minutes=60)
            for event in surprises:
                if event.impact_level == "T1":
                    logger.warning(
                        f"SURPRISE EVENT: {event.title} ({event.impact_level}) — "
                        f"auto-pausing for {SURPRISE_PAUSE_MINUTES}min"
                    )
                    return self._make_decision(
                        decision="blocked",
                        reason=(
                            f"Surprise news event '{event.title}' detected. "
                            f"Auto-pausing for {SURPRISE_PAUSE_MINUTES} minutes."
                        ),
                        confidence_score=1.0,
                        metadata={
                            "news_title": event.title,
                            "impact_level": event.impact_level,
                            "pause_minutes": SURPRISE_PAUSE_MINUTES,
                            "is_surprise": True,
                        },
                    )
        return None

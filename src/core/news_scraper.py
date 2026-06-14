"""
Economic Calendar Scraper — fetches upcoming high-impact news events
from ForexFactory and stores them in the news_events table.

The NewsAgent queries this table to block trading near high-impact events.
Without this scraper the table stays empty and news blocking never fires.

Runs as a periodic background task (every 4 hours is enough — the weekly
calendar doesn't change minute by minute).
"""

import asyncio
import uuid
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Optional

import httpx
from bs4 import BeautifulSoup

from src.db.database import async_session_factory
from src.db.models import NewsEvent
from src.db.repositories import NewsEventRepository
from src.logger import get_logger

logger = get_logger("news_scraper")

# Currencies we care about (those we trade)
WATCHED_CURRENCIES = {"USD", "EUR", "GBP", "JPY", "MXN", "XAU"}

# ForexFactory impact class → our T1/T2/T3 classification
_IMPACT_MAP = {
    "high":   "T1",
    "medium": "T2",
    "low":    "T3",
    "non-economic": "T3",
    "holiday": "T3",
}

_FF_URL = "https://www.forexfactory.com/calendar"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def _parse_impact(row) -> str:
    """Extract impact level from a ForexFactory calendar table row."""
    impact_td = row.find("td", class_=lambda c: c and "calendar__impact" in c)
    if not impact_td:
        return "T3"
    span = impact_td.find("span")
    if span:
        classes = span.get("class", [])
        for cls in classes:
            cls_lower = cls.lower()
            for keyword, level in _IMPACT_MAP.items():
                if keyword in cls_lower:
                    return level
    return "T3"


def _parse_time(row, current_date: datetime) -> Optional[datetime]:
    """Parse event time from a calendar row, combining with the section date."""
    time_td = row.find("td", class_=lambda c: c and "calendar__time" in c)
    if not time_td:
        return current_date

    time_text = time_td.get_text(strip=True)
    if not time_text or time_text in ("All Day", "Tentative", ""):
        return current_date.replace(hour=0, minute=0, second=0)

    try:
        t = datetime.strptime(time_text, "%I:%M%p")  # e.g. "8:30am"
        # ForexFactory times are in US/Eastern — approximate as UTC-5 (no DST handling)
        utc_offset = timedelta(hours=5)
        event_dt = current_date.replace(
            hour=t.hour, minute=t.minute, second=0, microsecond=0
        ) + utc_offset
        return event_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return current_date.replace(tzinfo=timezone.utc)


async def _scrape_forexfactory() -> List[Dict]:
    """
    Fetch and parse the ForexFactory economic calendar.
    Returns a list of event dicts with keys: title, currency, impact_level, event_time.
    """
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=20) as client:
            resp = await client.get(_FF_URL, headers=_HEADERS)
            resp.raise_for_status()
    except Exception as exc:
        logger.error(f"ForexFactory fetch failed: {exc}")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    table = soup.find("table", class_=lambda c: c and "calendar__table" in (c or ""))
    if not table:
        logger.warning("ForexFactory: calendar table not found in response")
        return []

    events = []
    current_date = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    for row in table.find_all("tr"):
        classes = row.get("class", [])

        # Detect date header rows — they carry class "calendar__row--day-*"
        if any("calendar__row--day-" in c for c in classes):
            date_td = row.find("td", class_=lambda c: c and "calendar__date" in (c or ""))
            if date_td:
                date_text = date_td.get_text(strip=True)
                try:
                    parsed = datetime.strptime(date_text, "%a%b %d")
                    current_date = current_date.replace(
                        month=parsed.month, day=parsed.day,
                        hour=0, minute=0, second=0, microsecond=0,
                    )
                except ValueError:
                    pass
            continue

        # Event rows
        currency_td = row.find("td", class_=lambda c: c and "calendar__currency" in (c or ""))
        if not currency_td:
            continue
        currency = currency_td.get_text(strip=True).upper()
        if currency not in WATCHED_CURRENCIES:
            continue

        title_td = row.find("td", class_=lambda c: c and "calendar__event" in (c or ""))
        if not title_td:
            continue
        title = title_td.get_text(strip=True)
        if not title:
            continue

        impact_level = _parse_impact(row)
        event_time = _parse_time(row, current_date)

        events.append({
            "title": title,
            "currency": currency,
            "impact_level": impact_level,
            "event_time": event_time,
            "is_scheduled": True,
        })

    logger.info(f"ForexFactory: scraped {len(events)} events for watched currencies")
    return events


async def _upsert_events(events: List[Dict]) -> int:
    """Insert new events into news_events, skip duplicates."""
    if not events:
        return 0
    saved = 0
    async with async_session_factory() as session:
        repo = NewsEventRepository(session)
        for evt in events:
            if not evt.get("event_time") or not evt.get("impact_level"):
                continue
            # Check for existing event at same time + currency + title
            existing = await repo.find_duplicate(
                currency=evt["currency"],
                title=evt["title"],
                event_time=evt["event_time"],
            )
            if existing:
                continue
            news_event = NewsEvent(
                id=uuid.uuid4(),
                title=evt["title"],
                currency=evt["currency"],
                impact_level=evt["impact_level"],
                event_time=evt["event_time"],
                is_scheduled=evt.get("is_scheduled", True),
                actual=None,
                forecast=None,
                previous=None,
            )
            session.add(news_event)
            saved += 1
        await session.commit()
    return saved


async def _prune_old_events() -> None:
    """Remove events older than 7 days to keep the table lean."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    async with async_session_factory() as session:
        from sqlalchemy import delete
        await session.execute(
            delete(NewsEvent).where(NewsEvent.event_time < cutoff)
        )
        await session.commit()


async def refresh_calendar() -> None:
    """Fetch today's + next 7 days calendar and store in DB. Call once on startup."""
    logger.info("Refreshing economic calendar from ForexFactory...")
    events = await _scrape_forexfactory()
    saved = await _upsert_events(events)
    await _prune_old_events()
    logger.info(f"Calendar refresh complete: {saved} new events stored")


class CalendarScheduler:
    """
    Background task that refreshes the economic calendar every 4 hours.
    The ForexFactory calendar for the current week is stable — hourly
    polling is wasteful; 4 hours is a good balance.
    """

    def __init__(self, interval_hours: int = 4):
        self._interval = interval_hours * 3600
        self._running = False

    async def start(self) -> None:
        self._running = True
        logger.info(f"Calendar scheduler started (every {self._interval // 3600}h)")
        # Immediate first run
        try:
            await refresh_calendar()
        except Exception as exc:
            logger.error(f"Initial calendar fetch failed: {exc}")
        while self._running:
            await asyncio.sleep(self._interval)
            try:
                await refresh_calendar()
            except Exception as exc:
                logger.error(f"Calendar refresh failed: {exc}")

    async def stop(self) -> None:
        self._running = False

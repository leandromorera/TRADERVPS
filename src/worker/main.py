"""
Worker Service — Background async task processor.

Handles CPU-intensive and time-consuming operations that should not block
the API server:
- Backtesting execution
- Report generation (daily, weekly, monthly)
- Periodic risk calculations
- Data synchronization
- Scheduled tasks

FR-025: Required service in Docker Compose deployment with health checks.
"""

import asyncio
import os
import signal
import sys
import time
from datetime import datetime, timezone, timedelta
from typing import Optional

from src.config import settings
from src.logger import setup_logging, get_logger
from src.db.database import async_session_factory
from src.db.redis_client import redis_client

logger = get_logger("worker")


class WorkerService:
    """
    Background worker that runs periodic tasks and async jobs.
    Mimics Celery-style execution without the overhead of a full broker.
    """

    def __init__(self):
        self._running = False
        self._tasks: list = []

    async def start(self):
        """Start the worker service."""
        self._running = True
        logger.info("Worker service starting...")

        # Connect to Redis
        try:
            await redis_client.connect()
            logger.info("Worker: Redis connected")
        except Exception as e:
            logger.error(f"Worker: Redis connection failed: {e}")

        # Register periodic tasks
        self._tasks = [
            asyncio.create_task(self._run_periodic("report_daily", 3600, self._generate_daily_report)),
            asyncio.create_task(self._run_periodic("report_weekly", 3600 * 24, self._generate_weekly_report)),  # Check daily if weekly needed
            asyncio.create_task(self._run_periodic("report_monthly", 3600 * 24, self._generate_monthly_report)),  # Check daily if monthly needed
            asyncio.create_task(self._run_periodic("health_check", 60, self._health_check)),
            asyncio.create_task(self._run_periodic("sync_state", 300, self._sync_system_state)),
        ]

        logger.info(f"Worker service started with {len(self._tasks)} tasks")

        # Keep running until cancelled
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            pass
        finally:
            await self.stop()

    async def stop(self):
        """Stop the worker service gracefully."""
        self._running = False
        for task in self._tasks:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await redis_client.disconnect()
        logger.info("Worker service stopped")

    async def _run_periodic(self, name: str, interval_seconds: int, coro):
        """Run a coroutine periodically at the given interval."""
        logger.info(f"Registered periodic task '{name}' every {interval_seconds}s")
        while self._running:
            try:
                start = time.monotonic()
                logger.debug(f"Running periodic task '{name}'")
                await coro()
                elapsed = time.monotonic() - start
                logger.debug(f"Periodic task '{name}' completed in {elapsed:.2f}s")
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Periodic task '{name}' failed: {e}")
            await asyncio.sleep(interval_seconds)

    async def _generate_daily_report(self):
        """Generate daily report if not already generated today."""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        report_key = f"report:daily:{today}"
        already_done = await redis_client.get(report_key)
        if already_done:
            return

        try:
            from src.reporting.generator import ReportGenerator
            async with async_session_factory() as session:
                generator = ReportGenerator()
                result = await generator.generate_report("daily", session, formats=["json", "html"])
                logger.info(f"Daily report generated: {result}")
                # Mark as done — TTL 25 hours to cover edge cases
                await redis_client.set(report_key, True, ttl=25 * 3600)
        except Exception as e:
            logger.error(f"Failed to generate daily report: {e}")

    async def _generate_weekly_report(self):
        """Generate weekly report if not already generated this week."""
        today = datetime.now(timezone.utc)
        # Only generate on Sundays
        if today.weekday() != 6:
            return
        week_num = today.isocalendar()[1]
        report_key = f"report:weekly:{today.year}:{week_num}"
        already_done = await redis_client.get(report_key)
        if already_done:
            return

        try:
            from src.reporting.generator import ReportGenerator
            async with async_session_factory() as session:
                generator = ReportGenerator()
                result = await generator.generate_report("weekly", session, formats=["json", "html", "pdf"])
                logger.info(f"Weekly report generated: {result}")
                await redis_client.set(report_key, True, ttl=8 * 24 * 3600)
        except Exception as e:
            logger.error(f"Failed to generate weekly report: {e}")

    async def _generate_monthly_report(self):
        """Generate monthly report on the 1st of each month."""
        today = datetime.now(timezone.utc)
        if today.day != 1:
            return
        report_key = f"report:monthly:{today.year}:{today.month}"
        already_done = await redis_client.get(report_key)
        if already_done:
            return

        try:
            from src.reporting.generator import ReportGenerator
            async with async_session_factory() as session:
                generator = ReportGenerator()
                result = await generator.generate_report("monthly", session, formats=["json", "html", "pdf"])
                logger.info(f"Monthly report generated: {result}")
                await redis_client.set(report_key, True, ttl=32 * 24 * 3600)
        except Exception as e:
            logger.error(f"Failed to generate monthly report: {e}")

    async def _health_check(self):
        """Periodic health check — ensure worker is alive."""
        await redis_client.set("worker:heartbeat", {
            "status": "alive",
            "last_seen": datetime.now(timezone.utc).isoformat(),
        }, ttl=120)

    async def _sync_system_state(self):
        """Periodically sync system state to Redis."""
        try:
            from src.db.repositories import AccountRepository
            async with async_session_factory() as session:
                repo = AccountRepository(session)
                account = await repo.get_default()
                if account:
                    await redis_client.set_system_state({
                        "balance": float(account.balance) if account.balance else 0,
                        "equity": float(account.equity) if account.equity else 0,
                        "margin": float(account.margin) if account.margin else 0,
                        "free_margin": float(account.free_margin) if account.free_margin else 0,
                        "last_updated": datetime.now(timezone.utc).isoformat(),
                    })
        except Exception as e:
            logger.error(f"State sync failed: {e}")


async def main():
    """Worker entry point."""
    setup_logging()
    logger.info("=" * 60)
    logger.info("Worker Service v1.0.0")
    logger.info("=" * 60)

    worker = WorkerService()

    # Handle graceful shutdown
    shutdown_event = asyncio.Event()

    def _signal_handler():
        logger.info("Received shutdown signal")
        shutdown_event.set()

    loop = asyncio.get_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _signal_handler)
        except NotImplementedError:
            # Windows doesn't support add_signal_handler
            pass

    try:
        await asyncio.gather(
            worker.start(),
            shutdown_event.wait(),
        )
    except (asyncio.CancelledError, KeyboardInterrupt):
        pass
    finally:
        await worker.stop()
        logger.info("Worker service exited")


if __name__ == "__main__":
    asyncio.run(main())

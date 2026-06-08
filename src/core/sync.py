"""Startup synchronization — reconcile internal state with MT5 broker."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession

from src.mt5.service import MT5Service
from src.db.repositories import (
    TradeRepository, PositionRepository, SymbolRepository,
    AccountRepository, SystemLogRepository,
)
from src.db.models import Trade, Position
from src.logger import get_logger

logger = get_logger("sync")


class StartupSync:
    """
    Synchronizes internal state with MT5 broker on startup/restart.
    MT5 is the source of truth — Redis/DB state is rebuilt from broker.
    Must complete in < 30 seconds.
    """

    def __init__(self, mt5_service: MT5Service, session_factory):
        self._mt5 = mt5_service
        self._session_factory = session_factory

    async def sync_all(self) -> Dict[str, Any]:
        """
        Full synchronization: sync positions, update account info, rebuild DB state.
        Returns sync summary.
        """
        start = datetime.now(timezone.utc)
        logger.info("Starting full synchronization from MT5...")

        result = {
            "positions_synced": 0,
            "positions_added": 0,
            "positions_closed": 0,
            "errors": [],
            "elapsed_seconds": 0,
        }

        if not self._mt5.connector.is_connected:
            logger.warning("Cannot sync: MT5 not connected")
            result["errors"].append("MT5 not connected")
            return result

        try:
            async with self._session_factory() as session:
                # Get MT5 positions (source of truth)
                mt5_positions = await self._mt5.connector.get_positions()
                position_repo = PositionRepository(session)
                trade_repo = TradeRepository(session)
                symbol_repo = SymbolRepository(session)
                account_repo = AccountRepository(session)
                log_repo = SystemLogRepository(session)

                account = await account_repo.get_default()

                # Get current DB open positions
                db_positions = await position_repo.get_open()
                db_trade_ids = {p.trade_id for p in db_positions}

                # Track MT5 tickets we've seen
                mt5_tickets_seen = set()

                for mt5_pos in mt5_positions:
                    ticket = mt5_pos["ticket"]
                    mt5_tickets_seen.add(ticket)

                    # Check if trade exists in DB
                    existing_trade = await trade_repo.get_by_ticket(ticket)

                    if existing_trade:
                        # Update existing position
                        if existing_trade.status == "closed":
                            # Re-open — broker has it open
                            existing_trade.status = "open"
                            existing_trade.open_price = Decimal(str(mt5_pos["open_price"]))
                            session.add(existing_trade)

                        # Update position record
                        for db_pos in db_positions:
                            if db_pos.trade_id == existing_trade.id:
                                db_pos.current_price = Decimal(str(mt5_pos["current_price"]))
                                db_pos.sl = Decimal(str(mt5_pos["sl"])) if mt5_pos.get("sl") else None
                                db_pos.tp = Decimal(str(mt5_pos["tp"])) if mt5_pos.get("tp") else None
                                db_pos.profit_current = Decimal(str(mt5_pos["profit"]))
                                db_pos.last_update = datetime.now(timezone.utc)
                                session.add(db_pos)
                                result["positions_synced"] += 1
                                break
                    else:
                        # New trade from broker — create in DB
                        symbol_db = await symbol_repo.get_by_name(mt5_pos["symbol"])
                        if symbol_db and account:
                            new_trade = Trade(
                                id=uuid.uuid4(),
                                account_id=account.id,
                                symbol_id=symbol_db.id,
                                mt5_ticket=ticket,
                                direction=mt5_pos["type"],
                                volume=Decimal(str(mt5_pos["volume"])),
                                open_price=Decimal(str(mt5_pos["open_price"])),
                                sl=Decimal(str(mt5_pos["sl"])) if mt5_pos.get("sl") else None,
                                tp=Decimal(str(mt5_pos["tp"])) if mt5_pos.get("tp") else None,
                                status="open",
                                open_time=mt5_pos.get("open_time", datetime.now(timezone.utc)),
                            )
                            await trade_repo.save(new_trade)

                            new_position = Position(
                                id=uuid.uuid4(),
                                trade_id=new_trade.id,
                                symbol_id=symbol_db.id,
                                mt5_position=ticket,
                                direction=mt5_pos["type"],
                                volume=Decimal(str(mt5_pos["volume"])),
                                open_price=Decimal(str(mt5_pos["open_price"])),
                                current_price=Decimal(str(mt5_pos["current_price"])),
                                sl=Decimal(str(mt5_pos["sl"])) if mt5_pos.get("sl") else None,
                                tp=Decimal(str(mt5_pos["tp"])) if mt5_pos.get("tp") else None,
                                profit_current=Decimal(str(mt5_pos["profit"])),
                                open_time=mt5_pos.get("open_time", datetime.now(timezone.utc)),
                            )
                            await position_repo.save(new_position)
                            result["positions_added"] += 1

                # Close trades in DB that are no longer in MT5
                for db_pos in db_positions:
                    if db_pos.mt5_position and db_pos.mt5_position not in mt5_tickets_seen:
                        # This position was closed in MT5 — close it in DB
                        await trade_repo.close_trade(
                            db_pos.trade_id,
                            close_price=db_pos.current_price or Decimal("0"),
                            profit=db_pos.profit_current or Decimal("0"),
                            reason="closed_by_broker",
                        )
                        result["positions_closed"] += 1

                # Update account info
                account_info = await self._mt5.connector.get_account_info()
                if account_info and account:
                    await account_repo.update_balance(
                        account.id,
                        balance=Decimal(str(account_info["balance"])),
                        equity=Decimal(str(account_info["equity"])),
                        margin=Decimal(str(account_info["margin"])),
                        free_margin=Decimal(str(account_info["free_margin"])),
                    )

                await log_repo.log(
                    "INFO", "sync",
                    f"Startup sync completed: {result['positions_synced']} synced, "
                    f"{result['positions_added']} added, {result['positions_closed']} closed",
                    metadata=result,
                )

        except Exception as e:
            logger.error(f"Sync error: {e}")
            result["errors"].append(str(e))

        elapsed = (datetime.now(timezone.utc) - start).total_seconds()
        result["elapsed_seconds"] = round(elapsed, 2)
        logger.info(f"Synchronization completed in {elapsed:.1f}s: {result}")

        return result

"""3-layer validation pipeline: Analyst → News → Risk."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, Dict, Any, List
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.core.mode_manager import ModeManager, OperationMode
from src.core.blocking_conditions import BlockingConditionsChecker, BlockingConditionResult
from src.core.system_state import SystemStateProvider
from src.agents.base import BaseAgent
from src.agents.analyst import AnalystAgent
from src.agents.news import NewsAgent
from src.agents.risk import RiskAgent
from src.strategies.base import SignalResult
from src.db.models import Signal, AgentDecision, Trade, Position, RiskEvent
from src.db.repositories import (
    SignalRepository, AgentDecisionRepository, TradeRepository,
    PositionRepository, AccountRepository, SymbolRepository,
    StrategyConfigRepository, SystemLogRepository, RiskEventRepository,
)
from src.logger import get_logger

logger = get_logger("pipeline")


class PipelineError(Exception):
    """Pipeline processing error."""
    pass


class ValidationPipeline:
    """
    Mandatory 3-stage validation pipeline:
    Stage 1: Technical Analyst — validates strategy signal
    Stage 2: News Agent — checks economic calendar + surprise events
    Stage 3: Risk Agent — validates risk parameters and blocking conditions

    Every signal MUST pass all 3 stages before execution (FR-004).
    Surprise events (FR-016) are checked during the news stage.
    """

    def __init__(
        self,
        mode_manager: ModeManager,
        system_state: SystemStateProvider,
        mt5_service=None,
    ):
        self._mode_manager = mode_manager
        self._state = system_state
        self._mt5 = mt5_service
        self._blocking_checker = BlockingConditionsChecker(system_state)

        # Initialize agents
        self._analyst_agent = AnalystAgent()
        self._news_agent = NewsAgent(system_state)
        self._risk_agent = RiskAgent(system_state, mode_manager)

    async def process_signal(
        self,
        signal_result: SignalResult,
        strategy_config: Dict[str, Any],
        session: AsyncSession,
    ) -> Dict[str, Any]:
        """
        Process a signal through the full 3-stage pipeline.
        Returns the pipeline result with all agent decisions.
        """
        trace_id = str(uuid.uuid4())
        logger.info(
            f"Pipeline processing signal: {signal_result.symbol} "
            f"{signal_result.direction} from {signal_result.strategy_name}",
            trace_id=trace_id,
        )

        # Create repositories
        signal_repo = SignalRepository(session)
        agent_decision_repo = AgentDecisionRepository(session)
        symbol_repo = SymbolRepository(session)
        strategy_repo = StrategyConfigRepository(session)
        system_log_repo = SystemLogRepository(session)
        risk_event_repo = RiskEventRepository(session)

        # Get DB entities
        symbol_db = await symbol_repo.get_by_name(signal_result.symbol)
        if not symbol_db:
            raise PipelineError(f"Symbol {signal_result.symbol} not found in database")

        strategy_db = await strategy_repo.get_by_id(signal_result.strategy_id)
        if not strategy_db:
            raise PipelineError(f"Strategy {signal_result.strategy_id} not found in database")

        # Create signal record
        signal = Signal(
            id=uuid.uuid4(),
            strategy_id=strategy_db.id,
            symbol_id=symbol_db.id,
            direction=signal_result.direction,
            entry_price=Decimal(str(signal_result.entry_price)),
            sl=Decimal(str(signal_result.stop_loss)) if signal_result.stop_loss else None,
            tp=Decimal(str(signal_result.take_profit)) if signal_result.take_profit else None,
            lot_size=Decimal(str(signal_result.lot_size)),
            signal_timestamp=datetime.now(timezone.utc),
            status="pending",
            validation_result={},
        )
        signal = await signal_repo.save(signal)

        pipeline_result = {
            "signal_id": str(signal.id),
            "symbol": signal_result.symbol,
            "direction": signal_result.direction,
            "entry_price": float(signal_result.entry_price),
            "stop_loss": float(signal_result.stop_loss) if signal_result.stop_loss else None,
            "lot_size": float(signal_result.lot_size),
            "stages": [],
            "approved": False,
            "final_decision": "rejected",
        }

        # --- STAGE 1: Technical Analyst ---
        logger.info(f"Stage 1: Technical Analyst — {signal_result.strategy_name}", trace_id=trace_id)
        analyst_decision = await self._analyst_agent.validate(signal_result, strategy_config)

        # Determine severity from analyst decision metadata
        analyst_severity = analyst_decision.get("metadata", {}).get("severity", "info")
        if analyst_decision["decision"] == "rejected":
            analyst_severity = "critical"
        elif analyst_decision["decision"] == "blocked":
            analyst_severity = "warning"

        analyst_record = AgentDecision(
            id=uuid.uuid4(),
            agent_type="analyst",
            signal_id=signal.id,
            decision=analyst_decision["decision"],
            reason=analyst_decision.get("reason", ""),
            confidence_score=Decimal(str(analyst_decision.get("confidence_score", 0))),
            severity=analyst_severity,
            metadata_=analyst_decision.get("metadata", {}),
            created_at=datetime.now(timezone.utc),
        )
        await agent_decision_repo.save(analyst_record)

        pipeline_result["stages"].append({
            "agent": "analyst",
            "decision": analyst_decision["decision"],
            "reason": analyst_decision.get("reason", ""),
            "confidence_score": analyst_decision.get("confidence_score", 0),
            "severity": analyst_severity,
        })

        if analyst_decision["decision"] == "rejected":
            await signal_repo.update_status(signal.id, "rejected", {"analyst_rejection": analyst_decision.get("reason", "")})
            pipeline_result["final_decision"] = "rejected"
            pipeline_result["approved"] = False
            await system_log_repo.log("INFO", "pipeline", f"Signal {signal.id} rejected by Analyst: {analyst_decision.get('reason', '')}")
            return pipeline_result

        # --- STAGE 2: News Agent ---
        logger.info(f"Stage 2: News Agent — checking calendar for {signal_result.symbol}", trace_id=trace_id)
        news_decision = await self._news_agent.validate(
            symbol=signal_result.symbol,
            direction=signal_result.direction,
        )

        # Also check for surprise events (FR-016)
        surprise_decision = await self._news_agent.check_surprise_events()
        if surprise_decision and surprise_decision["decision"] == "blocked":
            logger.warning(
                f"Surprise event detected for {signal_result.symbol}: "
                f"{surprise_decision.get('reason', '')}",
                trace_id=trace_id,
            )
            # A surprise event overrides the normal news decision
            news_decision = surprise_decision

        # Determine severity for news decision
        news_severity = news_decision.get("metadata", {}).get("severity", "info")
        if news_decision["decision"] == "blocked":
            news_severity = "critical"
        elif news_decision.get("metadata", {}).get("impact_level") == "T1":
            news_severity = "critical"
        elif news_decision.get("metadata", {}).get("impact_level") == "T2":
            news_severity = "warning"

        news_record = AgentDecision(
            id=uuid.uuid4(),
            agent_type="news",
            signal_id=signal.id,
            decision=news_decision["decision"],
            reason=news_decision.get("reason", ""),
            confidence_score=Decimal(str(news_decision.get("confidence_score", 1.0))),
            severity=news_severity,
            metadata_=news_decision.get("metadata", {}),
            created_at=datetime.now(timezone.utc),
        )
        await agent_decision_repo.save(news_record)

        pipeline_result["stages"].append({
            "agent": "news",
            "decision": news_decision["decision"],
            "reason": news_decision.get("reason", ""),
            "confidence_score": news_decision.get("confidence_score", 1.0),
            "severity": news_severity,
        })

        if news_decision["decision"] == "blocked":
            await signal_repo.update_status(signal.id, "rejected", {"news_block": news_decision.get("reason", "")})
            pipeline_result["final_decision"] = "blocked_by_news"
            pipeline_result["approved"] = False

            # Log risk event
            risk_event = RiskEvent(
                id=uuid.uuid4(),
                event_type="news_block",
                severity=news_severity,
                description=news_decision.get("reason", "News event blocking trade"),
                metadata_={"signal_id": str(signal.id), "symbol": signal_result.symbol},
            )
            await risk_event_repo.save(risk_event)

            await system_log_repo.log("WARN", "pipeline", f"Signal {signal.id} blocked by News: {news_decision.get('reason', '')}")
            return pipeline_result

        # --- STAGE 3: Risk Agent ---
        logger.info(f"Stage 3: Risk Agent — validating risk for {signal_result.symbol}", trace_id=trace_id)

        # Run blocking conditions
        blocking_result = await self._blocking_checker.check_all(
            symbol=signal_result.symbol,
            direction=signal_result.direction,
            lot_size=Decimal(str(signal_result.lot_size)),
            stop_loss=float(signal_result.stop_loss) if signal_result.stop_loss else None,
            strategy_type=signal_result.strategy_name,
            strategy_id=signal_result.strategy_id,
        )

        risk_decision = await self._risk_agent.validate(
            signal_result=signal_result,
            blocking_result=blocking_result,
            account_balance=Decimal(str(settings.initial_balance)),
        )

        # Determine severity from risk decision
        risk_severity = risk_decision.get("metadata", {}).get("severity", "info")
        if risk_severity == "CRITICAL":
            risk_severity = "critical"
        elif risk_decision["decision"] == "rejected":
            risk_severity = "critical"
        elif risk_decision["decision"] == "blocked":
            risk_severity = "warning"
        else:
            risk_severity = "info"

        risk_record = AgentDecision(
            id=uuid.uuid4(),
            agent_type="risk",
            signal_id=signal.id,
            decision=risk_decision["decision"],
            reason=risk_decision.get("reason", ""),
            confidence_score=Decimal(str(risk_decision.get("confidence_score", 1.0))),
            severity=risk_severity,
            metadata_={**risk_decision.get("metadata", {}), "blocking_conditions": blocking_result.to_dict()},
            created_at=datetime.now(timezone.utc),
        )
        await agent_decision_repo.save(risk_record)

        pipeline_result["stages"].append({
            "agent": "risk",
            "decision": risk_decision["decision"],
            "reason": risk_decision.get("reason", ""),
            "confidence_score": risk_decision.get("confidence_score", 1.0),
            "severity": risk_severity,
            "blocking_conditions": blocking_result.to_dict(),
        })

        # Check semiautomatic mode — requires user approval
        if self._mode_manager.requires_approval():
            pipeline_result["final_decision"] = "pending_approval"
            pipeline_result["approved"] = False
            await signal_repo.update_status(signal.id, "pending", {"requires_approval": True})
            await system_log_repo.log("INFO", "pipeline", f"Signal {signal.id} pending user approval (semiautomatic mode)")
            return pipeline_result

        if blocking_result.blocked:
            await signal_repo.update_status(signal.id, "rejected", {"blocking_conditions": blocking_result.to_dict()})
            pipeline_result["final_decision"] = "blocked_by_risk"
            pipeline_result["approved"] = False
            await system_log_repo.log("WARN", "pipeline", f"Signal {signal.id} blocked by Risk: {', '.join(blocking_result.reasons)}")
            return pipeline_result

        if risk_decision["decision"] == "rejected":
            await signal_repo.update_status(signal.id, "rejected", {"risk_rejection": risk_decision.get("reason", "")})
            pipeline_result["final_decision"] = "rejected"
            pipeline_result["approved"] = False
            await system_log_repo.log("WARN", "pipeline", f"Signal {signal.id} rejected by Risk: {risk_decision.get('reason', '')}")
            return pipeline_result

        # --- ALL STAGES APPROVED ---
        await signal_repo.update_status(signal.id, "approved", {"pipeline_result": pipeline_result})
        pipeline_result["final_decision"] = "approved"
        pipeline_result["approved"] = True
        await system_log_repo.log("INFO", "pipeline", f"Signal {signal.id} approved by all 3 stages")

        return pipeline_result

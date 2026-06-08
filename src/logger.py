"""Logging configuration for the trading system."""

import sys
import json
import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, Any

from loguru import logger

from src.config import settings


def serialize_record(record) -> str:
    """Serialize log record as JSON for structured logging."""
    subset = {
        "timestamp": datetime.fromtimestamp(record["time"].timestamp(), tz=timezone.utc).isoformat(),
        "level": record["level"].name,
        "module": record["name"],
        "function": record["function"],
        "line": record["line"],
        "message": record["message"],
        "trace_id": record.get("extra", {}).get("trace_id", None),
        "correlation_id": record.get("extra", {}).get("correlation_id", None),
        "metadata": record.get("extra", {}).get("metadata", None),
    }
    # Remove None values
    subset = {k: v for k, v in subset.items() if v is not None}
    return json.dumps(subset)


def setup_logging():
    """Configure logging based on application config."""
    logger.remove()

    log_level = settings.log_level.upper() if hasattr(settings, 'log_level') else "INFO"

    fmt = (
        "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
        "<level>{level: <8}</level> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
        "<level>{message}</level>"
    )

    # Console handler
    logger.add(
        sys.stdout,
        format=fmt,
        level=log_level,
        colorize=True,
    )

    # File handler
    logger.add(
        "logs/trader_{time:YYYY-MM-DD}.log",
        format=fmt,
        level=log_level,
        rotation="1 day",
        retention="30 days",
        compression="gz",
    )

    # Error file handler
    logger.add(
        "logs/errors_{time:YYYY-MM-DD}.log",
        format=fmt,
        level="ERROR",
        rotation="1 day",
        retention="90 days",
        compression="gz",
    )

    return logger


def get_logger(name: str, trace_id: Optional[str] = None, correlation_id: Optional[str] = None):
    """Get a logger instance with contextual information."""
    log = logger.bind(
        name=name,
        trace_id=trace_id or str(uuid.uuid4()),
        correlation_id=correlation_id,
    )
    return log

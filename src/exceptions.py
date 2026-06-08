"""Custom exceptions for the trading system."""

from typing import Optional, Dict, Any


class TraderBaseError(Exception):
    """Base exception for all trading system errors."""

    def __init__(self, message: str, code: str = "UNKNOWN_ERROR", metadata: Optional[Dict[str, Any]] = None):
        self.message = message
        self.code = code
        self.metadata = metadata or {}
        super().__init__(self.message)


class MT5ConnectionError(TraderBaseError):
    """MetaTrader 5 connection failure."""

    def __init__(self, message: str = "MT5 connection failed", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, code="MT5_CONNECTION_ERROR", metadata=metadata)


class MT5ExecutionError(TraderBaseError):
    """Order execution failure in MT5."""

    def __init__(self, message: str = "Order execution failed", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, code="MT5_EXECUTION_ERROR", metadata=metadata)


class MT5TimeoutError(TraderBaseError):
    """MT5 operation timeout."""

    def __init__(self, message: str = "MT5 operation timed out", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, code="MT5_TIMEOUT_ERROR", metadata=metadata)


class ValidationError(TraderBaseError):
    """Signal validation failed."""

    def __init__(self, message: str, reason: str = "GENERIC", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, code="VALIDATION_ERROR", metadata={**(metadata or {}), "reason": reason})


class RiskLimitExceeded(ValidationError):
    """Risk limit exceeded for a trade."""

    def __init__(self, message: str = "Risk limit exceeded", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, reason="RISK_LIMIT_EXCEEDED", metadata=metadata)


class SpreadOutOfBounds(ValidationError):
    """Spread exceeds configured limits."""

    def __init__(self, message: str = "Spread out of bounds", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, reason="SPREAD_OUT_OF_BOUNDS", metadata=metadata)


class DrawdownLimitExceeded(ValidationError):
    """Drawdown exceeds configured limit."""

    def __init__(self, message: str = "Drawdown limit exceeded", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, reason="DRAWDOWN_LIMIT_EXCEEDED", metadata=metadata)


class DailyLossExceeded(ValidationError):
    """Daily loss limit exceeded."""

    def __init__(self, message: str = "Daily loss limit exceeded", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, reason="DAILY_LOSS_EXCEEDED", metadata=metadata)


class StopLossNotDefined(ValidationError):
    """Stop loss not defined for a trade."""

    def __init__(self, message: str = "Stop loss not defined", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, reason="STOP_LOSS_NOT_DEFINED", metadata=metadata)


class NoConnectionError(ValidationError):
    """No MT5 connection available."""

    def __init__(self, message: str = "No MT5 connection", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, reason="NO_CONNECTION", metadata=metadata)


class NewsBlockError(ValidationError):
    """News event blocking trade."""

    def __init__(self, message: str = "News event blocking trade", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, reason="NEWS_BLOCK", metadata=metadata)


class StrategyNotApproved(ValidationError):
    """Strategy has not passed backtesting."""

    def __init__(self, message: str = "Strategy not backtested", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, reason="STRATEGY_NOT_APPROVED", metadata=metadata)


class ModeBlockError(ValidationError):
    """Operation mode blocks execution."""

    def __init__(self, message: str = "Mode blocks execution", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, reason="MODE_BLOCK", metadata=metadata)


class LowLiquidityError(ValidationError):
    """Low liquidity detected."""

    def __init__(self, message: str = "Low liquidity detected", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, reason="LOW_LIQUIDITY", metadata=metadata)


class SignalConflictError(ValidationError):
    """Conflicting signals for the same symbol."""

    def __init__(self, message: str = "Signal conflict detected", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, reason="SIGNAL_CONFLICT", metadata=metadata)


class EmergencyStopError(TraderBaseError):
    """Emergency stop activated."""

    def __init__(self, message: str = "Emergency stop activated", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, code="EMERGENCY_STOP", metadata=metadata)


class BacktestError(TraderBaseError):
    """Backtesting failed."""

    def __init__(self, message: str = "Backtest failed", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, code="BACKTEST_ERROR", metadata=metadata)


class ConfigurationError(TraderBaseError):
    """Configuration error."""

    def __init__(self, message: str = "Configuration error", metadata: Optional[Dict[str, Any]] = None):
        super().__init__(message, code="CONFIGURATION_ERROR", metadata=metadata)

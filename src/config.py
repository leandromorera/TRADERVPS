"""Application configuration using pydantic-settings."""

import os
from typing import Optional
from pydantic_settings import BaseSettings
from pydantic import Field, validator


class Settings(BaseSettings):
    # App
    app_name: str = "Trader AI System"
    debug: bool = False
    log_level: str = "INFO"

    # MT5 Credentials
    mt5_server: str = "MetaQuotes-Demo"
    mt5_login: int = 108028173
    mt5_trading_password: str = "U*5aAlYr"
    mt5_readonly_password: str = "@6ZlQdHu"

    # MT5 Linux bridge (mt5linux — set MT5_BRIDGE_HOST to your Windows machine IP)
    mt5_bridge_host: str = "127.0.0.1"
    mt5_bridge_port: int = 18812

    # Database
    postgres_user: str = "trader"
    postgres_password: str = "trader_secret_2024"
    postgres_db: str = "trader_db"
    postgres_host: str = "db"
    postgres_port: int = 5432
    database_url: Optional[str] = None

    @validator("database_url", pre=True)
    def assemble_db_url(cls, v: Optional[str], values: dict) -> str:
        if v:
            return v
        return (
            f"postgresql+asyncpg://{values.get('postgres_user', 'trader')}:"
            f"{values.get('postgres_password', 'trader_secret_2024')}@"
            f"{values.get('postgres_host', 'db')}:{values.get('postgres_port', 5432)}/"
            f"{values.get('postgres_db', 'trader_db')}"
        )

    # Redis
    redis_host: str = "redis"
    redis_port: int = 6379
    redis_password: str = "redis_secret_2024"
    redis_url: Optional[str] = None

    @validator("redis_url", pre=True)
    def assemble_redis_url(cls, v: Optional[str], values: dict) -> str:
        if v:
            return v
        return (
            f"redis://:{values.get('redis_password', 'redis_secret_2024')}@"
            f"{values.get('redis_host', 'redis')}:{values.get('redis_port', 6379)}/0"
        )

    # JWT
    jwt_secret: str = "your-jwt-secret-key-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_hours: int = 24
    jwt_refresh_token_expire_hours: int = 168

    # Risk Parameters
    risk_per_trade: float = 1.0
    max_daily_loss_pct: float = 5.0
    max_weekly_loss_pct: float = 10.0
    max_positions_open: int = 10
    max_positions_per_day: int = 20
    initial_balance: float = 100000.00

    # Rate Limiting
    rate_limit_requests: int = 100
    rate_limit_window_seconds: int = 60

    # WebSocket
    ws_heartbeat_interval: int = 5
    ws_heartbeat_timeout: int = 15

    # MT5 Connection
    mt5_reconnect_base_delay: int = 1
    mt5_reconnect_max_delay: int = 30
    mt5_reconnect_attempts: int = 5
    mt5_heartbeat_interval: int = 5

    # Backtesting
    backtest_min_trades: int = 50
    backtest_min_profit_factor: float = 1.2
    backtest_max_drawdown: float = 20.0
    backtest_timeout_seconds: int = 300

    # Market Data Provider
    # Options: 'oanda' (real-time, free) | 'twelvedata' (~5s delay, 800 credits/day free) | 'yfinance' (15-min delay)
    data_provider: str = "yfinance"

    # OANDA v20 API (get free practice account at oanda.com)
    oanda_api_key: Optional[str] = None
    oanda_account_id: Optional[str] = None
    oanda_practice: bool = True  # True = practice account, False = live

    # Twelve Data API (free tier at twelvedata.com — 800 credits/day)
    twelvedata_api_key: Optional[str] = None

    class Config:
        env_file = ".env"
        case_sensitive = False
        extra = "ignore"


settings = Settings()

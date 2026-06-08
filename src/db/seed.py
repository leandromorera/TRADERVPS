"""Database seeding with default demo account and symbols."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy.ext.asyncio import AsyncSession
from src.db.models import Account, Symbol, StrategyConfig


async def seed_database(session: AsyncSession):
    """Seed default demo account and symbols."""
    # Check if default account exists
    from sqlalchemy import select
    result = await session.execute(
        select(Account).where(Account.login == 108028173).limit(1)
    )
    if result.scalar_one_or_none():
        return  # Already seeded

    # Create default demo account
    account = Account(
        id=uuid.uuid4(),
        broker="MetaQuotes Ltd.",
        server="MetaQuotes-Demo",
        login=108028173,
        account_type="demo",
        balance=Decimal("100000.00"),
        equity=Decimal("100000.00"),
        margin=Decimal("0.00"),
        free_margin=Decimal("100000.00"),
        currency="USD",
        account_type_detail="Forex Netting",
        risk_per_trade=Decimal("1.0"),
        max_daily_loss=Decimal("5.0"),
        max_weekly_loss=Decimal("10.0"),
        max_positions_open=10,
        max_positions_per_day=20,
        trading_password="U*5aAlYr",
        readonly_password="@6ZlQdHu",
    )
    session.add(account)

    # Create symbols
    symbols_data = [
        ("EURUSD", 5, Decimal("0.00001"), Decimal("0.00010"), Decimal("30"), Decimal("0.01"), Decimal("100.0"), Decimal("0.01"), Decimal("1.0"), Decimal("50000.0")),
        ("GBPUSD", 5, Decimal("0.00001"), Decimal("0.00012"), Decimal("35"), Decimal("0.01"), Decimal("100.0"), Decimal("0.01"), Decimal("1.0"), Decimal("50000.0")),
        ("USDJPY", 3, Decimal("0.001"), Decimal("0.002"), Decimal("30"), Decimal("0.01"), Decimal("100.0"), Decimal("0.01"), Decimal("1.0"), Decimal("50000.0")),
        ("XAUUSD", 2, Decimal("0.01"), Decimal("0.05"), Decimal("80"), Decimal("0.01"), Decimal("50.0"), Decimal("0.01"), Decimal("10.0"), Decimal("100000.0")),
        ("USDMXN", 4, Decimal("0.0001"), Decimal("0.005"), Decimal("150"), Decimal("0.01"), Decimal("50.0"), Decimal("0.01"), Decimal("0.1"), Decimal("30000.0")),
    ]

    symbols = []
    for name, digits, pip_val, spread_avg, spread_max, min_lot, max_lot, lot_step, margin_req, max_exp in symbols_data:
        sym = Symbol(
            id=uuid.uuid4(),
            name=name,
            digits=digits,
            spread_current=spread_avg,
            spread_average=spread_avg,
            spread_max_allowed=spread_max,
            min_lot=min_lot,
            max_lot=max_lot,
            lot_step=lot_step,
            pip_value=pip_val,
            margin_required=margin_req,
            max_exposure=max_exp,
            is_active=True,
        )
        session.add(sym)
        symbols.append(sym)

    await session.flush()

    # Create default strategies
    strategies = [
        {
            "name": "EMA Crossover 20/50",
            "type": "ema_crossover",
            "parameters": {"fast_period": 20, "slow_period": 50, "signal_period": 9},
            "filters": {"min_atr": 0.0001, "max_spread_multiplier": 2.0, "trading_hours": {"start": "00:00", "end": "23:59"}},
            "priority": 5,
            "symbols": ["EURUSD", "GBPUSD", "USDJPY"],
            "timeframes": ["M15", "H1"],
        },
        {
            "name": "RSI + Trend",
            "type": "rsi_trend",
            "parameters": {"rsi_period": 14, "oversold": 30, "overbought": 70, "ema_trend": 200},
            "filters": {"min_atr": 0.0001, "max_spread_multiplier": 2.0},
            "priority": 4,
            "symbols": ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD"],
            "timeframes": ["M15", "H1", "H4"],
        },
        {
            "name": "MACD",
            "type": "macd",
            "parameters": {"fast_period": 12, "slow_period": 26, "signal_period": 9},
            "filters": {"min_atr": 0.0001, "max_spread_multiplier": 2.0},
            "priority": 3,
            "symbols": ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "USDMXN"],
            "timeframes": ["M15", "H1"],
        },
        {
            "name": "Bollinger Bands",
            "type": "bollinger",
            "parameters": {"period": 20, "std_dev": 2.0},
            "filters": {"min_atr": 0.0001, "max_spread_multiplier": 2.0},
            "priority": 2,
            "symbols": ["EURUSD", "GBPUSD", "USDJPY"],
            "timeframes": ["M15", "H1"],
        },
        {
            "name": "Breakout",
            "type": "breakout",
            "parameters": {"lookback_period": 20, "breakout_multiplier": 0.5},
            "filters": {"min_atr": 0.0002, "max_spread_multiplier": 2.0},
            "priority": 2,
            "symbols": ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD"],
            "timeframes": ["M15", "H1"],
        },
        {
            "name": "Mean Reversion",
            "type": "mean_reversion",
            "parameters": {"lookback_period": 20, "entry_std_dev": 2.0, "take_profit_std_dev": 0.5},
            "filters": {"min_atr": 0.0001, "max_spread_multiplier": 1.5},
            "priority": 1,
            "symbols": ["EURUSD", "GBPUSD", "USDJPY"],
            "timeframes": ["M15", "H1"],
        },
        {
            "name": "Price Action",
            "type": "price_action",
            "parameters": {"lookback_candles": 5, "pattern_strength": 0.7},
            "filters": {"min_atr": 0.0001, "max_spread_multiplier": 2.0},
            "priority": 3,
            "symbols": ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "USDMXN"],
            "timeframes": ["M15", "H1", "H4"],
        },
    ]

    for s in strategies:
        strategy = StrategyConfig(
            id=uuid.uuid4(),
            name=s["name"],
            type=s["type"],
            parameters=s["parameters"],
            filters=s["filters"],
            priority=s["priority"],
            symbols=s["symbols"],
            timeframes=s["timeframes"],
            is_active=True,
            is_backtested=False,
        )
        session.add(strategy)

    await session.commit()

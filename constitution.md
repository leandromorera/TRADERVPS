# Constitution - Sistema de Trading Algorítmico Multi-Agente

## Core Principles

### P1: Security First
- Every trade MUST pass through all 3 validation layers (Analyst → News → Risk)
- No trade without stop loss
- Emergency stop must always be accessible
- All decisions must be auditable

### P2: Zero Trust Trading
- Validate every signal regardless of source
- Never assume MT5 connection is stable
- Always verify risk limits before execution
- Log every decision with full traceability

### P3: Fail Safe
- On connection loss → exponential backoff → auto-pause
- On spread anomaly → reject signal
- On drawdown limit → close positions, block trading
- On critical error → emergency mode

### P4: Data Integrity
- Every tick, signal, trade, and decision is persisted
- timestamps are UNIX UTC
- UUIDs for all entities
- Immutable audit log

### P5: Operational Modes
- demo: Full simulation with MT5 demo account
- paper_trading: Simulated execution, real market data
- semiautomatic: System generates signals, user approves
- automatic: Full auto-trading with all validations
- emergency: Kill switch - close all, block new trades
- paused: Stop new signals, keep positions open

### P6: Quality Gates for Strategies
- Must pass backtesting: ≥50 trades, PF > 1.2, DD < 20%
- No untested strategy goes to automatic mode
- Strategy conflicts resolved by priority

## Non-Negotiable Constraints

1. The 3-layer validation pipeline is MANDATORY for every trade
2. Emergency button MUST work in < 5 seconds total
3. All agent decisions must be logged
4. No trade execution without stop loss
5. System must handle all 8 edge cases from spec

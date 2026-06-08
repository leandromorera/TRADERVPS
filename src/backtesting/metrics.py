"""Backtest metrics calculator — computes performance metrics from trade results."""

import numpy as np
from typing import List, Dict, Any


class BacktestMetricsCalculator:
    """
    Calculates performance metrics from backtest trade results.
    Metrics: win rate, profit factor, Sharpe ratio, max drawdown,
    total P&L, avg profit, avg loss, max consecutive losses.
    """

    def calculate(self, trades: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Calculate all performance metrics from a list of trades.
        Each trade dict must have a 'profit' key (float).
        """
        if not trades:
            return {
                "total_trades": 0,
                "win_rate": 0.0,
                "profit_factor": 0.0,
                "sharpe_ratio": 0.0,
                "max_drawdown": 0.0,
                "total_pnl": 0.0,
                "avg_profit": 0.0,
                "avg_loss": 0.0,
                "max_consecutive_losses": 0,
            }

        profits = np.array([t.get("profit", 0) for t in trades])
        total_trades = len(trades)

        # Win rate
        winning_trades = profits[profits > 0]
        losing_trades = profits[profits < 0]
        win_rate = (len(winning_trades) / total_trades) * 100 if total_trades > 0 else 0.0

        # Profit factor
        total_wins = np.sum(winning_trades) if len(winning_trades) > 0 else 0
        total_losses = abs(np.sum(losing_trades)) if len(losing_trades) > 0 else 0
        profit_factor = float(total_wins / total_losses) if total_losses > 0 else float('inf')

        # Total P&L
        total_pnl = float(np.sum(profits))

        # Average profit/loss
        avg_profit = float(np.mean(winning_trades)) if len(winning_trades) > 0 else 0.0
        avg_loss = float(np.mean(losing_trades)) if len(losing_trades) > 0 else 0.0

        # Max consecutive losses
        max_consecutive_losses = self._max_consecutive_losses(profits)

        # Max drawdown
        max_drawdown = self._max_drawdown(profits)

        # Sharpe ratio (assuming 0% risk-free rate)
        sharpe_ratio = self._sharpe_ratio(profits)

        return {
            "total_trades": total_trades,
            "win_rate": round(win_rate, 2),
            "profit_factor": round(profit_factor, 2) if profit_factor != float('inf') else 999.99,
            "sharpe_ratio": round(sharpe_ratio, 4),
            "max_drawdown": round(max_drawdown, 2),
            "total_pnl": round(total_pnl, 2),
            "avg_profit": round(avg_profit, 2),
            "avg_loss": round(avg_loss, 2),
            "max_consecutive_losses": max_consecutive_losses,
        }

    def _max_consecutive_losses(self, profits: np.ndarray) -> int:
        """Calculate maximum consecutive losing trades."""
        max_consec = 0
        current_consec = 0
        for p in profits:
            if p < 0:
                current_consec += 1
                max_consec = max(max_consec, current_consec)
            else:
                current_consec = 0
        return max_consec

    def _max_drawdown(self, profits: np.ndarray) -> float:
        """Calculate maximum drawdown as percentage."""
        if len(profits) == 0:
            return 0.0

        cumulative = np.cumsum(profits)
        running_max = np.maximum.accumulate(cumulative)
        drawdowns = cumulative - running_max

        # Only count negative drawdowns
        if len(drawdowns) == 0 or np.max(drawdowns) >= 0:
            return 0.0

        # Convert to percentage relative to peak
        peak = running_max[np.argmin(drawdowns)]
        if peak > 0:
            max_dd = abs(float(np.min(drawdowns)) / peak) * 100
        else:
            max_dd = abs(float(np.min(drawdowns)))

        return max_dd

    def _sharpe_ratio(self, profits: np.ndarray) -> float:
        """Calculate annualized Sharpe ratio."""
        if len(profits) < 2:
            return 0.0

        returns = profits / (abs(profits).mean() if profits.mean() != 0 else 1)
        mean_return = np.mean(returns)
        std_return = np.std(returns, ddof=1)

        if std_return == 0:
            return 0.0

        # Annualize (assuming ~252 trading days, ~252 trades per year for daily)
        sharpe = (mean_return / std_return) * np.sqrt(252)
        return float(sharpe)


class BacktestValidator:
    """
    Validates backtest results against minimum requirements.
    Requirements: ≥50 trades, PF > 1.2, DD < 20%
    """

    @staticmethod
    def is_approved(metrics: Dict[str, Any]) -> bool:
        """Check if backtest meets minimum requirements."""
        required_trades = 50
        min_profit_factor = 1.2
        max_drawdown = 20.0

        if metrics["total_trades"] < required_trades:
            return False
        if metrics["profit_factor"] <= min_profit_factor:
            return False
        if metrics["max_drawdown"] >= max_drawdown:
            return False

        return True

    @staticmethod
    def get_fail_reasons(metrics: Dict[str, Any]) -> List[str]:
        """Get list of reasons why backtest failed validation."""
        reasons = []
        if metrics["total_trades"] < 50:
            reasons.append(f"Insufficient trades: {metrics['total_trades']}/50")
        if metrics["profit_factor"] <= 1.2:
            reasons.append(f"Profit factor too low: {metrics['profit_factor']:.2f} (min 1.2)")
        if metrics["max_drawdown"] >= 20.0:
            reasons.append(f"Max drawdown too high: {metrics['max_drawdown']:.1f}% (max 20%)")
        return reasons

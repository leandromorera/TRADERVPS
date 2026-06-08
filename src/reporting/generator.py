"""Report generator — PDF, HTML, JSON exportable reports.

Generates periodic reports (daily, weekly, monthly) with comparative analysis
by strategy, symbol, and timeframe (FR-017). Fetches real data from PostgreSQL
including closed trades, agent decisions, signals, risk events, and backtest results.
"""

import json
import os
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Optional, Dict, Any, List
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.repositories import (
    TradeRepository, AccountRepository, SignalRepository,
    AgentDecisionRepository, RiskEventRepository,
    StrategyConfigRepository, BacktestResultRepository,
    SymbolRepository,
)
from src.logger import get_logger

logger = get_logger("reporting")

# Report output directory
REPORT_DIR = "reports"


class ReportGenerator:
    """
    Generates periodic reports (daily, weekly, monthly) in PDF, HTML, and JSON.
    Includes comparative analysis by strategy, symbol, and timeframe (FR-017).
    """

    def __init__(self):
        os.makedirs(REPORT_DIR, exist_ok=True)

    async def generate_report(
        self,
        report_type: str,  # "daily", "weekly", "monthly"
        session: AsyncSession,
        formats: List[str] = None,
    ) -> Dict[str, str]:
        """
        Generate a report and return paths to generated files.
        formats: list of "json", "html", "pdf" (default: all three)
        """
        formats = formats or ["json", "html", "pdf"]
        report_data = await self._collect_report_data(report_type, session)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        results = {}

        if "json" in formats:
            path = f"{REPORT_DIR}/{report_type}_report_{timestamp}.json"
            with open(path, "w") as f:
                json.dump(report_data, f, default=str, indent=2)
            results["json"] = path

        if "html" in formats:
            path = f"{REPORT_DIR}/{report_type}_report_{timestamp}.html"
            html = self._generate_html(report_data, report_type)
            with open(path, "w") as f:
                f.write(html)
            results["html"] = path

        if "pdf" in formats:
            try:
                from weasyprint import HTML
                html_path = results.get("html")
                if html_path:
                    pdf_path = html_path.replace(".html", ".pdf")
                    HTML(filename=html_path).write_pdf(pdf_path)
                    results["pdf"] = pdf_path
            except ImportError:
                logger.warning("weasyprint not installed — PDF generation skipped")
            except Exception as e:
                logger.error(f"PDF generation failed: {e}")

        logger.info(f"Generated {report_type} report: {results}")
        return results

    async def _collect_report_data(
        self, report_type: str, session: AsyncSession,
    ) -> Dict[str, Any]:
        """Collect all data needed for the report from the database."""
        now = datetime.now(timezone.utc)

        # Determine time range based on report type
        if report_type == "daily":
            since = now.replace(hour=0, minute=0, second=0, microsecond=0)
        elif report_type == "weekly":
            since = now - timedelta(days=now.weekday())
            since = since.replace(hour=0, minute=0, second=0, microsecond=0)
        elif report_type == "monthly":
            since = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        else:
            since = now - timedelta(days=1)

        account_repo = AccountRepository(session)
        trade_repo = TradeRepository(session)
        signal_repo = SignalRepository(session)
        agent_repo = AgentDecisionRepository(session)
        risk_repo = RiskEventRepository(session)
        strat_repo = StrategyConfigRepository(session)
        symbol_repo = SymbolRepository(session)
        bt_repo = BacktestResultRepository(session)

        account = await account_repo.get_default()
        active_strategies = await strat_repo.get_active()
        all_symbols = await symbol_repo.get_active()

        # ——— Fetch real data from DB ———

        # Recent signals in the time range
        recent_signals_raw = await signal_repo.get_in_range(since, now, limit=100)
        recent_signals = [
            {
                "id": str(s.id),
                "direction": s.direction,
                "symbol_id": str(s.symbol_id),
                "entry_price": float(s.entry_price) if s.entry_price else 0,
                "status": s.status,
                "signal_timestamp": s.signal_timestamp.isoformat() if s.signal_timestamp else None,
            }
            for s in recent_signals_raw
        ]
        signals_by_status: Dict[str, int] = {}
        for s in recent_signals_raw:
            st = s.status or "unknown"
            signals_by_status[st] = signals_by_status.get(st, 0) + 1

        # Recent agent decisions in the time range
        recent_decisions_raw = await agent_repo.get_in_range(since, now, limit=200)
        recent_decisions = [
            {
                "id": str(d.id),
                "agent_type": d.agent_type,
                "decision": d.decision,
                "reason": d.reason,
                "severity": d.severity,
                "confidence_score": float(d.confidence_score) if d.confidence_score else 0,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in recent_decisions_raw
        ]

        # Recent risk events in the time range
        recent_risk_events_raw = await risk_repo.get_in_range(since, now, limit=100)
        recent_risk_events = [
            {
                "id": str(e.id),
                "event_type": e.event_type,
                "severity": e.severity,
                "description": e.description,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in recent_risk_events_raw
        ]

        # Closed trades in the time range (for P&L analysis)
        closed_trades = []
        total_pnl = Decimal("0")
        winning_trades = 0
        losing_trades = 0
        if account:
            closed_trades_raw = await trade_repo.get_closed_in_range(account.id, since, now)
            for t in closed_trades_raw:
                pnl = t.profit or Decimal("0")
                total_pnl += pnl
                if pnl > 0:
                    winning_trades += 1
                elif pnl < 0:
                    losing_trades += 1
                closed_trades.append({
                    "id": str(t.id),
                    "symbol_id": str(t.symbol_id),
                    "direction": t.direction,
                    "volume": float(t.volume) if t.volume else 0,
                    "open_price": float(t.open_price) if t.open_price else 0,
                    "close_price": float(t.close_price) if t.close_price else 0,
                    "profit": float(pnl),
                    "open_time": t.open_time.isoformat() if t.open_time else None,
                    "close_time": t.close_time.isoformat() if t.close_time else None,
                    "close_reason": t.close_reason,
                })

        total_trades = winning_trades + losing_trades
        win_rate = (winning_trades / total_trades * 100) if total_trades > 0 else 0

        # ——— Per-strategy comparative analysis ———
        strategies_comparison = []
        for s in active_strategies:
            # Get backtest results for this strategy
            bt_results = await bt_repo.get_by_strategy(s.id)
            latest_bt = bt_results[0] if bt_results else None

            strat_info = {
                "name": s.name,
                "type": s.type,
                "active": s.is_active,
                "priority": s.priority,
                "symbols": s.symbols or [],
                "timeframes": s.timeframes or [],
                "is_backtested": s.is_backtested,
            }

            if latest_bt:
                strat_info["backtest"] = {
                    "total_trades": latest_bt.total_trades,
                    "win_rate": float(latest_bt.win_rate) if latest_bt.win_rate else 0,
                    "profit_factor": float(latest_bt.profit_factor) if latest_bt.profit_factor else 0,
                    "sharpe_ratio": float(latest_bt.sharpe_ratio) if latest_bt.sharpe_ratio else 0,
                    "max_drawdown": float(latest_bt.max_drawdown) if latest_bt.max_drawdown else 0,
                    "total_pnl": float(latest_bt.total_pnl) if latest_bt.total_pnl else 0,
                    "avg_profit": float(latest_bt.avg_profit) if latest_bt.avg_profit else 0,
                    "avg_loss": float(latest_bt.avg_loss) if latest_bt.avg_loss else 0,
                    "max_consecutive_losses": latest_bt.max_consecutive_losses or 0,
                    "symbol": latest_bt.symbol.name if latest_bt.symbol else None,
                    "timeframe": latest_bt.timeframe,
                }
            strategies_comparison.append(strat_info)

        # ——— Per-symbol comparative analysis ———
        symbols_comparison = []
        for sym in all_symbols:
            # Count trades per symbol in this period
            sym_trades = [t for t in closed_trades if t["symbol_id"] == str(sym.id)]
            sym_total = len(sym_trades)
            sym_pnl = sum(t["profit"] for t in sym_trades)
            symbols_comparison.append({
                "name": sym.name,
                "total_trades": sym_total,
                "total_pnl": round(sym_pnl, 2),
                "spread_current": float(sym.spread_current) if sym.spread_current else 0,
                "spread_max_allowed": float(sym.spread_max_allowed) if sym.spread_max_allowed else 0,
            })

        # ——— Per-timeframe comparative analysis (FR-017) ———
        # Group closed trades by timeframe by looking at each trade's signal's strategy timeframes
        timeframes_comparison = {}
        for t in closed_trades_raw:
            # Get the signal to find strategy timeframe
            if t.signal:
                strategy = t.signal.strategy
                if strategy and strategy.timeframes:
                    for tf in strategy.timeframes:
                        if tf not in timeframes_comparison:
                            timeframes_comparison[tf] = {
                                "timeframe": tf,
                                "total_trades": 0,
                                "winning_trades": 0,
                                "losing_trades": 0,
                                "total_pnl": 0.0,
                                "avg_profit": 0.0,
                                "avg_loss": 0.0,
                                "strategies": set(),
                                "symbols": set(),
                            }
                        tf_data = timeframes_comparison[tf]
                        tf_data["total_trades"] += 1
                        pnl = float(t.profit) if t.profit else 0
                        tf_data["total_pnl"] += pnl
                        if pnl > 0:
                            tf_data["winning_trades"] += 1
                        elif pnl < 0:
                            tf_data["losing_trades"] += 1
                        if strategy:
                            tf_data["strategies"].add(strategy.name)
                        if t.symbol:
                            tf_data["symbols"].add(t.symbol.name)

        # Also include backtest results grouped by timeframe
        for s in active_strategies:
            bt_results = await bt_repo.get_by_strategy(s.id)
            for bt in bt_results:
                tf = bt.timeframe
                if tf not in timeframes_comparison:
                    timeframes_comparison[tf] = {
                        "timeframe": tf,
                        "total_trades": 0,
                        "winning_trades": 0,
                        "losing_trades": 0,
                        "total_pnl": 0.0,
                        "avg_profit": 0.0,
                        "avg_loss": 0.0,
                        "strategies": set(),
                        "symbols": set(),
                    }
                tf_data = timeframes_comparison[tf]
                # Only aggregate backtest data if we haven't already added live trades
                if tf_data["total_trades"] == 0:
                    tf_data["total_trades"] = bt.total_trades or 0
                    tf_data["total_pnl"] = float(bt.total_pnl) if bt.total_pnl else 0
                    tf_data["strategies"].add(s.name)
                    if bt.symbol:
                        tf_data["symbols"].add(bt.symbol.name)

        # Convert sets to lists for JSON serialization
        for tf_name, tf_data in timeframes_comparison.items():
            tf_data["strategies"] = list(tf_data["strategies"])
            tf_data["symbols"] = list(tf_data["symbols"])
            if tf_data["total_trades"] > 0:
                tf_data["win_rate_pct"] = round(
                    tf_data["winning_trades"] / tf_data["total_trades"] * 100, 2
                )
            else:
                tf_data["win_rate_pct"] = 0.0

        timeframes_list = sorted(
            timeframes_comparison.values(),
            key=lambda x: x["timeframe"],
        )

        return {
            "report_type": report_type,
            "generated_at": now.isoformat(),
            "period": {
                "from": since.isoformat(),
                "to": now.isoformat(),
            },
            "account": {
                "balance": float(account.balance) if account and account.balance else 0,
                "equity": float(account.equity) if account and account.equity else 0,
                "margin": float(account.margin) if account and account.margin else 0,
                "free_margin": float(account.free_margin) if account and account.free_margin else 0,
            },
            "performance": {
                "total_trades": total_trades,
                "winning_trades": winning_trades,
                "losing_trades": losing_trades,
                "win_rate_pct": round(win_rate, 2),
                "total_pnl": float(total_pnl),
                "avg_pnl_per_trade": float(total_pnl / total_trades) if total_trades > 0 else 0,
            },
            "signals_summary": {
                "total": len(recent_signals),
                "by_status": signals_by_status,
            },
            "strategies": strategies_comparison,
            "symbols": symbols_comparison,
            "timeframes": timeframes_list,  # FR-017: Timeframe comparison
            "recent_signals": recent_signals[:50],  # Top 50
            "recent_decisions": recent_decisions[:50],  # Top 50
            "recent_risk_events": recent_risk_events[:50],  # Top 50
            "closed_trades_summary": closed_trades[:50],  # Top 50
            "warning": (
                "Forex y trading con apalancamiento implican riesgo elevado "
                "de pérdida de capital. Este sistema no garantiza ganancias."
            ),
        }

    def _generate_html(self, data: Dict[str, Any], report_type: str) -> str:
        """Generate HTML report from data."""
        # Strategies rows
        strategies_rows = ""
        for s in data.get("strategies", []):
            bt = s.get("backtest")
            if bt:
                bt_info = (
                    f"Trades: {bt['total_trades']} | "
                    f"WR: {bt['win_rate']:.1f}% | "
                    f"PF: {bt['profit_factor']:.2f} | "
                    f"Sharpe: {bt['sharpe_ratio']:.2f} | "
                    f"DD: {bt['max_drawdown']:.1f}%"
                )
            else:
                bt_info = "Not backtested"
            strategies_rows += f"""
            <tr>
                <td>{s['name']}</td>
                <td>{s['type']}</td>
                <td>{'✅' if s['active'] else '❌'}</td>
                <td>{', '.join(s.get('symbols', []))}</td>
                <td>{', '.join(s.get('timeframes', []))}</td>
                <td>{bt_info}</td>
            </tr>
            """

        # Symbols rows
        symbols_rows = ""
        for sym in data.get("symbols", []):
            symbols_rows += f"""
            <tr>
                <td>{sym['name']}</td>
                <td>{sym['total_trades']}</td>
                <td>${sym['total_pnl']:,.2f}</td>
                <td>{sym['spread_current']}</td>
                <td>{sym['spread_max_allowed']}</td>
            </tr>
            """

        # Timeframe rows (FR-017)
        timeframes_rows = ""
        for tf in data.get("timeframes", []):
            pnl = tf.get("total_pnl", 0)
            pnl_class = "positive" if pnl >= 0 else "negative"
            timeframes_rows += f"""
            <tr>
                <td>{tf['timeframe']}</td>
                <td>{tf['total_trades']}</td>
                <td>{tf.get('winning_trades', 0)}</td>
                <td>{tf.get('losing_trades', 0)}</td>
                <td>{tf.get('win_rate_pct', 0):.1f}%</td>
                <td class="{pnl_class}">${pnl:,.2f}</td>
                <td>{', '.join(tf.get('strategies', []))}</td>
                <td>{', '.join(tf.get('symbols', []))}</td>
            </tr>
            """

        # Performance metrics
        perf = data.get("performance", {})

        # Risk events
        risk_rows = ""
        for evt in data.get("recent_risk_events", [])[:20]:
            risk_rows += f"""
            <tr>
                <td>{evt.get('created_at', 'N/A')[:19]}</td>
                <td>{evt.get('event_type', 'N/A')}</td>
                <td>{evt.get('severity', 'N/A')}</td>
                <td>{evt.get('description', 'N/A')}</td>
            </tr>
            """

        html = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <title>{report_type.title()} Report — Trader AI System</title>
            <style>
                body {{ font-family: Arial, sans-serif; margin: 40px; }}
                h1 {{ color: #1a365d; }}
                h2 {{ color: #2d3748; border-bottom: 2px solid #1a365d; padding-bottom: 5px; }}
                .warning {{ 
                    background: #fff3cd; border: 1px solid #ffc107; 
                    padding: 15px; border-radius: 5px; margin: 20px 0;
                }}
                table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
                th, td {{ padding: 10px; text-align: left; border-bottom: 1px solid #ddd; }}
                th {{ background-color: #1a365d; color: white; }}
                tr:hover {{ background-color: #f5f5f5; }}
                .metric-container {{ display: flex; flex-wrap: wrap; gap: 10px; margin: 20px 0; }}
                .metric {{ 
                    background: #f0f4f8; 
                    padding: 15px; margin: 0; border-radius: 8px;
                    min-width: 140px; flex: 1;
                }}
                .metric-value {{ font-size: 24px; font-weight: bold; color: #2d3748; }}
                .metric-label {{ font-size: 14px; color: #718096; }}
                .positive {{ color: #38a169; }}
                .negative {{ color: #e53e3e; }}
                .section {{ margin: 30px 0; }}
                footer {{ margin-top: 40px; color: #718096; font-size: 12px; border-top: 1px solid #ddd; padding-top: 10px; }}
            </style>
        </head>
        <body>
            <h1>📊 {report_type.title()} Report — Trader AI System</h1>
            <p>Generated: {data.get('generated_at', 'N/A')[:19]}</p>
            <p>Period: {data.get('period', {}).get('from', 'N/A')[:19]} to {data.get('period', {}).get('to', 'N/A')[:19]}</p>

            <div class="warning">
                ⚠️ {data.get('warning', 'Risk warning')}
            </div>

            <div class="section">
                <h2>Account Summary</h2>
                <div class="metric-container">
                    <div class="metric">
                        <div class="metric-value">${data.get('account', {}).get('balance', 0):,.2f}</div>
                        <div class="metric-label">Balance</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value">${data.get('account', {}).get('equity', 0):,.2f}</div>
                        <div class="metric-label">Equity</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value">${data.get('account', {}).get('margin', 0):,.2f}</div>
                        <div class="metric-label">Margin</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value">${data.get('account', {}).get('free_margin', 0):,.2f}</div>
                        <div class="metric-label">Free Margin</div>
                    </div>
                </div>
            </div>

            <div class="section">
                <h2>Performance Summary</h2>
                <div class="metric-container">
                    <div class="metric">
                        <div class="metric-value">{perf.get('total_trades', 0)}</div>
                        <div class="metric-label">Total Trades</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value" style="color: #38a169;">{perf.get('winning_trades', 0)}</div>
                        <div class="metric-label">Winning</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value" style="color: #e53e3e;">{perf.get('losing_trades', 0)}</div>
                        <div class="metric-label">Losing</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value">{perf.get('win_rate_pct', 0):.1f}%</div>
                        <div class="metric-label">Win Rate</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value {'positive' if perf.get('total_pnl', 0) >= 0 else 'negative'}">
                            ${perf.get('total_pnl', 0):,.2f}
                        </div>
                        <div class="metric-label">Total P&L</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value">${perf.get('avg_pnl_per_trade', 0):,.2f}</div>
                        <div class="metric-label">Avg P&L/Trade</div>
                    </div>
                </div>
            </div>

            <div class="section">
                <h2>📡 Signals Summary</h2>
                <div class="metric-container">
                    <div class="metric">
                        <div class="metric-value">{data.get('signals_summary', {}).get('total', 0)}</div>
                        <div class="metric-label">Total Signals</div>
                    </div>
                    {''.join(f'<div class="metric"><div class="metric-value">{v}</div><div class="metric-label">{k}</div></div>' for k, v in data.get('signals_summary', {}).get('by_status', {}).items())}
                </div>
            </div>

            <div class="section">
                <h2>🎯 Strategy Comparison</h2>
                <table>
                    <thead>
                        <tr>
                            <th>Name</th><th>Type</th><th>Active</th>
                            <th>Symbols</th><th>Timeframes</th><th>Backtest</th>
                        </tr>
                    </thead>
                    <tbody>
                        {strategies_rows}
                    </tbody>
                </table>
            </div>

            <div class="section">
                <h2>💱 Symbol Comparison</h2>
                <table>
                    <thead>
                        <tr>
                            <th>Symbol</th><th>Trades</th><th>P&L</th>
                            <th>Spread (current)</th><th>Max Allowed</th>
                        </tr>
                    </thead>
                    <tbody>
                        {symbols_rows}
                    </tbody>
                </table>
            </div>

            <div class="section">
                <h2>⏱️ Timeframe Comparison (FR-017)</h2>
                <table>
                    <thead>
                        <tr>
                            <th>Timeframe</th><th>Trades</th><th>Wins</th><th>Losses</th>
                            <th>Win Rate</th><th>P&L</th><th>Strategies</th><th>Symbols</th>
                        </tr>
                    </thead>
                    <tbody>
                        {timeframes_rows if timeframes_rows else '<tr><td colspan="8" style="text-align:center;color:#718096;">No timeframe data available for this period</td></tr>'}
                    </tbody>
                </table>
            </div>

            <div class="section">
                <h2>⚠️ Risk Events</h2>
                <table>
                    <thead>
                        <tr><th>Time</th><th>Type</th><th>Severity</th><th>Description</th></tr>
                    </thead>
                    <tbody>
                        {risk_rows if risk_rows else '<tr><td colspan="4" style="text-align:center;color:#718096;">No risk events in this period</td></tr>'}
                    </tbody>
                </table>
            </div>

            <footer>
                <p>Trader AI System — Automated Trading Report<br>
                This report is for informational purposes only. Trading involves substantial risk.</p>
            </footer>
        </body>
        </html>
        """
        return html

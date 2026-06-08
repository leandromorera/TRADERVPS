"""
Trader AI System — Admin Dashboard
Human-friendly interface: agent activity, live prices, positions,
risk controls, and one-click trading decisions.
"""

import os
import time
from typing import Optional, Dict, Any, List

import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import httpx

# ── Config ───────────────────────────────────────────────────────────────────
API_BASE = os.getenv("API_URL", "http://127.0.0.1:8000")

st.set_page_config(
    page_title="Trader AI",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
[data-testid="stSidebar"] { background: #0f1117; }
.agent-card {
    border-radius: 10px; padding: 14px 18px; margin-bottom: 10px;
    border-left: 4px solid #555;
}
.agent-card.buy  { border-color: #00c853; background: rgba(0,200,83,.08); }
.agent-card.sell { border-color: #ff1744; background: rgba(255,23,68,.08); }
.agent-card.hold { border-color: #ffc107; background: rgba(255,193,7,.08); }
.agent-card.idle { border-color: #555;    background: rgba(80,80,80,.08); }
.big-stop > button {
    background:#c62828 !important; color:#fff !important;
    font-weight:700 !important; border-radius:8px !important;
}
.feed-item { border-left:3px solid #333; padding:5px 12px; margin-bottom:5px; color:#ccc; font-size:.86rem; }
.feed-item.ok   { border-color:#00c853; }
.feed-item.warn { border-color:#ffc107; }
.feed-item.err  { border-color:#ff1744; }
</style>
""", unsafe_allow_html=True)

RISK_WARN = "⚠️ Forex trading with leverage carries high risk of capital loss."

# ── API helper ────────────────────────────────────────────────────────────────
def get_token() -> Optional[str]:
    return st.session_state.get("token")

def api(method: str, path: str, data: Optional[Dict] = None, silent: bool = False) -> Optional[Any]:
    token = get_token()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    url = f"{API_BASE}{path}"
    try:
        if method == "GET":
            r = httpx.get(url, headers=headers, timeout=10)
        else:
            r = httpx.post(url, headers=headers, json=data or {}, timeout=10)
        if r.status_code == 200:
            return r.json()
        if r.status_code == 401:
            st.session_state.pop("token", None)
            st.rerun()
        if not silent:
            st.toast(f"API {r.status_code}: {r.text[:120]}", icon="⚠️")
    except Exception as e:
        if not silent:
            st.toast(f"Connection error: {e}", icon="🔌")
    return None

# ── Login ─────────────────────────────────────────────────────────────────────
def login_page():
    st.markdown("<br>", unsafe_allow_html=True)
    col = st.columns([1, 1.3, 1])[1]
    with col:
        st.markdown("## 🤖 Trader AI System")
        st.markdown("*Multi-Agent Algorithmic Trading*")
        st.divider()
        username = st.text_input("Username", value="admin")
        password = st.text_input("Password", value="trader_admin_2024", type="password")
        if st.button("Sign in", type="primary", use_container_width=True):
            r = api("POST", "/api/v1/auth/login",
                    {"username": username, "password": password}, silent=True)
            if r and "access_token" in r:
                st.session_state.token = r["access_token"]
                st.rerun()
            else:
                st.error("Invalid credentials — check API is running")
        st.caption(RISK_WARN)

# ── Formatters ────────────────────────────────────────────────────────────────
MODES = ["demo", "paper_trading", "semiautomatic", "automatic", "paused", "emergency"]
MODE_ICONS = {"demo":"🔵","paper_trading":"🟣","semiautomatic":"🟡","automatic":"🟢","paused":"⚪","emergency":"🔴"}

def mode_label(m: str) -> str:
    return f"{MODE_ICONS.get(m,'⚫')} {m.replace('_',' ').title()}"

def fmt_usd(v: float, sign: bool = True) -> str:
    if sign:
        return f"${v:+,.2f}" if v != 0 else "$0.00"
    return f"${v:,.2f}"

def pnl_icon(v: float) -> str:
    return "🟢" if v > 0 else ("🔴" if v < 0 else "⚫")

def agent_card(name: str, icon: str, ts: str, summary: str, confidence: float, signal: str = "idle"):
    cls = signal if signal in ("buy","sell","hold","idle") else "idle"
    bar = "█" * int(confidence * 10) + "░" * (10 - int(confidence * 10))
    st.markdown(f"""
<div class="agent-card {cls}">
  <b>{icon} {name}</b>&nbsp;<span style="color:#666;font-size:.8rem">{ts}</span><br>
  <span style="font-size:.92rem">{summary}</span><br>
  <span style="color:#666;font-size:.76rem">Confidence {bar} {confidence*100:.0f}%</span>
</div>""", unsafe_allow_html=True)

# ── Sidebar ───────────────────────────────────────────────────────────────────
def render_sidebar(status: Dict) -> str:
    with st.sidebar:
        st.markdown("## 🤖 Trader AI")
        connected = status.get("mt5_connected", False)
        mode      = status.get("mode", "demo")

        paper = status.get("paper_mode", False)
        if paper:
            st.markdown("MT5: 📄 Paper Trading (yfinance)")
        else:
            st.markdown(f"MT5: {'🟢 Connected' if connected else '🔴 Offline'}")
        st.markdown(f"Mode: {mode_label(mode)}")
        st.markdown(f"**Balance:** {fmt_usd(status.get('balance',0), sign=False)}")
        eq        = status.get("equity", status.get("balance", 0))
        delta_eq  = eq - status.get("balance", 0)
        st.markdown(f"**Equity:** {fmt_usd(eq, sign=False)} {pnl_icon(delta_eq)}")
        st.divider()

        # Mode selector
        st.markdown("**⚙️ Operation Mode**")
        valid_modes = [m for m in MODES if m != "emergency"]
        idx = valid_modes.index(mode) if mode in valid_modes else 0
        new_mode = st.selectbox(
            "mode", valid_modes, index=idx,
            format_func=mode_label, label_visibility="collapsed",
        )
        if new_mode != mode:
            r = api("GET", f"/api/v1/trading/mode/{new_mode}")
            if r:
                st.toast(f"Mode → {new_mode}", icon="⚙️")
                st.rerun()

        st.divider()

        # Emergency stop
        if st.button("⏸ Pause System", use_container_width=True):
            api("GET", "/api/v1/trading/mode/paused")
            st.rerun()

        st.markdown('<div class="big-stop">', unsafe_allow_html=True)
        if st.button("🛑 EMERGENCY STOP", use_container_width=True, type="primary"):
            st.session_state["confirm_stop"] = True
        st.markdown("</div>", unsafe_allow_html=True)

        if st.session_state.get("confirm_stop"):
            st.error("Close ALL positions immediately?")
            c1, c2 = st.columns(2)
            with c1:
                if st.button("✅ Confirm", use_container_width=True):
                    r = api("POST", "/api/v1/trading/emergency")
                    n = r.get("closed_positions", 0) if r else 0
                    st.toast(f"Emergency stop — {n} positions closed", icon="🛑")
                    st.session_state.pop("confirm_stop", None)
                    st.rerun()
            with c2:
                if st.button("❌ Cancel", use_container_width=True):
                    st.session_state.pop("confirm_stop", None)
                    st.rerun()

        st.divider()

        # Nav
        page = st.radio(
            "Navigate",
            ["📊 Overview", "🤖 Agents", "📋 Positions", "🎯 Strategies", "⚙️ Settings"],
            label_visibility="collapsed",
        )

        st.divider()
        interval = st.slider("Auto-refresh (s)", 3, 30, 5)
        st.session_state["_refresh"] = interval

        if st.button("🚪 Logout", use_container_width=True):
            st.session_state.clear()
            st.rerun()

        st.caption(RISK_WARN)

    return page

# ── Page: Overview ────────────────────────────────────────────────────────────
def page_overview(status: Dict, positions: List[Dict]):
    st.markdown("## 📊 System Overview")

    balance   = status.get("balance", 0.0)
    equity    = status.get("equity", balance)
    daily_pnl = status.get("daily_pnl", 0.0)
    dd_day    = status.get("daily_drawdown_pct", 0.0)
    dd_week   = status.get("weekly_drawdown_pct", 0.0)
    n_pos     = status.get("open_positions", 0)
    last_tick = status.get("last_tick_timestamp", "—")

    c1,c2,c3,c4,c5,c6 = st.columns(6)
    c1.metric("Balance",         fmt_usd(balance, sign=False))
    c2.metric("Equity",          fmt_usd(equity, sign=False), delta=f"{equity-balance:+,.2f}")
    c3.metric("Daily P&L",       fmt_usd(daily_pnl))
    c4.metric("Daily Drawdown",  f"{dd_day:.1f}%", delta_color="inverse")
    c5.metric("Weekly Drawdown", f"{dd_week:.1f}%", delta_color="inverse")
    c6.metric("Open Positions",  n_pos)

    paper = status.get("paper_mode", False)
    src_label = "📄 Paper Trading — yfinance data (Yahoo Finance, ~15 min delayed)" if paper else f"Server: {status.get('server','—')}"
    st.caption(f"{src_label}  |  Last tick: {last_tick}  |  Login: {status.get('login','—')}")

    # Live prices
    prices = status.get("prices", {})
    if prices:
        st.markdown("### 💹 Live Prices")
        pcols = st.columns(len(prices))
        for i, (sym, tick) in enumerate(prices.items()):
            bid    = tick.get("bid", 0)
            ask    = tick.get("ask", 0)
            spread = tick.get("spread", 0)
            with pcols[i]:
                label = f"{bid:.5f}" if bid < 100 else f"{bid:.3f}"
                st.metric(sym, label, delta=f"spread {spread:.5f}" if spread < 0.1 else f"spread {spread:.3f}", delta_color="off")
                st.caption(f"ask {ask:.5f}" if ask < 100 else f"ask {ask:.3f}")

    st.divider()

    left, right = st.columns([3, 2])

    with left:
        st.markdown("### 📋 Open Positions")
        if positions:
            df = pd.DataFrame(positions)
            display_cols = [c for c in
                ["ticket","symbol","type","volume","open_price","current_price","sl","tp","profit"]
                if c in df.columns]
            df_show = df[display_cols].copy()
            if "type" in df_show.columns:
                df_show["type"] = df_show["type"].map(lambda v: "BUY" if v == 0 else "SELL")
            st.dataframe(df_show, use_container_width=True, hide_index=True)
            total = sum(p.get("profit", 0) for p in positions)
            st.markdown(f"**Floating P&L: {pnl_icon(total)} {fmt_usd(total)}**")
        else:
            connected = status.get("mt5_connected", False)
            if connected:
                st.info("No open positions — system is flat.")
            else:
                st.warning("MT5 not connected — cannot load positions.")

    with right:
        st.markdown("### 🛡 Risk Gauges")
        max_dd_day, max_dd_week = 5.0, 10.0

        fig_d = go.Figure(go.Indicator(
            mode="gauge+number", value=dd_day,
            title={"text": "Daily Drawdown %", "font": {"color": "white"}},
            number={"suffix": "%", "font": {"color": "white"}},
            gauge={
                "axis": {"range": [0, max_dd_day], "tickcolor": "white"},
                "bar": {"color": "#ff1744" if dd_day > 3 else "#ffc107" if dd_day > 1.5 else "#00c853"},
                "steps": [
                    {"range": [0, 1.5], "color": "rgba(0,200,83,.12)"},
                    {"range": [1.5, 3], "color": "rgba(255,193,7,.12)"},
                    {"range": [3, 5],   "color": "rgba(255,23,68,.12)"},
                ],
                "threshold": {"line": {"color": "white", "width": 2}, "value": max_dd_day * 0.6},
            }
        ))
        fig_d.update_layout(height=200, margin=dict(t=50,b=10,l=20,r=20),
                            paper_bgcolor="#0f1117", font_color="white")
        st.plotly_chart(fig_d, use_container_width=True)

        fig_w = go.Figure(go.Indicator(
            mode="gauge+number", value=dd_week,
            title={"text": "Weekly Drawdown %", "font": {"color": "white"}},
            number={"suffix": "%", "font": {"color": "white"}},
            gauge={
                "axis": {"range": [0, max_dd_week], "tickcolor": "white"},
                "bar": {"color": "#ff1744" if dd_week > 6 else "#ffc107" if dd_week > 3 else "#00c853"},
                "steps": [
                    {"range": [0, 3],  "color": "rgba(0,200,83,.12)"},
                    {"range": [3, 6],  "color": "rgba(255,193,7,.12)"},
                    {"range": [6, 10], "color": "rgba(255,23,68,.12)"},
                ],
            }
        ))
        fig_w.update_layout(height=200, margin=dict(t=50,b=10,l=20,r=20),
                            paper_bgcolor="#0f1117", font_color="white")
        st.plotly_chart(fig_w, use_container_width=True)

        st.markdown("### 📈 Active Strategies")
        strats = status.get("active_strategies", [])
        if strats:
            for s in strats:
                syms = ", ".join(s.get("symbols") or ["all"])
                tfs  = ", ".join(s.get("timeframes") or [s.get("timeframe", "H1")])
                st.markdown(f"- **{s.get('name', s.get('type','?'))}** — {syms} @ {tfs}")
        else:
            st.info("No active strategies configured yet.")


# ── Page: Agents ──────────────────────────────────────────────────────────────
def page_agents(status: Dict):
    st.markdown("## 🤖 Agent Activity")
    st.caption(
        "Six specialized agents analyze the market in parallel. Every trade signal passes through a "
        "3-stage validation pipeline before execution: Technical Analyst → News Agent → Risk Agent."
    )

    connected = status.get("mt5_connected", False)
    mode      = status.get("mode", "demo")

    if not connected:
        st.warning(
            "🔌 MT5 bridge is offline — agents are in standby mode.  \n"
            "To activate: run `python -m mt5linux --port 18812` on your Windows machine, "
            "then set `MT5_BRIDGE_HOST=<your-windows-ip>` in `.env` and restart trader-api."
        )

    st.markdown("### 🔄 Signal Validation Pipeline")
    p1, p2, p3, p4 = st.columns(4)
    clr = "#00c853" if connected else "#555"
    for col, lbl in zip([p1,p2,p3,p4], [
        "📈 Signal Generated",
        "📰 News Check",
        "🛡 Risk Check",
        "✅ Execute / ❌ Block",
    ]):
        col.markdown(
            f'<div style="text-align:center;padding:10px;border:1px solid {clr};'
            f'border-radius:8px;font-size:.85rem">{lbl}</div>',
            unsafe_allow_html=True,
        )

    st.divider()
    st.markdown("### 🧬 Agent Status")

    agents_cfg = [
        ("Technical Analyst", "📈",
         "Scans price action using EMA crossover, RSI divergence, MACD, and Bollinger Band squeezes. "
         "Produces a directional signal (BUY/SELL/HOLD) with confidence score.",
         "idle" if not connected else "hold"),
        ("News Agent", "📰",
         "Monitors economic calendar for T1/T2/T3 impact events. Blocks signals during ±30 min windows "
         "around high-impact releases. Checks for surprise events via Redis pub/sub.",
         "idle" if not connected else "hold"),
        ("Risk Agent", "🛡",
         "Enforces 10 blocking conditions: max daily drawdown (5%), weekly drawdown (10%), "
         "open position count, emergency mode flag, and backtest approval status.",
         "idle" if not connected else "hold"),
        ("Supervisor", "🧠",
         "Orchestrates the full pipeline. Receives signals from Technical Analyst, routes through "
         "News and Risk validation, and sends approved signals to the MT5 execution engine.",
         "idle" if not connected else "hold"),
        ("Reporter", "📄",
         "Generates daily, weekly, and monthly reports in PDF/HTML/JSON format. "
         "Triggered automatically at end-of-day or on demand via API.",
         "idle"),
        ("Backtesting Agent", "🔬",
         "Runs offline backtests against historical OHLCV data. Approves strategy deployment "
         "only when profit factor ≥ 1.2, max drawdown ≤ 20%, and ≥ 50 trades sampled.",
         "idle"),
    ]

    cols = st.columns(2)
    for i, (name, icon, desc, signal) in enumerate(agents_cfg):
        conf = 0.0 if not connected else (0.72 if signal == "hold" else 0.0)
        ts   = "Standby — MT5 offline" if not connected else "Monitoring…"
        with cols[i % 2]:
            agent_card(name, icon, ts, desc, conf, signal)

    st.divider()
    st.markdown("### 🗂 Recent Decisions")
    st.info(
        "Agent decision history will appear here once MT5 is connected and strategies are active.  \n"
        "Decisions are stored in PostgreSQL and surfaced via WebSocket events."
    )

    if mode == "semiautomatic":
        st.divider()
        st.markdown("### ✅ Pending Approvals")
        st.info(
            "In **semiautomatic** mode, signals waiting for manual approval appear here.  \n"
            "No pending approvals right now."
        )


# ── Page: Positions ───────────────────────────────────────────────────────────
def page_positions(status: Dict, positions: List[Dict]):
    st.markdown("## 📋 Positions")

    paper = status.get("paper_mode", False)
    connected = status.get("mt5_connected", False) or paper
    if not connected:
        st.warning("MT5 not connected — position data unavailable.")
        return

    if not positions:
        st.info("System is flat — no open positions.")
        return

    total_profit = sum(p.get("profit", 0) for p in positions)
    total_vol    = sum(p.get("volume", 0) for p in positions)

    c1, c2, c3 = st.columns(3)
    c1.metric("Floating P&L", fmt_usd(total_profit), delta_color="normal")
    c2.metric("Total Lots",   f"{total_vol:.2f}")
    c3.metric("Positions",    len(positions))

    st.divider()

    df = pd.DataFrame(positions)
    if "symbol" in df.columns and "profit" in df.columns:
        fig = px.bar(
            df, x="symbol", y="profit", color="profit",
            color_continuous_scale=["#ff1744", "#333", "#00c853"],
            title="Floating P&L by Symbol",
        )
        fig.update_layout(
            paper_bgcolor="#0f1117", plot_bgcolor="#0f1117",
            font_color="white", showlegend=False,
            margin=dict(t=40,b=20,l=10,r=10),
        )
        st.plotly_chart(fig, use_container_width=True)

    st.markdown("### Manage Positions")
    for pos in positions:
        ticket = pos.get("ticket", "?")
        sym    = pos.get("symbol", "")
        typ    = "BUY 🟢" if pos.get("type") == 0 else "SELL 🔴"
        vol    = pos.get("volume", 0)
        op     = pos.get("open_price", 0)
        cp     = pos.get("current_price", 0)
        pnl    = pos.get("profit", 0)
        sl     = pos.get("sl") or 0
        tp     = pos.get("tp") or 0
        is_fx  = op < 100
        fmt    = lambda v: (f"{v:.5f}" if is_fx else f"{v:.3f}") if v else "—"

        with st.expander(f"{typ}  {sym}  {vol} lots  —  P&L: {fmt_usd(pnl)}", expanded=False):
            cc1,cc2,cc3,cc4 = st.columns(4)
            cc1.metric("Open",    fmt(op))
            cc2.metric("Current", fmt(cp))
            cc3.metric("SL",      fmt(sl))
            cc4.metric("TP",      fmt(tp))

            if st.button(f"Close #{ticket}", key=f"close_{ticket}"):
                r = api("POST", "/api/v1/trading/close", {"ticket": ticket})
                if r:
                    st.toast(f"Position #{ticket} closed", icon="✅")
                    st.rerun()


# ── Page: Strategies ──────────────────────────────────────────────────────────
def page_strategies(status: Dict):
    st.markdown("## 🎯 Strategies")
    st.caption(
        "Strategies generate signals that are validated by the 3-stage agent pipeline "
        "(Technical Analyst → News → Risk) before any order is executed."
    )

    strats = status.get("active_strategies", [])
    if strats:
        st.markdown("### Active")
        for s in strats:
            name = s.get("name", s.get("type", "Unknown"))
            syms = s.get("symbols") or ["all pairs"]
            tfs  = s.get("timeframes") or [s.get("timeframe", "H1")]
            with st.expander(f"**{name}**", expanded=True):
                c1, c2 = st.columns(2)
                with c1:
                    st.markdown(f"**Type:** `{s.get('type','')}`")
                    st.markdown(f"**Symbols:** {', '.join(syms)}")
                    st.markdown(f"**Timeframes:** {', '.join(tfs)}")
                    st.markdown(f"**Priority:** {s.get('priority', '—')}")
                with c2:
                    params = s.get("parameters", {}) or {}
                    if params:
                        st.markdown("**Parameters:**")
                        for k, v in params.items():
                            st.markdown(f"- `{k}` = `{v}`")
        st.divider()
    else:
        st.info("No strategies are active. Run the backtesting agent to validate and deploy a strategy.")

    st.markdown("### Available Strategy Types")
    catalog = [
        ("📊", "EMA Crossover",   "Fast/slow EMA crossing — classic trend-following.",       "Trending markets"),
        ("📉", "RSI + Trend",     "RSI oversold/overbought with EMA-200 direction filter.",   "Ranging markets"),
        ("📈", "MACD",            "MACD line crossing signal line with histogram filter.",     "Trending markets"),
        ("🎯", "Bollinger Bands", "Price touching upper/lower bands with squeeze detection.", "Mean-reverting"),
        ("💥", "Breakout",        "Price breaking above resistance / below support.",          "Volatile sessions"),
        ("↩️", "Mean Reversion",  "Price >2σ from SMA — expects return to mean.",             "Low volatility"),
        ("🕯", "Price Action",    "Candlestick patterns: engulfing, doji, 3 soldiers.",        "Any market"),
    ]
    cols = st.columns(2)
    for i, (icon, name, desc, best) in enumerate(catalog):
        with cols[i % 2]:
            st.markdown(f"**{icon} {name}**  \n{desc}  \n*Best for: {best}*")
            st.markdown("---")


# ── Page: Settings ────────────────────────────────────────────────────────────
def page_settings(status: Dict):
    st.markdown("## ⚙️ Settings")
    tab1, tab2, tab3 = st.tabs(["🔗 MT5 Connection", "📊 Risk Limits", "🩺 Services"])

    with tab1:
        st.markdown("### Account")
        st.markdown(f"""
| Field | Value |
|---|---|
| Server | {status.get('server', 'MetaQuotes-Demo')} |
| Login | {status.get('login', 108028173)} |
| Mode | {mode_label(status.get('mode','demo'))} |
| MT5 Status | {'🟢 Connected' if status.get('mt5_connected') else '🔴 Offline'} |
""")

        st.markdown("### Linux Bridge (mt5linux)")
        st.markdown(
            "The official MetaTrader5 package only runs on Windows. "
            "On this Linux server we use the **mt5linux** bridge — a TCP proxy to a Windows MT5 terminal."
        )
        host = st.text_input("Bridge Host (Windows machine IP)", value=os.getenv("MT5_BRIDGE_HOST", "127.0.0.1"))
        port = st.number_input("Bridge Port", value=int(os.getenv("MT5_BRIDGE_PORT", "18812")), min_value=1, max_value=65535)

        st.markdown("**Setup steps on Windows:**")
        st.code("pip install mt5linux\npython -m mt5linux --port 18812", language="bash")

        if st.button("Save bridge settings"):
            env_path = "/opt/speckit-projects/trader/.env"
            try:
                lines = open(env_path).readlines()
                new_lines = []
                for line in lines:
                    if line.startswith("MT5_BRIDGE_HOST="):
                        new_lines.append(f"MT5_BRIDGE_HOST={host}\n")
                    elif line.startswith("MT5_BRIDGE_PORT="):
                        new_lines.append(f"MT5_BRIDGE_PORT={port}\n")
                    else:
                        new_lines.append(line)
                open(env_path, "w").writelines(new_lines)
                st.success("Saved. Restart: `sudo systemctl restart trader-api`")
            except Exception as e:
                st.error(f"Cannot write .env: {e}")

    with tab2:
        st.markdown("### Current Risk Parameters")
        c1, c2, c3 = st.columns(3)
        c1.metric("Max Daily Loss", "5%")
        c1.metric("Max Weekly Loss", "10%")
        c2.metric("Risk per Trade", "1%")
        c2.metric("Max Positions/Day", "20")
        c3.metric("Max Open Positions", "10")
        c3.metric("Backtest Min PF", "1.2×")
        st.info("To change risk limits edit `/opt/speckit-projects/trader/.env` and restart trader-api.")

    with tab3:
        st.markdown("### System Services")
        import subprocess
        services = ["trader-api", "trader-dashboard", "trader-worker"]
        cols = st.columns(len(services))
        for col, name in zip(cols, services):
            try:
                r = subprocess.run(["systemctl", "is-active", name], capture_output=True, text=True)
                active = r.stdout.strip() == "active"
                col.markdown(f"**{name}**  \n{'🟢 Running' if active else '🔴 Stopped'}")
                if not active:
                    col.code(f"sudo systemctl start {name}")
            except Exception:
                col.markdown(f"**{name}**  \n⚫ Unknown")

        st.divider()
        st.markdown("**Useful commands:**")
        st.code(
            "sudo systemctl restart trader-api\n"
            "sudo systemctl status trader-api\n"
            "sudo journalctl -u trader-api -f",
            language="bash",
        )
        st.markdown(f"**API Docs:** [{API_BASE}/api/v1/docs]({API_BASE}/api/v1/docs)")


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    if not get_token():
        login_page()
        st.stop()

    status    = api("GET", "/api/v1/status", silent=True) or {}
    pos_data  = api("GET", "/api/v1/trading/positions", silent=True)
    positions = pos_data.get("positions", []) if pos_data else []

    page = render_sidebar(status)

    if page == "📊 Overview":
        page_overview(status, positions)
    elif page == "🤖 Agents":
        page_agents(status)
    elif page == "📋 Positions":
        page_positions(status, positions)
    elif page == "🎯 Strategies":
        page_strategies(status)
    elif page == "⚙️ Settings":
        page_settings(status)

    interval = st.session_state.get("_refresh", 5)
    time.sleep(interval)
    st.rerun()


if __name__ == "__main__":
    main()

"""WebSocket endpoint for real-time dashboard updates every 100ms."""

import asyncio
import json
from datetime import datetime, timezone
from typing import Set, Dict, Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, status
from jose import JWTError, jwt

from src.config import settings
from src.db.redis_client import redis_client
from src.logger import get_logger

logger = get_logger("websocket")

router = APIRouter()


class ConnectionManager:
    """Manages WebSocket connections with JWT auth."""

    def __init__(self):
        self.active_connections: Set[WebSocket] = set()
        self._broadcast_task = None

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.add(websocket)

    def disconnect(self, websocket: WebSocket):
        self.active_connections.discard(websocket)

    async def broadcast(self, message: Dict[str, Any]):
        """Send a message to all connected clients."""
        if not self.active_connections:
            return

        payload = json.dumps(message, default=str)
        dead = set()

        for connection in self.active_connections:
            try:
                await connection.send_text(payload)
            except Exception:
                dead.add(connection)

        for conn in dead:
            self.active_connections.discard(conn)


manager = ConnectionManager()


async def verify_ws_token(websocket: WebSocket) -> bool:
    """Verify JWT token from WebSocket query parameters."""
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Missing token")
        return False

    try:
        payload = jwt.decode(
            token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
        if payload.get("type") != "access":
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Invalid token type")
            return False
        return True
    except JWTError:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Invalid token")
        return False


@router.websocket("/ws/dashboard")
async def dashboard_websocket(websocket: WebSocket):
    """
    WebSocket endpoint for real-time dashboard updates.
    Authenticated via JWT token in query parameter.
    Emits updates every ~100ms with: prices, positions, signals, decisions, state, alerts.
    """
    # Verify JWT
    if not await verify_ws_token(websocket):
        return

    await manager.connect(websocket)
    client_addr = websocket.client.host if websocket.client else "unknown"
    logger.info(f"WebSocket client connected: {client_addr}")

    try:
        while True:
            # Listen for client messages (heartbeat, controls)
            try:
                data = await asyncio.wait_for(
                    websocket.receive_text(), timeout=settings.ws_heartbeat_interval
                )
                # Handle client messages if needed
                if data == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))
            except asyncio.TimeoutError:
                # No message — continue sending updates
                pass

            # Build dashboard update
            update = await _build_dashboard_update()
            await websocket.send_text(json.dumps(update, default=str))

            # Small sleep to maintain ~100ms update rate
            await asyncio.sleep(0.1)

    except WebSocketDisconnect:
        logger.info(f"WebSocket client disconnected: {client_addr}")
    except Exception as e:
        logger.error(f"WebSocket error for {client_addr}: {e}")
    finally:
        manager.disconnect(websocket)


async def _build_dashboard_update() -> Dict[str, Any]:
    """Build a comprehensive dashboard update payload."""
    system_state = await redis_client.get_system_state() or {}
    mode = await redis_client.get_mode() or "demo"
    connected = await redis_client.get_connection_status()

    # Get latest ticks
    symbols = ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "USDMXN"]
    ticks = {}
    for sym in symbols:
        tick = await redis_client.get_latest_tick(sym)
        if tick:
            ticks[sym] = tick

    return {
        "type": "dashboard_update",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "connection": {
            "mt5_connected": bool(connected),
            "server": "MetaQuotes-Demo",
            "login": 108028173,
        },
        "mode": mode,
        "prices": ticks,
        "balance": system_state.get("balance", 0),
        "equity": system_state.get("equity", 0),
        "margin": system_state.get("margin", 0),
        "free_margin": system_state.get("free_margin", 0),
        "positions": system_state.get("positions", []),
        "signals": system_state.get("recent_signals", []),
        "decisions": system_state.get("recent_decisions", []),
        "alerts": system_state.get("recent_alerts", []),
        "risk_warning": (
            "Forex y trading con apalancamiento implican riesgo elevado "
            "de pérdida de capital. Este sistema no garantiza ganancias."
        ),
    }

"""WebSocket client for dashboard real-time data."""

import asyncio
import json
from typing import Optional, Dict, Any, Callable
import websockets

from src.logger import get_logger

logger = get_logger("dashboard_ws")


class DashboardWSClient:
    """
    WebSocket client connecting to the API's /ws/dashboard endpoint.
    Receives real-time updates every ~100ms.
    """

    def __init__(self, ws_url: str, token: str):
        self._ws_url = ws_url
        self._token = token
        self._ws: Optional[websockets.WebSocketClientProtocol] = None
        self._running = False
        self._on_update: Optional[Callable] = None
        self._task: Optional[asyncio.Task] = None

    def on_update(self, callback: Callable):
        """Set callback for incoming updates."""
        self._on_update = callback

    async def connect(self):
        """Connect to the WebSocket endpoint."""
        url = f"{self._ws_url}/ws/dashboard?token={self._token}"
        try:
            self._ws = await websockets.connect(url)
            self._running = True
            self._task = asyncio.create_task(self._receive_loop())
            logger.info("Dashboard WS connected")
        except Exception as e:
            logger.error(f"Dashboard WS connection failed: {e}")

    async def disconnect(self):
        """Disconnect from WebSocket."""
        self._running = False
        if self._task:
            self._task.cancel()
        if self._ws:
            await self._ws.close()
        logger.info("Dashboard WS disconnected")

    async def _receive_loop(self):
        """Receive and process messages."""
        while self._running and self._ws:
            try:
                message = await asyncio.wait_for(self._ws.recv(), timeout=10)
                data = json.loads(message)
                if self._on_update:
                    await self._on_update(data)
            except asyncio.TimeoutError:
                # Send heartbeat
                try:
                    await self._ws.send("ping")
                except Exception:
                    break
            except Exception as e:
                logger.error(f"WS receive error: {e}")
                break

    async def send(self, message: str):
        """Send a message to the server."""
        if self._ws:
            try:
                await self._ws.send(message)
            except Exception as e:
                logger.error(f"WS send error: {e}")

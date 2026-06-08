# MQL5 Expert Advisor — Primary Connection Layer

This directory contains the MQL5 Expert Advisor (EA) that serves as the
**primary connection layer** between the Trader AI System and MetaTrader 5.

## Architecture

The EA provides a bidirectional communication channel using a TCP socket
protocol. The Python FastAPI backend connects as a client to this EA.

Communication uses a JSON-based protocol over TCP with framing.

## Protocol

### Commands (Python → EA)

| Command | Payload | Description |
|---------|---------|-------------|
| `get_tick` | `{"symbol":"EURUSD"}` | Get latest tick |
| `get_positions` | `{}` | Get all open positions |
| `get_account_info` | `{}` | Get account info |
| `get_symbol_info` | `{"symbol":"EURUSD"}` | Get symbol info |
| `place_order` | `{"symbol":"EURUSD","type":0,"volume":0.1,"sl":1.05,"tp":1.08}` | Place market order |
| `modify_position` | `{"ticket":12345,"sl":1.05,"tp":1.08}` | Modify SL/TP |
| `close_position` | `{"ticket":12345}` | Close position |
| `close_all` | `{}` | Close all positions |
| `get_rates` | `{"symbol":"EURUSD","timeframe":15,"count":100}` | Get historical rates |
| `ping` | `{}` | Connection heartbeat |

### Events (EA → Python)

| Event | Payload | Description |
|-------|---------|-------------|
| `tick` | `{"symbol":"EURUSD","bid":1.1234,...}` | Real-time tick |
| `position_open` | `{"ticket":12345,...}` | New position opened |
| `position_close` | `{"ticket":12345,...}` | Position closed |
| `position_modify` | `{"ticket":12345,"sl":1.05}` | Position modified |
| `order_filled` | `{"order_ticket":12345,...}` | Order filled |
| `error` | `{"code":...}` | Error occurred |
| `pong` | `{}` | Heartbeat response |

### Framing

Messages are framed as:
```
<length:4bytes><json_payload>\n
```

The length is a 4-byte big-endian unsigned integer representing the
payload length in bytes (excluding the length header itself).

### Port

Default port: `15555` (configurable via EA input parameter `SocketPort`)

## Installation

1. Copy `TraderAI_EA.mq5` to `MQL5/Experts/` directory
2. Compile in MetaEditor (F7)
3. Attach to a chart in MT5
4. Enable "Allow DLL imports" and "Allow WebRequest"
5. Configure input parameters if needed

## Input Parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| `SocketPort` | 15555 | TCP port for socket communication |
| `HeartbeatInterval` | 5 | Seconds between heartbeat pings |
| `MaxRetries` | 5 | Max reconnection attempts |
| `RetryDelay` | 3 | Seconds between retries |
| `TradingPassword` | (empty) | If set, verifies trading permissions |

## Security

- The EA should only run on the local VPS/network (not exposed to internet)
- The Python backend connects via Docker internal network
- Credentials are never sent over the socket — only actions

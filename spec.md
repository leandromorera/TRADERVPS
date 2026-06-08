# Feature Specification: Sistema de Trading Algorítmico Multi-Agente con Conexión MetaTrader 5 / MQL5 — Especificación Completa

**Feature Branch**: `###-sistema-de-trading-algorítmico-multi-agente-con-conexión-metatrader-5-mql5-especificación-completa`  
**Created**: 2026-06-08  
**Status**: Draft  
**Input**: User description: "Sistema de trading algorítmico enterprise-grade conectado a MetaTrader 5 vía MQL5 Expert Advisor (capa primaria) y python-mt5-connector (capa secundaria). Integra 6 agentes de IA (Analista Técnico, Riesgo, Noticias, Backtesting, Supervisor, Reportes) con pipeline de validación multi-capa obligatorio de 3 etapas (Analista → Noticias → Riesgo). Soporta 6 modos de operación (demo, paper trading, semiautomático, automático, emergencia, pausa). Estrategias: EMA Crossover (20/50), RSI+Trend, MACD, Bollinger Bands, Breakout, Mean Reversion, Price Action con filtros ATR, horario, spread, noticias. Símbolos: EURUSD, GBPUSD, USDJPY, XAUUSD, USD/MXN (límites spread independientes). Noticias: T1 (bloqueo ±30min), T2 (±15min), T3 (solo aviso). Eventos sorpresa = T1 + pausa 60min. Riesgo: 0.5%-1% por operación, pérdida máxima diaria 5%, semanal 10%, máximo operaciones/día, exposición por símbolo. SL obligatorio. Dashboard WebSocket 100ms. Backtesting con Sharpe, PF, Win Rate, Max DD. Stack confirmado: Python 3.11+ / FastAPI / PostgreSQL 15+ / Redis 7.x / Streamlit (MVP) → React 18+ TypeScript (production). JWT auth. REST API + WebSocket. Docker compose en VPS/self-hosted con alta disponibilidad. Prometheus/Grafana. 10 condiciones de bloqueo. Cuenta demo: MetaQuotes-Demo, #108028173, 100,000 USD. Passwords: trading U*5aAlYr, read-only @6ZlQdHu. Sistema NO garantiza ganancias — prioriza preservación de capital."

## User Scenarios & Testing *(mandatory)*
P1 - US-001: Como trader, quiero conectar el sistema a mi cuenta demo MetaTrader 5 (MetaQuotes-Demo, #108028173) para leer precios y ejecutar órdenes de prueba con 100,000 USD virtuales. AC: Conexión ping < 500ms. Lectura bid/ask/spread EURUSD. Balance 100,000 USD, equity, margen, margen libre. Tipo cuenta Forex Netting USD.

P1 - US-002: Como trader, quiero que cada señal sea validada por el Agente de Riesgo antes de ejecutar, para no exceder límites configurados. AC: Lote que excede riesgo 0.5%-1% se bloquea. Rechazo registrado con causa. Verifica límite diario 5%, semanal 10%, exposición por símbolo.

P1 - US-003: Como trader, quiero botón de emergencia que detenga todo y cierre posiciones. AC: Botón siempre visible. Bloquea nuevas órdenes < 1s. Cierra posiciones < 5s. Cambia a modo emergency. Registro en BD con timestamp y usuario.

P1 - US-004: Como trader, quiero que cada decisión de cada agente sea registrada para auditoría completa. AC: Tabla agent_decisions con timestamp, agente_id, señal_id, decisión, razón, confidence_score, metadata. Trazabilidad señal → ejecución/rechazo.

P2 - US-005: Como trader, quiero configurar y activar múltiples estrategias (EMA Crossover, RSI+Trend, MACD, Bollinger, Breakout, Mean Reversion, Price Action). AC: Cada estrategia configurable. Activación independiente. Filtros comunes: ATR, horario, spread máximo, noticias. Priorización configurable.

P2 - US-006: Como trader, quiero probar estrategias con datos históricos antes de usarlas en demo/real. AC: Backtesting desde dashboard. Reporte: win rate, PF, Sharpe, max DD, total trades, ganancia/promedio, pérdida/promedio, por símbolo y temporalidad. Mínimo 50 trades. PF > 1.2 y DD < 20% para automático. Backtesting < 5 min para 1 año M15.

P2 - US-007: Como trader, quiero que el Agente de Noticias analice eventos económicos con clasificación T1/T2/T3 para evitar noticias de alto impacto. AC: Calendario económico integrado. T1 bloquea ±30min. T2 bloquea ±15min. T3 solo aviso. Eventos sorpresa: auto-pausa 60min.

P2 - US-008: Como trader, quiero dashboard en tiempo real con balance, equity, operaciones abiertas, señales, decisiones IA, estado conexión. AC: WebSocket cada 100ms. Muestra: conexión MetaQuotes-Demo, balance, equity, margen, drawdown, P&L diario, operaciones activas, historial, señales, decisiones IA, estrategias activas, selector modo, botón emergencia, reportes. Advertencia riesgo pérdida capital visible.

P2 - US-009: Como trader, quiero operar EURUSD, GBPUSD, USDJPY, XAUUSD, USD/MXN simultáneamente. AC: Multi-símbolo. Límites exposición por símbolo independientes. USD/MXN con spread máximo independiente más amplio. Señales en paralelo.

P3 - US-010: Como trader, quiero informes periódicos automáticos (diarios, semanales, mensuales). AC: PDF/HTML/JSON. Incluye: total trades, win rate, PF, P&L, drawdown, comparativa por estrategia/símbolo/temporalidad. Envío configurable.

P3 - US-011: Como trader, quiero modo semiautomático donde el sistema genera señales y yo apruebo manualmente. AC: Notificación dashboard. Botón Aprobar/Rechazar con timeout configurable (default 60s). Timeout = rechazo automático.

P3 - US-012: Como trader, quiero trailing stop dinámico y TP dinámico. AC: Trailing stop configurable (activación en pips, distancia). TP dinámico basado en ATR o ratio R/R. Actualización automática en MT5.

P1 - US-013: Como trader, quiero que el sistema use mis credenciales demo específicas (MetaQuotes-Demo, 108028173). AC: Trading password U*5aAlYr para operaciones. Read-only @6ZlQdHu para monitoreo. Verificación saldo inicial 100,000 USD.

P2 - US-014: Como trader, quiero acceder al sistema via REST API con JWT desde herramientas externas. AC: Endpoints REST protegidos JWT. Token expira 24h configurable. Refresh token. Rate limiting Redis 100 req/min.

P2 - US-015: Como admin, quiero desplegar en VPS self-hosted con alta disponibilidad. AC: Docker compose con health checks. Redis failover. PostgreSQL backups. Prometheus/Grafana. Logs centralizados.

### Edge Cases
1. Pérdida conexión MT5 durante operación abierta: Reintento exponencial 1s/2s/4s/8s/max30s. 60s sin reconexión → modo pausa. Órdenes abiertas continúan en MT5. Heartbeat 5s con timeout 15s.

2. Spread excesivo (especialmente USD/MXN): Si spread > 2x promedio últimas 20 velas, rechazar señal. USD/MXN: límite independiente más amplio por símbolo basado en promedio histórico.

3. Condición de carrera: dos señales opuestas mismo símbolo: FIFO, rechazar segunda con "Señal contradictoria". Mutex por símbolo en pipeline.

4. Noticia sorpresa no programada: Auto-pausa 60min. Registrar "noticia sorpresa T1". Feed noticias tiempo real.

5. Drawdown diario > 5%: cerrar mayor pérdida, bloquear resto del día. Drawdown semanal > 10%: cierre total. Alertas 50%/75%/90% del límite.

6. Fallo backtesting: No permitir estrategias no probadas. Error CRITICAL en system_logs. Validar integridad datos históricos.

7. Estrategias opuestas mismo símbolo: Ejecutar mayor prioridad, rechazar segunda. "Conflicto estrategias: [est1] vs [est2]". Priorización configurable.

8. Mercado sin liquidez (spread > 5x o gap > 0.5% en 1min): Pausa 15min automática. Requiere confirmación manual.

9. USD/MXN spread amplio: Límites por símbolo basados en promedio histórico. Configuración independiente por defecto más amplia.

10. Timeout semiautomático (default 60s): Rechazar con "Timeout aprobación usuario". No reintentar. Alerta visual 30s, destello 45s.

11. Fallo autenticación MT5: Si MetaQuotes-Demo/108028173/U*5aAlYr falla: error CRITICAL, bloquear operaciones, notificar. Verificar al inicio de cada sesión.

12. Password read-only usada para trading: Detectar permisos insuficientes con @6ZlQdHu. Advertencia dashboard. No ejecutar órdenes.

13. Falla VPS/self-hosted: Posiciones MT5 continúan con SL/TP del broker. Al reinicio, sincronizar desde MT5. Reconstruir Redis desde PostgreSQL.

14. Race condition rate limiting JWT: Redis INCR atómico previene sobregiros. 429 Too Many Requests con headers Retry-After.

## Requirements *(mandatory)*

### Functional Requirements
FR-001: El sistema DEBE establecer conexión bidireccional con MetaTrader 5 vía MQL5 Expert Advisor (capa primaria) o python-mt5-connector (capa secundaria), con autenticación login/password/server. Credenciales demo por defecto: servidor MetaQuotes-Demo, login 108028173, trading password U*5aAlYr, read-only password @6ZlQdHu.

FR-002: El sistema DEBE leer ticks tiempo real (bid, ask, spread, volumen) para símbolos configurados (EURUSD, GBPUSD, USDJPY, XAUUSD, USD/MXN mínimo), latencia máxima 50ms desde tick MT5.

FR-003: El sistema DEBE ejecutar órdenes mercado (buy/sell), modificación (SL/TP/trailing stop), cierre posiciones, validando cada operación contra riesgo antes del envío a MT5.

FR-004: El sistema DEBE implementar pipeline validación multi-capa obligatorio 3 etapas: Agente Analista Técnico → Agente Noticias → Agente Riesgo. Ninguna operación puede saltarse este pipeline.

FR-005: El sistema DEBE rechazar automáticamente cualquier operación sin stop loss definido, registrando en agent_decisions con severidad CRITICAL.

FR-006: El sistema DEBE calcular tamaño lote basado en: riesgo configurado (0.5%-1%), SL en pips, valor pip del símbolo, saldo actual (inicial 100,000 USD). Respetar min_lot, max_lot, lot_step del símbolo.

FR-007: El sistema DEBE verificar 10 condiciones de bloqueo: (1) conexión MT5 activa, (2) spread dentro límite por símbolo, (3) drawdown dentro límite, (4) pérdida diaria no excedida (5%), (5) no hay noticias T1/T2 cerca, (6) SL definido, (7) lote dentro riesgo, (8) estrategia aprobada backtesting, (9) modo no es pause/emergency, (10) liquidez suficiente.

FR-008: El sistema DEBE registrar en PostgreSQL cada señal, validación agente, decisión ejecución/rechazo, operación ejecutada con timestamp UNIX UTC y UUID único. Inmutable — sin borrados lógicos ni físicos.

FR-009: El sistema DEBE proporcionar endpoint REST GET /api/v1/status con autenticación JWT: conexión MT5 (bool), servidor MetaQuotes-Demo, modo operación, balance, equity, margen, margen libre, drawdown diario, drawdown semanal, posiciones abiertas, ganancia/pérdida diaria, timestamp último tick, estrategias activas.

FR-010: El sistema DEBE exponer WebSocket /ws/dashboard (autenticado JWT) con actualizaciones cada 100ms: precios bid/ask/spread, cambios posición, señales nuevas, decisiones IA, estado sistema, alertas riesgo.

FR-011: El sistema DEBE ejecutar backtesting offline con datos históricos PostgreSQL: win rate, PF, Sharpe, max DD, total P&L, número trades, ganancia promedio, pérdida promedio, max consecutive losses, por símbolo y temporalidad. Completar < 5 min para 1 año M15.

FR-012: El sistema DEBE soportar 7 estrategias configurables: EMA Crossover (20/50), RSI+Trend, MACD, Bollinger Bands, Breakout, Mean Reversion, Price Action. Filtros: ATR volatilidad, horario, spread máximo, noticias. Activación/desactivación independiente.

FR-013: El sistema DEBE soportar 6 modos operación con transiciones controladas: demo, paper_trading, semiautomatic, automatic, emergency, paused. Registrar transición en system_logs con timestamp, usuario, razón.

FR-014: El sistema DEBE verificar backtesting aprobado (≥50 trades, PF > 1.2, DD < 20%) antes de modo automático. Estrategias no probadas solo en demo o paper_trading.

FR-015: El sistema DEBE implementar botón emergencia: (a) cambiar a modo emergency, (b) cerrar posiciones < 5s, (c) bloquear nuevas órdenes < 1s, (d) registrar activación en risk_events.

FR-016: El sistema DEBE clasificar noticias: T1 (crítico — bloqueo ±30min), T2 (alto — ±15min), T3 (medio — solo aviso). Eventos sorpresa = T1 automático + pausa 60min.

FR-017: El sistema DEBE generar informes periódicos (diarios, semanales, mensuales) exportables PDF/HTML/JSON con comparativa por estrategia, símbolo, temporalidad.

FR-018: El sistema DEBE almacenar en Redis caché estado (modo, conexión, posiciones, balance, equity) TTL 30s, actualización forzada en cambios. Redis para rate limiting (100 req/min) y WebSocket pub/sub.

FR-019: El sistema DEBE implementar trailing stop dinámico configurable (activación tras N pips ganancia, distancia en pips). TP dinámico basado en ATR o ratio R/R. Actualización automática en MT5.

FR-020: El sistema DEBE exponer métricas Prometheus /metrics y logs estructurados Grafana: operaciones/min, latencia pipeline, errores conexión, drawdown actual, señales generadas vs ejecutadas.

FR-021: El sistema DEBE verificar credenciales MT5 al inicio de cada sesión probando conexión con trading password. Si falla: error CRITICAL, bloquear operaciones hasta actualizar.

FR-022: El sistema DEBE diferenciar trading password (U*5aAlYr) de read-only (@6ZlQdHu). Trading para ejecutar, read-only para monitoreo.

FR-023: El sistema DEBE mostrar advertencia en dashboard: "Forex y trading con apalancamiento implican riesgo elevado de pérdida de capital. Este sistema no garantiza ganancias."

FR-024: El sistema DEBE implementar autenticación JWT para todos los endpoints REST y WebSocket. Token expira 24h configurable. Refresh token. Rate limiting 100 req/min/usuario via Redis.

FR-025: El sistema DEBE desplegarse via Docker compose en VPS/self-hosted con alta disponibilidad. Servicios: api, db (PostgreSQL 15+), redis (Redis 7.x), dashboard (Streamlit MVP→React production), worker, prometheus, grafana. Health checks obligatorios.

FR-026: El sistema DEBE sincronizar posiciones abiertas desde MT5 al iniciar/reiniciar, reconstruyendo estado interno desde broker. No asumir cache Redis como fuente de verdad.

### Key Entities *(include if feature involves data)*
1. accounts (id UUID PK, broker VARCHAR(100) DEFAULT 'MetaQuotes Ltd.', server VARCHAR(255) DEFAULT 'MetaQuotes-Demo', login INTEGER DEFAULT 108028173, account_type VARCHAR(20) CHECK demo/real, balance DECIMAL(18,8) DEFAULT 100000.00, equity DECIMAL(18,8), margin DECIMAL(18,8), free_margin DECIMAL(18,8), currency VARCHAR(10) DEFAULT 'USD', account_type_detail VARCHAR(50) DEFAULT 'Forex Netting', risk_per_trade DECIMAL(5,2) DEFAULT 1.0, max_daily_loss DECIMAL(5,2) DEFAULT 5.0, max_weekly_loss DECIMAL(5,2) DEFAULT 10.0, max_positions_open INTEGER DEFAULT 10, max_positions_per_day INTEGER DEFAULT 20, trading_password VARCHAR(255) ENCRYPTED, readonly_password VARCHAR(255) ENCRYPTED, jwt_secret VARCHAR(255) ENCRYPTED, created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ)

2. symbols (id UUID PK, name VARCHAR(20) UNIQUE, digits INTEGER, spread_current DECIMAL(10,5), spread_average DECIMAL(10,5), spread_max_allowed DECIMAL(10,5) -- independiente por símbolo, USD/MXN más amplio, min_lot DECIMAL(10,5), max_lot DECIMAL(10,5), lot_step DECIMAL(10,5), pip_value DECIMAL(18,8), margin_required DECIMAL(18,8), max_exposure DECIMAL(18,8), is_active BOOLEAN DEFAULT true)

3. market_ticks (id BIGSERIAL PK, symbol_id UUID FK→symbols, bid DECIMAL(18,8), ask DECIMAL(18,8), spread DECIMAL(10,5), volume DECIMAL(18,2), tick_timestamp TIMESTAMPTZ, received_at TIMESTAMPTZ, INDEX(symbol_id, tick_timestamp))

4. market_candles (id BIGSERIAL PK, symbol_id UUID FK→symbols, timeframe VARCHAR(5) CHECK M1/M5/M15/H1/H4/D1, open/high/low/close DECIMAL(18,8), volume DECIMAL(18,2), spread_avg DECIMAL(10,5), open_time TIMESTAMPTZ, close_time TIMESTAMPTZ, UNIQUE(symbol_id, timeframe, open_time))

5. signals (id UUID PK, strategy_id UUID FK→strategy_configs, symbol_id UUID FK→symbols, direction buy/sell, entry_price/sl/tp/lot_size DECIMAL, signal_timestamp TIMESTAMPTZ, status pending/approved/rejected/executed/expired, validation_result JSONB, INDEX(symbol_id, status))

6. trades (id UUID PK, signal_id FK, account_id FK, symbol_id FK, mt5_ticket BIGINT UNIQUE, direction, volume, open_price, close_price, sl, tp, trailing_stop, commission, swap, profit, open_time, close_time, status open/closed, close_reason VARCHAR(50))

7. positions (id UUID PK, trade_id FK, symbol_id FK, mt5_position BIGINT UNIQUE, direction, volume, open_price, current_price, sl, tp, trailing_stop_current, profit_current, open_time, last_update)

8. risk_events (id UUID PK, event_type CHECK drawdown_limit/spread_limit/daily_loss/weekly_loss/max_positions/exposure_limit/emergency_stop/low_liquidity/news_block/auth_failure, severity info/warning/critical, description TEXT, metadata JSONB, created_at, INDEX(severity))

9. agent_decisions (id UUID PK, agent_type analyst/risk/news/backtesting/supervisor/reporter, signal_id FK, decision approved/rejected/blocked/pending, reason TEXT, confidence_score DECIMAL(5,2), metadata JSONB, created_at, INDEX(agent_type, signal_id))

10. backtest_results (id UUID PK, strategy_id FK, symbol_id FK, timeframe, date_from/to, total_trades, win_rate, profit_factor, sharpe_ratio, max_drawdown, total_pnl, avg_profit, avg_loss, max_consecutive_losses, results_by_symbol JSONB, results_by_timeframe JSONB, results_detail JSONB, created_at)

11. strategy_configs (id UUID PK, name, description, type ema_crossover/rsi_trend/macd/bollinger/breakout/mean_reversion/price_action, parameters JSONB, filters JSONB, priority INTEGER, symbols TEXT[], timeframes TEXT[], is_active BOOLEAN, is_backtested BOOLEAN, backtest_id FK, created_at, updated_at)

12. news_events (id UUID PK, title, impact_level T1/T2/T3, currency, event_time, actual/forecast/previous DECIMAL, description TEXT, is_scheduled BOOLEAN, created_at, INDEX(event_time, impact_level))

13. system_logs (id BIGSERIAL PK, level DEBUG/INFO/WARN/ERROR/FATAL, module, message, metadata JSONB, trace TEXT, created_at, INDEX(level, module))

14. api_tokens (id UUID PK, account_id FK, token_hash VARCHAR(255) NOT NULL, token_type access/refresh, expires_at TIMESTAMPTZ, is_revoked BOOLEAN, created_at, INDEX(account_id, is_revoked))

## Success Criteria *(mandatory)*

### Measurable Outcomes
SC-001: Conexión estable MT5 (MetaQuotes-Demo) ≥ 99.5% en sesiones 24h continuas demo.
SC-002: Latencia señal→ejecución < 500ms en condiciones normales.
SC-003: 0 operaciones sin 3 capas validación (Analista+Noticias+Riesgo). Auditoría semanal.
SC-004: Botón emergencia: modo < 1s, cierre posiciones < 5s desde click.
SC-005: Dashboard WebSocket latencia < 200ms backend→frontend.
SC-006: Backtesting < 5 min para 1 año datos M15.
SC-007: Cobertura tests ≥ 80% módulos críticos: riesgo, ejecución, MT5, agentes, pipeline, auth.
SC-008: Auditoría completa: 100% señales, decisiones, operaciones, riesgos, modos, errores en PostgreSQL.
SC-009: Dashboard 8h continuas sin caídas, actualizando cada 100ms.
SC-010: Estrategias automáticas: solo con backtesting aprobado (≥50 trades, PF>1.2, DD<20%). 0 excepciones.
SC-011: MVP opera varios días en demo (MetaQuotes-Demo, #108028173, 100,000 USD) sin errores técnicos.
SC-012: Autenticación MT5 exitosa en < 3s con ambas passwords.
SC-013: API JWT: auth < 200ms. Rate limit excedido → 429 con headers.
SC-014: Docker compose VPS: todos servicios con health check en < 60s.
SC-015: Sincronización al reinicio: reconciliación MT5 < 30s sin pérdida de datos.

## Assumptions
Stack confirmado: Python 3.11+ / FastAPI 0.104+ / SQLAlchemy 2.0+ async / Alembic / PostgreSQL 15+ / Redis 7.x / Streamlit 1.28+ (MVP) → React 18+ TypeScript (production) / JWT / REST API / WebSocket / Pandas 2.0+ / NumPy 1.24+ / TA-Lib / pytest / Docker compose / Prometheus / Grafana. Cuenta demo: MetaQuotes-Demo, login 108028173, trading U*5aAlYr, read-only @6ZlQdHu, Forex Netting USD, 100,000 USD. Broker: MetaQuotes Ltd. Arquitectura: monolito modular sin microservicios en MVP. MQL5 Expert Advisor primario, python-mt5-connector secundario. Agentes IA: lógica determinista con TA-Lib, sin ML en MVP. PostgreSQL 14 tablas + Alembic. Redis para cache (TTL 30s), rate limiting (100 req/min), pub/sub WebSocket. Dashboard: Streamlit MVP → React production. Despliegue: Docker compose VPS/self-hosted con alta disponibilidad. Seguridad: JWT, .env Docker secrets, passwords encriptadas. Trade-off: seguridad y trazabilidad sobre velocidad (~100-200ms latencia pipeline). No-goles: sin garantía de ganancias, sin estrategias no probadas en automático, sin operaciones sin SL, sin ignorar riesgo por velocidad. MVP: operar en demo sin errores técnicos.
# Validation Checklist: Feature

**Source**: /projects/trader/spec.md

## Functional Requirements Validation

- [ ] **FR-001**: El sistema DEBE leer ticks en tiempo real (bid, ask, spread, volumen) para símbolos configurados (EURUSD, GBPUSD, USDJPY, XAUUSD, USD/MXN mínimo), con latencia máxima 50ms desde tick en MT5.
- [ ] **FR-002**: El sistema DEBE ejecutar órdenes de mercado (buy/sell), modificación (SL/TP/trailing stop), y cierre de posiciones, validando cada operación contra el módulo de riesgo antes del envío a MT5.
- [ ] **FR-003**: El sistema DEBE implementar pipeline de validación multi-capa obligatorio de 3 etapas
- [ ] **FR-004**: El sistema DEBE rechazar automáticamente cualquier operación sin stop loss definido, registrando en agent_decisions con severidad CRITICAL.
- [ ] **FR-005**: El sistema DEBE calcular tamaño de lote basado en
- [ ] **FR-006**: El sistema DEBE verificar 10 condiciones de bloqueo antes de ejecutar cualquier orden
- [ ] **FR-007**: El sistema DEBE proporcionar endpoint REST GET /api/v1/status con autenticación JWT que retorne
- [ ] **FR-008**: El sistema DEBE exponer WebSocket en /ws/dashboard (autenticado JWT) que emita actualizaciones cada 100ms con
- [ ] **FR-009**: El sistema DEBE ejecutar backtesting offline con datos históricos PostgreSQL, calculando
- [ ] **FR-010**: El sistema DEBE soportar 7 estrategias configurables
- [ ] **FR-011**: El sistema DEBE soportar 6 modos de operación con transiciones controladas
- [ ] **FR-012**: El sistema DEBE verificar que una estrategia tenga backtesting aprobado (≥50 trades, PF > 1.2, DD < 20%) antes de modo automático. Estrategias no probadas solo en demo o paper_trading.
- [ ] **FR-013**: El sistema DEBE implementar botón de emergencia
- [ ] **FR-014**: El sistema DEBE clasificar noticias económicas en 3 niveles
- [ ] **FR-015**: El sistema DEBE generar informes periódicos configurables (diarios, semanales, mensuales) exportables en PDF, HTML y JSON, con comparativa por estrategia, símbolo y temporalidad.
- [ ] **FR-016**: El sistema DEBE implementar trailing stop dinámico configurable
- [ ] **FR-017**: El sistema DEBE exponer métricas Prometheus en /metrics y logs estructurados para Grafana
- [ ] **FR-018**: El sistema DEBE diferenciar entre contraseña de trading (U*5aAlYr) y de solo lectura (@6ZlQdHu). Usar trading para ejecutar órdenes, read-only para monitoreo.
- [ ] **FR-019**: El sistema DEBE mostrar en el dashboard advertencia
- [ ] **FR-020**: El sistema DEBE implementar autenticación JWT para todos los endpoints REST y WebSocket. Token con expiración configurable (default 24h). Rate limiting
- [ ] **FR-021**: El sistema DEBE desplegarse via Docker compose en VPS/self-hosted con alta disponibilidad
- [ ] **FR-022**: El sistema DEBE sincronizar el estado de las posiciones abiertas desde MT5 al iniciar/reiniciar, reconstruyendo el estado interno desde el broker en lugar de asumir cache Redis como fuente de verdad.

## Implementation Quality

- [ ] Code follows established patterns and style guide
- [ ] All functions have clear documentation
- [ ] Error handling is comprehensive and user-friendly
- [ ] Input validation prevents security vulnerabilities
- [ ] Performance requirements are met
- [ ] Security best practices are implemented

## Testing Coverage

- [ ] Unit tests for all business logic functions
- [ ] Integration tests for API endpoints
- [ ] End-to-end tests for critical user workflows
- [ ] Error scenario testing (network failures, invalid inputs)
- [ ] Performance testing under expected load
- [ ] Security testing (authentication, authorization)
- [ ] Cross-browser/platform compatibility testing

## Final Validation

- [ ] All success criteria from specification are met
- [ ] No critical or high-severity bugs remain
- [ ] Performance benchmarks achieved
- [ ] User acceptance testing completed
- [ ] Documentation updated and reviewed
- [ ] Ready for production deployment

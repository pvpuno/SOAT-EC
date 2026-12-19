# Hoja de ruta e issues iniciales

## Fase 1 — Base (en curso)
- [x] Modelo de datos, migración, seed de ejemplo, `/healthz` `/readyz` `/api/v1/about`
- [x] Endpoints públicos `GET /zones`, `GET /zones/{code}`, `GET /alerts?status=active` y CAP por identificador
- [ ] `GET /shelters` (falta modelo de carga de albergues y fuente de datos)
- [x] Ingestor INAMHI con mock (`respx`), reintentos, control de calidad e idempotencia por `(station_id, ts, source)`
- [ ] **Validar el contrato real de INAMHI** (el JSON actual es una suposición; ver `ingestor/inamhi.py`) y sus términos de uso
- [ ] Partición mensual automática de `readings`

## Fase 2 — Núcleo
- [x] Evaluador: umbral efectivo por zona, ventana móvil, histéresis, dedup y cooldown (SPEC §7)
- [ ] CAP `Update`/`Cancel`: renovar o escalar una alerta vigente (hoy el evento sostenido no re-alerta hasta re-armarse)
- [ ] Watchdog de estaciones obsoletas con métrica `stations_stale_total` (hoy solo se ignoran)
- [x] Generador CAP 1.2 validado contra el XSD oficial, con `[NO OFICIAL]`, 911, polígonos lat,lon y `sent` en -05:00
- [ ] **CAP `Update`/`Cancel` con `<references>`**: limitación conocida; el generador rechaza otro msgType que `Alert`
- [ ] Firma XMLDSig del CAP (el XSD ya admite el bloque `Signature`)
- [ ] Verificar el SHA-256 del XSD con una descarga directa (ver `backend/app/cap/schemas/README.md`)
- [x] Cola de moderación por API (listar, detalle, aprobar, rechazar con motivo), auditoría, roles y JWT
- [x] Worker de despacho de aprobadas y vencimiento de alertas (`scripts/worker.py`, canales simulados)
- [x] **Regla de dos personas** para `severe`/`extreme` y para respuesta `Evacuate`, con quórum garantizado por la BD (trigger)
- [ ] Escalar de `Prepare` a `Evacuate` sobre un aviso ya publicado (requiere CAP `Update`); hoy `Evacuate` es una decisión de la regla desde el inicio
- [ ] Limitación de tasa por IP en `/auth/login` (hoy solo hay bloqueo de cuenta tras 5 fallos)
- [ ] Cancelar un aviso ya publicado (requiere CAP `Cancel`)
- [ ] Escalamiento de pendientes fuera de SLA (hoy solo se marca `sla_breached`)
- [x] Dispatcher simulado (solo alertas aprobadas; `partial`/`failed` por canal) y aprobación por moderador
- [ ] Reintentos con backoff y circuit breaker por canal

## Fase 3+ — Clientes y canales
- [ ] Panel web de moderación (consume la API ya lista) · App móvil MVP · Push FCM/APNs · Telegram · IoT

## Issues para abrir en GitHub
1. `good first issue`: reemplazar el seed por polígonos reales de una fuente con licencia abierta
2. `good first issue`: traducción de interfaz y plantillas a kichwa y shuar (con revisión nativa)
3. `help wanted`: conector de avisos públicos oficiales para `official_relay`
4. `help wanted`: estudio de términos de uso de INAMHI y otras fuentes

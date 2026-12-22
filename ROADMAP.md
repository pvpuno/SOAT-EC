# Hoja de ruta e issues iniciales

## Fase 1 — Base (en curso)
- [x] Modelo de datos, migración, seed de ejemplo, `/healthz` `/readyz` `/api/v1/about`
- [x] Endpoints públicos `GET /zones`, `GET /zones/{code}`, `GET /alerts?status=active` y CAP por identificador
- [x] `GET /shelters` con carga desde GeoJSON (`scripts/load_shelters.py`) y seed de ejemplo; la fuente oficial de albergues está pendiente
- [x] Ingestor INAMHI con mock (`respx`), reintentos, control de calidad e idempotencia por `(station_id, ts, source)`
- [ ] **Validar el contrato real de INAMHI** (el JSON actual es una suposición; ver `ingestor/inamhi.py`) y sus términos de uso — investigación 2026-12-20 en `docs/FUENTES_DATOS.md`: fuentes WFS/WordPress/datosabiertos identificadas; faltan el endpoint de niveles en tiempo real y las licencias por dataset
- [ ] Fuente de caudal pronosticado asociable a zonas: GEOGLOWS quedó priorizado como fuente satelital (CC BY 4.0; conector `ingestor/geoglows.py`). La semilla contiene cinco candidatos `pending` de correspondencia tramo-río → zona, todos con `activation_allowed=false`; las correspondencias y umbrales requieren validación hidrológica (ver `docs/FUENTES_DATOS.md`). Para niveles en tiempo real siguen pendientes estaciones IoT propias o convenio con INAMHI
- [x] Partición mensual automática de `readings`: `ensure_monthly_partitions` en cada ciclo con `PARTITION_MANAGEMENT=true` (idempotente) + `scripts/manage_partitions.py` para crear/eliminar con retención

## Fase 2 — Núcleo
- [x] Evaluador: umbral físico por zona, prioridad de respuesta según vulnerabilidad, ventana móvil, histéresis, dedup y cooldown (SPEC §7)
- [ ] CAP `Update`/`Cancel` **automáticos** desde el motor de reglas: renovar o escalar cuando una alerta vigente sube de severidad (hoy el evento sostenido no re-alerta hasta re-armarse)
- [x] Watchdog de estaciones obsoletas: reporta en `audit_log` (1 vez por estación y 24 h) y expone `stations_stale_total` en `/metrics`; avisar a operadores por push/SMS queda para la Fase C
- [x] Generador CAP 1.2 validado contra el XSD oficial, con `[NO OFICIAL]`, 911, polígonos lat,lon y `sent` en -05:00
- [x] **CAP `Update`/`Cancel` con `<references>`**: las hijas `Update`/`Cancel` (`parent_alert_id`) nacen `pending` con su propia aprobación y el generador las valida contra el XSD
- [x] Firma XMLDSig del CAP (enveloped RSA-SHA256 con par clave/certificado configurado; se valida contra el XSD **antes** de firmar porque la copia local no declara `ds:Signature`)
- [x] Verificar el SHA-256 del XSD con descarga directa (2026-12-19: idéntico al oficial; repetible con `python backend/scripts/verify_xsd.py`)
- [x] Cola de moderación por API (listar, detalle, aprobar, rechazar con motivo), auditoría, roles y JWT
- [x] Worker de despacho de aprobadas y vencimiento de alertas (`scripts/worker.py`, canales simulados)
- [x] **Regla de dos personas** para `severe`/`extreme` y para respuesta `Evacuate`, con quórum garantizado por la BD (trigger)
- [x] Escalar de `Prepare` a `Evacuate` sobre un aviso ya publicado: `POST /moderation/alerts/{id}/update` crea la hija `Update` (dos personas si aplica) y el worker emite CAP `Update`
- [x] Limitación de tasa por IP en `/auth/login`: intentos fallidos por IP en ventana deslizante contando `audit_log` (429 + Retry-After, configurable con `LOGIN_IP_MAX_FAILED`/`LOGIN_IP_WINDOW_MIN`); el bloqueo de cuenta tras 5 fallos se mantiene
- [x] Cancelar un aviso ya publicado: `POST /moderation/alerts/{id}/cancel`; al despacharse el CAP `Cancel`, la cadena queda `cancelled`
- [ ] Escalamiento de pendientes fuera de SLA (hoy solo se marca `sla_breached`)
- [x] Dispatcher simulado (solo alertas aprobadas; `partial`/`failed` por canal) y aprobación por moderador
- [ ] Reintentos con backoff y circuit breaker por canal
- [x] Conector `official_relay`: ingesta de payloads JSON con `source_ref` obligatorio, idempotencia y auto-aprobación opcional de la copia fiel (`app/relay/official.py`, `scripts/relay_payload.py`); la fuente real de avisos oficiales sigue pendiente (issue 3)

## Fase 3+ — Clientes y canales
- [ ] Panel web de moderación (consume la API ya lista) · App móvil MVP · Push FCM/APNs · Telegram · IoT

## Issues para abrir en GitHub
1. `good first issue`: reemplazar el seed por polígonos reales de una fuente con licencia abierta
2. `good first issue`: traducción de interfaz y plantillas a kichwa y shuar (con revisión nativa)
3. `help wanted`: conector de avisos públicos oficiales para `official_relay`
4. `help wanted`: estudio de términos de uso de INAMHI y otras fuentes

## Hidrología de doble canal — cambio breaking y bloqueos (2026-12-21)

- **Breaking change:** `hazard_threshold` ya no se multiplica por vulnerabilidad. El umbral físico
  se expresa en `stage_m` (canal observacional) o `discharge_m3s` (canal predictivo); la
  vulnerabilidad modifica únicamente `response_priority` y la prioridad de gestión. `vuln_weight`
  puede configurarse por zona en `zones.vuln_weight` y usa `VULN_WEIGHT` como default global si es
  `NULL`. Los tests que asumían el multiplicador anterior fueron actualizados.
- **Fase de integración predictiva bloqueada hasta validación hidrológica de zone_reach_mapping y umbrales.**
  El feature flag `enable_geoglows_predictive_channel=false` es el valor inicial y el canal no
  consulta GEOGLOWS mientras esté apagado.
- La semilla deja cinco correspondencias `pending` y no activas: GYE-NOBOL-01, ESM-ATACA-01,
  ESM-MUISN-01, ESM-BORBO-01 y ESM-SLORE-01. Las cuatro zonas sin outlet quedan `no_geoglows`:
  **ESM-ESMER-01, ESM-RVERD-01, ESM-QUINI-01 y MAN-PORTO-01**.
- No se cargan curvas de descarga iniciales ni umbrales inventados. Las curvas INAMHI requieren
  validar vigencia, datum, rango y correspondencia estación–tramo antes de su carga.

### Los siete riesgos del informe y su tratamiento

1. Outlet cercano pero hidrológicamente incorrecto → alerta en zona no relacionada: validación
   topológica y hidrológica de `zone_reach_mapping`.
2. Curva expirada → pronóstico de nivel incorrecto: control de vigencia y `curve_expired`.
3. Extrapolación de curva → nivel poco confiable: bloqueo `out_of_range`, sin extrapolar.
4. Percentil interpretado como inundación → falsas alarmas: calibración por impactos; los
   percentiles no son umbrales automáticos.
5. Faltantes tratados como cero → condición normal ficticia: valores `NULL` y control de calidad.
6. Horizonte de 14 días tratado igual de confiable → alertas prematuras: horizontes operacionales
   72/120/336 h y revisión para horizontes medios.
7. Señal SOAT-EC confundida con alerta SNGR → confusión institucional: `[NO OFICIAL]`, separación
   de la señal predictiva y moderación; nunca se reemplaza el canal oficial.

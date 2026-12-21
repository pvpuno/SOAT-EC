> **Proyecto comunitario no oficial.** Lee primero `docs/MODO_COMUNITARIO.md`: en caso de conflicto, ese documento prevalece sobre esta especificación (sin Cell Broadcast, sin aprobación SNGR, aprobación por moderadores, `auto_approve` solo para `official_relay`).

# SOAT-EC — Especificación técnica v2

Sistema de Orquestación de Alertas Tempranas para Ecuador. Documento para usar como `SPEC.md` en el repositorio (el `CLAUDE.md` de §17 es el arranque para Claude Code).

**Cambios respecto a v1:** ver §19.

---

## 1. Resumen ejecutivo

SOAT-EC no crea sensores ni pronósticos propios. Consume datos de INAMHI, SNGR, ECU 911 y sensores comunitarios, aplica reglas geoespaciales de exposición y despacha alertas localizadas por Cell Broadcast (CAP 1.2), sirenas IoT, push y SMS. Incluye app ciudadana offline-first y panel administrativo con flujo de aprobación SNGR.

**Objetivos medibles (SLO):**

| Ruta | Objetivo |
|---|---|
| Alerta de nivel alto con `auto_approve = true`: umbral superado → despacho a todos los canales | p95 < 5 min |
| Alerta con aprobación humana: propuesta → decisión del aprobador | SLA 3 min; escalamiento automático al superar el plazo (§7.4) |
| Alerta con aprobación humana: aprobación → despacho | p95 < 60 s |

> La v1 prometía < 5 min "para alertas automáticas de nivel alto", pero el flujo exigía aprobación SNGR. Ahora son dos rutas con SLO distinto.

---

## 2. Alcance y módulos

| Módulo | Descripción | Prioridad |
|---|---|---|
| ingestor | Conectores a INAMHI, SNGR, ECU 911 (reportes de incidentes), albergues, satélite, IoT | P0 |
| rule-engine | Reglas geoespaciales, umbrales zonales, histéresis y deduplicación | P0 |
| cap-generator | Generación, firma y validación de CAP 1.2 | P0 |
| dispatcher | Envío a ARCOTEL (Cell Broadcast), SMS, push, sirenas | P0 |
| api-gateway | REST/WebSocket para app y panel | P0 |
| mobile-app | App ciudadana React Native (offline-first) | P0 |
| admin-panel | Mapa, cola de aprobación, reglas, auditoría | P1 |
| iot-sirens | MQTT + LoRaWAN para sirenas y sensores comunitarios | P1 |
| analytics | Métricas, SITREP, dashboards | P2 |

---

## 3. Arquitectura general

ECU 911 aparece en dos papeles distintos: **fuente** (reportes de incidentes) y, con ARCOTEL, **gateway de salida** hacia Cell Broadcast.

```mermaid
flowchart TB
    subgraph Fuentes["Fuentes externas"]
        INAMHI[INAMHI<br/>API pronósticos y estaciones]
        SNGR[SNGR<br/>Capas GIS + validación]
        ECU911IN[ECU 911<br/>Reportes de incidentes]
        SHELTERS[Albergues<br/>ArcGIS REST]
        SAT[Satélite<br/>Sentinel/GOES]
        IOTIN[Sensores IoT<br/>MQTT]
    end

    subgraph Core["SOAT-EC Core"]
        ING[Ingestor<br/>FastAPI workers]
        MQ[(Redis Streams)]
        RULE[Rule Engine<br/>Geo + Umbrales + Histéresis]
        CAP[CAP Generator<br/>XML 1.2 + firma]
        APPR{Aprobación}
        DISP[Dispatcher<br/>Multi-canal + reintentos]
        DB[(PostgreSQL + PostGIS)]
    end

    subgraph Canales["Difusión"]
        ARC[Gateway ARCOTEL<br/>Cell Broadcast]
        SMS[SMS gateway]
        PUSH[Push FCM/APNs]
        SIREN[Sirenas IoT<br/>MQTT]
    end

    subgraph Clientes["Clientes"]
        APP[App ciudadana]
        PANEL[Panel admin]
        SIREN_NODE[Sirenas físicas]
    end

    INAMHI --> ING
    SNGR --> ING
    ECU911IN --> ING
    SHELTERS --> ING
    SAT --> ING
    IOTIN --> ING
    ING --> DB
    ING --> MQ --> RULE
    RULE --> DB
    RULE --> APPR
    APPR -->|aprobada o auto| CAP --> DISP
    PANEL --> APPR
    DISP --> ARC
    DISP --> SMS
    DISP --> PUSH --> APP
    DISP --> SIREN --> SIREN_NODE
    APP --> DB
    PANEL --> DB
```

**Flujo principal**

1. El ingestor consulta INAMHI cada 5 min (o recibe push/webhook), idempotente por `(station_id, ts, source)`.
2. Normaliza y persiste en PostGIS; publica en Redis Streams.
3. El rule-engine evalúa reglas por zona (intersección geoespacial + umbral físico + ventana móvil); la vulnerabilidad ajusta la prioridad, no el umbral.
4. Si se cumple y no hay alerta vigente equivalente (§7.3) → crea propuesta en `pending` (o `approved` si `auto_approve`).
5. SNGR aprueba, rechaza o la propuesta escala por timeout (§7.4).
6. cap-generator produce XML CAP 1.2 firmado y validado → dispatcher envía por canal en paralelo.
7. Todo queda en `alert_events` y `audit_log`.

---

## 4. Stack tecnológico

| Capa | Tecnología | Justificación |
|---|---|---|
| Backend | Python 3.12 + FastAPI + SQLAlchemy 2 + GeoAlchemy2 + Alembic | Ecosistema GIS y ML |
| DB | PostgreSQL 16 + PostGIS 3.4 | Consultas geoespaciales nativas |
| Cola | Redis 7 (Streams, consumer groups) | Simple; migrable a RabbitMQ |
| CAP | lxml + XSD oficial OASIS CAP 1.2 + firma XMLDSig (signxml) | Estándar de interoperabilidad |
| GIS | GeoPandas, Shapely, Rasterio, pyproj | Procesamiento de capas |
| Mobile | React Native (Expo SDK 51) + TypeScript + Zustand + WatermelonDB + i18next | Offline-first |
| Panel | React 18 + Vite + TypeScript + MapLibre GL JS + TanStack Query | Mapas vectoriales ligeros |
| IoT | Mosquitto (MQTT/TLS) + ChirpStack (LoRaWAN) | Redes de bajo consumo |
| Deploy | Docker Compose (dev) / Kubernetes (prod) | Escalado horizontal del dispatcher |
| Observabilidad | Prometheus + Grafana + Loki + Sentry | Trazabilidad |
| CI/CD | GitHub Actions + Trivy + pytest + Playwright + Detox | Calidad y seguridad |

---

## 5. Estructura del repositorio

```
soat-ec/
├── CLAUDE.md
├── SPEC.md
├── docker-compose.yml
├── .env.example
├── docs/
│   └── arcotel_integration.md
├── backend/
│   ├── pyproject.toml
│   ├── alembic/
│   ├── scripts/
│   │   ├── simulate_flood.py
│   │   └── load_seed.py
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── security.py            # JWT, HMAC, redact()
│   │   ├── db/{models.py, session.py}
│   │   ├── ingestor/{inamhi.py, sngr.py, shelters.py, iot.py, scheduler.py}
│   │   ├── rule_engine/{evaluator.py, geo.py, rules.py, dedup.py}
│   │   ├── cap/{generator.py, signer.py, validator.py, severity_map.py, schemas/cap_1_2.xsd}
│   │   ├── dispatcher/{arcotel.py, sms.py, push.py, sirens.py, retry.py}
│   │   ├── api/{routes_alerts.py, routes_zones.py, routes_shelters.py, routes_subscriptions.py, ws.py}
│   │   └── tests/
│   └── data/
│       └── seed_zones.geojson     # Esmeraldas, Guayas, Manabí (datos de ejemplo)
├── mobile/
├── admin/
└── infra/{k8s/, mosquitto/}
```

---

## 6. Modelo de datos (PostgreSQL + PostGIS)

Convenciones: geometrías en `EPSG:4326`. **Toda distancia en metros se calcula con `geography`** (`ST_DWithin(geom::geography, …, metros)`) o proyectando a `EPSG:32717` (UTM 17S). Nunca con grados.

```sql
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE zones (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code          TEXT UNIQUE NOT NULL,                -- "ESM-ESMER-01"
    name          TEXT NOT NULL,
    province      TEXT NOT NULL,
    canton        TEXT NOT NULL,
    parish        TEXT,
    geom          GEOMETRY(Polygon, 4326) NOT NULL CHECK (ST_IsValid(geom)),
    population    INTEGER,
    vulnerability NUMERIC(3,2) CHECK (vulnerability BETWEEN 0 AND 1),
    vuln_weight   NUMERIC,                              -- NULL = default global config.VULN_WEIGHT
    timezone      TEXT NOT NULL DEFAULT 'America/Guayaquil',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX zones_geom_idx ON zones USING GIST (geom);

CREATE TABLE stations (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code            TEXT UNIQUE NOT NULL,
    name            TEXT,
    type            TEXT NOT NULL CHECK (type IN ('pluvio','hidro','meteo')),
    source          TEXT NOT NULL CHECK (source IN ('inamhi','iot')),
    geom            GEOMETRY(Point, 4326) NOT NULL,
    metric          TEXT NOT NULL,                     -- 'level_m','precip_mm_h'
    threshold_warn  NUMERIC,
    threshold_alert NUMERIC,
    threshold_crit  NUMERIC,
    basin           TEXT,
    last_reading_at TIMESTAMPTZ,
    CHECK (threshold_warn < threshold_alert AND threshold_alert < threshold_crit)
);
CREATE INDEX stations_geom_idx ON stations USING GIST (geom);

-- Particionada por mes (alto volumen)
CREATE TABLE readings (
    id          BIGSERIAL,
    station_id  UUID NOT NULL REFERENCES stations(id),
    ts          TIMESTAMPTZ NOT NULL,
    value       NUMERIC NOT NULL,
    unit        TEXT,
    source      TEXT NOT NULL,
    quality     TEXT NOT NULL DEFAULT 'ok' CHECK (quality IN ('ok','suspect','bad')),
    raw         JSONB,
    PRIMARY KEY (id, ts),
    UNIQUE (station_id, ts, source)                    -- idempotencia del ingestor
) PARTITION BY RANGE (ts);

CREATE TABLE rules (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name         TEXT NOT NULL,
    version      INTEGER NOT NULL DEFAULT 1,
    enabled      BOOLEAN NOT NULL DEFAULT true,
    condition    JSONB NOT NULL,
    action       JSONB NOT NULL,
    auto_approve BOOLEAN NOT NULL DEFAULT false,
    cooldown_min INTEGER NOT NULL DEFAULT 60,
    created_by   TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE alerts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cap_identifier  TEXT UNIQUE NOT NULL,
    rule_id         UUID REFERENCES rules(id),
    parent_alert_id UUID REFERENCES alerts(id),        -- Update/Cancel encadenados
    msg_type        TEXT NOT NULL DEFAULT 'Alert' CHECK (msg_type IN ('Alert','Update','Cancel')),
    status          TEXT NOT NULL CHECK (status IN
                    ('pending','approved','rejected','expired','sending','sent','partial','failed','cancelled')),
    severity        TEXT NOT NULL CHECK (severity IN ('minor','moderate','severe','extreme')),
    urgency         TEXT NOT NULL CHECK (urgency IN ('Immediate','Expected','Future','Past','Unknown')),
    certainty       TEXT NOT NULL DEFAULT 'Likely' CHECK (certainty IN ('Observed','Likely','Possible','Unlikely','Unknown')),
    event           TEXT NOT NULL CHECK (event IN ('Flood','FlashFlood','Landslide','Tsunami','Storm','Other')),
    headline        TEXT NOT NULL,
    description     TEXT,
    instruction     TEXT,
    cap_xml         XML,
    evidence        JSONB,                             -- lecturas + pronóstico que dispararon la regla
    expires_at      TIMESTAMPTZ,
    approved_by     TEXT,
    approved_at     TIMESTAMPTZ,
    sent_at         TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Reemplaza alerts.zones UUID[] (un array no admite FK)
CREATE TABLE alert_zones (
    alert_id UUID NOT NULL REFERENCES alerts(id) ON DELETE CASCADE,
    zone_id  UUID NOT NULL REFERENCES zones(id),
    PRIMARY KEY (alert_id, zone_id)
);

CREATE TABLE alert_events (                            -- trazabilidad por canal
    id         BIGSERIAL PRIMARY KEY,
    alert_id   UUID NOT NULL REFERENCES alerts(id),
    channel    TEXT NOT NULL,
    state      TEXT NOT NULL CHECK (state IN ('queued','sent','delivered','failed','retrying')),
    detail     JSONB,
    ts         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE audit_log (                               -- append-only
    id         BIGSERIAL PRIMARY KEY,
    ts         TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor      TEXT NOT NULL,
    role       TEXT,
    action     TEXT NOT NULL,                          -- approve, reject, cancel, rule_update, send...
    entity     TEXT NOT NULL,
    entity_id  TEXT NOT NULL,
    before     JSONB,
    after      JSONB,
    ip         INET
);
REVOKE UPDATE, DELETE ON audit_log FROM PUBLIC;

CREATE TABLE shelters (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name       TEXT NOT NULL,
    geom       GEOMETRY(Point, 4326) NOT NULL,
    capacity   INTEGER CHECK (capacity >= 0),
    occupied   INTEGER NOT NULL DEFAULT 0 CHECK (occupied >= 0),
    status     TEXT NOT NULL CHECK (status IN ('active','full','closed')),
    contact    TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX shelters_geom_idx ON shelters USING GIST (geom);

-- Datos personales (LOPDP): cifrar phone y device_token en reposo (pgcrypto o cifrado de aplicación)
CREATE TABLE subscriptions (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    device_token BYTEA,
    phone        BYTEA,
    geom         GEOMETRY(Point, 4326),                -- redondear a ~500 m (minimización)
    zone_id      UUID REFERENCES zones(id),
    language     TEXT NOT NULL DEFAULT 'es' CHECK (language IN ('es','qu','jiv')),
    channels     TEXT[] NOT NULL DEFAULT ARRAY['push','cellbroadcast'],
    consent_at   TIMESTAMPTZ NOT NULL,
    consent_ver  TEXT NOT NULL
);
```

**Mapeo de severidad** (módulo `cap/severity_map.py`, única fuente de verdad): `minor→Minor`, `moderate→Moderate`, `severe→Severe`, `extreme→Extreme`. Los valores de BD van en minúscula; CAP exige capitalizados.

---

## 7. Motor de reglas

### 7.1 Condición (`condition`, JSONB)

```json
{
  "all": [
    { "station_type": "hidro", "metric": "level_m", "op": ">=",
      "value_ref": "threshold_alert",
      "window": { "n": 3, "min_consecutive": 3 } },
    { "source": "inamhi", "within_hours": 6,
      "forecast_precip_mm": { "op": ">=", "value": 80 } }
  ]
}
```

Soporta `all`, `any` y `not`. Validar con JSON Schema al crear/editar reglas.

### 7.2 Acción (`action`, JSONB)

```json
{
  "event": "Flood",
  "severity": "severe",
  "urgency": "Immediate",
  "certainty": "Likely",
  "target_zones": {
    "mode": "intersect_buffer",
    "buffer_m": 3000,
    "filter": { "vulnerability": { "op": ">=", "value": 0.5 } }
  },
  "channels": ["cell_broadcast", "push", "sms", "siren"],
  "message_template": "flood_es_v1",
  "ttl_hours": 12
}
```

`buffer_km` pasa a `buffer_m` y se ejecuta con `ST_DWithin(zones.geom::geography, station.geom::geography, :buffer_m)`.

### 7.3 Umbral físico, prioridad, ventana, histéresis y deduplicación

- **Umbral físico:** `hazard_threshold = threshold_X`, sin multiplicar por vulnerability. El canal observacional usa `stage_m` y el predictivo `discharge_m3s`; una zona puede tener umbrales en ambas unidades.
- **Prioridad de respuesta:** `response_priority = base × (1 + vuln_weight × vulnerability_acotada)`. `vuln_weight` se lee de `zones.vuln_weight` y, si es `NULL`, usa el default global `config.VULN_WEIGHT` (0.25 por defecto). La vulnerabilidad no modifica el nivel ni el caudal umbral.
- **Ventana móvil:** se exigen `min_consecutive` lecturas de las últimas `n` con `quality = 'ok'`. Evita falsos positivos por picos aislados.
- **Histéresis:** la regla se rearma cuando el valor baja de `0.9 × hazard_threshold` durante 3 lecturas.
- **Deduplicación:** mientras exista una alerta vigente (`sent`, no expirada) para la misma `(rule_id, zona)`, no se crea otra. Si la severidad sube se emite un `Update` con `<references>` a la anterior; si el riesgo cesa, un `Cancel`.
- **Cooldown:** `rules.cooldown_min` por `(rule_id, zona)`.
- **Canal predictivo:** `enable_geoglows_predictive_channel=false` por defecto; mientras esté
  apagado no se consulta GEOGLOWS ni se generan alertas. Los horizontes configurables son 72 h
  (operacional), 120 h (vigilancia reforzada) y 336 h (perspectiva). La probabilidad de excedencia
  usa `ensemble_exceedance_probability_min=0.40` y `ensemble_min_valid_members=41`, sujeta a
  validación local. Las evaluaciones se auditan en `forecast_evaluations`.

### 7.4 Aprobación y escalamiento

- Estados: `pending → approved | rejected | expired`.
- Si `pending` supera 3 min: notificación a todos los `approver` (push + SMS) y a los 6 min, a `admin`.
- Reglas con `auto_approve = true` solo se permiten para `severity ∈ {minor, moderate}` **o** para `severe/extreme` con acta de autorización SNGR registrada en la regla (`action.authorization_ref`). Esto lo valida el endpoint `POST /rules`.
- Rechazo y expiración se registran en `audit_log`.

### 7.5 Datos obsoletos (watchdog)

Si una estación crítica no reporta en `> 3 × su periodo`, se marca `stale`, se emite métrica `stations_stale_total` y se alerta a operadores. Una lectura `stale` nunca dispara reglas.

### 7.6 Evaluador (pseudocódigo)

```python
async def evaluate_rule(rule: Rule, ctx: EvalContext) -> AlertProposal | None:
    if not check_condition(rule.condition, ctx):
        return None
    zones = await geo.target_zones(rule.action["target_zones"], ctx.station)  # ST_DWithin sobre geography
    zones = dedup.filter_active(rule, zones)                                  # §7.3
    if not zones:
        return None
    return AlertProposal(
        rule_id=rule.id, zones=zones, evidence=ctx.snapshot(),
        status="approved" if rule.auto_approve else "pending",
    )
```

---

## 8. Generador CAP 1.2

Requisitos:

- `sender` institucional configurable (`CAP_SENDER`), p. ej. `alertas@sngr.gob.ec` (**confirmar dominio real con SNGR**; en v1 había `snr@soat.gob.ec`, probablemente un error).
- `identifier` único: `SOAT-EC-YYYYMMDD-NNNN` (secuencia diaria en BD).
- `<polygon>` generado desde `zones.geom` (formato CAP: `lat,lon lat,lon …`, **latitud primero**, anillo cerrado). `ST_AsGeoJSON` entrega lon,lat: invertir.
- Un `<area>` por zona; `<geocode>` con `zone_code`.
- `expires` calculado con `ttl_hours`.
- `msgType = Update | Cancel` incluyen `<references>` (`sender,identifier,sent`).
- Idioma: un `<info>` por idioma (`es-EC`, `qu`, `jiv`) cuando existan plantillas.
- Firma XMLDSig con `signer.py` (enveloped RSA-SHA256): en comunidad con par clave/certificado auto firmados (`CAP_PRIVATE_KEY_PEM` + `CAP_CERT_PEM`); el gateway ARCOTEL la validaría con su PKI institucional. La copia local del XSD no declara `ds:Signature`: validar ANTES de firmar.
- Validación XSD **antes** de firmar y de enviar. Descargar `CAP-v1.2.xsd` del sitio de OASIS y versionarlo en el repo.
- `status`: `Actual` en producción; `Test` en entornos no productivos (`config.CAP_STATUS`) para que nunca salgan alertas reales desde dev/staging.

Ejemplo (el polígono es ilustrativo):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
  <identifier>SOAT-EC-20261218-0001</identifier>
  <sender>alertas@sngr.gob.ec</sender>
  <sent>2026-12-18T14:30:00-05:00</sent>
  <status>Actual</status>
  <msgType>Alert</msgType>
  <scope>Public</scope>
  <info>
    <language>es-EC</language>
    <category>Met</category>
    <event>Flood</event>
    <responseType>Evacuate</responseType>
    <urgency>Immediate</urgency>
    <severity>Severe</severity>
    <certainty>Likely</certainty>
    <expires>2026-12-19T02:30:00-05:00</expires>
    <headline>Inundación inminente en Nobol</headline>
    <description>Nivel del río Daule supera umbral crítico. Crecida esperada en 4 horas.</description>
    <instruction>Evacuar al albergue más cercano indicado en la app.</instruction>
    <area>
      <areaDesc>Nobol, Guayas</areaDesc>
      <polygon>-1.91000,-79.63000 -1.91000,-79.61000 -1.93000,-79.61000 -1.93000,-79.63000 -1.91000,-79.63000</polygon>
      <geocode><valueName>zone_code</valueName><value>GYE-NOBOL-01</value></geocode>
    </area>
  </info>
</alert>
```

> Las rutas y albergues concretos no van fijos en `instruction`: se leen de `shelters` al generar la alerta (límite práctico de Cell Broadcast ≈ 90 caracteres por página; el texto largo va en push/app).

---

## 9. API REST

| Método | Ruta | Descripción | Auth |
|---|---|---|---|
| GET | `/api/v1/zones?bbox=…` | Polígonos en vista | pública |
| GET | `/api/v1/zones/{id}` | Detalle + estaciones cercanas | pública |
| GET | `/api/v1/shelters?near=lat,lng&radius_m=5000` | Albergues activos | pública |
| GET | `/api/v1/alerts?status=active` | Alertas activas | pública |
| GET | `/api/v1/alerts/{id}` | Detalle y evidencia | operator+ |
| POST | `/api/v1/alerts/{id}/approve` | Aprobar | approver |
| POST | `/api/v1/alerts/{id}/reject` | Rechazar (motivo obligatorio) | approver |
| POST | `/api/v1/alerts/{id}/cancel` | Cancelar (emite CAP `Cancel`) | approver |
| POST | `/api/v1/alerts/{id}/update` | Actualizar/escalar publicado (emite CAP `Update`) | approver |
| POST | `/api/v1/rules` | Crear regla | admin |
| PUT | `/api/v1/rules/{id}` | Editar (incrementa `version`) | admin |
| GET | `/api/v1/readings?station_id=…&from=…&to=…` | Serie temporal | operator+ |
| POST | `/api/v1/subscriptions` | Alta con consentimiento | pública + captcha |
| DELETE | `/api/v1/subscriptions/{id}` | Derecho al olvido | titular |
| GET | `/healthz`, `/readyz`, `/metrics` | Salud y métricas | interna |
| WS | `/ws/alerts` | Alertas en vivo | token |

- Auth: JWT (panel, con roles), API key + HMAC con timestamp anti-replay (integraciones), rate limiting por IP, captcha en endpoints públicos de escritura.
- **Aprobación con doble factor:** `approve` exige re-autenticación reciente (TOTP) para `severe/extreme`.
- Idempotencia: `Idempotency-Key` en los `POST` de aprobación/cancelación.
- Errores: formato RFC 9457 (`application/problem+json`).

---

## 10. App móvil ciudadana

Stack: React Native + Expo + TypeScript, Zustand, WatermelonDB, expo-notifications, MapLibre.

**Pantallas:** Onboarding (permisos + consentimiento LOPDP) · Home (semáforo, próxima alerta, "Estoy a salvo") · Mapa (offline) · Alerta activa (pantalla completa) · Albergues · Historial · Ajustes (canales, idioma `es`/`qu`/`jiv`, contactos de emergencia).

**Offline-first**

- Sincronización de WatermelonDB cada 15 min en background y al abrir la app.
- Alertas críticas se persisten localmente; el push es *data-only* de alta prioridad y la app decide cómo mostrar según `severity`.
- Tiles vectoriales por provincia pre-descargados (máx. 50 MB).
- Al abrir la app sin red muestra la última alerta activa no expirada desde caché.

**Notificaciones**

- Push FCM/APNs como complemento de Cell Broadcast (que es el canal primario y no requiere app).
- Deep link a la alerta; sonido/vibración por severidad; canal Android de alta importancia y *critical alerts* en iOS (requiere entitlement de Apple).
- Deduplicación por `cap_identifier` entre push, SMS y Cell Broadcast.

**Accesibilidad:** contraste alto, lector de pantalla, no depender solo del color en el semáforo.

---

## 11. Panel administrativo

- **Mapa en vivo:** MapLibre + capas PostGIS + WebSocket.
- **Cola de aprobación:** detalle con evidencia (lecturas, pronóstico, zonas y población afectada), Aprobar/Rechazar/Cancelar, cuenta regresiva del SLA.
- **Reglas:** editor con validación por JSON Schema y vista previa de zonas afectadas (*dry-run*, sin enviar).
- **Estaciones:** umbrales y estado `stale`.
- **Albergues:** CRUD + ocupación.
- **Reportes:** SITREP en PDF/CSV.
- **Auditoría:** visor de `audit_log`.
- **Modo simulacro:** alertas con `status = Exercise`, visibles solo para suscriptores de prueba.

Roles: `viewer`, `operator`, `approver` (SNGR), `admin`.

---

## 12. IoT / sirenas

- ESP32 + LoRa (SX1276) → ChirpStack → MQTT `sirens/{zone_code}/cmd`.
- Broker con TLS y ACL por topic.
- Comando firmado con HMAC-SHA256 que incluye `nonce` y `ts`; la sirena rechaza comandos con más de 60 s de antigüedad o con `nonce` repetido.
- Heartbeat cada 5 min; alerta si una sirena lleva > 15 min sin reportar.
- Prueba programada mensual de sirenas (comando `test`) con registro en `audit_log`.
- Sensores de nivel: publican en `sensors/{code}/level`; el ingestor los guarda como `source='iot'` con `quality` según validación de rango.

---

## 13. Seguridad, cumplimiento y accesibilidad

- **LOPDP:** consentimiento explícito y versionado, minimización (ubicación aproximada), cifrado de `phone` y `device_token`, derecho al olvido, política de retención.
- **Firma de alertas** (§8) y gestión de claves en KMS/HSM o *secret manager*; rotación documentada.
- **Secretos** nunca en el repositorio; `.env.example` sin valores reales.
- **Logs:** nunca PII; usar `redact()`.
- **Rate limiting, captcha, CORS restrictivo, TLS en todo el tránsito.**
- **Dependencias:** Trivy, `pip-audit`, `npm audit` en CI.
- **WCAG 2.2 AA** en panel; lectores de pantalla en app.
- **Idiomas:** `es-EC`, `qu` (kichwa), `jiv` (shuar) con i18next. Las traducciones de mensajes de alerta deben ser revisadas por hablantes nativos/autoridad competente antes de usarse en producción.
- **Auditoría:** `audit_log` append-only.

---

## 14. Despliegue y observabilidad

- Dev: `docker-compose up -d` (Postgres/PostGIS, Redis, backend, admin, Mosquitto).
- Prod: Kubernetes; dispatcher con HPA por longitud de cola; PostgreSQL con réplica y backups probados; Redis con persistencia AOF.
- **Failover:** si el rule-engine o el dispatcher caen, la cola persiste y se reanuda; las alertas aprobadas no se pierden (estado en BD, entrega *at-least-once* con idempotencia por `cap_identifier`).
- **Reintentos** con backoff exponencial y *circuit breaker* por canal; si Cell Broadcast falla, se intensifica push/SMS y se alerta a operadores.
- Métricas:
  - `alert_e2e_latency_seconds` (umbral → primer canal enviado)
  - `alert_approval_wait_seconds`
  - `alerts_pending_approval_total`
  - `dispatcher_failures_total{channel}`
  - `stations_stale_total`
  - `iot_sirens_offline_total`
- Alertas de operación: `e2e_latency > 300s` (solo ruta automática), `dispatcher_failures > 5%`, `pending_approval > SLA` → PagerDuty/Slack.

---

## 15. Estrategia de pruebas

- **Unitarias:** evaluador (umbral físico y prioridad, ventana, histéresis, dedup), severity_map, generador CAP (XSD, polígono lat/lon, firma).
- **Propiedad/geo:** casos con buffer en metros comparados contra cálculo en UTM.
- **Integración:** mocks de INAMHI/ARCOTEL con `respx`; PostGIS real en contenedor (testcontainers).
- **E2E:** Playwright (panel), Detox (app).
- **Simulación:** `simulate_flood.py` con escenarios por provincia (Guayas, Manabí, Esmeraldas), incluyendo falla de un canal y timeout de aprobación.
- **Carga:** 1 M de suscripciones simuladas para dimensionar el dispatcher.
- **Cobertura mínima:** 80 % en `rule_engine`, `cap` y `dispatcher`.

---

## 16. Roadmap por fases

| Fase | Duración | Entregable |
|---|---|---|
| 0 | 1 sem | Convenios y accesos: INAMHI, SNGR, ARCOTEL, XSD y claves de firma; datos oficiales de zonas |
| 1 | 2 sem | Backend base + modelo de datos + ingestor INAMHI (mock) |
| 2 | 2 sem | Rule engine + CAP generator + dispatcher simulado |
| 3 | 3 sem | App móvil MVP |
| 4 | 2 sem | Panel admin con cola de aprobación |
| 5 | 2 sem | Integración real ARCOTEL + SMS + push |
| 6 | 2 sem | IoT sirenas + LoRaWAN piloto |
| 7 | 2 sem | Hardening, auditoría, accesibilidad, i18n, simulacro nacional |

La Fase 0 es nueva: las integraciones con ARCOTEL/SNGR dependen de acuerdos institucionales y suelen ser el camino crítico.

---

## 17. `CLAUDE.md` (arranque para Claude Code)

```markdown
# SOAT-EC — Sistema de Orquestación de Alertas Tempranas

## Contexto
Sistema para Ecuador que consume datos de INAMHI, SNGR y ECU 911, evalúa reglas
geoespaciales y despacha alertas CAP 1.2 por Cell Broadcast, push, SMS y sirenas IoT.
App ciudadana offline-first + panel admin. Spec completa en `SPEC.md`.

## Stack
- Backend: Python 3.12, FastAPI, SQLAlchemy 2 + GeoAlchemy2, Alembic, PostgreSQL 16 + PostGIS
- Cola: Redis Streams
- Mobile: React Native (Expo) + TypeScript + WatermelonDB + Zustand
- Admin: React 18 + Vite + TypeScript + MapLibre GL JS + TanStack Query
- IoT: Mosquitto MQTT + ChirpStack

## Reglas de desarrollo
1. Todo endpoint nuevo debe tener test (pytest) y docstring OpenAPI.
2. Todo modelo nuevo va con migración Alembic y seed en `data/`.
3. CAP XML se valida contra `backend/app/cap/schemas/cap_1_2.xsd` antes de firmar y enviar.
4. Consultas geoespaciales siempre con PostGIS. Distancias en metros: `geography` o EPSG:32717, nunca grados.
5. No hardcodear umbrales: leer de `stations.threshold_*` o `zone_thresholds`; `zones.vulnerability` solo ajusta la prioridad de respuesta (SPEC §7.3).
6. Mobile: componentes funcionales y hooks; estado global con Zustand.
7. Admin: TanStack Query para datos; MapLibre para mapas.
8. Seguridad: nunca loggear PII (phone, device_token). Usar `redact()`.
9. i18n obligatorio en strings visibles (`i18next`).
10. Commits en español, Conventional Commits.
11. Severidad en BD en minúscula; convertir con `cap/severity_map.py`, nunca a mano.
12. Fuera de producción `CAP_STATUS=Test`: ninguna alerta de dev/staging puede salir como `Actual`.
13. Los datos de `seed_zones.geojson` son de ejemplo; no usarlos como datos oficiales.

## Comandos
- `docker-compose up -d` → Postgres, Redis, backend, Mosquitto
- `cd backend && pytest` → tests
- `cd mobile && npx expo start` → app
- `cd admin && npm run dev` → panel
- `python backend/scripts/load_seed.py` → carga zonas de ejemplo
- `python backend/scripts/simulate_flood.py --province esmeraldas` → simulación E2E

## Orden de implementación sugerido
1. `db/models.py` + migración inicial + `scripts/load_seed.py`
2. `ingestor/inamhi.py` (con mock)
3. `rule_engine/` (evaluator, geo, dedup) + tests
4. `cap/` (generator, severity_map, validator XSD, signer) + tests
5. `dispatcher/` (simulado primero, con reintentos)
6. `api/` + WebSocket + audit_log
7. `mobile/` MVP
8. `admin/` cola de aprobación

## Referencias
- CAP 1.2: https://docs.oasis-open.org/emergency/cap/v1.2/
- PostGIS: https://postgis.net/docs/
- ARCOTEL Cell Broadcast: `docs/arcotel_integration.md`
```

---

## 18. Criterios de aceptación del MVP

1. Al inyectar una lectura que cumple la ventana móvil sobre `threshold_alert` físico, el sistema genera la propuesta en < 30 s.
2. El CAP generado valida contra el XSD de CAP 1.2 sin errores y el polígono usa orden lat,lon con anillo cerrado.
3. El dispatcher simulado registra envío exitoso a los 4 canales en `alert_events`; con un canal forzado a fallar, reintenta y marca `partial` sin bloquear los demás.
4. Una lectura aislada (1 de 3) **no** dispara alerta; una vigente no se duplica (dedup) y la escalada genera `Update`.
5. Con la app abierta tras recibir el push, muestra la alerta a pantalla completa en < 10 s. Sin conexión, al abrir la app muestra la última alerta activa desde caché local.
6. El panel permite aprobar/rechazar/cancelar con registro en `audit_log`; una propuesta `pending` > 3 min escala a los aprobadores.
7. La ruta auto-aprobada cumple p95 < 5 min extremo a extremo en la simulación.
8. Cobertura ≥ 80 % en `rule_engine`, `cap` y `dispatcher`.
9. `seed_zones.geojson` carga sin errores y todas las geometrías pasan `ST_IsValid`.

---

## 19. Registro de cambios v1 → v2

| # | Cambio | Motivo |
|---|---|---|
| 1 | Buffers en metros con `geography`/UTM | `buffer_km` sobre EPSG:4326 operaba en grados |
| 2 | Tabla `alert_zones` | `UUID[]` no admite FK |
| 3 | Mapeo de severidad y `CHECK` en `urgency`, `event`, `certainty` | BD en minúscula vs. CAP capitalizado |
| 4 | Criterio 4 del MVP reformulado | Un push no llega en modo avión |
| 5 | Dos SLO (automática vs. con aprobación) y escalamiento | La v1 mezclaba aprobación humana con < 5 min |
| 6 | Umbral físico, prioridad por vulnerabilidad, ventana, histéresis, dedup, cooldown | Evitar falsos positivos sin alterar magnitudes físicas |
| 7 | CAP `Update`/`Cancel`, `expires`, firma, `status=Test` fuera de prod | Ciclo de vida completo y seguridad en dev |
| 8 | Polígono CAP en orden lat,lon generado desde PostGIS | El ejemplo tenía placeholder y GeoJSON usa lon,lat |
| 9 | `sender` configurable y a confirmar | `snr@soat.gob.ec` parecía un typo |
| 10 | `audit_log`, `alert_events` y `readings` particionada con `UNIQUE` | Tablas citadas pero no definidas; idempotencia |
| 11 | Watchdog de estaciones `stale` | Una estación caída no debe pasar desapercibida |
| 12 | Cifrado de PII y ubicación aproximada | LOPDP y minimización |
| 13 | Códigos de idioma `qu`, `jiv` | `ktchwa`/`shua` no eran códigos válidos |
| 14 | ECU 911 como fuente y ARCOTEL como salida en el diagrama | Rol ambiguo en la v1 |
| 15 | Fase 0 de convenios; seed con Esmeraldas | Camino crítico institucional |

# SOAT-EC — Alertas tempranas comunitarias para Ecuador

> **Proyecto comunitario y NO OFICIAL.** No tiene vínculo con SNGR, INAMHI, ECU 911 ni ARCOTEL y no reemplaza sus canales. En una emergencia siga las indicaciones oficiales y llame al **911**.

SOAT-EC reúne datos públicos hidrometeorológicos, aplica reglas geoespaciales y difunde avisos localizados (push y otros canales) con una app ciudadana offline-first y un panel de moderación. Los avisos propios de la comunidad siempre pasan por un moderador.

## Estado
Fases 1 y 2 en curso: datos PostGIS, ingestor INAMHI (mock), motor de reglas y propuestas de aviso pendientes de moderación. Simulación E2E: `python backend/scripts/simulate_flood.py`.

| Módulo | Estado |
|---|---|
| Modelo de datos + migración | listo |
| Seed de zonas (ejemplo) | listo |
| Ingestor INAMHI | listo con mock; falta validar contra la API real |
| Motor de reglas | listo (umbral físico, prioridad por vulnerabilidad, ventana, histéresis, dedup) |
| Generador CAP 1.2 (XSD oficial) | listo; falta Update/Cancel y firma |
| API de moderación (JWT, roles, auditoría) | lista |
| Endpoints públicos (zonas, avisos, CAP) | listos |
| Dispatcher y worker | canales simulados |
| App móvil / Panel | pendiente |

## Arranque rápido
```bash
cp .env.example backend/.env
docker-compose up -d
curl localhost:8000/api/v1/about
```

## Moderación por API
```bash
cd backend && python scripts/create_moderator.py ana approver      # pide contraseña (>= 12 car.)
TOKEN=$(curl -s localhost:8000/api/v1/auth/login -H 'content-type: application/json' \
  -d '{"username":"ana","password":"..."}' | python -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/v1/moderation/alerts        # pendientes
curl -X POST -H "Authorization: Bearer $TOKEN" localhost:8000/api/v1/moderation/alerts/<id>/approve
python scripts/worker.py --once      # despacha las aprobadas (canales SIMULADOS)
```
**Regla de dos personas:** las alertas `severe`/`extreme`, o con respuesta `Evacuate`, necesitan la aprobación de dos moderadores *distintos*; con una sola quedan `pending`. Un rechazo cancela el aviso. El respaldo está en la base de datos, no solo en el código. La respuesta por defecto es `Prepare`.

Roles: `viewer` (lee) < `operator` (+ auditoría) < `approver` (aprueba/rechaza) < `admin`. Documentación interactiva en `/docs`.

## Estado hidrológico del sistema

- **Implementado:** doble canal de umbrales (`stage_m` observacional y `discharge_m3s` predictivo),
  separación entre umbral físico y prioridad de respuesta con `vuln_weight` por zona y default global,
  conector GEOGLOWS con mock y fixtures,
  control de calidad de ensamble, inversión acotada de curvas, auditoría `forecast_evaluations` y
  semilla de correspondencias candidatas. El paquete `soat_ec_reach_mapping` genera evidencia GIS en
  un entorno aislado; `backend/scripts/load_reach_mapping_evidence.py` importa su CSV revisado con
  validaciones independientes, deduplicación idempotente y estado siempre `low`/`pending`.
- **Bloqueado:** el canal predictivo está deshabilitado con
  `enable_geoglows_predictive_channel=false`. No consulta GEOGLOWS ni genera alertas mientras esté
  apagado. Las cinco correspondencias iniciales están `pending`, con confianza `low`,
  `activation_allowed=false` y versión de red sin inventar.
- **Requiere validación externa:** correspondencias tramo–zona, tiempos de viaje, umbrales
  hidrológicos, datum y vigencia de las curvas INAMHI, y calibración local del umbral de excedencia
  del 40 %. Las zonas ESM-ESMER-01, ESM-RVERD-01, ESM-QUINI-01 y MAN-PORTO-01 quedan
  `no_geoglows` hasta demostrar una correspondencia válida.
- La señal predictiva, si algún día se habilita, nace `pending` y requiere moderación; no se
  auto-aprueba ni sustituye los avisos oficiales. Detalle en `docs/DISENO_HIDROLOGICO.md` y
  `ROADMAP.md`.

## Documentación
- `SPEC.md` — especificación técnica
- `docs/MODO_COMUNITARIO.md` — reglas del proyecto no oficial (prevalece sobre la spec)
- `CONTRIBUTING.md` — cómo colaborar
- `ROADMAP.md` — hoja de ruta y primeros issues
- `docs/DESPLIEGUE_NUBE.md` — guía de despliegue piloto en Cloud Run + Supabase

Licencia: AGPL-3.0 (si alguien opera una versión modificada como servicio, debe publicar sus cambios).

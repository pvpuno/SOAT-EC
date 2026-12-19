# SOAT-EC — Alertas tempranas comunitarias (NO OFICIAL)

## Contexto
Proyecto open source (AGPL-3.0) para Ecuador, sin vínculo con SNGR/INAMHI/ECU 911/ARCOTEL.
Consume datos públicos, evalúa reglas geoespaciales y difunde avisos por push y otros canales
propios. Spec: `SPEC.md`. Reglas del proyecto no oficial: `docs/MODO_COMUNITARIO.md` (prevalece).

## Reglas de desarrollo
1. Todo endpoint nuevo: test (pytest) + docstring OpenAPI.
2. Todo modelo nuevo: migración Alembic + seed en `backend/data/` + test en `test_models_metadata.py`.
3. CAP XML se valida contra `backend/app/cap/schemas/cap_1_2.xsd` antes de enviar.
4. PostGIS siempre; distancias en metros con `geography` o EPSG:32717, nunca grados.
5. Sin umbrales hardcodeados: `stations.threshold_*` y `zones.vulnerability`.
6. Mobile: componentes funcionales + hooks, estado con Zustand. Admin: TanStack Query + MapLibre.
7. Nunca loggear PII; usar `redact()`. i18n obligatorio (`i18next`).
8. Commits en español, Conventional Commits.
9. Severidad vía `cap/severity_map.py`. Fuera de prod, CAP `status=Test`.
10. **No suplantar entidades oficiales**: todo mensaje lleva `config.disclaimer` y la etiqueta [NO OFICIAL].
11. `auto_approve` prohibido en reglas comunitarias (CHECK en BD); solo `official_relay` puede ser automático.
12. Aprobar NO despacha: solo el worker envía alertas `approved`; nunca despachar vencidas ni pendientes.
12a. Regla de dos personas: `approvals_required` se fija al crear la alerta (`moderation.required_approvals`); el trigger `enforce_approval_quorum` impide liberar sin quórum. Nunca saltarla ni bajar `MIN_APPROVALS_HIGH_RISK` en producción.
12a2. `response_type` por defecto = `Prepare`; `Evacuate` solo si la regla lo pide expresamente (y entonces exige dos personas).
12b. El rol del moderador se lee de la BD en cada petición (nunca del token). Endpoints públicos no exponen evidencia ni moderadores.
12c. `[NO OFICIAL]` se quita solo si `ALERT_MODE=official` y la alerta está aprobada; en modo comunitario 'approved' = moderador, no SNGR.
13. No implementar `dispatcher/arcotel.py` sin convenio institucional.

## Comandos
- `docker-compose up -d` → Postgres/PostGIS, Redis, backend (migra y carga seed)
- `cd backend && pip install -e ".[dev]" && pytest` (con `TEST_DATABASE_URL` corre también los tests `db`)
- `cd backend && alembic upgrade head` · `python scripts/load_seed.py`
- `python backend/scripts/simulate_flood.py --province esmeraldas` (y `--cleanup`)
- `python backend/scripts/create_moderator.py <usuario> <rol>` · `python backend/scripts/worker.py --once`
- `ruff check backend`

## Siguiente en el orden de implementación
1. ✅ models + migración + seed
2. ✅ `ingestor/` (contrato INAMHI supuesto: validar)
3. ✅ `rule_engine/` + `pipeline.py`
4. ✅ `cap/generator.py` (CAP Update/Cancel y firma: pendientes)
5. ✅ `dispatcher/` simulado + `moderation.py`; canales reales: siguiente
6. ✅ `api/` (auth JWT, moderación, público) + audit_log; WebSocket: pendiente
7. `mobile/` MVP  8. `admin/` cola de moderación

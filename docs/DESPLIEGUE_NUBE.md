# Despliegue piloto en la nube: Cloud Run + Supabase

> **Guía no ejecutada de extremo a extremo.** Los comandos provienen de la documentación oficial de
> [Google Cloud Run](https://cloud.google.com/run/docs) y [Supabase](https://supabase.com/docs);
> verifícalos antes de usarlos en producción. Al preparar este documento **no se desplegó nada** y no se
> crearon recursos en la nube. El objetivo es un piloto con datos de ejemplo, no exposición pública real
> (ver el checklist final).

## Arquitectura objetivo

- **Backend FastAPI** → Cloud Run, con la imagen de `backend/Dockerfile`. El contenedor escucha en
  `$PORT` (Cloud Run define `PORT=8080`; en local sigue siendo 8000).
- **PostgreSQL + PostGIS** → Supabase (plan Free). Las migraciones Alembic crean las extensiones
  `postgis` y `pgcrypto` solas.
- **Migraciones y seed** → se ejecutan contra Supabase desde tu máquina o desde el CI, no desde el
  contenedor.
- **Redis** → no hace falta: el código solo tiene `REDIS_URL` en `config.py`, ningún módulo lo usa.
- **Worker de despacho** → pendiente de programador (ver sección dedicada más abajo).

## 1. Supabase (base de datos)

1. Crea un proyecto en el [plan Free](https://supabase.com/pricing) y elige la región más cercana
   (p. ej. `us-east-1`). Guarda la contraseña de la base de datos en un gestor de secretos.
2. Las migraciones ejecutan `CREATE EXTENSION IF NOT EXISTS postgis` y `pgcrypto`. Si el rol no tiene
   permiso, habilítalas desde el SQL Editor del proyecto.
3. Obtén la cadena de conexión en **Project Settings → Database → Connection string**. Para la app y
   las migraciones usa la **Direct connection** (puerto 5432):

   ```text
   postgresql+psycopg://postgres:<password>@db.<project-ref>.supabase.co:5432/postgres
   ```

   El pooler (puerto 6543, modo transaction) es opcional; si lo usas, verifica el manejo de prepared
   statements con psycopg.
4. Límites del plan Free: 500 MB de base de datos, **pausa tras 1 semana de inactividad** de la base de
   datos y **sin backups automáticos**. Si el worker consulta la base periódicamente, el proyecto no se
   pausa. Mientras tanto, haz backups manuales con `pg_dump`.

## 2. Google Cloud (backend)

1. Instala la [gcloud CLI](https://cloud.google.com/sdk/docs/install), crea un proyecto con cuenta de
   facturación. El tier gratuito de Cloud Run requiere tarjeta, pero no genera costo mientras el uso
   quede dentro de las cuotas mensuales.
2. Habilita las APIs:

   ```bash
   gcloud services enable run.googleapis.com artifactregistry.googleapis.com \
     cloudbuild.googleapis.com secretmanager.googleapis.com
   ```

3. Guarda los secretos (nunca en el repo):

   ```bash
   # DATABASE_URL de Supabase (direct connection del paso 1.3)
   printf '%s' 'postgresql+psycopg://postgres:<password>@db.<project-ref>.supabase.co:5432/postgres' \
     | gcloud secrets create soat-db-url --data-file=-

   # JWT_SECRET propio, >= 32 caracteres (generarlo así, como sugiere .env.example):
   python -c 'import secrets; print(secrets.token_urlsafe(48))'
   # pégalo en el siguiente comando:
   gcloud secrets create soat-jwt-secret --data-file=-
   ```

4. Despliega desde el repo (la carpeta `backend/` contiene el Dockerfile):

   ```bash
   cd backend
   gcloud run deploy soat-ec --source . --region us-central1 \
     --set-env-vars ENV=staging,ALERT_MODE=community,CAP_SENDER=alertas.tudominio.org,CORS_ORIGINS='[]' \
     --set-secrets DATABASE_URL=soat-db-url:latest,JWT_SECRET=soat-jwt-secret:latest \
     --allow-unauthenticated
   ```

   - `ENV=staging` deja los CAP con `status=Test`. Con `ENV=prod`, `assert_production_ready` exige:
     `JWT_SECRET` propio de ≥ 32 caracteres, `MIN_APPROVALS_HIGH_RISK >= 2`, `TWO_PERSON_SEVERITIES`
     con `severe` y `extreme`, y `CAP_SENDER` que no sea `example.org`.
   - `INAMHI_BASE_URL` vacío = ingestor **mock**, sin peticiones reales a la red. No lo configures hasta
     validar la API real de INAMHI (Fase B).
   - `--allow-unauthenticated` hace la API pública, como está pensada los endpoints públicos. La
     moderación sigue protegida por JWT. Quítalo si prefieres restringir el acceso con IAM.

5. Ejecuta migraciones, seed y el primer moderador **desde tu máquina**, apuntando a Supabase:

   ```bash
   cd backend
   export DATABASE_URL='postgresql+psycopg://postgres:<password>@db.<project-ref>.supabase.co:5432/postgres'
   alembic upgrade head
   python scripts/load_seed.py
   MODERATOR_PASSWORD='<contraseña de 12+ chars>' python scripts/create_moderator.py ana admin
   ```

6. Verificación:

   ```bash
   curl https://<servicio>.a.run.app/healthz
   curl https://<servicio>.a.run.app/readyz   # debe devolver la versión de PostGIS
   curl https://<servicio>.a.run.app/api/v1/about
   ```

## 3. Worker de despacho (pendiente)

`scripts/worker.py` es un worker de desarrollo y los canales son **simulados** (`MockChannel`). Opciones:

- **Piloto:** ejecutar `python scripts/worker.py --once` periódicamente desde un entorno que tenga
  acceso a la base de datos (tu máquina o una tarea del CI).
- **Producción:** un Cloud Run Job con la misma imagen ejecutando `python scripts/worker.py --once`,
  disparado cada 5 minutos por Cloud Scheduler. Requiere configurar la invocación autenticada del job;
  los comandos exactos no están probados en esta guía — consúltalos en la documentación de
  [Cloud Run jobs](https://cloud.google.com/run/docs/create-jobs) y
  [Cloud Scheduler](https://cloud.google.com/scheduler/docs).

## Cambios de infraestructura incluidos en este PR

- `backend/Dockerfile`: el `CMD` ahora respeta `$PORT` (requerido por Cloud Run) y ya no incluye
  `--reload`. `docker-compose` no se ve afectado porque define su propio `command`.
- Esta guía y su enlace en el README.

## Checklist antes de exponer público

- [ ] **Fase B:** datos reales validados (API INAMHI, polígonos y umbrales calibrados). Hoy todo es de
  ejemplo y el ingestor usa mock.
- [ ] **LOPDP:** cifrado de teléfono/token en suscripciones (las columnas existen; el cifrado está
  pendiente) y consentimiento/versionado.
- [ ] **Backups** de Supabase (el plan Free no tiene automáticos).
- [ ] **Simulacro** cerrado con la comunidad (piloto).
- [ ] Secretos solo en Secret Manager; `.env.example` sin valores reales; nada de PII en logs ni fixtures.
- [ ] `ALERT_MODE=community`, etiqueta `[NO OFICIAL]` y disclaimer activos; sin dominios `.gob.ec`.

## Límites gratuitos a tener en cuenta

| Recurso | Límite |
|---|---|
| Cloud Run | Cuota mensual "siempre gratis"; requiere cuenta de facturación |
| Supabase Free | 500 MB, pausa por inactividad de la base de datos, sin backups automáticos |

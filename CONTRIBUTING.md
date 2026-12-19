# Cómo contribuir

¡Gracias por querer ayudar! Este proyecto es comunitario y **no oficial** (lee `docs/MODO_COMUNITARIO.md`).

## Primeros pasos
```bash
git clone <tu-fork> && cd soat-ec
cp .env.example backend/.env
docker-compose up -d            # Postgres/PostGIS, Redis, backend (migra y carga el seed)
cd backend && pip install -e ".[dev]"
TEST_DATABASE_URL=postgresql+psycopg://soat:soat@localhost:5432/soat pytest
```
La API queda en http://localhost:8000/docs. Para probar la moderación crea un usuario con `python backend/scripts/create_moderator.py ana approver`.

## Flujo
1. Busca un issue con la etiqueta `good first issue` o abre uno para discutir tu idea.
2. Rama `feat/…` o `fix/…`; commits en español con Conventional Commits (`feat(cap): …`).
3. Abre un PR con la plantilla completa; el CI debe pasar.

## Reglas que más importan
- Distancias siempre en metros con `geography`/EPSG:32717, nunca en grados.
- Sin umbrales hardcodeados; severidad solo vía `cap/severity_map.py`.
- Nunca PII en logs, tests ni datos de ejemplo.
- Los polígonos de `seed_zones.geojson` son de ejemplo; si aportas datos reales, cita la fuente y la licencia.

## Dónde ayudar
Ingestor INAMHI · motor de reglas · generador CAP · app móvil (React Native) · panel (React) · traducciones kichwa/shuar (revisadas por hablantes nativos) · documentación · pruebas.

## Conducta
Trato respetuoso y colaborativo. No se tolera el acoso. Los reportes se envían a los maintainers por los canales indicados en `SECURITY.md`.

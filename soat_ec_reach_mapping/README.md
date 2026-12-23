# SOAT-EC — GEOGLOWS reach-to-risk-zone mapping

Pipeline reproducible para calcular evidencia geométrica y topológica entre zonas de riesgo PostGIS y reaches GEOGLOWS. No valida hidrológicamente ni habilita alertas.

## 1. Entorno

Recomendado: Python 3.12, PostgreSQL 16, PostGIS 3.4.

```bash
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell
# .venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -e '.[test]'
```

O instale `requirements.txt`.

## 2. Preparar GEOGLOWS GIS

Descargue la hidrografía RFS V2 para las VPU que cubren las nueve zonas. El insumo requerido es `streams_{vpu}.gpkg`, con líneas y los campos `LINKNO` y `DSLINKNO`. Mantenga también la versión de la metadata con latitud/longitud de outlet y las áreas/orden disponibles.

Ejemplo de estructura local (no se incluyen datos GEOGLOWS en este paquete):

```text
data/
└── geoglows/
    ├── streams_<VPU>.gpkg
    └── package-metadata-table.parquet
```

La capa de streams puede incluir atributos de orden y áreas (`strmOrder`, `USContArea`, `DSContArea`). La metadata puede incluir `latitude`, `longitude`, `areasqkm` y/o `DSLINKNO`. En RFS V2, la documentación ubica `DSLINKNO` y `USLINKNOs` en `nexus_{vpu}.gpkg`; cuando `DSLINKNO` no está en las líneas ni en la metadata, indique `--nexus-file data/geoglows/nexus_<VPU>.gpkg` para reconstruir el enlace dirigido. El script falla si hay contradicciones entre fuentes. El script resuelve nombres comunes ignorando mayúsculas/minúsculas. Si su descarga usa otros nombres, añádalos a los alias de `choose_column()`/`_normalise_metadata()` antes de ejecutar; no renombre valores semánticos de manera arbitraria.

**Importante:** la tabla de metadata de `geoglows` no sustituye a las líneas de `streams_{vpu}.gpkg`. `latlon_to_river()` devuelve el outlet más cercano, no una conexión de red.

## 3. Configurar PostGIS

El script asume por defecto:

- tabla `public.zones`;
- PK `zone_id`;
- código de zona `zone_code`;
- geometría `geom` en SRID 4326;
- tabla de salida `public.zone_reach_mapping`, que ya existe.

Ajuste los argumentos de columnas si el esquema físico difiere. La lectura de geometría transforma a EPSG:4326. No se ejecuta cálculo de distancia dentro de SQL; el script calcula con PyProj/Geod. Si se opta por una variante SQL, las distancias deben usar `geography` (por ejemplo, `ST_Distance(point::geography, boundary::geography)`) y no grados de `geometry`.

Ejemplo de variables:

```bash
export DATABASE_URL='postgresql+psycopg://soat_user:***@localhost:5432/soat_ec'
```

## 4. Ejecutar en modo evidencia (predeterminado y recomendado)

```bash
python scripts/compute_zone_reach_mapping.py \
  --streams-file data/geoglows/streams_<VPU>.gpkg \
  --metadata-file data/geoglows/package-metadata-table.parquet \
  --nexus-file data/geoglows/nexus_<VPU>.gpkg \
  --network-version 'GEOGLOWS_RFSv2_<fecha-descarga>_<VPU>' \
  --out-dir output/reach_mapping
```

Si el GeoPackage usa varias capas, indique `--streams-layer <nombre>`. Si la metadata no dispone de outlets completos, el fallback oficial es opcional y puede ser lento:

```bash
python scripts/compute_zone_reach_mapping.py \
  --streams-file data/geoglows/streams_<VPU>.gpkg \
  --metadata-file data/geoglows/package-metadata-table.parquet \
  --geoglows-outlet-fallback \
  --network-version 'GEOGLOWS_RFSv2_<fecha-descarga>_<VPU>'
```

Radios usados por defecto:

- 5 km para el resto de zonas;
- 15 km para `ESM-RVERD-01` (para examinar el outlet reportado a 12,8 km);
- 10 km para `ESM-QUINI-01` y `MAN-PORTO-01`.

Puede configurar el radio general mediante `--default-radius-km`. Los overrides por zona se documentan en el script y en el manifiesto.

Archivos generados:

| Archivo | Contenido |
|---|---|
| `zone_reach_candidates.csv` | Una fila por par zona–outlet candidato; incluye clasificación, métricas, ruta LINKNO, motivo y siguiente acción |
| `zone_summary.csv` | Estado agregado por zona y radio usado |
| `zone_reach_candidates.geojson` | Puntos outlet para revisión en QGIS |
| `zone_reach_routes.geojson` | Geometría de la cadena de línea central recorrida hasta la zona |
| `run_manifest.json` | Versión, fecha, conteos, bordes colgantes, ciclos, reglas y limitaciones |

Los archivos GeoJSON se pueden cargar en QGIS junto con `zones`. El GeoJSON de candidatos representa puntos outlet; el de rutas representa segmentos recorridos, no perímetros de inundación.

## 5. Insertar evidencia demostrada (opcional)

Después de revisar los CSV/GeoJSON, ejecutar con `--insert`:

```bash
python scripts/compute_zone_reach_mapping.py \
  --streams-file data/geoglows/streams_<VPU>.gpkg \
  --metadata-file data/geoglows/package-metadata-table.parquet \
  --network-version 'GEOGLOWS_RFSv2_<fecha-descarga>_<VPU>' \
  --insert \
  --out-dir output/reach_mapping
```

El insert:

- solo considera pares con ruta topológica demostrada (`inside`, `upstream`, `shared`);
- omite `pending_review` y `no_geoglows`, porque no son valores del ENUM de `zone_reach_mapping`;
- escribe `confidence='low'`, `validation_status='pending'`, `activation_allowed=false`;
- escribe `travel_time_h=NULL`;
- conserva la relación base, método de área y razón en `notes`;
- evita duplicados por `(zone_id, river_id, source_network_version)` cuando ya existe una fila no rechazada.

No ejecuta `UPDATE`, no elimina filas y nunca inserta `approved` ni `activation_allowed=true`. Revise permisos de base de datos y haga backup antes de cualquier escritura operacional.

## 6. Tests

```bash
pytest
```

Los tests sintéticos cubren outlet inside, outlet cercano sin conectividad, upstream topológico, tributario Strahler 1, shared, filtro de largo alcance, distancia geodésica y guardas de inserción.

## 7. Integración recomendada

1. Descargar las VPU completas necesarias y documentar su checksum/fecha/versión.
2. Comparar cobertura de VPU y resolver todos los `DSLINKNO` colgantes relevantes.
3. Ejecutar en read-only.
4. Abrir puntos/rutas/polígonos en QGIS y revisar los candidatos primarios y secundarios.
5. Solicitar a INAMHI/SNGR la estación, serie, datum, curva vigente y documentación NWLF.
6. Estimar `travel_time_h` solo con hidrogramas o modelo de tránsito calibrado.
7. Un hidrólogo/revisor institucional registra aprobación en un flujo separado.

## 8. Limitación funcional relevante

La `contributing_area_fraction` de la salida es conservadora: el denominador se toma en el outlet del primer reach que intersecta el polígono, porque los atributos de áreas en los nodos de inicio/fin no definen el área exacta en un punto intermedio del segmento. Para exactitud puntual se requieren áreas incrementales, catchments adecuados o un nodo de red en el cruce. El campo de salida no debe presentarse como exactitud hidrológica de campo.

## 9. Compatibilidad verificada

El código está escrito para Python 3.12+ y evita APIs exclusivas de 3.13. En el entorno de generación de este paquete, los tests se ejecutaron con Python 3.13.5 (11 tests aprobados); no se dispuso de un intérprete Python 3.12 para una segunda ejecución. Antes de desplegar en el backend SOAT-EC, ejecutar `pytest` dentro del entorno Python 3.12 de la aplicación.

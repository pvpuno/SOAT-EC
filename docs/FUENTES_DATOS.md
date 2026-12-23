# Fuentes de datos reales (INAMHI y afines) — investigación de Fase B

Investigación del 2026-12-20 con peticiones directas desde el entorno de desarrollo. Objetivo:
identificar fuentes oficiales utilizables para reemplazar los datos de ejemplo (zonas, estaciones,
alertas) y validar el contrato del ingestor INAMHI. **Nada de esto está validado para producción
todavía**: licencias por dataset/capa, contrato de niveles en tiempo real y calibración de umbrales
siguen pendientes (ver abajo).

## Servicios encontrados

### 1. GeoNode/GeoServer público — `https://geoservicios.inamhi.gob.ec/`
`GetCapabilities` WFS responde 200 y lista capas. Las más relevantes para SOAT-EC:
- **Administrativas**: `geonode:ecuador_cantones`, `geonode:ecuador_parroquias`,
  `geonode:provincias`, `geonode:costa_provincias`, `geonode:galapagos`.
- **Hidrológicas**: `geonode:cuencas_inamhi`, `geonode:cuencas_maate`,
  `geonode:demarcaciones_hidrograficas`, `geonode:zonas_modelo_cuenca_esmeraldas`.
- **Pronóstico diario**: capas `geonode:pronostico_mañana_tarde_DDMMYYYY` y
  `geonode:pronostico_noche_madrugada_DDMMYYYY` (el nombre de la capa cambia a diario).
- Otras: `geonode:regiones_precip`, `geonode:regiones_tempe`, `geonode:geoglows_ecuador`,
  `geonode:hidroelectricasshape`, `geonode:prueba_peligro_*` (capas de prueba), series
  `geonode:anomalias_*`.
- **No hay capas WFS de estaciones ni niveles de río en tiempo real**: ese dato parece exponerse
  por el visor web, no por WFS.

### 2. Sitio institucional — `https://servicios.inamhi.gob.ec/`
WordPress con API REST expuesta (`/wp-json/`). La página `/alertas` carga la lista de alertas por
JavaScript («Consultando las alertas…») y publica **boletines PDF oficiales** por región
(`www.inamhi.gob.ec/guayaquil/*.pdf`, `loja/*.pdf`, `riobamba/*.pdf`) y pronósticos
(`www.inamhi.gob.ec/pronostico/advertencia.pdf`, `Prediccion_hidrologica_EHA.pdf`,
`nowcasting.pdf`).

### 3. Portal de datos abiertos — `https://datosabiertos.gob.ec/`
Organización INAMHI con datasets en CSV (estadísticas mensuales de temperatura y precipitación).
El catálogo permite filtrar por licencia y varios datasets aparecen con **CC-BY**; la licencia es
por dataset y debe verificarse antes de reutilizar.

### 4. GEOGLOWS — `https://inamhi.geoglows.org/`
Pronósticos hidrometeorológicos y datos satelitales para Ecuador con descarga.

## Qué significa para SOAT-EC
- **Polígonos oficiales de zonas**: las capas WFS de cantones, parroquias, cuencas y demarcaciones
  hidrológicas son la fuente candidata para reemplazar `backend/data/seed_zones.geojson` (hoy de
  ejemplo). Antes de adoptarlas: verificar licencia/atribución de cada capa en GeoNode y que los
  umbrales los calibren hidrólogos.
- **Alertas oficiales (`official_relay`)**: la página de alertas y los boletines PDF son candidatas
  de fuente para el conector `app/relay/official.py`; falta definir el contrato de entrada (JSON del
  visor o boletines) y sus términos de uso.
- **Lecturas en tiempo real (ingestor INAMHI)**: el contrato JSON de `ingestor/inamhi.py` sigue
  siendo una suposición. Hay que inspeccionar las peticiones XHR del visor hidrometeorológico
  (`servicios.inamhi.gob.ec`, sección «Visor Hidrometeorológico / Aplicaciones Web») para validar
  endpoints reales de niveles y estación.
- **Regla permanente** (MODO_COMUNITARIO §5): respetar términos de uso, atribución, caché y límites
  de frecuencia; nada de scraping agresivo.

## Comandos para reverificar
```bash
curl -fsSL 'https://geoservicios.inamhi.gob.ec/geoserver/ows?service=WFS&request=GetCapabilities' \
  -o /tmp/inamhi_wfs.xml
grep -o '<Name>geonode:[^<]*</Name>' /tmp/inamhi_wfs.xml | sort -u
curl -fsSL https://servicios.inamhi.gob.ec/alertas -o /tmp/inamhi_alertas.html
```

## Pendientes que requieren expertos o credenciales
1. Licencias exactas por capa WFS y dataset (GeoNode/datosabiertos).
2. Contrato real de niveles de río en tiempo real (inspeccionar XHR del visor).
3. Polígonos y umbrales calibrados por hidrólogos; datos oficiales de estaciones y albergues.
4. Definición del feed oficial de alertas para `official_relay`.

## Visor CASTEHR y API pública de índices (verificado 2026-12-20)

El visor enlazado desde `servicios.inamhi.gob.ec/aplicaciones-web/` responde en
`http://200.110.94.20/monitor` como app Angular **CASTEHR**. Detalle de despliegue: los assets JS se
sirven desde la **raíz** del servidor (`http://200.110.94.20/main.<hash>.js`); las rutas `/monitor/*`
devuelven `index.html` (fallback SPA), así que publicado así el visor no carga sus bundles desde
`/monitor/`.

### API pública identificada (sin autenticación en los GET probados)
Base: `http://200.110.94.20:8000` (definida en el bundle como `backend`).

| Endpoint | Formato de respuesta |
|---|---|
| `GET /castehr/stationsInventory/` | Lista JSON de estaciones: `{id, code1, name, institution, latitude, longitude, is_virtual}` (618 estaciones). **Los campos lat/lng aparecen invertidos**. |
| `GET /castehr/station/{id}/` | Detalle de estación (mismos campos + `created_when`, `rec_status`). |
| `GET /castehr/stationIndexSeriesInventory/{id}/` | Índices por estación: `[{id_idx, indice, año_ini, año_fin, res_temp}]` → Monitor, SPI, SSMI, SNDVI, STI, SPEI; `res_temp: "Mensual"`. |
| `GET /castehr/monthIndexDataByLapse/{st}/{idx}/1/yIni=AAAA/mIni=MM/yEnd=AAAA/mEnd=MM/` | `[{estacion: [{name, code, lat, lng}], datos: [{date: "YYYYMM", value: "NA" \| número}]}]`. |
| `GET /castehr/stationDataSeriesInventory/{id}/` | 404 para la estación 1 (no todas las estaciones tienen series de datos). |
| Otros | CSV (`overviewStationIndexCsv`, `overviewStationMonitorCsv`), mapas PNG/TIF y boletines PDF (`getMonthBulletin`). |

Ejemplo real (estación 1): `datos` con `{"date":"202106","value":"-0.36"}`; los meses sin dato
vienen como `"NA"`.

### Términos y controles
- `robots.txt` de `servicios.inamhi.gob.ec` y `www.inamhi.gob.ec`: solo `Disallow: /wp-admin/`
  (permite el contenido público; `admin-ajax.php` permitido).
- No se encontró una página de términos de uso específica (búsqueda en la API REST de WordPress sin
  resultados; el pie del sitio no enlaza términos ni licencia).
- La API no solicita tokens ni captchas en estos endpoints; **no se intentó evadir ningún control**.
- **Recomendación:** solicitar autorización/licencia escrita a INAMHI antes de usar estas fuentes en
  producción y citar la atribución. Los datasets de datosabiertos.gob.ec sí publican licencia (varios
  CC-BY), pero son otro servicio.

### Frecuencia y viabilidad como fuente de producción
- Los datos son **índices climáticos mensuales de sequía** (no niveles de río) y la serie conocida
  cubre **2021–2025**: histórico, no tiempo real.
- **No es viable como fuente de niveles de río en tiempo real** para las reglas de inundación de
  SOAT-EC. Sí puede servir como fuente histórica de índices climáticos y metadata de estaciones,
  con cautelas: HTTP sobre IP pública, coordenadas invertidas en el JSON, sin SLA ni licencia
  explícita, y segmentos de ruta inferidos del bundle (verificados solo para la estación 1).
- Conector implementado: `app/ingestor/inamhi_levels.py` (cliente real `HttpLevelsClient` y mock
  `MockLevelsClient` con fixtures grabados en `app/tests/fixtures/`, sin red en los tests).
- **Alternativas para niveles en tiempo real** (ver ROADMAP): API pública de GEOGLOWS para
  pronósticos, estaciones IoT propias y convenio con INAMHI para un feed oficial de niveles.

## GEOGLOWS (fuente satelital priorizada) — verificado 2026-12-20

### API REST y cliente Python
- REST: `https://geoglows.ecmwf.int/api/v2/{producto}/{river_id}?date=YYYYMMDD&format=json`.
  Productos: `forecast` (caudal promedio), `forecaststats` (min/25 %/mediana/75 %/max de 51
  ensembles), `forecastensembles` (52 series) y `dates` (fechas disponibles, más reciente primero).
  Parámetros: `river_id` (entero de 9 dígitos, LINKNO/COMID TDX-Hydro), `date` (YYYYMMDD o
  YYYYMMDDHH; si se omite, la API devuelve la más reciente), `format` (csv|json) y `source`.
- Respuesta `forecaststats` (JSON oriented por columnas): `datetime[]`, `flow_avg`, `flow_min`,
  `flow_max`, `flow_med`, `flow_25p`, `flow_75p`, `high_res[]` y `metadata{river_id, start_date,
  end_date, gen_date, units}`. Paso **horario** y horizonte de ~14 días (ejemplo grabado:
  2026-12-20 → 2027-01-03, 280 puntos). Los valores `""` son dato faltante.
- Cliente Python oficial: paquete **`geoglows`** (pygeoglows 2.2.0, `pip install geoglows`), usado en
  `app/ingestor/geoglows.py` (`HttpGeoglowsClient`). `latlon_to_river` / `river_to_latlon` necesitan
  la tabla `package-metadata-table.parquet` (~139 MB, columnas LINKNO/VPUCode/lat/lon); el
  `v2-model-table.parquet` por defecto del paquete **no incluye lat/lon** (inconsistencia del
  paquete). También existe fuente **AWS Open Data** (bucket S3 `geoglows-v2`, series zarr).
- **Licencia de datos: CC BY 4.0** (`https://geoglows.ecmwf.int/license`, sección *Data License*),
  con atribución a GEOGLOWS/ECMWF, enlace a la licencia e indicar cambios. El software es
  BSD-3-Clause. Es compatible con producción si se cita la fuente.

### Mapeabilidad tramo ↔ zona (validación con datos reales, 2026-12-20)
Se cruzó `package-metadata-table.parquet` (outlets) con los polígonos de `seed_zones.geojson`;
evidencia grabada en `app/tests/fixtures/geoglows_zone_mappability.json`:
- **Con outlets dentro del polígono**: GYE-NOBOL-01 (LINKNO 670046499 y 670052639),
  ESM-ATACA-01, ESM-MUISN-01, ESM-BORBO-01 y ESM-SLORE-01.
- **Sin outlets dentro**: ESM-ESMER-01 (el más cercano está a ~1.9 km), ESM-RVERD-01 (~12.8 km),
  ESM-QUINI-01 y MAN-PORTO-01.

### Limitación y necesidad de correspondencia
El pronóstico es por **tramo de río**, no por polígono de zona. La asociación espacial es directa
solo cuando el outlet del tramo cae dentro del polígono; en las demás zonas (y para tramos que
cruzan varias zonas) se necesita una **capa de correspondencia tramo-río → zona** (p. ej. un outlet
representativo por zona validado por hidrólogos). El test `test_geoglows.py` verifica la asociación
del pronóstico a 3-6 h para **GYE-NOBOL-01**, cuyo outlet sí cae dentro del polígono existente.
El conector `app/ingestor/geoglows.py` ya implementa cliente real y mock. La semilla
`backend/data/hydrology_seed.json` contiene cinco candidatos `pending`, con confianza `low`,
`activation_allowed=false` y `source_network_version=NULL` porque no se inventó una versión inmutable
de la red. El paquete `soat_ec_reach_mapping` genera un CSV de evidencia en un entorno GIS aislado;
`backend/scripts/load_reach_mapping_evidence.py` lo importa después de revisión, exige elegibilidad
explícita y fuerza `low`/`pending`, sin activación ni tiempo de viaje. **El canal predictivo sigue
deshabilitado** con `enable_geoglows_predictive_channel=false`; primero deben validarse la
correspondencia tramo–zona y los umbrales. Véase `docs/DISENO_HIDROLOGICO.md`.

## Curvas INAMHI, NWLF y calibración probabilística (incorporado del informe hidrológico)

- El repositorio oficial de curvas de descarga de INAMHI se describe en el informe como **29
  estaciones y 59 curvas**. Antes de cargarlas hay que contrastar la matriz actualizada de
  ecuaciones, aforos, datum, rango y período de vigencia; no se asume que todas estén vigentes.
- La metodología **NWLF** se documenta como **FDC-WLDC/DWLT** (curva de duración y transformación
  nivel–caudal). El código, los parámetros y los datos de calibración deben reproducirse y
  validarse localement; no se carga ninguna curva inicial en `rating_curves`.
- Los percentiles **90/95/99 de NASA SERVIR** son referencia estadística para calibración, no
  umbrales automáticos de inundación ni probabilidades de impacto.
- La probabilidad de excedencia del ensamble usa un umbral configurable de **0.40 (40 %)**, sujeto
  a validación local, y exige al menos **41 de 51 miembros probabilísticos válidos**. El miembro
  determinístico de alta resolución se muestra por separado y no cuenta como miembro probabilístico.
- Las curvas vencidas o con `Q` fuera de `[Qmin, Qmax]` devuelven `curve_expired` o `out_of_range`
  y `stage_m=NULL`; el servicio no extrapola ni sustituye silenciosamente por el extremo del rango.
- El test `test_rating_curve_ecuacion_inamhi_real` verifica la ecuación del informe
  `Q = 39.1492(H + 0.63)^2.01386` y la recuperación del `H` esperado para un `Q` dentro de rango.
  Debe pasar obligatoriamente antes de cargar cualquier curva real; no sustituye la validación de
  vigencia, datum, rango, estación–tramo y monotonía de cada curva.
- La frecuencia de actualización y las condiciones de reutilización de cada curva INAMHI deben
  confirmarse con el repositorio oficial antes de una carga de producción.

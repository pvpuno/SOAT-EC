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

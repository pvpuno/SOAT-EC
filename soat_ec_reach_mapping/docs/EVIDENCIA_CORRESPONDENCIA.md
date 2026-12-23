# SOAT-EC — Evidencia técnica de correspondencia tramo GEOGLOWS → zona de riesgo

**Versión:** 0.1.0  
**Fecha de preparación:** 22-12-2026  
**Estado:** documento de revisión; no constituye aprobación hidrológica ni habilita alertas automáticas.  
**Ámbito:** nueve zonas semilla de Guayas, Esmeraldas y Manabí.

---

## 1. Objeto y dictamen ejecutivo

Este documento establece el procedimiento reproducible para vincular un `river_id` de GEOGLOWS con un polígono `zones` de SOAT-EC. La correspondencia se considera demostrada únicamente cuando:

1. El outlet del tramo está dentro del polígono y la geometría de su cauce intersecta el polígono (`inside`); o
2. El outlet está fuera, pero una cadena dirigida de red `LINKNO → DSLINKNO` llega a un tramo cuya línea central entra/intersecta el polígono (`upstream`).

La proximidad outlet–polígono se conserva como atributo de diagnóstico. **No demuestra conexión ni sustituye la distancia de red.** Un outlet cercano a 1,9 km sin ruta es `pending_review`, no `upstream`. Un outlet a 12,8 km solo puede proponerse como `upstream` con ruta dirigida demostrada y fracción de área aportante ≥ 0,05. La fracción es un filtro conservador de priorización, no un umbral de seguridad ni un criterio de exclusión por orden de Strahler.

**Resultado con la información disponible en esta solicitud:** se puede fijar el criterio y preparar el proceso ejecutable, pero no se pueden calcular valores reales de `network_distance_km`, `contributing_area_fraction`, `strahler_order` ni las cadenas de LINKNO para las nueve zonas. Faltan los polígonos efectivos, el archivo de líneas GEOGLOWS de las VPU correspondientes y la tabla real de metadata/outlets. No se inventan esos valores. Las decisiones por zona al final de este documento son estados de evidencia disponibles, no resultados de una ejecución GIS.

Ninguna correspondencia debe pasar a `approved` ni a `activation_allowed=true` por este proceso. El importador backend recibe el CSV revisado y fuerza `validation_status='pending'`, `confidence='low'`, `travel_time_h=NULL` y `activation_allowed=false`; los campos de activación del CSV se ignoran.

## 2. Datos mínimos y procedencia

### 2.1. Capas necesarias

| Insumo | Campos mínimos | Uso |
|---|---|---|
| `zones` en PostGIS | `id` (UUID), código de zona (`code`) y polígono `geom` en SRID 4326 | Geometría de la zona de riesgo y FK de la correspondencia |
| GEOGLOWS `streams_{vpu}.gpkg` | `LINKNO`, `DSLINKNO`, geometría LineString/MultiLineString, orden Strahler y, si están presentes, `USContArea`/`DSContArea` | Red dirigida y medición de recorrido sobre la línea central |
| Metadata de outlets | `LINKNO`, `latitude`, `longitude`, área acumulada (`areasqkm` o equivalente), orden de cauce | Punto outlet y atributos del tramo candidato |
| Versión del conjunto de datos | V2/VPU/fecha de descarga u otra etiqueta inmutable | Trazabilidad en `source_network_version` |

La red debe incluir las VPU que contienen las zonas y todas las conexiones aguas abajo necesarias para seguir `DSLINKNO`. Si un `DSLINKNO` apunta fuera del archivo cargado, ese borde es colgante: el script no presume que el tramo faltante está conectado.

### 2.2. Paquete `geoglows`

El paquete oficial documenta:

- `geoglows.streams.latlon_to_river(lat, lon)`: devuelve el `River ID` cuyo outlet es el más cercano a las coordenadas.
- `geoglows.streams.river_to_latlon(river_id)`: devuelve `[lat, lon]` del outlet para un ID dado.
- `geoglows.streams.river_to_vpu(river_id)`: obtiene la VPU asociada.

Estas utilidades sirven para consulta y recuperación de metadata de outlets. **`latlon_to_river` no es evidencia topológica**: solo identifica el outlet más cercano. El script no usa esa respuesta para declarar una relación `inside` o `upstream`. La conexión se demuestra con líneas GIS y `LINKNO → DSLINKNO`.

Fuentes: [documentación de geoglows](https://geoglows.readthedocs.io/en/latest/) y [API de `geoglows.streams`](https://geoglows.readthedocs.io/en/latest/api-documentation/streams.html).

### 2.3. Componentes de hidrografía GEOGLOWS

La documentación oficial de RFS V2 identifica los componentes `streams_{vpu}.gpkg`, `catchments_{vpu}.spatialite` y `nexus_{vpu}.gpkg`. Los ríos se identifican por un ID único equivalente a LINKNO/COMID; el nodo de conexión usa `DSLINKNO` para indicar el enlace aguas abajo y `USLINKNOs` para enumerar enlaces aguas arriba. La documentación también indica que la hidrografía deriva de TDX-Hydro/TanDEM-X y que existe procesamiento de simplificación/dissolve y eliminación de algunas cuencas pequeñas.

La ejecución principal usa las líneas de `streams_{vpu}.gpkg` más el campo `DSLINKNO` de la capa o de la metadata. Cuando no esté disponible allí, el script permite derivarlo desde `nexus_{vpu}.gpkg`: cada `DSLINKNO` se asocia con los IDs enumerados en `USLINKNOs`, invirtiendo así la tabla de confluencias. Las contradicciones entre fuentes detienen el proceso. No utiliza el orden de Strahler como filtro: el orden queda guardado como atributo descriptivo. Las ramas de orden bajo siguen siendo candidatas, pues un tributario pequeño puede ser relevante para una crecida rápida/local.

Fuente: [Hidrografía RFS/GEOGLOWS](https://training.geoglows.org/es/rfs/datasets/hydrography/).

## 3. Algoritmo hidrológico y reglas de cálculo

### 3.1. Grafo dirigido y confluencias

Cada reach es un nodo identificado por `LINKNO`. Su único enlace inmediato aguas abajo es `DSLINKNO`. Se construye:

- `downstream[LINKNO] = DSLINKNO`;
- `upstream[DSLINKNO] = lista de LINKNO que drenan a ese enlace`.

Así se mantiene la dirección del flujo y las confluencias (varios tributarios pueden apuntar al mismo tramo aguas abajo). Para cada candidato se parte de su **outlet** y se comienza por el `DSLINKNO`; el tramo candidato no se suma a la distancia porque el origen es precisamente su punto de salida.

En cada segmento posterior:

1. Se identifica el extremo aguas arriba mediante la conexión geométrica con el outlet del segmento anterior.
2. Se verifica la coherencia del extremo aguas abajo con las coordenadas outlet del propio tramo, si están disponibles.
3. Si la separación entre la conexión topológica y el extremo geométrico supera 25 m (configurable), la cadena se invalida para esa evaluación. La separación nunca se suma como longitud de río.
4. Se comprueba si la línea central intersecta el polígono. Si lo hace, se localiza la primera intersección siguiendo el sentido aguas arriba→aguas abajo y se detiene el recorrido.
5. Si no lo hace, se suma la longitud geodésica del segmento y se continúa por su `DSLINKNO`.

Un ciclo, un `DSLINKNO` ausente, una geometría no lineal o una brecha geométrica superior a la tolerancia impiden afirmar la conectividad.

### 3.2. `distance_km`

Distancia desde el outlet (punto GEOGLOWS) hasta el límite del polígono. Si el punto está cubierto por el polígono, el resultado es exactamente `0,00 km`. Si está fuera, se calcula el punto más cercano al límite usando una proyección métrica local y se refina la distancia con el elipsoide WGS84 (`pyproj.Geod`). Se redondea a dos decimales.

Esta magnitud se utiliza para priorizar candidatos y para aplicar los radios 2/5/10/15 km. No es una distancia de propagación por el río.

### 3.3. `network_distance_km`

Longitud geodésica acumulada sobre las líneas centrales desde el outlet candidato, siguiendo exclusivamente `DSLINKNO`, hasta la primera intersección del recorrido con el polígono. La longitud de los tramos completos y del fragmento parcial de entrada se calcula sobre WGS84. El fragmento parcial se obtiene con referenciación lineal en una proyección azimutal equidistante local; su longitud final se calcula geodésicamente.

- `inside`: `0,00 km`, porque el outlet ya está dentro y el tramo asociado intersecta la zona.
- `upstream`: suma de los tramos aguas abajo hasta la primera entrada al polígono.
- Sin ruta dirigida demostrada: `NULL`; no se estima a partir de `distance_km`.

### 3.4. `contributing_area_fraction`

La proporción propuesta es:

\[
F_A = \frac{A_{\mathrm{outlet,candidato}}}{A_{\mathrm{inlet,zona}}}
\]

El numerador se toma del área acumulada del reach candidato en su outlet (`DSContArea` o `areasqkm`). Para el denominador, el archivo estándar contiene áreas al inicio/fin de cada reach (`USContArea`/`DSContArea`) y no necesariamente el área exacta en el punto donde la línea cruza el límite del polígono. Por ello, el script utiliza `DSContArea` (o `areasqkm`) del primer reach que intersecta la zona, es decir, el área acumulada en el outlet aguas abajo de ese reach.

Ese denominador es una **cota superior conservadora** del área en el punto interior de cruce; por tanto, el cociente tiende a no sobrestimar la fracción. No se interpola linealmente el área a lo largo del segmento, porque no se conoce dónde se incorporan espacialmente las áreas tributarias. Si las áreas de origen no están disponibles o son inconsistentes (`A_candidato > A_inlet`), el cociente queda `NULL` y se genera observación de QA.

Para mejorar la precisión se requiere una de estas fuentes: nodo de red exactamente en la entrada, polígonos de cuenca de cada reach y su unión/intersección con el punto, o datos de área incremental/subcuenca a lo largo del tramo.

### 3.5. Distancia de búsqueda y decisión

| Banda | Regla | Decisión propuesta |
|---|---|---|
| Outlet dentro del polígono | El outlet está cubierto y la línea central del reach intersecta el polígono | `inside`, `confidence_proposed=high`, `ambiguous=false` salvo conflicto por múltiples candidatos |
| 0–2 km, outlet fuera | Solo puede ser `upstream` si la ruta dirigida llega a una línea que intersecta el polígono | Ruta demostrada: `upstream`, media, ambigua y requiere tiempo de viaje. Sin ruta: `pending_review`, baja, ambigua |
| 2–5 km | La proximidad no basta; debe demostrarse ruta | Ruta demostrada: `upstream`, media, ambigua. Sin ruta: `no_geoglows` para ese candidato |
| >5 km | Debe demostrarse ruta y `F_A ≥ 0,05` | Cumple ambos: `upstream`, media, ambigua. No cumple/no hay área: no elegible como `upstream`; queda `no_geoglows` con razón auditable |
| >5 km con `F_A` desconocida | Evidencia incompleta | No se asigna `upstream`; solicitar área/base espacial mejor |
| Mismo `river_id` asociado a varias zonas | Evaluación independiente para cada par | `shared`; CSV conserva `base_relation_type` para no ocultar que una relación compartida puede ser aguas arriba |

**Umbral de área 0,05 (5 %):** se usa únicamente para el filtro extraordinario de candidatos a más de 5 km. Es un umbral operativo de priorización para evitar que un outlet distante con una contribución marginal se convierta en candidato principal sin revisión. No significa que una cuenca del 4 % sea inocua, ni autoriza a ignorar un tributario: el candidato subumbral se conserva en los CSV de evidencia con su razón. No se usa Strahler para excluirlo.

**Múltiples candidatos:** se asigna `primary_candidate=true` al candidato `inside` preferente; en ausencia de uno, al de mayor fracción aportante. Se conservan todos los candidatos topológicos. Empate de fracciones (tolerancia 0,01) o conflicto entre `inside` y `upstream` marca los pares como ambiguos y exige revisión humana.

### 3.6. `travel_time_h`

El script no calcula tiempo de viaje. El campo queda `NULL` siempre. Debe obtenerse mediante:

- desfase temporal entre hidrogramas observados aguas arriba y aguas abajo, usando series sincronizadas y eventos identificables; o
- un modelo de tránsito (por ejemplo, Muskingum/Muskingum-Cunge o hidrodinámico) calibrado y contrastado con estaciones y geometría local.

No se adopta una velocidad supuesta ni una relación distancia/velocidad genérica.

## 4. Tabla de decisión disponible con los datos entregados

**Convención:** `N/D` significa que no hay insumo suficiente para calcularlo. `0,00*` significa que el outlet se reporta dentro del polígono; el resultado directo cero se confirma en ejecución junto con la intersección de la línea central. Los identificadores no provistos no se inventan.

| Zona | `river_id` informado | Relación preliminar | `distance_km` | `network_distance_km` | `contributing_area_fraction` | Strahler | Confianza propuesta ahora | Ambigua | Motivo/acción |
|---|---:|---|---:|---:|---:|---:|---|---|---|
| GYE-NOBOL-01 | `670046499` | `inside` candidato | 0,00 | 0,00* | N/D | N/D | low | true | Outlet reportado dentro; falta ejecutar test de línea/área y revisar si hay candidatos concurrentes |
| ESM-ATACA-01 | N/D | `inside` candidato | 0,00 | 0,00* | N/D | N/D | low | true | Outlet reportado dentro; falta `LINKNO` y evidencia GIS reproducible |
| ESM-MUISN-01 | N/D | `inside` candidato | 0,00 | 0,00* | N/D | N/D | low | true | Outlet reportado dentro; falta `LINKNO` y evidencia GIS reproducible |
| ESM-BORBO-01 | N/D | `inside` candidato | 0,00 | 0,00* | N/D | N/D | low | true | Outlet reportado dentro; falta `LINKNO` y evidencia GIS reproducible |
| ESM-SLORE-01 | N/D | `inside` candidato | 0,00 | 0,00* | N/D | N/D | low | true | Outlet reportado dentro; falta `LINKNO` y evidencia GIS reproducible |
| ESM-ESMER-01 | N/D | `pending_review` | 1,90 | N/D | N/D | N/D | low | true | Proximidad <2 km; no se ha suministrado cadena LINKNO→DSLINKNO. No asignar automáticamente |
| ESM-RVERD-01 | N/D | `no_geoglows` provisional / decisión abierta | 12,80 | N/D | N/D | N/D | low | true | Debe ejecutarse radio 15 km. Solo pasa a `upstream` si ruta y F_A≥0,05 |
| ESM-QUINI-01 | N/D | `no_geoglows` no confirmado | N/D | N/D | N/D | N/D | low | true | Buscar outlets y rutas en radio 10 km; sin coordenadas ni red no puede confirmarse ausencia |
| MAN-PORTO-01 | N/D | `no_geoglows` no confirmado | N/D | N/D | N/D | N/D | low | true | Buscar outlets y rutas en radio 10 km; sin coordenadas ni red no puede confirmarse ausencia |

### 4.1. ESM-ESMER-01 — outlet reportado a 1,9 km

- **Geométrico:** la distancia reportada al outlet más cercano es 1,90 km y el outlet está fuera del polígono. No se declara `inside`.
- **Topológico:** la información entregada no incluye el `LINKNO` candidato ni sus sucesores `DSLINKNO`. Por tanto, no se puede contestar con evidencia si el outlet drena aguas abajo hacia una línea que intersecta la zona. La ruta que debe salir del script es una cadena explícita `LINKNO candidato → DSLINKNO → … → LINKNO de entrada`; si no aparece, se registra la causa de terminación/brecha.
- **Área:** `contributing_area_fraction=N/D`; faltan área del candidato y área de entrada.
- **Decisión actual:** `pending_review`, `confidence_proposed=low`, `ambiguous=true`. Si al ejecutar la red completa aparece ruta, cambia a `upstream`, propuesta media, ambigua y con validación de tiempo de viaje pendiente. Si no aparece ruta, se mantiene `pending_review` por la proximidad menor de 2 km, sin inserción como mapping topológico.
- **Consulta INAMHI/SNGR:** “¿Se puede validar esta correspondencia? ¿Existe una estación hidrológica asociada a este tramo? ¿Cuál es el datum y la serie de niveles disponible? ¿Hay curva de descarga vigente para esa estación?”

### 4.2. ESM-RVERD-01 — outlet reportado a 12,8 km

- **Geométrico:** distancia reportada de 12,80 km; queda fuera del radio general de 5 km. El script amplía explícitamente el examen de esta zona a 15 km; no transforma esa distancia en una asignación.
- **Topológico:** no se entregó `river_id`, geometría ni cadena `DSLINKNO`. No es posible confirmar la ruta ni afirmar que no existe.
- **Área:** `contributing_area_fraction=N/D`. El filtro de largo alcance exige `F_A≥0,05`, calculado con áreas acumuladas verificables.
- **Decisión actual:** no asignar. Tras la ejecución: `upstream` solo si hay ruta y `F_A≥0,05`; de otro modo `no_geoglows` para el alcance evaluado, conservando en evidencia cualquier ruta subumbral.
- **Consulta INAMHI/SNGR:** “¿Se puede validar esta correspondencia? ¿Existe una estación hidrológica asociada a este tramo? ¿Cuál es el datum y la serie de niveles disponible? ¿Hay curva de descarga vigente para esa estación?”

### 4.3. ESM-QUINI-01

- **Geométrico:** no se proporcionó distancia ni coordenada de outlet candidato.
- **Topológico:** ejecutar la búsqueda extendida a 10 km contra metadata completa y VPU que cubran el polígono; reportar outlets encontrados, tramos que cruzan el polígono y cadenas dirigidas. La ausencia de un outlet cercano por sí sola no demuestra ausencia de río.
- **Área:** no calculable sin candidato/inlet reach.
- **Decisión actual:** `no_geoglows` no confirmado. Si el escaneo completo no encuentra un outlet candidato dentro de 10 km conectado por DSLINKNO a una línea que intersecte la zona, reportar `no_geoglows` **para ese radio y versión**.
- **Consulta INAMHI/SNGR:** “¿Existe alguna estación INAMHI asociada a este polígono que pudiera usarse como fuente alternativa? ¿Cuál?”

### 4.4. MAN-PORTO-01

- **Geométrico:** no se proporcionó distancia ni coordenada de outlet candidato.
- **Topológico:** ejecutar el mismo escaneo extendido de 10 km. Inspeccionar particularmente líneas que crucen el polígono y si sus antecesores están presentes en la VPU. Una desconexión por VPU incompleta no debe reportarse como cuenca inexistente.
- **Área:** no calculable sin candidato/inlet reach.
- **Decisión actual:** `no_geoglows` no confirmado. Si no hay ruta dirigida demostrable dentro del dominio/radio cargado, reportar `no_geoglows` con versión y cobertura explícitas.
- **Consulta INAMHI/SNGR:** “¿Existe alguna estación INAMHI asociada a este polígono que pudiera usarse como fuente alternativa? ¿Cuál?”

### 4.5. GYE-NOBOL-01, ESM-ATACA-01, ESM-MUISN-01, ESM-BORBO-01 y ESM-SLORE-01

Se informó que los cinco outlets están dentro de sus polígonos. Para cada par, la regla es `inside` cuando se verifica que la geometría del reach asociado intersecta el polígono. En ese caso `distance_km=0,00` y `network_distance_km=0,00`. La fracción de área y el orden de Strahler se obtienen de metadata real. Los candidatos grabados son `GYE-NOBOL-01` (`670046499`), `ESM-ATACA-01` (`670057657`), `ESM-MUISN-01` (`670058690`), `ESM-BORBO-01` (`670085298`) y `ESM-SLORE-01` (`670053545`); son evidencia pendiente, no correspondencias validadas, y la versión inmutable de la red debe suministrarse al ejecutar el pipeline.

Aunque la clasificación geométrica sea `inside`, la fila de base de datos permanece `pending`, `low`, `activation_allowed=false`; la confianza propuesta puede ascender a `high` en el informe CSV después de validar la línea y descartar conflictos, no por este documento.

## 5. Zonas sin correspondencia demostrada (`no_geoglows`)

En el estado actual no es correcto afirmar que los cuatro casos están confirmados como `no_geoglows`: no se ha corrido la búsqueda contra las geometrías/metadata reales. El script los reportará como `no_geoglows` solo para una versión de red y un radio explícitos, o como `pending_review` cuando se encuentre un outlet a menos de 2 km pero no se demuestre ruta.

| Zona | Radio de evaluación | Qué debe comprobarse | Motivo para cerrar como `no_geoglows` |
|---|---:|---|---|
| ESM-ESMER-01 | 5 km | outlet candidato a 1,90 km y cadena aguas abajo | No se demuestra ruta; por proximidad <2 km se mantiene `pending_review`, no se cierra automáticamente |
| ESM-RVERD-01 | 15 km | ruta y fracción de área aportante | No existe ruta válida o F_A<0,05/no disponible para el alcance evaluado |
| ESM-QUINI-01 | 10 km | cualquier outlet candidato, línea que cruce zona y cadena de red | No hay candidato conectado dentro del radio ni línea de red utilizable en VPU cargada |
| MAN-PORTO-01 | 10 km | cualquier outlet candidato, línea que cruce zona y cadena de red | No hay candidato conectado dentro del radio ni línea de red utilizable en VPU cargada |

Para cada zona que termine en `no_geoglows`, se solicita a INAMHI/SNGR: **“¿Existe alguna estación INAMHI asociada a este polígono que pudiera usarse como fuente alternativa? ¿Cuál?”** Además, solicitar la coordenada de estación, datum vertical, serie observada, resolución temporal, completitud, control de calidad y curva nivel–caudal aplicable.

## 6. Solicitudes formales a INAMHI / SNGR

### 6.1. Curvas de descarga y metadata de estaciones

Solicitar versión vigente, ecuación, coeficientes, período de validez, rango de niveles, datum de referencia, cambios de sección, aforos usados, incertidumbre y fecha de última revisión de las siguientes estaciones:

1. **H0168 — Esmeraldas DJ Sade**.
2. **H0173 — Teaone AJ Esmeraldas**.
3. **H0235 — Chone en Chone**.
4. **H0266 — Portoviejo en H. Vásquez (Guarumo)**.
5. **H0349 — Babahoyo en Babahoyo**.
6. **H0365 — Daule en La Capilla**.

El portal público de INAMHI mantiene una sección de curvas de descarga e informa 29 estaciones y 59 curvas en el informe 2022–2024. El propio portal exige revisar período de validez y rango de nivel y, a la fecha de preparación, el enlace de descarga de la matriz consolidada aparece pendiente de configuración en la página. Por ello, esta solicitud pide a la institución la matriz oficial vigente, no asume que cada código de esta lista tenga hoy una curva vigente publicada en el portal.

Fuentes: [Curvas de descarga INAMHI](https://servicios.inamhi.gob.ec/curvas-de-descarga/) y [Aplicaciones web INAMHI](https://servicios.inamhi.gob.ec/aplicaciones-web/).

### 6.2. Datos de niveles en tiempo real

Solicitar:

- feed/API oficial y documentación técnica para niveles observados;
- endpoint, formato, método de autenticación, límites de consulta y política de uso;
- código y coordenadas de estación, datum vertical, unidad, frecuencia de muestreo y zona horaria;
- timestamp de observación, timestamp de recepción, latencia y política de corrección;
- flags de calidad, estados de transmisión/mantenimiento y tratamiento de datos faltantes;
- historial de niveles y caudales para análisis de desfase y calibración;
- mecanismo de descarga masiva o publicación interoperable (CSV/JSON/OGC/API).

El portal institucional describe un Visor Hidrometeorológico con estaciones y datos en tiempo real, capas por demarcación y descarga. Eso no acredita por sí solo que exista un endpoint público estable, que la serie de nivel se pueda consumir de forma automatizada o que estén disponibles las estaciones solicitadas. Debe entregarse y probarse el mecanismo oficial. Si CASTEHR/visor solo muestra una vista sin exportación de serie, solicitar explícitamente el servicio fuente o un mecanismo institucional alternativo.

### 6.3. Documentación técnica del NWLF

Solicitar el paquete de documentación del National Water Level Forecast (NWLF) desplegado para Ecuador, incluyendo:

- arquitectura, repositorios/versiones, despliegue, dependencias y responsables;
- catálogo de estaciones habilitadas y su relación `station_id ↔ GEOGLOWS LINKNO`;
- origen, datum, frecuencia, período y calidad de las series observadas;
- implementación del método DWLT (Discharge-to-Water Level Transformation), curvas de duración mensuales y controles de extrapolación;
- fuentes de pronóstico GEOGLOWS y frecuencia de actualización;
- umbrales de nivel/período de retorno, incertidumbre, validación retrospectiva y métricas;
- API/servicios de consulta, formato de datos, autenticación, límites y condiciones de reutilización;
- documentación de la validación de estaciones y tramos descartados por falta de correspondencia espacial o series.

La publicación de NWLF de 2025 describe una aplicación abierta y configurable que integra GEOGLOWS con niveles observados locales y el método DWLT. Un estudio técnico posterior resume la implementación ecuatoriana y advierte variabilidad en la cobertura/completitud de estaciones; se requiere la documentación operacional específica y vigente, no extrapolar de la publicación a la instalación activa.

Fuentes: [artículo NWLF (2025)](https://doi.org/10.1016/j.infgeo.2025.100008) y [repositorio NOAA del artículo](https://repository.library.noaa.gov/view/noaa/72788).

### 6.4. Validación de tiempos de viaje

Para cada correspondencia `upstream`, solicitar al INAMHI las estaciones aguas arriba/abajo que permitan estimar desfases de hidrograma, series horarias/subhorarias, metadatos de sincronización, aforos y curvas de descarga. Si no existen dos estaciones observadas adecuadas, se requiere calibrar un modelo de tránsito con parámetros locales y validar contra eventos históricos. Hasta entonces `travel_time_h=NULL` y no se autoriza el disparo automático basado en una supuesta hora de llegada.

## 7. Limitaciones que deben acompañar a toda aprobación

1. **Hidrofabricación global, no levantamiento local.** GEOGLOWS RFS usa una red global de líneas centrales/áreas de drenaje generada a partir de TDX-Hydro y otras fuentes topográficas. La línea central modelada puede desplazarse respecto al cauce observado, canales urbanos, encauzamientos, alcantarillas, diques, derivaciones y estructuras hidráulicas. Una intersección SIG es evidencia del modelo, no prueba de la conexión hidráulica actual en campo.
2. **Simplificación y omisión de cabeceras/áreas pequeñas.** La documentación GEOGLOWS informa que se disolvieron segmentos de cabecera en varias regiones y que se eliminaron algunas cuencas pequeñas, con umbrales diferentes según región. Esto puede afectar tributarios locales y zonas urbanas; el orden de Strahler no debe usarse como filtro de seguridad.
3. **Escala hidrometeorológica global.** La publicación técnica del servicio reporta forzantes meteorológicas de 18 km y paso de 3 horas para los pronósticos de flujo, y advierte que eventos muy localizados o de corta duración pueden no capturarse o aparecer suavizados. GEOGLOWS no sustituye pluviómetros, estaciones locales, modelación hidráulica urbana ni observación de campo.
4. **No hay precisión falsa en la distancia.** `network_distance_km` solo se informa si existe geometría de línea y continuidad de red. `contributing_area_fraction` se etiqueta con su método conservador porque el punto de entrada normalmente no es un nodo explícito.
5. **La asociación no es una autorización.** El código genera evidencia, no aprueba. La autoridad técnica de INAMHI/SNGR o el hidrólogo responsable debe revisar mapas, rutas, estaciones, curvas y contexto físico.

Referencias: [hidrografía GEOGLOWS RFS](https://training.geoglows.org/es/rfs/datasets/hydrography/) y [artículo técnico GEOGLOWS ECMWF](https://doi.org/10.1111/jfr3.12859).

## 8. Glosario

| Término | Definición para revisión |
|---|---|
| `LINKNO` / `river_id` | Identificador único del segmento de río GEOGLOWS; equivalente funcional al COMID/Reach ID. |
| `DSLINKNO` | Identificador del segmento inmediatamente aguas abajo. Define el sentido de propagación en el grafo. |
| `network distance` | Longitud recorrida siguiendo la línea central y los enlaces aguas abajo; no es una línea recta entre dos puntos. |
| `contributing area fraction` | Cociente entre área acumulada del reach candidato y área acumulada de referencia en la entrada de la zona. Indica cuánto representa el área del candidato respecto al área drenada al punto de entrada. |
| `Strahler order` | Orden topológico de la corriente. Describe la jerarquía de la red; no mide por sí solo peligrosidad y no se usa para descartar tributarios. |
| `inside` | El outlet del reach cae dentro del polígono y la línea central del reach asociado intersecta la zona. |
| `upstream` | El outlet está fuera, pero una cadena dirigida aguas abajo desde ese outlet llega a un tramo cuya línea central intersecta la zona. |
| `shared` | El mismo `river_id` tiene correspondencia demostrada con más de una zona. El CSV conserva la relación base (`inside`/`upstream`). |
| `pending_review` | Existe proximidad que merece inspección, pero aún no se demostró una ruta topológica. No es un valor permitido por la restricción CHECK de la tabla y no se inserta en ella. |
| `no_geoglows` | No se encontró una correspondencia elegible para la versión de red y radio documentados. No equivale a afirmar que no exista río local. |
| `travel_time_h` | Tiempo entre la respuesta observada/modelada en el reach y la llegada a la zona; requiere series observadas o modelo de tránsito calibrado. |
| VPU | Unidad vectorial de procesamiento GEOGLOWS que agrupa cuencas para distribuir la hidrografía. |
| DWLT | Discharge-to-Water Level Transformation: transformación de caudal simulado a nivel usando observaciones locales/curvas de duración. |

## 9. Criterios de aprobación humana

Una fila podrá considerarse para `approved` solo después de que el revisor confirme y registre, como mínimo:

- versión de la red, ID de tramo, geometría y cadena `LINKNO → DSLINKNO` reproducible;
- mapa con zona, línea central, outlet, primer punto de entrada y tributarios relevantes;
- `network_distance_km`, método de área y `contributing_area_fraction`, incluidas sus incertidumbres;
- estación INAMHI aplicable, datum, continuidad de la serie, curva de descarga y vigencia/rango;
- tiempo de viaje medido o modelado/calibrado cuando la relación base sea `upstream`;
- revisión de cauces reales y estructuras que puedan interrumpir, desviar o acelerar el flujo;
- responsable, fecha, observaciones y evidencia archivada.

**Regla SOAT-EC de activación:** `validation_status='approved'` + `activation_allowed=true` + `confidence IN ('high','medium')` + `travel_time_h IS NOT NULL` para relación base `upstream`. Este paquete no satisface ni modifica esa autorización.

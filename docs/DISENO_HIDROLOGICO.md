# Informe técnico de diseño hidrológico y validación de SOAT-EC

**Fecha de revisión de fuentes: 20 de diciembre de 2026.**

## 1. Dictamen técnico general

SOAT-EC tiene una base tecnológica aprovechable, pero todavía no está en
condiciones de generar alertas automáticas de inundación a partir de
GEOGLOWS. Hay tres problemas que deben resolverse antes de activar ese
mecanismo:

1.  **Correspondencia espacial e hidrológica:** un outlet cercano a un
    polígono no necesariamente representa el río que produce la
    inundación en esa zona.
2.  **Compatibilidad de variables:** un caudal pronosticado en m³/s no
    puede compararse directamente con un umbral de nivel en metros.
3.  **Interpretación del pronóstico:** superar un percentil estadístico
    no demuestra, por sí solo, que ocurrirá una inundación.

La arquitectura recomendada mantiene dos canales independientes:

-   **Canal observacional:** nivel de río medido por una estación,
    comparado con umbrales locales en metros.
-   **Canal predictivo:** caudal GEOGLOWS, comparado con umbrales de
    caudal en m³/s y evaluado probabilísticamente mediante sus miembros
    de ensamble.

Cuando exista una transformación local validada de caudal a nivel, el
canal predictivo podrá generar además un pronóstico de nivel. No debe
ser una condición obligatoria para utilizar GEOGLOWS.

Esta arquitectura es compatible con el enfoque de INAMHI NWLF, que
transforma simulaciones de caudal mediante distribuciones estadísticas
locales de caudal y nivel, y con Hydroviewer, que utiliza excedencias de
umbrales de período de retorno en los ensambles.

**Decisión de implementación:** conservar los umbrales actuales en
metros, incorporar umbrales independientes en m³/s y mantener
deshabilitada la activación automática por GEOGLOWS en las zonas que no
tengan una correspondencia tramo--zona validada.

## 2. Alcance y hallazgos de la investigación

  -----------------------------------------------------------------------
  Fuente consultada                   Hallazgo relevante para SOAT-EC
  ----------------------------------- -----------------------------------
  INAMHI -- Curvas de descarga        Repositorio oficial con 29
                                      estaciones y 59 curvas; cada curva
                                      tiene período y rango de validez.

  Informe INAMHI 2022--2024           Documenta levantamientos
                                      topográficos, batimétricos, aforos
                                      y ajustes de curvas. Recomienda al
                                      menos tres aforos líquidos por
                                      estación y año para mantenerlas
                                      actualizadas.

  NASA SERVIR -- EIA Ecuador 2024     Calculó percentiles 90, 95 y 99 por
                                      tramo GEOGLOWS con datos históricos
                                      1940--2010 y estudió excedencias
                                      entre 2017 y 2024.

  IntechOpen 2026 -- implementación   Documenta Hydroviewer, HVT y NWLF,
  INAMHI-GEOGLOWS                     alrededor de 40 casos validados de
                                      advertencia de inundación en 38
                                      cuencas durante 2024--2025 y
                                      aproximadamente 29% de datos
                                      faltantes en las series de nivel.

  Basu et al. 2026                    Aporta un marco metodológico para
                                      evaluar información de observación
                                      terrestre en entornos con escasez
                                      de datos; no es una norma
                                      ecuatoriana de umbrales.

  Documentación GEOGLOWS              Describe pronósticos de ensamble de
                                      15 días, miembros de distinta
                                      resolución y degradación de
                                      resolución temporal hacia el final
                                      del horizonte.

  INAMHI -- manual del visor          Los umbrales verde/amarillo/rojo
                                      son valores locales basados en
                                      estudios; no existe una tabla
                                      nacional uniforme para todos los
                                      ríos.

  SNGR -- Manual COE y estrategia     La alerta institucional considera
  para época lluviosa                 amenaza, vulnerabilidad y
                                      exposición; INAMHI produce
                                      información técnica y SNGR coordina
                                      su difusión y gestión.
  -----------------------------------------------------------------------

**Precisión metodológica:** el estudio de percentiles 90/95/99 atribuido
a la línea de trabajo GEOGLOWS/INAMHI está documentado en la evaluación
económica presentada en AGU24. No debe confundirse con el artículo
metodológico de Basu et al. publicado en 2026.

------------------------------------------------------------------------

# PROBLEMA 1 --- Correspondencia tramo GEOGLOWS → zona de riesgo

## 1.1. Criterio hidrológico

La correspondencia no debe establecerse únicamente mediante proximidad
geográfica. Deben distinguirse:

1.  **Intersección espacial:** el tramo atraviesa la zona o está dentro
    de su polígono.
2.  **Conectividad hidrológica:** el tramo se encuentra aguas arriba y
    su flujo llega a un río que atraviesa la zona.
3.  **Proximidad geométrica:** el tramo está cerca del polígono, pero no
    se ha demostrado que tenga relación hidrológica con él.

GEOGLOWS es un modelo hidrológico global. Su red y resolución no
necesariamente coinciden con la ubicación exacta de estaciones o
estructuras hidráulicas. La distancia entre outlet y zona no es
suficiente para demostrar representatividad.

## 1.2. Matriz de decisión

  --------------------------------------------------------------------------
  Situación         `relation_type`   Confianza inicial ¿Puede activar
                                                        alerta automática?
  ----------------- ----------------- ----------------- --------------------
  Outlet dentro del `inside`          high              Sí, después de
  polígono y tramo                                      validar tramo y
  asociado al cauce                                     umbral
  que afecta la
  zona

  Geometría del     `inside`          high              Sí, si se confirma
  tramo intersecta                                      el río y su
  el polígono                                           influencia

  Outlet fuera,     `upstream`        medium            Sí, después de
  conectado aguas                                       validar conectividad
  arriba mediante                                       y tiempo de viaje
  la red fluvial

  Outlet entre 0 y  Pendiente         low               No
  2 km, sin
  conectividad
  comprobada

  Outlet entre 2 y  `upstream`        medium            Condicional
  5 km con
  conectividad
  comprobada

  Outlet a más de 5 `upstream`        medium o high     Condicional
  km, con
  conectividad y
  propagación
  verificadas

  Un tramo sirve a  `shared`          Según validación  Sí,
  varias zonas                                          independientemente
                                                        por zona

  No existe tramo   Sin asignación    low / none        No
  relacionado o
  evidencia
  suficiente
  --------------------------------------------------------------------------

Los valores de 2 km (radio inicial de búsqueda), 5 km (límite para
impedir asignaciones basadas exclusivamente en proximidad) y 10 km
(revisión manual reforzada) son parámetros operativos propuestos. No son
límites físicos de propagación ni estándares publicados por INAMHI.

La decisión definitiva debe depender de conectividad de red y tiempo de
viaje.

## 1.3. Outlet fuera del polígono, pero aguas arriba

Evaluar cuatro variables:

### A. Conectividad de red

Debe demostrarse que existe una ruta fluvial dirigida desde el tramo
GEOGLOWS hasta el cauce que atraviesa la zona. La ruta debe respetar la
dirección de drenaje y las confluencias. La proximidad espacial sin
continuidad de red no sirve.

### B. Distancia hidrológica

Almacenar dos valores:

-   `distance_km`: distancia geométrica entre outlet y límite del
    polígono.
-   `network_distance_km`: distancia siguiendo el cauce aguas abajo
    hasta el punto de entrada del río en la zona.

La segunda es más significativa para evaluar la relación hidrológica.

### C. Área de drenaje aportante

Calcular el área de captación acumulada en el outlet y compararla con el
área de drenaje que llega al punto de control de la zona.

Campo propuesto:

`contributing_area_fraction = A_outlet / A_zone_inlet`

Este indicador ayuda a identificar si el tramo representa una
contribución pequeña o importante. No se recomienda un porcentaje
universal mínimo: la contribución depende de lluvia, humedad
antecedente, tributarios y regulación del cauce.

### D. Tiempo de viaje

Estimar el tiempo que necesita la onda de crecida para desplazarse desde
el tramo pronosticado hasta la zona. La mejor evidencia es la diferencia
temporal entre hidrogramas observados aguas arriba y aguas abajo. Si no
hay estaciones suficientes, utilizar un modelo de tránsito de avenidas
calibrado.

No asignar tiempos de viaje usando únicamente distancia dividida por una
velocidad supuesta.

El orden de Strahler debe almacenarse como atributo descriptivo, pero no
utilizarse para excluir automáticamente tributarios de orden bajo.

### Aplicación a los casos del proyecto

  -----------------------------------------------------------------------
  Distancia reportada                 Decisión
  ----------------------------------- -----------------------------------
  1,9 km                              Candidato prioritario. Asignar
                                      `upstream` y confianza `medium`
                                      solamente después de demostrar
                                      conectividad. Si solo hay
                                      proximidad, mantener `low`.

  12,8 km                             No asignar automáticamente por
                                      distancia. Incorporar solo si se
                                      demuestra conexión aguas arriba,
                                      ruta válida de propagación y tiempo
                                      de viaje utilizable.

  Sin dato                            Mantener sin correspondencia. No
                                      inventar `river_id`.
  -----------------------------------------------------------------------

El caso de 1,9 km merece revisión prioritaria, pero no es
automáticamente representativo. El de 12,8 km no queda descartado por
principio, aunque exige evidencia hidrológica mayor.

## 1.4. Un tramo que afecta varias zonas

Una misma predicción puede generar señales para varias zonas, pero cada
una debe evaluarse por separado.

Reglas:

-   La zona que contiene el tramo recibe evaluación directa.
-   Las zonas aguas abajo reciben evaluación de propagación, desplazando
    temporalmente el hidrograma conforme al tiempo de viaje validado.
-   Las zonas aguas arriba no reciben alertas por un pronóstico generado
    en un tramo aguas abajo.
-   Las zonas no conectadas hidrológicamente no reciben alertas por
    compartir proximidad geográfica.

No sumar caudales de diferentes tramos mediante ponderaciones
arbitrarias. Cuando varios tributarios confluyen, la agregación de
hidrogramas requiere tránsito y conservación del caudal.

## 1.5. Zonas sin outlet GEOGLOWS cercano

Declarar explícitamente la falta de cobertura. No asignar
automáticamente el outlet más cercano con confianza baja para utilizarlo
como disparador: eso produciría una apariencia de cobertura inexistente.

La zona puede seguir recibiendo señales de precipitación observada,
pronóstico meteorológico, FFGS, sensores locales de nivel, reportes
territoriales de SNGR/GAD e información satelital. Estas fuentes pueden
formar otro canal de alerta, sin fingir que GEOGLOWS representa la zona.

## 1.6. Tabla `zone_reach_mapping`

  Campo                          Tipo sugerido   Descripción
  ------------------------------ --------------- ---------------------------------------
  `mapping_id`                   UUID            Identificador
  `zone_id`                      FK              Zona de riesgo
  `river_id`                     VARCHAR(9)      LINKNO/COMID como texto
  `relation_type`                ENUM            inside, upstream, shared
  `distance_km`                  NUMERIC         Distancia geométrica
  `network_distance_km`          NUMERIC         Distancia por cauce
  `travel_time_h`                NUMERIC         Tiempo de propagación validado
  `contributing_area_fraction`   NUMERIC         Fracción de área aportante
  `strahler_order`               SMALLINT        Orden del cauce
  `confidence`                   ENUM            high, medium, low
  `validation_status`            ENUM            pending, reviewed, approved, rejected
  `validated_by`                 VARCHAR         Técnico o institución
  `validated_at`                 TIMESTAMPTZ     Fecha de validación
  `activation_allowed`           BOOLEAN         Autoriza o impide disparos
  `source_network_version`       VARCHAR         Versión de red GEOGLOWS
  `notes`                        TEXT            Justificación técnica

Añadir una tabla de cobertura por zona:

`zone_forecast_coverage(zone_id, coverage_status, last_validation, reason, updated_at)`

Estados: `validated`, `provisional`, `no_geoglows`, `requires_review`.

### Regla de autorización

``` text
validation_status = 'approved'
AND activation_allowed = TRUE
AND confidence IN ('high', 'medium')
AND (
  relation_type = 'inside'
  OR travel_time_h IS NOT NULL
)
AND forecast_data_quality = 'valid'
```

Para `inside` no exigir `travel_time_h` hasta otro tramo. Sí exigir
verificación geométrica e hidrológica.

**Decisión para las nueve zonas semilla:** las cinco con outlet dentro
del polígono pasan a validación prioritaria, pero no activan alertas
hasta resolver umbrales y unidades. Las otras cuatro mantienen cobertura
pendiente o inexistente, según corresponda.

------------------------------------------------------------------------

# PROBLEMA 2 --- Conversión de caudal a nivel mediante curvas de gasto

## 2.1. Fuente oficial INAMHI

La fuente prioritaria es el repositorio oficial:

https://servicios.inamhi.gob.ec/curvas-de-descarga/

La plataforma publica 29 estaciones y 59 curvas, ecuaciones
nivel--caudal, períodos de validez, rangos de nivel y el informe técnico
2022--2024 con matriz consolidada.

El informe documenta trabajos de topografía, batimetría, aforos líquidos
y ajustes de curvas. Describe homogeneización, verificación y relleno de
series históricas de niveles mediante correlación con estaciones vecinas
y tiempos de propagación. Recomienda al menos tres aforos líquidos por
estación y año para mantener actualizadas las curvas.

Estaciones que merecen revisión para las zonas de Esmeraldas, Manabí y
Guayas:

  Código   Estación
  -------- --------------------------
  H0168    Esmeraldas DJ Sade
  H0173    Teaone AJ Esmeraldas
  H0235    Chone en Chone
  H0266    Portoviejo en H. Vásquez
  H0349    Babahoyo en Babahoyo
  H0365    Daule en La Capilla

Que una estación aparezca en el inventario no demuestra que su curva
corresponda al tramo que afecta a una zona semilla. Hay que establecer
la correspondencia estación--tramo--zona.

La disponibilidad de una curva no significa que esté vigente hoy. Por
ejemplo, la curva de Aguarico en Nueva Loja (H1133) documentada en el
informe tiene validez hasta el 11 de septiembre de 2022 y rango de nivel
de 0 a 7,30 m. No utilizarla operacionalmente en diciembre de 2026 sin
actualización oficial.

## 2.2. Inversión de una curva de gasto

Una forma frecuente es:

\[ Q=a(H+c)\^b \]

Donde Q es caudal (m³/s), H es nivel (m) y a, b, c son coeficientes de
la estación y período correspondiente.

La inversión:

\[ H=`\left`{=tex}(`\frac{Q}{a}`{=tex}`\right`{=tex})\^{1/b}-c \]

Para una curva expresada como:

\[ Q=a(H-h_0)\^b \]

La inversa es:

\[ H=h_0+`\left`{=tex}(`\frac{Q}{a}`{=tex}`\right`{=tex})\^{1/b} \]

### Ejemplo ilustrativo del informe INAMHI

La curva H1133 aparece expresada como:

\[ Q=39.1492(H+0.63)\^{2.01386} \]

Su inversión matemática:

\[
H=`\left`{=tex}(`\frac{Q}{39.1492}`{=tex}`\right`{=tex})\^{1/2.01386}-0.63
\]

Su aplicación está limitada al período y rango establecidos por INAMHI.
Como su período terminó en 2022, no utilizar como conversión operacional
actual sin actualización oficial.

### Validaciones obligatorias

1.  La curva corresponde a la estación y tramo seleccionados.
2.  Su período de validez incluye la fecha de aplicación.
3.  La ecuación tiene unidades correctas.
4.  El caudal está dentro del rango de caudales representado por el
    rango de nivel.
5.  La función es monótona e invertible en ese intervalo.
6.  No existen condiciones hidráulicas que hagan inadecuada una relación
    unívoca.

Calcular:

\[ Q\_{`\min`{=tex}}=f(H\_{`\min`{=tex}}) \]

\[ Q\_{`\max`{=tex}}=f(H\_{`\max`{=tex}}) \]

Si el caudal pronosticado está fuera del intervalo:

``` text
conversion_status = 'out_of_range'
predicted_stage = NULL
```

No extrapolar silenciosamente, sustituir por el nivel máximo ni usar una
curva expirada como vigente. Desbordamientos, controles hidráulicos,
cambios de sección y remansos pueden modificar la relación.

## 2.3. Alternativas cuando no existe curva

  -----------------------------------------------------------------------
  Alternativa             Criterio técnico        Recomendación
  ----------------------- ----------------------- -----------------------
  Curva oficial INAMHI    Mediciones y aforos de  Preferida
  vigente                 estación
                          correspondiente

  Transformación          Series históricas       Muy recomendable donde
  FDC--WLDC del NWLF      locales de caudal y     haya datos suficientes
                          nivel

  Curva regionalizada     Estación donante        Provisional
                          hidrológicamente
                          semejante y validación
                          local

  Modelo hidráulico       Topografía, batimetría, Aceptable con
  sintético               secciones, pendiente,   información suficiente
                          rugosidad y calibración

  Escalamiento por área   Estimación de caudal,   No convierte Q
  de cuenca               no de nivel             directamente en H

  Sin conversión          Umbrales independientes Preferible a conversión
                          de caudal y nivel       inventada
  -----------------------------------------------------------------------

### Metodología NWLF

El National Water Level Forecast de INAMHI utiliza una transformación
denominada Discharge-to-Water Level Transformation (DWLT).

Relaciona:

-   Flow Duration Curve (FDC): curva de duración de caudales.
-   Water Level Duration Curve (WLDC): curva de duración de niveles.

La probabilidad de no excedencia sirve como variable de enlace entre la
distribución histórica del caudal simulado por GEOGLOWS y la
distribución de niveles observados por INAMHI. Se aplican distribuciones
mensuales para representar diferencias estacionales.

Esta transformación estadística puede generar niveles pronosticados en
una estación con datos suficientes, pero no demuestra por sí sola qué
nivel habrá en cualquier punto de la cuenca. No es equivalente a una
curva hidráulica de gasto.

Almacenar dos métodos independientes:

-   `rating_curve_inverse`
-   `duration_curve_mapping`

Cada resultado registra el método utilizado.

## 2.4. Incertidumbre de las curvas

Fuentes de incertidumbre:

-   Errores de medición de nivel y aforo.
-   Escasez de mediciones en niveles extremos.
-   Cambios del fondo y sección transversal.
-   Sedimentación, erosión, vegetación y obstrucciones.
-   Remansos y controles aguas abajo.
-   Histéresis entre ramas ascendente y descendente de una crecida.

Con N miembros de ensamble, invertir cada caudal válido:

\[ H_i=f\^{-1}(Q_i) \]

Calcular una distribución de niveles pronosticados. Si se dispone de
incertidumbre estadística de los coeficientes, propagarla mediante Monte
Carlo.

Registrar:

  Producto                     Resultado
  ---------------------------- ----------------------------
  Nivel pronosticado central   H mediano
  Nivel inferior               Percentil inferior
  Nivel superior               Percentil superior
  Incertidumbre de curva       Disponible / no disponible
  Curva utilizada              ID de versión
  Validez                      Válida / expirada
  Rango                        Dentro / fuera

No publicar un intervalo de confianza sin información suficiente para
calcularlo.

## 2.5. Motor con dos unidades

El motor debe admitir diferentes magnitudes físicas. No forzar
conversión en todos los casos.

``` text
threshold_metric:
    stage_m
    discharge_m3s

threshold_source:
    inamhi_rating_curve
    nwlf_dwlt
    local_hydrological_study
    geoglows_percentile
    regionalized
```

Ejemplo de configuración:

  zone_id   metric          threshold_type         threshold_value
  --------- --------------- ---------------- ---------------------
  Z001      stage_m         warning            Según estudio local
  Z001      stage_m         critical           Según estudio local
  Z001      discharge_m3s   watch                              Q90
  Z001      discharge_m3s   alert                              Q95
  Z001      discharge_m3s   extreme                            Q99

Los valores son configurables, no constantes del código. Un umbral en
metros solo compara con nivel medido o pronosticado en metros. Un umbral
en m³/s solo compara con caudal observado o pronosticado en m³/s.

### Revisar la fórmula de vulnerabilidad actual

Actualmente:

\[ H\_{efectivo}=H\_{base}(1-0.25V) \]

No aplicar directamente esta fórmula a umbrales físicos de nivel sin
justificación local. El nivel depende de un datum o referencia de
medición; multiplicar su valor absoluto por vulnerabilidad puede alterar
el umbral por la referencia de cero utilizada.

Separar:

-   `hazard_threshold`: nivel o caudal físicamente asociado a impactos.
-   `vulnerability_score`: vulnerabilidad de población o
    infraestructura.
-   `response_priority`: prioridad operacional derivada de amenaza,
    exposición y vulnerabilidad.

La vulnerabilidad debe modificar prioridad de respuesta, no la relación
hidráulica del río.

------------------------------------------------------------------------

# PROBLEMA 3 --- Definición de umbrales de alerta

## 3.1. Percentiles GEOGLOWS 90, 95 y 99

Son adecuados para identificar caudales estadísticamente elevados, pero
no son por sí solos umbrales de inundación ni niveles oficiales de
alerta.

El estudio presentado en AGU24 documenta este procedimiento:

1.  Series diarias de caudal de tramos GEOGLOWS v2, desde la década de
    1940 hasta 2024.
2.  Percentiles 90, 95 y 99 por tramo con datos de 1940--2010.
3.  Identificación de días en que el caudal superaba cada percentil.
4.  Agregación mensual de excedencias entre 2017 y 2024.
5.  Conteo de ríos y días con excedencias por provincia.

En una distribución histórica completa:

-   Q90 se supera aproximadamente el 10% de los días.
-   Q95 se supera aproximadamente el 5%.
-   Q99 se supera aproximadamente el 1%.

Aproximadamente equivalen a 36,5, 18,3 y 3,65 días de excedencia al año
bajo una interpretación diaria estacionaria. No equivalen a ese número
de inundaciones: las excedencias pueden agruparse en un evento.

No afirmar que Q90 equivale a aviso, Q95 a alerta y Q99 a emergencia sin
estudiar impactos históricos por tramo.

### Niveles estadísticos internos sugeridos

  -----------------------------------------------------------------------
  Estado interno SOAT-EC  Condición inicial       Interpretación
  ----------------------- ----------------------- -----------------------
  Normal                  Q \< Q90                Dentro del rango
                                                  habitual

  Vigilancia              Q alcanza Q90           Caudal elevado frente a
                                                  climatología

  Alerta técnica          Q alcanza Q95           Condición inusual que
                                                  requiere evaluación

  Crítico                 Q alcanza Q99           Condición extrema que
                                                  requiere evaluación
                                                  prioritaria
  -----------------------------------------------------------------------

Son niveles internos de análisis, no equivalencias legales o automáticas
de estados SNGR.

### Probabilidad de excedencia del ensamble

\[ P(Q\>Q\_{umbral})=
`\frac{N_{\text{miembros que superan el umbral}}}`{=tex}
{N\_{`\text{miembros válidos}`{=tex}}} \]

IntechOpen 2026 documenta que Hydroviewer Ecuador utilizaba
originalmente un criterio superior al 50% de miembros del ensamble por
encima de umbrales de período de retorno. Una evaluación empírica
posterior encontró que 40% era más efectivo como indicador de
potenciales condiciones de inundación.

Probar inicialmente:

``` text
ensemble_exceedance_probability >= 0.40
```

Condiciones:

1.  Aplicarlo a umbrales hidrológicos definidos.
2.  Validarlo por cuenca, zona y horizonte.

Ese porcentaje es la fracción de escenarios del ensamble que supera un
umbral de caudal; no es la probabilidad de inundación de una vivienda.

### Percentiles y períodos de retorno

Almacenar ambos. Los percentiles comparan condiciones relativas; los
períodos de retorno representan rareza estadística bajo supuestos
determinados.

La documentación GEOGLOWS describe umbrales asociados a períodos de
retorno de 2, 10, 25 y 50 años. El Hydroviewer usa este tipo de umbrales
para representar excedencias en ensambles.

  Indicador   Uso
  ----------- ----------------------------------------
  Q90         Vigilancia de caudales elevados
  Q95         Detección de caudales muy elevados
  Q99         Condiciones extremadamente elevadas
  Q2 años     Referencia de frecuencia de excedencia
  Q10 años    Evento menos frecuente
  Q25 años    Evento severo
  Q50 años    Evento muy severo

Calcular percentiles condicionados por mes o temporada, especialmente en
la Costa ecuatoriana. Un caudal anómalo en estación seca puede ser
normal durante la época lluviosa.

## 3.2. Umbrales INAMHI y SNGR

Distinguir:

-   **Umbral hidrológico:** valor de caudal o nivel que indica una
    condición del río.
-   **Umbral técnico de advertencia:** condición que lleva a comunicar
    un potencial evento adverso.
-   **Estado oficial de alerta:** decisión institucional de la autoridad
    competente.

Los SAT de Zarumilla, Cañar y Coca documentados por INAMHI en 2014
utilizaban umbrales de nivel y precipitación acumulada. Los niveles de
advertencia se utilizaban junto con datos en tiempo real. Los sistemas
de Cañar y Coca estaban entonces en prueba y ajuste.

El manual del visor hidrometeorológico mantiene el principio de umbrales
locales:

-   Verde: condiciones normales.
-   Amarillo: situación de alerta.
-   Rojo: situación de peligro.

No presenta valores universales para todos los ríos.

El Manual COE contempla estados de alerta asociados a colores. Su
evolución depende de amenaza, vulnerabilidad y exposición. No es
obligatorio pasar por todos los niveles: un evento rápido puede
justificar un salto de estado.

La estrategia nacional de preparación para época lluviosa distingue
responsabilidades:

-   INAMHI produce pronósticos y parámetros técnicos.
-   SNGR articula difusión y seguimiento mediante unidades de monitoreo
    y Sala de Situación.
-   Gobiernos locales y organismos de respuesta participan en gestión
    territorial.

SOAT-EC debe presentar señales como resultados técnicos propios, sin
atribuirles automáticamente condición de declaratoria oficial SNGR.

### Precipitación de 80--100 mm

No se verificó un documento técnico público que establezca 80--100 mm
como umbral nacional general para inundaciones.

Una entrevista publicada el 17 de septiembre de 2026 atribuyó al
director del INAMHI referencias para Manabí:

-   40--50 mm en 24 horas: reforzar vigilancia.
-   Cerca o por encima de 100 mm en 24 horas: especial atención.

Se aclaró que son valores referenciales, dependientes de la cuenca y no
una declaratoria automática.

No codificar 80 o 100 mm como umbral general de Ecuador. Los umbrales de
precipitación dependen de duración (1, 3, 6, 12, 24 h), intensidad,
humedad antecedente, área, pendiente, cobertura del suelo y drenaje.

Distinguir inundación fluvial de inundación pluvial.

## 3.3. Tiempo de anticipación por tipo de cuenca

No establecerlo exclusivamente por tamaño de cuenca. Variables
decisivas:

-   Tiempo de concentración.
-   Tiempo de propagación del hidrograma.
-   Pendiente y forma de cuenca.
-   Distribución de precipitación.
-   Saturación antecedente.
-   Almacenamiento y regulación.
-   Distancia del tramo GEOGLOWS a la zona.

Clasificación inicial de diseño:

  ------------------------------------------------------------------------
  Tiempo de respuesta       Anticipación prioritaria Herramienta principal
  estimado
  --------------------- ---------------------------- ---------------------
  Menos de 3 h                                   3 h Sensores locales,
                                                     lluvia en tiempo real
                                                     y nowcasting

  3--6 h                                      3--6 h Niveles observados,
                                                     lluvia y caudal

  6--12 h                                    6--12 h GEOGLOWS, estaciones
                                                     y lluvia pronosticada

  12--24 h                                  12--24 h GEOGLOWS y validación
                                                     local

  24--48 h                                  24--48 h Ensamble GEOGLOWS y
                                                     seguimiento

  48--72 h                                  48--72 h Ensamble, escenarios
                                                     y preparación

  Más de 72 h               48--72 h como ventana de Vigilancia y
                                          referencia preparación, sujetas
                                                     a validación
  ------------------------------------------------------------------------

Es una clasificación propuesta, no una tabla oficial ecuatoriana.

### Tiempo de llegada

Para tramo aguas arriba:

\[ T\_{`\text{llegada}`{=tex}}= T\_{`\text{cruce en tramo}`{=tex}}+
T\_{`\text{viaje tramo-zona}`{=tex}} \]

-   `T_cruce_en_tramo`: instante en que pronóstico supera umbral.
-   `T_viaje_tramo-zona`: tiempo de propagación validado.

Usar el tiempo de llegada para determinar anticipación efectiva. No
calcularlo con velocidad de propagación genérica.

### Horizonte de 14 días

La documentación GEOGLOWS describe:

-   51 miembros de ensamble asociados al forzamiento HTESSEL, resolución
    espacial aproximada de 18 km y temporal de 3 horas.
-   Un miembro determinístico adicional, aproximadamente 9 km y 1 hora.
-   Degradación de resolución temporal hacia el final del período
    pronosticado.

Verificar que los datos horarios del conector sean resolución nativa del
producto y no interpolación de datos de intervalo mayor.

Política propuesta:

  -----------------------------------------------------------------------
  Horizonte               Uso                     Política
  ----------------------- ----------------------- -----------------------
  0--72 h                 Operacional             Puede activar reglas
                                                  automáticas si
                                                  correspondencia,
                                                  umbrales, datos y
                                                  desempeño están
                                                  validados

  Días 4--5               Vigilancia reforzada    Mayor prudencia;
                                                  persistencia y revisión
                                                  del operador antes de
                                                  comunicación pública

  Días 6--14              Perspectiva             Planificación y
                                                  tendencias; no activar
                                                  directamente alertas
                                                  públicas automáticas
  -----------------------------------------------------------------------

Estos límites son una política conservadora propuesta; ajustar por
validación de cuenca.

### Sobre el supuesto 61,6% de acierto a tres días

No se verificó ese porcentaje en las fuentes públicas consultadas. Antes
de utilizarlo se necesita conocer:

-   Definición de acierto.
-   Umbral evaluado.
-   Número de eventos.
-   Variable evaluada: caudal, nivel o inundación.
-   Definición de horizonte.
-   Tratamiento de falsas alarmas y eventos perdidos.

No es lo mismo acertar la superación de un percentil que predecir una
inundación con impactos.

## 3.4. Reglas del motor

``` text
PARA CADA zona:

    1. Verificar correspondencia zona-tramo.
    2. Consultar umbral de caudal de la zona.
    3. Obtener miembros válidos del ensamble.
    4. Calcular proporción de miembros que superan cada umbral.
    5. Identificar primer instante de superación.
    6. Aplicar tiempo de tránsito si el tramo está aguas arriba.
    7. Evaluar ventana de anticipación.
    8. Calcular calidad y confianza de la señal.
    9. Generar evento predictivo o solicitar revisión.
```

Configuración inicial:

  Variable                         Valor/regla
  -------------------------------- ---------------------------
  `watch_threshold`                Q90
  `alert_threshold`                Q95
  `critical_threshold`             Q99
  `ensemble_probability_min`       0,40, sujeto a validación
  `operational_horizon_h`          72
  `medium_horizon_h`               120
  `long_horizon_h`                 336
  `allow_low_confidence_trigger`   false
  `require_mapping_approved`       true

`forecastensembles` permite calcular probabilidades de excedencia.
`forecaststats` proporciona estadísticas como mínimo, máximo, media,
mediana y percentiles 25 y 75, pero no permite calcular exactamente la
proporción de miembros que supera un umbral arbitrario.

No contar el miembro determinístico de mayor resolución como si fuera un
miembro probabilístico adicional.

------------------------------------------------------------------------

# PROBLEMA 4 --- Protocolo de validación y manejo de incertidumbre

## 4.1. Eventos históricos

La primera fuente debe ser el registro de validación operacional
INAMHI-GEOGLOWS y SNGR.

IntechOpen reporta alrededor de 40 casos de advertencias de inundación
validadas durante 2024--2025, distribuidos en 38 cuencas.

Casos documentados:

-   **Esmeraldas:** Quinindé, Esmeraldas, Colope, Teaone y Zapallo.
-   **Manabí:** Santa Ana, Garrapata, Chone, Mosquito, Canuto, Mongolia,
    Buena Vista, Pecadillo, Portoviejo y Jama.
-   También hay cuencas de Napo--Orellana, Azuay--Cañar, Sucumbíos, Los
    Ríos, Morona Santiago y Zamora Chinchipe.

Son una buena base para Esmeraldas y Manabí. El resumen publicado no
sustituye una base completa de eventos. Se necesitan horas de emisión,
caudales pronosticados, observaciones y hora de inicio de impactos. La
lista resumida no identifica expresamente una muestra de Guayas; esa
provincia requiere validación complementaria.

### Tabla `historical_flood_events`

  Campo                      Descripción
  -------------------------- --------------------------
  `event_id`                 Identificador
  `basin_id`                 Cuenca
  `zone_id`                  Zona afectada
  `river_id`                 Tramo GEOGLOWS
  `event_start`              Inicio observado
  `event_peak`               Máximo nivel o caudal
  `event_end`                Fin
  `observed_stage_m`         Nivel observado
  `observed_discharge_m3s`   Caudal observado
  `flood_occurred`           Evidencia de inundación
  `impact_description`       Impactos confirmados
  `evidence_source`          INAMHI, SNGR, GAD u otra
  `verification_status`      Validado / pendiente

Para evaluación retrospectiva conservar emisiones históricas del modelo.
No basta con descargar hoy un pronóstico histórico y compararlo con el
evento: reconstruir qué pronóstico estaba disponible al momento de
decisión.

Cada registro debe tener fecha/hora de emisión, versión de modelo,
`river_id`, miembro, fecha/hora pronosticada, caudal, umbral, resultado
de regla, observación posterior.

Separar:

-   Calibración: eventos 2024.
-   Validación temporal independiente: eventos 2025, sin modificar
    retrospectivamente las reglas.

Realizar validación cruzada por cuencas. Incluir eventos de inundación y
períodos sin inundación; solo eventos positivos no permiten medir falsas
alarmas.

## 4.2. Métricas

No validar únicamente con R², NSE o RMSE. La pregunta de un SAT es si
advirtió a tiempo, cuántas veces se equivocó y cuántos eventos no
detectó.

### Matriz de contingencia

  Resultado                             Descripción
  ------------------------------------- -----------------------------
  Acierto (Hit)                         Alerta y evento ocurrido
  Falsa alarma (False Alarm)            Alerta y evento no ocurrido
  Evento perdido (Miss)                 Inundación sin alerta
  Rechazo correcto (Correct Negative)   Sin alerta y sin inundación

### Métricas recomendadas

  -----------------------------------------------------------------------
  Métrica                 Fórmula                 Objetivo
  ----------------------- ----------------------- -----------------------
  POD / Hit Rate          Hits / (Hits + Misses)  Proporción de eventos
                                                  detectados

  FAR                     False Alarms / (Hits +  Proporción de alertas
                          False Alarms)           falsas

  CSI                     Hits / (Hits + Misses + Desempeño conjunto
                          False Alarms)

  Frequency Bias          (Hits + False Alarms) / Tendencia a alertar
                          (Hits + Misses)         demasiado o poco

  Lead Time               Inicio del evento −     Anticipación
                          primera alerta

  Brier Score             Error cuadrático medio  Calidad probabilística
                          de probabilidades
  -----------------------------------------------------------------------

Para caudal mantener NSE, KGE, RMSE, error porcentual de volumen y sesgo
de caudal máximo.

HVT de INAMHI-GEOGLOWS incorpora evaluaciones NSE, RMSE y KGE, gráficos
de comparación, sesgo y evaluación de pronósticos. SOAT-EC debe agregar
métricas orientadas a eventos.

### Tiempo de anticipación efectivo

Guardar:

``` text
forecast_issue_time
predicted_threshold_crossing
predicted_zone_arrival_time
first_alert_time
observed_event_start
observed_event_peak
```

Calcular anticipación pronosticada, anticipación real, error de hora de
llegada y tiempo disponible para acción preventiva. Medir duración de
falsas alarmas.

## 4.3. Datos faltantes GEOGLOWS

Los valores JSON `""` deben resolverse en el conector, antes de
almacenar:

``` python
def parse_discharge(value):
    if value is None or value == "":
        return {"value": None, "quality": "missing"}

    try:
        return {"value": float(value), "quality": "valid"}
    except (ValueError, TypeError):
        return {"value": None, "quality": "invalid"}
```

Un dato faltante nunca se transforma en caudal cero.

Estados mínimos:

  Estado                Interpretación
  --------------------- ------------------------
  valid                 Dato numérico válido
  missing               Dato ausente
  invalid               Valor no interpretable
  stale                 Dato desactualizado
  api_error             Error de servicio
  incomplete_ensemble   Ensamble incompleto
  not_available         Producto no disponible

Si el ensamble tiene menos miembros disponibles que el mínimo
operacional, no calcular probabilidad como si todos estuvieran
presentes.

Política inicial propuesta: exigir al menos 80% de los 51 miembros
probabilísticos válidos, equivalente a 41 miembros. Es un control de
calidad sugerido para el piloto, no un requisito oficial GEOGLOWS.

Si no se cumple:

``` text
forecast_quality = degraded
probability_exceedance = NULL
automatic_probability_trigger = false
```

Mostrar el miembro determinístico por separado; no reemplaza la
distribución probabilística.

## 4.4. Series INAMHI con datos faltantes

La implementación NWLF documenta más de 250 estaciones, registros de
varias décadas y alrededor de 29% de datos faltantes.

Las curvas de duración y transformaciones estadísticas pueden verse
afectadas si los faltantes coinciden con períodos lluviosos o extremos.

### Series históricas

Puede realizarse control, homogeneización y relleno estadístico cuando
esté justificado. El informe INAMHI documenta relleno mediante
correlación con estaciones vecinas y tiempos de propagación.

Conservar procedencia:

``` text
observation_status:
    observed
    interpolated
    reconstructed
    estimated
```

Las observaciones reconstruidas no deben tratarse automáticamente como
mediciones reales en evaluación.

### Series en tiempo real

No rellenar faltantes para activar alertas como si fueran observaciones:

``` text
station_status = offline
observation_status = unavailable
```

GEOGLOWS puede seguir como información complementaria, pero el operador
debe saber que no hay confirmación instrumental. La ausencia de medición
no significa condiciones normales.

## 4.5. Protocolo previo a producción

1.  **Auditoría de cobertura espacial:** validar polígonos, outlets, red
    fluvial, relaciones aguas arriba/abajo y estaciones.
2.  **Auditoría de umbrales:** comprobar unidad, fuente, vigencia y
    relación con eventos históricos.
3.  **Preparación del archivo histórico:** incorporar eventos positivos
    y períodos sin inundación; reconstruir emisiones GEOGLOWS.
4.  **Validación hidrológica:** medir errores de caudal, sesgo y ajuste;
    contrastar niveles pronosticados con estaciones cuando corresponda.
5.  **Validación de alertas:** calcular POD, FAR, CSI, eventos perdidos,
    anticipación y confiabilidad probabilística.
6.  **Pruebas de integración:** conversiones, reglas, persistencia,
    pérdida de información, datos incompletos y excepciones.
7.  **Modo sombra:** ejecutar con pronósticos reales sin alertas
    públicas automáticas; comparar con decisiones y observaciones de
    operadores.

### Condiciones de aprobación por zona

  -----------------------------------------------------------------------
  Condición                           Requisito
  ----------------------------------- -----------------------------------
  Correspondencia                     Relación tramo--zona aprobada

  Umbral                              Fuente documentada y unidad
                                      correcta

  Curva                               Vigente, dentro de rango y asociada
                                      correctamente, si hay conversión

  Historial                           Eventos positivos y negativos

  Desempeño                           Métricas e intervalos de
                                      incertidumbre

  Anticipación                        Ventana de respuesta documentada

  Datos                               Control de calidad y faltantes

  Operación                           Responsable técnico y procedimiento

  Seguridad                           Fallos API y pérdida de sensores
                                      probados
  -----------------------------------------------------------------------

Una zona que no cumpla puede continuar en canales observacionales o
meteorológicos, pero no debe presentarse como validada para pronóstico
automático GEOGLOWS.

## 4.6. Comunicación de incertidumbre

### Para operador SNGR

El panel debe mostrar:

-   Caudal pronosticado central.
-   Dispersión del ensamble.
-   Porcentaje de miembros que supera el umbral.
-   Umbral y fuente.
-   Hora prevista de superación.
-   Tiempo de llegada estimado.
-   Confianza de correspondencia tramo--zona.
-   Estado de cobertura instrumental.
-   Última actualización del pronóstico.

Ejemplo ilustrativo, no evento real:

**Señal hidrológica predictiva --- Revisión técnica**

-   Condición: Q95 superado.
-   Proporción del ensamble sobre umbral: 44%.
-   Ventana pronosticada: 12--18 horas.
-   Relación espacial: aguas arriba.
-   Confianza de correspondencia: media.
-   Estación local: sin observación reciente.

Interpretación: escenario de caudal elevado. Revisar evolución del
pronóstico, precipitación y observaciones disponibles. No constituye
confirmación de inundación.

### Para ciudadanía

Evitar: «El río se desbordará en seis horas», salvo evidencia suficiente
y advertencia oficial que respalde esa afirmación.

Mensaje responsable:

> Los modelos hidrológicos identifican condiciones que podrían producir
> un aumento significativo del caudal del río en las próximas horas. Se
> recomienda mantenerse informado mediante los canales oficiales y
> atender las indicaciones de las autoridades locales.

Cuando exista alerta oficial, SOAT-EC debe transmitirla respetando
origen institucional, alcance territorial y vigencia.

No ocultar incertidumbre para aparentar precisión. Mostrar qué se sabe,
qué se pronostica y qué no se ha podido verificar.

------------------------------------------------------------------------

# 5. Supuestos, vacíos de información y riesgos

La información pública permite establecer la arquitectura, pero no
aprobar todavía las nueve zonas como puntos de pronóstico de inundación.

## 5.1. Información pendiente de INAMHI

  -----------------------------------------------------------------------
  Información requerida   Razón                   Solicitud
  ----------------------- ----------------------- -----------------------
  Matriz consolidada      Verificar ecuaciones y  Curvas y matriz
  actualizada de curvas   vigencia                2025--2026

  Curvas vigentes H0168,  Evaluar estaciones      Ecuaciones, aforos y
  H0173, H0235, H0266,    útiles                  coordenadas
  H0349, H0365

  Datos originales de     Evaluar incertidumbre   Mediciones
  aforo                                           nivel--caudal y errores

  Datum de estaciones     Homogeneizar niveles    Cotas y cambios de cero

  Correspondencia         Validar vínculo         Archivo geoespacial
  estaciones--river_id                            oficial

  Documentación NWLF      Reproducir DWLT         Código, parámetros y
                                                  datos de calibración

  Series históricas de    Validar resultados      Series originales y
  nivel                                           banderas de calidad

  Habilidad por horizonte Determinar anticipación Resultados por cuenca,
                                                  lead time y temporada
  -----------------------------------------------------------------------

La fuente oficial de curvas existe, pero no demuestra que todas sigan
vigentes en 2026.

## 5.2. Información pendiente de SNGR

Solicitar:

1.  Registro detallado de los aproximadamente 40 casos de advertencia
    GEOGLOWS validados en 2024--2025.
2.  Informes de situación.
3.  Fechas y horas de advertencias.
4.  Criterios para clasificar advertencias acertadas.
5.  Protocolos de activación y escalamiento.
6.  Identificación de umbrales de caudal crítico o niveles utilizados en
    SAT operativos.

No se verificó públicamente un umbral nacional denominado «nivel 3 de
caudal crítico» asociado universalmente a 48--72 horas. Puede
corresponder a un producto particular; se requiere su documento técnico.

No confundir porcentaje de miembros del ensamble que supera un umbral
con probabilidad de impacto en población.

## 5.3. Información pendiente de MAATE, GAD y otras instituciones

Solicitar:

-   Delimitaciones de cuencas y microcuencas.
-   Ejes de cauces y direcciones de drenaje.
-   Modelos digitales de elevación.
-   Historial de inundaciones.
-   Estudios hidráulicos y mapas de inundación.
-   Secciones transversales y batimetrías.
-   Infraestructura hidráulica, puentes, alcantarillas y regulación.

También consultar EPN, Universidad de Cuenca, CELEC y empresas
municipales de agua y alcantarillado.

No se encontró un repositorio nacional público consolidado de curvas de
gasto de esas instituciones que sustituya al registro oficial INAMHI.
Esto no significa que no existan estudios particulares.

## 5.4. Visor INAMHI y AdaptaClima

El manual público del visor hidrometeorológico INAMHI fue desarrollado
en el marco de AdaptaClima. Documenta visualización de estaciones,
parámetros, capas geográficas y herramientas de consulta. El sitio de
aplicaciones INAMHI describe consulta de estaciones con datos en tiempo
real y descarga de información.

No se identificó en esos manuales una API REST pública y documentada que
garantice acceso programático estable a todas las series de nivel.

Solicitar al INAMHI:

-   URL y documentación de servicios de datos.
-   Autenticación.
-   Frecuencia de actualización.
-   Identificadores de estación.
-   Unidades y datum de niveles.
-   Políticas de acceso y reutilización.

No construir un conector de producción mediante extracción de datos de
la interfaz gráfica.

## 5.5. Riesgos principales

  -----------------------------------------------------------------------
  Riesgo                  Consecuencia            Tratamiento
  ----------------------- ----------------------- -----------------------
  Outlet cercano pero     Alerta en zona no       Validación topológica
  hidrológicamente        relacionada
  incorrecto

  Curva expirada          Pronóstico de nivel     Control de vigencia
                          incorrecto

  Extrapolación de curva  Nivel poco confiable    Bloqueo fuera de rango

  Percentil interpretado  Falsas alarmas          Calibración por
  como inundación                                 impactos

  Faltantes tratados como Condición normal        NULL y calidad
  cero                    ficticia

  Horizonte de 14 días    Alertas prematuras      Política por horizonte
  tratado igual de
  confiable

  Señal SOAT-EC           Confusión institucional Separar señal
  confundida con alerta                           predictiva y estado
  SNGR                                            oficial
  -----------------------------------------------------------------------

------------------------------------------------------------------------

# 6. Arquitectura de datos recomendada

``` mermaid
flowchart TD
    A["GEOGLOWS API"] --> B["Ingesta de pronósticos"]
    C["INAMHI: estaciones y niveles"] --> D["Ingesta observacional"]
    E["Curvas de descarga y NWLF"] --> F["Motor de transformación"]
    G["Red fluvial GEOGLOWS"] --> H["Correspondencia tramo-zona"]
    I["Polígonos PostGIS"] --> H

    B --> J["Datos normalizados y control de calidad"]
    D --> J
    H --> K["Contexto hidrológico de cada zona"]
    F --> L["Pronóstico de nivel cuando esté validado"]
    J --> M["Motor de reglas de caudal"]
    L --> N["Motor de reglas de nivel"]
    K --> M
    K --> N

    M --> O["Evaluación de amenaza"]
    N --> O
    O --> P["Riesgo y prioridad operacional"]
    P --> Q["Validación y gestión de alertas"]
    Q --> R["Operador / SNGR / GAD"]
```

## 6.1. Tabla `rating_curves`

  Campo                    Tipo
  ------------------------ ----------------------
  `curve_id`               UUID
  `station_id`             FK
  `river_id`               VARCHAR(9), nullable
  `formula_type`           ENUM
  `coefficient_a`          NUMERIC
  `coefficient_b`          NUMERIC
  `stage_offset`           NUMERIC
  `stage_min_m`            NUMERIC
  `stage_max_m`            NUMERIC
  `discharge_min_m3s`      NUMERIC
  `discharge_max_m3s`      NUMERIC
  `valid_from`             DATE
  `valid_to`               DATE
  `uncertainty_metadata`   JSONB
  `source_document`        TEXT
  `validation_status`      ENUM

Los coeficientes deben permitir representar la forma matemática
documentada. No forzar todas las curvas a una misma ecuación.

## 6.2. Tabla `zone_thresholds`

  Campo                  Tipo
  ---------------------- --------------------
  `threshold_id`         UUID
  `zone_id`              FK
  `metric`               ENUM
  `threshold_category`   ENUM
  `threshold_value`      NUMERIC
  `unit`                 VARCHAR
  `season_month`         SMALLINT, nullable
  `valid_from`           DATE
  `valid_to`             DATE
  `source_type`          VARCHAR
  `source_reference`     TEXT
  `validation_status`    ENUM

## 6.3. Tabla `forecast_evaluations`

Campos recomendados:

``` text
evaluation_id
forecast_run_id
zone_id
river_id
threshold_id
forecast_issue_time
predicted_event_time
predicted_arrival_time
ensemble_valid_count
ensemble_exceedance_count
exceedance_probability
mapping_confidence
data_quality
lead_time_hours
decision
decision_reason
created_at
```

Registrar cada evaluación, no solamente las alertas generadas. Esto
permite auditar por qué el sistema activó o no una alerta.

------------------------------------------------------------------------

# 7. Plan de implementación recomendado

No conectar GEOGLOWS directamente al motor actual de alertas.
Implementar primero las capas intermedias.

  -----------------------------------------------------------------------
  Fase                    Actividad               Entregable
  ----------------------- ----------------------- -----------------------
  1                       Normalización de        Esquema dual de
                          unidades y fuentes      umbrales

  2                       Correspondencia         `zone_reach_mapping`
                          espacial e hidrológica  validado

  3                       Incorporación de curvas Servicio de conversión
                          y DWLT                  y control de vigencia

  4                       Umbrales estadísticos y `zone_thresholds` y
                          probabilísticos         reglas GEOGLOWS

  5                       Reconstrucción de       Dataset de validación
                          eventos históricos

  6                       Validación              Informe de desempeño
                          retrospectiva y modo
                          sombra

  7                       Activación controlada   Primeras zonas
                                                  aprobadas
  -----------------------------------------------------------------------

## Criterio de aceptación por zona

-   [ ] Polígono y cauce correctamente asociados.
-   [ ] Tramo GEOGLOWS validado topológicamente.
-   [ ] Relación aguas arriba y tiempo de viaje documentados, cuando
    corresponda.
-   [ ] Umbrales de caudal y nivel identificados y documentados.
-   [ ] Curva o transformación validada, si se utiliza.
-   [ ] Datos faltantes y calidad del ensamble controlados.
-   [ ] Evaluación histórica de falsas alarmas y eventos perdidos.
-   [ ] Procedimiento de revisión y comunicación aprobado.

Esta lista es una herramienta de control de implementación, no una
certificación hidrológica. La aprobación definitiva debe documentar las
pruebas y evidencias.

------------------------------------------------------------------------

# 8. Decisiones finales

  -----------------------------------------------------------------------
  Problema                            Decisión
  ----------------------------------- -----------------------------------
  Tramo--zona                         Correspondencia por intersección,
                                      topología y propagación; no solo
                                      distancia

  Outlet a 1,9 km                     Candidato prioritario, validación
                                      obligatoria

  Outlet a 12,8 km                    No asignar por proximidad; aceptar
                                      con conectividad y propagación
                                      demostradas

  Tramo compartido                    Evaluación independiente por zona y
                                      tiempo de llegada

  Sin cobertura GEOGLOWS              Declarar `no_geoglows`; no inventar
                                      correspondencias

  Curvas de gasto                     Priorizar INAMHI y controlar rango
                                      y vigencia

  Sin curva                           Umbrales independientes en m³/s;
                                      evaluar DWLT donde haya series

  Percentiles                         Q90/Q95/Q99 como niveles
                                      estadísticos internos, no alertas
                                      legales

  Ensamble                            Evaluar probabilidad de excedencia;
                                      probar 40% como referencia

  Anticipación                        Definir por tiempo de respuesta y
                                      tiempo de viaje

  Horizonte                           Operación hasta 72 h; vigilancia
                                      posterior y perspectiva a 14 días

  Validación                          Casos 2024--2025 y eventos
                                      negativos

  Incertidumbre                       Mostrar calidad, dispersión,
                                      cobertura y confianza

  Alertas oficiales                   Mantener procedencia institucional
                                      y diferenciarlas de señales SOAT-EC
  -----------------------------------------------------------------------

**Conclusión:** la decisión más importante no es conseguir más
pronósticos, sino garantizar que cada pronóstico corresponda al río
correcto, a la zona correcta y a un umbral físicamente coherente.

Un sistema con cobertura de nueve zonas, pero con cuatro
correspondencias no demostradas y conversiones de unidades no resueltas,
puede generar más riesgo del que pretende reducir. Es preferible tener
cinco zonas correctamente caracterizadas que nueve zonas con una falsa
sensación de cobertura.

## Fuentes técnicas principales

1.  [INAMHI --- Repositorio oficial de curvas de
    descarga](https://servicios.inamhi.gob.ec/curvas-de-descarga/).
2.  [NASA NTRS --- Economic Impact Assessments of application of
    GEOGLOWS in Ecuador
    (2024)](https://ntrs.nasa.gov/citations/20240015016).
3.  [IntechOpen --- From Data Streams to Decisions
    (2026)](https://www.intechopen.com/chapters/1249470).
4.  [Basu et al. (2026) --- Environmental Research Communications, 8,
    032501](https://doi.org/10.1088/2515-7620/ae53ad).
5.  [INAMHI --- Visor hidrometeorológico y manual de
    usuario](https://inamhi.gob.ec/visor/assets/guias/MANUAL%20DE%20USUARIO%20VISOR%20HIDRO-METEOROLOGICO.pdf).
6.  [GEOGLOWS --- Documentación de la
    API](https://geoglows.readthedocs.io/en/latest/api-documentation.html).
7.  [Hales et al. --- Advancing global hydrologic modeling with the
    GEOGLOWS ECMWF streamflow
    service](https://doi.org/10.1111/jfr3.12859).
8.  [INAMHI --- Sistemas de alerta temprana hidrometeorológicos ante
    inundaciones por crecidas de
    ríos](https://www.inamhi.gob.ec/Publicaciones/inf%20gestion/Revista%20Inamhi%2053%20a.pdf).
9.  [SNGR --- Estados de alerta por eventos
    peligrosos](https://manualcoe.gestionderiesgos.gob.ec/portfolio-item/estados-de-alerta-por-eventos-peligrosos/).

------------------------------------------------------------------------

## Siguiente paso técnico recomendado

Construir y validar la correspondencia tramo--zona de las nueve zonas
semilla, empezando por las cinco con outlet dentro de sus polígonos y el
caso de 1,9 km. Ese resultado permitirá determinar qué zonas pueden
pasar a integración predictiva y cuáles deben permanecer explícitamente
sin cobertura.

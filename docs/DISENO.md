# Diseño: Reporte automático de calidad de línea

Documento de diseño del proyecto. Explica qué se construye, cómo y por qué.

## 1. Arquitectura

```mermaid
flowchart LR
    K[Kaggle<br/>3 CSV comprimidos] -->|descargar.py<br/>API oficial + SHA-256| R[(data/raw<br/>zip)]
    R -->|ingesta.py<br/>lectura por bloques<br/>desde el zip| B[(bronze<br/>Parquet ancho<br/>copia fiel)]
    B -->|transformar.py<br/>por lotes y estación| S[(silver<br/>pieza x estación<br/>formato largo)]
    S -->|modelo.py + sql/<br/>DuckDB con tope de RAM| W[(warehouse.duckdb<br/>esquema estrella<br/>+ vistas KPI)]
    W -->|COPY| G[(gold<br/>Parquet)]
    G --> PBI[Power BI<br/>.pbip / .pbix]
    W --> REP[Reporte semanal<br/>Excel + PDF<br/>fase 6]
    REP --> MAIL[Correo<br/>+ log + alerta]
    W --> DQ[Registro de calidad<br/>de datos<br/>fase 2]
```

La estructura sigue el patrón **medallion** (bronze, silver, gold), común en
ingeniería de datos:

| Capa | Qué contiene | Por qué existe |
|---|---|---|
| raw | Los zips tal como vienen de Kaggle | Es la fuente auditable. El SHA-256 prueba que no se alteró |
| bronze | Los mismos datos en Parquet con tipos fijos | Leer el CSV es el paso más lento. Se hace una sola vez |
| silver | Una fila por pieza y estación, con conteos y tiempos | Pasa de más de 4,000 columnas casi vacías a un formato útil para calidad |
| gold | Esquema estrella y agregados | Es lo que consumen Power BI y el reporte |

**Por qué este diseño responde a "mi laptop no tiene tanta RAM":**

- **Lectura en streaming.** Ningún paso carga un archivo completo en memoria. La
  ingesta lee bloques del CSV dentro del zip y la transformación lee lotes del
  Parquet.
- **Tope de RAM en DuckDB.** Las agregaciones grandes usan un tope de memoria y,
  si no alcanza, escriben a disco temporal en lugar de fallar.
- **Medición en cada paso.** Cada paso registra tiempo, CPU y pico de RAM en
  `resultados/metricas_ejecucion.csv`. Las cifras del README salen de ahí.

## 2. Estructura del repositorio

```
├── config/config.toml          parámetros: rutas, tamaño de bloque, tope de RAM, periodo
├── src/bosch_calidad/
│   ├── descargar.py            fase 0: API de Kaggle + manifiesto SHA-256
│   ├── ingesta.py              fase 1: zip -> bronze
│   ├── transformar.py          fase 1: bronze -> silver
│   ├── modelo.py               fase 1 y 3: ejecuta sql/ en DuckDB, exporta gold
│   ├── periodos.py             fase 4: fechas anonimizadas -> semanas
│   ├── medicion.py             tiempo y RAM de cada paso
│   ├── esquema.py              interpreta L#_S#_F# / D#
│   ├── sintetico.py            datos falsos con patrones conocidos (pruebas y CI)
│   ├── pipeline.py             línea de comandos
│   ├── validacion.py           fase 2: 35 reglas + perfil de columnas + compuerta
│   └── reporte/                fase 6: datos de la semana, Excel + tabla dinámica, PDF, correo, alertas
├── scripts/benchmark_ingesta.py  RAM contra tiempo en 4 configuraciones
├── sql/                        01 staging, 02 dimensiones, 03 hechos, 04 KPIs
├── powerbi/                    Power Query, DAX y guía; el .pbip va aquí
├── automatizacion/             scripts del Programador de tareas de Windows
├── web/                        página de resultados generada desde resultados/
├── tests/                      pytest
├── resultados/                 métricas y KPIs REALES (sí se versionan)
├── docs/                       este diseño, reglas del dataset, capturas
├── .github/workflows/ci.yml    pruebas + pipeline sintético en Linux y Windows
└── data/                       NO se versiona: raw, bronze, silver, gold, warehouse
```

## 3. Modelo de datos (esquema estrella)

```mermaid
erDiagram
    dim_linea    ||--o{ dim_estacion : contiene
    dim_periodo  ||--o{ fact_pieza : "semana de inicio"
    dim_ruta     ||--o{ fact_pieza : "recorrido"
    fact_pieza   ||--o{ fact_pieza_estacion : "pasa por"
    dim_estacion ||--o{ fact_pieza_estacion : ""
    dim_estacion ||--o{ agg_estacion_periodo_ruta : ""
    dim_periodo  ||--o{ agg_estacion_periodo_ruta : ""
    dim_ruta     ||--o{ agg_estacion_periodo_ruta : ""

    fact_pieza {
        bigint id_pieza PK
        tinyint falla "Response: 1 = falló la inspección final"
        int ruta_key FK
        int periodo_key FK
        float t_inicio
        float t_fin
        float lead_time
        int n_estaciones
        int n_mediciones
    }
    fact_pieza_estacion {
        bigint id_pieza FK
        int estacion_key FK
        int periodo_key
        int ruta_key
        tinyint falla
        float t_entrada
        float t_salida
        float t_a_siguiente
        int n_num
        int n_cat
        int n_fecha
    }
    agg_estacion_periodo_ruta {
        int estacion_key FK
        int periodo_key FK
        int ruta_key FK
        int n_piezas
        int n_fallas
        float suma_t_a_siguiente
        int n_t_a_siguiente
    }
    dim_estacion {
        int estacion_key PK
        string estacion
        string estacion_completa
        int linea_key FK
    }
    dim_linea { int linea_key PK
        string linea }
    dim_ruta { int ruta_key PK
        string ruta
        int n_lineas }
    dim_periodo { int periodo_key PK
        string periodo
        float t_desde
        float t_hasta }
```

**Decisiones de modelado para defender:**

1. **Dos tablas de hechos, con dos granos distintos.**
   - `fact_pieza` tiene una fila por pieza. De aquí salen "piezas procesadas" y
     "% falla", sin contar dos veces una misma pieza.
   - `fact_pieza_estacion` tiene una fila por pieza y estación. De aquí salen las
     métricas por estación y los tiempos de paso. Sumar sus filas cuenta una pieza
     tantas veces como estaciones visitó, y es el error más común en este tipo de
     modelo.
2. **Agregado para Power BI.** `fact_pieza_estacion` tiene decenas de millones de
   filas, demasiado para un .pbix ágil en una laptop. Power BI importa
   `agg_estacion_periodo_ruta`, que da los mismos totales por estación, semana y
   ruta con muchas menos filas. Una prueba verifica que ambos concilian.
3. **Falla a nivel pieza.** El dataset solo dice si la pieza falló la inspección
   final. No dice en qué estación se originó la falla. Por eso `falla` se copia a
   cada estación solo para poder agregar, y las métricas por estación se
   interpretan como asociación.
4. **Ruta como secuencia de líneas** (por ejemplo `L0-L3`). Es una granularidad
   que se puede leer en un Pareto. La secuencia exacta de estaciones produce miles
   de combinaciones y se puede añadir como análisis aparte.
5. **`dim_periodo` sin calendario.** Ver la sección 5.

## 4. KPIs y fórmulas

N = piezas en el filtro (desde `fact_pieza`). F = piezas con `falla = 1`.

| KPI | Fórmula | Fuente | Nota |
|---|---|---|---|
| Piezas procesadas | N = COUNT(piezas) | fact_pieza | Cada pieza cuenta una vez |
| Piezas con falla | F = SUM(falla) | fact_pieza | |
| % Falla | F / N × 100 | fact_pieza | |
| PPM | F / N × 1,000,000 | fact_pieza | Métrica estándar en automotriz |
| FPY en inspección final | 1 − F / N | fact_pieza | Solo hay resultado de la prueba final |
| Pareto por ruta | Fallas por ruta en orden descendente, % acumulado, clase A hasta el 80 % | fact_pieza + dim_ruta | Válido porque cada pieza tiene una sola ruta |
| Tasa por estación | F_s / N_s, con N_s = piezas que pasaron por s | fact_pieza_estacion | |
| Fallas esperadas | N_s × (F / N) | | Lo que tendría la estación si fallara como el promedio |
| Exceso de fallas | F_s − N_s × (F / N) | | Base del Pareto por estación. Corrige el sesgo por volumen |
| Lift | (F_s / N_s) / (F / N) | | 2.0 = falla el doble que el promedio |
| Señal estadística | Límite inferior de Wilson 95 % de F_s / N_s > F / N | | Evita perseguir ruido en estaciones con poco volumen |
| Tiempo a siguiente estación | mediana y promedio de t_entrada(siguiente) − t_entrada(s) | fact_pieza_estacion | En unidades del dataset |
| Lead time por pieza | t_fin − t_inicio | fact_pieza | |
| Tendencia semanal | PPM por semana | fact_pieza + dim_periodo | |
| Límites de carta p | p̄ ± 3·√(p̄(1 − p̄) / n_semana) | | Una semana arriba del LCS se marca fuera de control |
| Δ vs semana anterior | PPM_k − PPM_(k−1) | | |
| Cobertura de datos | % de piezas con fecha y con ruta | fact_pieza | KPI de calidad de datos |

**Por qué el Pareto por estación NO cuenta fallas directamente.** Si una estación
procesa el 100 % de las piezas, tendrá el 100 % de las fallas aunque no tenga
nada que ver con ellas. Contar fallas solo mide volumen. El exceso contra lo
esperado sí señala dónde se concentran las fallas más de lo normal.

**Limitación que ya mostraron las pruebas.** Si dos estaciones siempre aparecen
juntas en el recorrido, tienen la misma tasa y el método no puede distinguirlas.
En los datos sintéticos, L1_S10 y L1_S11 salen con señal aunque solo se plantó la
falla en S11. La conclusión correcta es "revisar el tramo S10-S11", no "la culpa
es de S11".

## 5. Fechas anonimizadas y "semanas"

Bosch reescaló las marcas de tiempo a unidades sin escala, de 0 a ~1,700. No hay
día, hora ni año.

**Propuesta:**

1. Contar piezas iniciadas por intervalo de 0.1 unidades.
2. Calcular la autocorrelación de esa serie. Una planta produce con ritmo semanal
   (fines de semana, turnos), así que la serie debe parecerse a sí misma
   desplazada una semana.
3. El desplazamiento entre 5 y 40 unidades con la autocorrelación más alta es la
   duración estimada de una semana. Se guarda junto con su fuerza en `meta_modelo`.
4. Si el ciclo es débil, con autocorrelación menor a 0.2, se usa el valor de
   respaldo de la configuración y se registra que se usó.
5. Semana k = piso((t_inicio − t0) / unidades_por_semana) + 1.

En la comunidad de Kaggle circula la hipótesis de que 0.01 unidades equivalen a
6 minutos. Con esa hipótesis, una semana mediría 16.8 unidades. No se asume: el
pipeline la contrasta con su propia estimación y el README reporta lo que salga.

**Limitación (va al README).** Las "semanas" son periodos de igual duración desde
el inicio del dataset. No son semanas de calendario. Sirven para tendencias y
comparaciones entre periodos, no para fechas reales. Además, la primera y la
última semana pueden estar incompletas.

## 6. Plan por fases

Cada fase termina con algo que funciona, se prueba y se puede mostrar. Los
commits sugeridos son pequeños: haz uno por cada viñeta.

| Fase | Entregable | Estado |
|---|---|---|
| 0 | Repo, entorno, CI, reglas del dataset revisadas, descarga | Hecho: reglas aceptadas, descarga con SHA-256. Falta llenar la tabla de reglas |
| **1 MVP** | **Ingesta + transformación + modelo mínimo + página 1 de Power BI** | **Pipeline sobre el dataset real: 5.8 min, pico de ingesta < 800 MB. Falta armar la página de Power BI** |
| 2 | Validación: nulos, duplicados, rangos, consistencia entre archivos, registro de problemas | Hecho: 35 reglas, compuerta de calidad, 0 errores en datos reales |
| 3 | Modelo completo: atributos de estación (n° de features), opción de servir en PostgreSQL | PostgreSQL hecho: esquema con llaves y CHECKs, carga por COPY, vistas de KPIs y conciliación. Falta: atributos de estación |
| 4 | KPIs completos: validar periodicidad real, medianas de tiempos, exceso por estación | Hecho: periodo de 16.79 unidades, carta p′ de Laney (sigma_z 2.81), lead time y tiempos por estación |
| 5 | Power BI: 3 páginas, drill-down línea → estación, medidas documentadas, .pbip | Pendiente |
| 6 | Automatización: Programador de tareas, Excel con tabla dinámica, PDF, correo, log, alerta de falla, modo de carga incremental semanal | Hecho: reporte en 5.7 s, tabla dinámica por COM, alertas y códigos de salida. Ver docs/AUTOMATIZACION.md |
| 7 | Comparación manual vs automático, README final, guion de 2 minutos | Lado automático medido y protocolo manual listo (docs/COMPARACION_MANUAL.md); guion en docs/PITCH.md. Falta cronometrar el proceso manual |

**Commits sugeridos para lo ya hecho:**

1. `chore: estructura del repo, .gitignore de datos y configuración`
2. `feat(ingesta): lectura por bloques desde zip a Parquet con tipos fijos`
3. `feat(medicion): tiempo, CPU y pico de RAM por paso`
4. `feat(transformar): formato largo pieza x estación por lotes`
5. `feat(periodos): estimación del ciclo semanal por autocorrelación`
6. `feat(modelo): esquema estrella y vistas de KPIs en DuckDB`
7. `test: pruebas unitarias y de punta a punta con datos sintéticos`
8. `ci: GitHub Actions en Linux y Windows`
9. `docs: diseño, reglas del dataset y guía de Power BI`
10. `fix(descarga): CLI de kaggle 2.x y codificación utf-8`
11. `perf(ingesta): lectura sin hilos y bloques de 8 MB según benchmark`
11b. `fix(ingesta): grupos de Parquet de 25k filas, independientes del bloque de lectura`
11c. `feat(medicion): registrar energía, carga del sistema y proporción CPU/reloj`
11d. `perf: benchmark 2x2 de ingesta con repeticiones`
15. `feat(kpis): carta p' de Laney y semanas debajo del límite inferior`
16. `feat(kpis): lead time, tiempo por estación y PPM semanal por estación`
17. `test(kpis): Laney, conciliación por estación y tiempos`
18. `feat(web): página de resultados generada desde resultados/`
19. `feat(reporte): datos de la semana con límites de Laney sin ver el futuro`
20. `feat(reporte): Excel con fórmulas, gráficas y formato condicional`
21. `feat(reporte): tabla dinámica real vía Excel COM con degradación controlada`
22. `feat(reporte): PDF de dos páginas, correo SMTP o bandeja, log y alertas`
23. `feat(automatizacion): scripts del Programador de tareas`
24. `test(reporte): Laney, Excel, correo, avance semanal, alerta y compuerta`
25. `docs: automatización, protocolo de comparación manual y guion de entrevista`
26. `feat(reporte): alerta temprana por estación ajustada por el movimiento de la planta`
27. `feat(servir): capa de PostgreSQL con llaves, CHECKs, COPY y conciliación`
28. `test(servir): PostgreSQL temporal, integridad e idempotencia`
29. `feat(powerbi): medidas DAX de Laney y guía de páginas 2 y 3`
30. `perf(servir): llaves después del COPY y 512 MB de sesión (2,290 s a 44 s)`
31. `feat(reporte): historial de alertas con y sin ajuste por la planta`
32. `feat(web): sección del reporte semanal y alerta temprana`
12. `feat(validacion): 35 reglas de calidad, perfil de columnas y compuerta`
13. `test(validacion): datos corruptos a propósito detienen el pipeline`
14. `docs: resultados reales, benchmark y validación en el README`

### Hallazgos de la primera ejecución (ya cubiertos por reglas de la fase 2)

- **Piezas vacías.** 582 piezas tienen resultado de inspección pero ninguna
  medición, atributo ni fecha en ninguna estación.
- **Fechas sin medición.** 19 combinaciones de pieza y estación tienen fecha pero
  ninguna medición numérica.
- **Rutas incompletas.** Hay rutas con una sola pieza que no pasan por la línea 3
  (L0-L1 y L0-L2), aunque casi todas las piezas terminan en L3.
- **Una sola marca de tiempo por estación.** En el 98.1 % de las combinaciones de
  pieza y estación todas las fechas son iguales. Por eso el tiempo de paso se
  mide entre estaciones y no dentro de cada una.
- **Estaciones con volumen mínimo.** Algunas estaciones tienen muy pocas piezas,
  por ejemplo L3_S46 con una. El reporte debe exigir un volumen mínimo antes de
  mostrar su tasa.
- **Carta p muy sensible.** 21 de 103 semanas quedaban fuera de control. Resuelto
  con la carta p′ de Laney (7 semanas) y con la marca de semanas por debajo del
  límite inferior.

### Notas de la fase 6, decididas desde ahora

- **Tabla dinámica real en Excel.** openpyxl y xlsxwriter no crean tablas
  dinámicas. Se usará Excel por COM (`pywin32`), que sí las crea y además exporta
  a PDF. Funciona porque la automatización corre en Windows con Excel instalado.
  En CI se prueba la generación de datos del reporte, no el COM.
- **"Actualizar datos" con un dataset estático.** El dataset no recibe datos
  nuevos. La automatización simula la operación semanal: cada ejecución procesa la
  siguiente semana, en modo incremental e idempotente (re-ejecutar una semana no
  duplica datos). El README lo dice explícitamente.

## 7. Qué NO hace este proyecto

- **No predice fallas.** Eso fue el objetivo de la competencia. Aquí el objetivo
  es el reporte de calidad.
- **No atribuye causas.** Las métricas por estación son asociaciones.
- **No usa fechas reales.** Ver la sección 5.

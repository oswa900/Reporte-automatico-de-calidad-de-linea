# Reporte automático de calidad de línea

[![CI](https://github.com/oswa900/Reporte-automatico-de-calidad-de-linea/actions/workflows/ci.yml/badge.svg)](https://github.com/oswa900/Reporte-automatico-de-calidad-de-linea/actions/workflows/ci.yml)
[![Página de resultados](https://github.com/oswa900/Reporte-automatico-de-calidad-de-linea/actions/workflows/pages.yml/badge.svg)](https://oswa900.github.io/Reporte-automatico-de-calidad-de-linea/)
![Python 3.11 | 3.12](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
[![Licencia MIT](https://img.shields.io/badge/licencia-MIT-green)](LICENSE)

**Página de resultados interactiva:** https://oswa900.github.io/Reporte-automatico-de-calidad-de-linea/

Pipeline de datos que consolida los datos reales y anonimizados de producción que
Bosch publicó en Kaggle. Los valida, los modela en un esquema estrella y alimenta
un dashboard de Power BI y un reporte semanal automático.

> **Estado.** Pipeline, validación, KPIs y reporte semanal automático funcionan
> sobre el dataset real completo. Falta armar el dashboard en Power BI Desktop
> (el modelo, Power Query y las medidas DAX ya están en `powerbi/`) y medir el
> tiempo del reporte manual para la comparación de la fase 7.

## Problema

Un practicante de digitalización en calidad pasa horas consolidando archivos,
calculando PPM y armando el mismo reporte cada semana. Este proyecto automatiza
ese ciclo con datos de producción reales:

- **Volumen:** más de un millón de piezas.
- **Planta:** 4 líneas y unas 50 estaciones.
- **Formato:** archivos que no caben en la RAM de una laptop.

## Arquitectura

```mermaid
flowchart LR
    K[Kaggle] --> R[(raw zip)] --> B[(bronze Parquet)] --> S[(silver<br/>pieza x estación)]
    S --> W[(DuckDB<br/>esquema estrella)] --> G[(gold Parquet)] --> P[Power BI]
    W --> X[Excel + PDF + correo<br/>semanal]
```

El detalle de cada decisión está en [docs/DISENO.md](docs/DISENO.md):

- arquitectura,
- modelo de datos,
- KPIs con sus fórmulas,
- manejo de las fechas anonimizadas,
- plan por fases.

## Cómo ejecutarlo

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install -e .

# Prueba rápida sin descargar nada (datos SINTÉTICOS)
python -m bosch_calidad.pipeline todo --sintetico

# Datos reales: primero acepta las reglas en Kaggle y configura ~/.kaggle/kaggle.json
python -m bosch_calidad.pipeline descargar
python -m bosch_calidad.pipeline todo

# Reporte semanal: Excel con tabla dinámica + PDF + correo (o .eml local)
python -m bosch_calidad.reporte --semana 42

# Servir el esquema estrella en PostgreSQL (para Power BI y consultas SQL)
pip install -e ".[postgres]"
python -m bosch_calidad.pipeline servir --pg "postgresql://usuario@localhost:5432/calidad"
```

Las salidas quedan en `data/`, que no se versiona. Las métricas de cada
ejecución quedan en `resultados/`.

## Reporte semanal automático

`python -m bosch_calidad.reporte` genera el reporte de una semana y lo envía. El
Programador de tareas de Windows lo corre cada lunes con
`automatizacion/ejecutar_reporte.ps1`. La guía completa está en
[docs/AUTOMATIZACION.md](docs/AUTOMATIZACION.md).

| Pieza | Qué contiene |
|---|---|
| Excel | Resumen con fórmulas vivas y semáforo de Laney; tendencia y Pareto con gráficas nativas; estaciones con barras de datos; detalle como Tabla de Excel; **tabla dinámica real** creada por Excel COM, con un campo calculado de PPM |
| PDF | Dos páginas: KPIs, tendencia de 12 semanas con límites de Laney, Pareto por ruta, estaciones con exceso de fallas y estado de la calidad de datos |
| Correo | Resumen en el cuerpo y los dos adjuntos, por SMTP; sin SMTP queda como .eml en una bandeja local |
| Registro | Log rotativo, una línea JSON por ejecución y tiempos por paso en `resultados/ejecuciones_reporte.csv` |
| Alerta temprana | Estaciones que empeoraron **más que la planta** esa semana, con su propia carta p′ de Laney y la expectativa ajustada por el movimiento de la planta. Si cuatro o más estaciones de una línea alertan a la vez, se resumen como un evento de la línea |
| Alertas de falla | Cualquier error envía una alerta y termina con código 1; si la compuerta de calidad se cierra, código 2 y no se publica nada |

Página 1 del PDF de la semana 42, generada por el pipeline con datos reales:

![Reporte semanal, semana 42](docs/img/reporte_semana_042_p1.png)

Tiempos medidos, fuente `resultados/ejecuciones_reporte.csv`:

| Ejecución | Tiempo |
|---|---|
| Reporte de una semana (datos, Excel, tabla dinámica, PDF, correo) | 5.7 s |
| Con actualización de datos y compuerta de calidad | 147 s |

**Por qué ajustar por la planta.** Sin el ajuste, una semana mala para toda la
planta dispara alertas en decenas de estaciones por la misma causa. En las 99
semanas reportables del dataset, con al menos 1,000 piezas cada una, el ajuste
baja las alertas de 181 a 33. Fuente: `resultados/alertas_estacion_historico.csv`. En la semana 53,
19 estaciones de L0 alertaban sin ajuste y ninguna con ajuste, porque subió toda
la planta. En la semana 84 queda lo que sí es específico: L2_S27 con 7.8 veces
lo esperado y un grupo de 10 estaciones de L3, de S39 a S51, que apunta a una
rama de esa línea.

La tabla dinámica es el paso más lento del reporte, unos 4.4 s, porque abre
Excel. La comparación contra el reporte manual sigue el protocolo de
[docs/COMPARACION_MANUAL.md](docs/COMPARACION_MANUAL.md) y está pendiente de
medir con cronómetro.

## Capa de servicio en PostgreSQL

`python -m bosch_calidad.pipeline servir` copia el esquema estrella de DuckDB a
PostgreSQL, que es el servidor al que se conectan Power BI y otras personas. Ahí
la base de datos garantiza la integridad con llaves primarias, llaves foráneas y
CHECKs. La carga va en una sola transacción: las tablas entran con COPY, después
se crean las llaves y al final se concilia contra DuckDB. Si algo no cuadra, se
revierte todo.

Carga del dataset real completo, con el detalle de pieza por estación, en un
PostgreSQL 18 temporal. Las dos cargas se hicieron en la misma laptop y ambas en
batería:

| Fase | Memoria por defecto | Memoria de sesión de 512 MB |
|---|---|---|
| COPY de 15,576,048 filas en 7 tablas | 71.6 s | 72.5 s |
| Crear llaves primarias, foráneas e índices | 2,290 s | **44.3 s** |
| Total | unos 39 min | **125.3 s** |

| Verificación | Resultado |
|---|---|
| Conciliación | Las 7 tablas cuadran con DuckDB en filas y fallas |
| KPI global en PostgreSQL | 1,183,747 piezas, 6,879 fallas, 5,811 PPM: idéntico a DuckDB |
| Consulta de la carta p′ de Laney | 0.22 s, las mismas 7 semanas fuera de control |
| Tamaño en disco | 1,621 MB |

**Lo que se aprendió.** El orden importa y la memoria importa más:

- **Llaves desde el inicio.** Con las llaves declaradas antes del COPY, la carga
  no terminó en más de 20 minutos: PostgreSQL verifica la llave foránea fila por
  fila.
- **Llaves después, con memoria por defecto.** Crear las llaves al final tardó
  2,290 s, porque PostgreSQL ordenaba y cruzaba millones de filas en disco con
  sus 64 MB y 4 MB por defecto.
- **Llaves después, con 512 MB.** La misma creación tardó 44.3 s, 52 veces menos.
  Casi todo ese tiempo, 39.6 s, es la llave del detalle de 14.4 millones de filas.

El tiempo de cada sentencia queda en la bitácora `calidad.carga`. Sin el detalle,
que Power BI no necesita, se cargan 1,193,890 filas en lugar de 15.6 millones.

Las pruebas levantan un PostgreSQL temporal con los binarios instalados, o los
que traen los runners de GitHub Actions. Comprueban cuatro cosas: que la carga
concilia, que la base rechaza llaves huérfanas y valores inválidos, que recargar
es idempotente y que una llave huérfana hace fallar la carga completa.

## Resultados

Primera ejecución completa sobre el dataset real. Todas las cifras vienen de
los archivos de `resultados/`; ninguna es estimada a mano.

### Rendimiento del pipeline

Ejecución completa con la configuración final, con el equipo conectado y sin
pausas: en todos los pasos el tiempo de CPU es igual o mayor al de reloj.
Equipo: laptop con Windows 11, 14 hilos y 15.5 GB de RAM. Fecha: 2026-12-01.
Fuente: `resultados/metricas_ejecucion.csv`.

| Paso | Reloj (s) | CPU (s) | Pico de RAM (MB) | Filas de salida |
|---|---|---|---|---|
| Ingesta train_numeric (970 columnas) | 55.2 | 60.4 | 597 | 1,183,747 |
| Ingesta train_date (1,157 columnas) | 75.8 | 80.6 | 582 | 1,183,747 |
| Ingesta train_categorical (2,141 columnas) | 98.2 | 101.9 | 776 | 1,183,747 |
| Transformación numérica | 16.0 | 24.4 | 1,342 | 14,382,139 |
| Transformación de fechas | 27.5 | 38.2 | 2,198 | 14,382,158 |
| Transformación categórica | 17.8 | 41.6 | 1,812 | 1,495,962 |
| Modelo: staging en DuckDB | 3.8 | 12.0 | 3,545 | 14,382,158 |
| Modelo: esquema estrella y KPIs | 9.0 | 25.5 | 2,347 | 14,382,158 |
| Exportar gold | 0.3 | 0.7 | 1,690 | 6 tablas |
| Validación (35 reglas) | 46.6 | 84.1 | 1,153 | 35 reglas |
| **Total** | **350.2 (5.8 min)** | | **3,545** | |

Volumen en cada capa:

| Capa | Tamaño |
|---|---|
| raw (3 zip) | 347 MB |
| bronze (Parquet ancho) | 1,162 MB |
| silver (pieza x estación) | 119 MB |
| gold (para Power BI) | 16 MB |

Lo que muestran estas cifras:

- **La ingesta es el 65 % del tiempo** y usa un solo núcleo: su CPU apenas
  supera al reloj. El cuello de botella es descomprimir el zip.
- **El formato largo reduce 10 veces el volumen.** De bronze a silver se pasa de
  más de 4,200 columnas casi vacías a una fila por pieza y estación.
- **Las fechas pesan más en Parquet que en zip** (868 MB contra 59 MB). En el CSV
  la misma marca de tiempo se repite a lo largo de cada fila y el zip la comprime
  bien. Parquet comprime por columna, donde esa repetición no queda junta.
- **El pico de RAM ahora está en DuckDB, no en la ingesta.** El staging llega a
  3.5 GB porque DuckDB tiene un tope de 3 GB y lo usa. Bajar ese tope es la
  siguiente optimización a medir.

### Optimización de RAM: experimento 2×2

La primera ejecución tuvo un pico de 3.7 GB en la ingesta. Se probaron dos
factores sobre los tres archivos, con el equipo conectado y cada configuración en
un proceso nuevo:

- **Lectura:** con hilos y bloques de 32 MB, o sin hilos y bloques de 8 MB.
- **Grupos de Parquet:** un grupo por bloque leído, o grupos de 25,000 filas.

Fuentes: `resultados/benchmark_ingesta.csv` y
`resultados/benchmark_repeticiones_train_date.csv`. Script:
`scripts/benchmark_ingesta.py`.

Tiempo de ingesta en segundos y pico de RAM en MB:

| Archivo | Hilos, 32 MB, grupo por bloque | Hilos, 32 MB, grupos de 25k | Sin hilos, 8 MB, grupo por bloque | **Sin hilos, 8 MB, grupos de 25k** |
|---|---|---|---|---|
| train_numeric | 71.6 s / 2,736 MB | 62.0 s / 2,733 MB | 64.7 s / 625 MB | **57.1 s / 606 MB** |
| train_date | 85.6 s / 2,507 MB | 87.1 s / 2,513 MB | 92.6 s / 879 MB | **76.4 s / 592 MB** (mediana de 3) |
| train_categorical | 99.5 s / 3,751 MB | 91.2 s / 3,768 MB | 118.6 s / 1,356 MB | **98.8 s / 783 MB** |

Tiempo de releer el Parquet resultante, que es lo que pagan la transformación y
la validación:

| Archivo | Hilos, 32 MB, grupo por bloque | Hilos, 32 MB, grupos de 25k | Sin hilos, 8 MB, grupo por bloque | Sin hilos, 8 MB, grupos de 25k |
|---|---|---|---|---|
| train_numeric | 0.9 s | 0.9 s | 1.4 s | 0.9 s |
| train_date | 1.6 s | 1.5 s | 3.4 s | 1.5 s |
| train_categorical | 2.6 s | 2.5 s | 5.4 s | 4.2 s |

Conclusiones:

- **Leer sin hilos y en bloques de 8 MB reduce el pico de la ingesta entre 4.2 y
  4.8 veces**, sin perder velocidad. Los hilos no aceleran porque descomprimir el
  zip ocurre en un solo hilo.
- **Con bloques chicos hay que agrupar antes de escribir.** Un grupo de Parquet
  por bloque de 8 MB dejó el archivo categórico con 320 grupos, 685,120
  fragmentos de columna y 56 MB de metadatos. Eso volvió más lentas la escritura
  y la relectura, y aumentó la RAM.
- **La configuración elegida, sin hilos, 8 MB y grupos de 25k, tiene la menor
  RAM en los tres archivos.** Es la más rápida en train_numeric y train_date. En
  train_categorical queda 8 % detrás de la variante con hilos, que usa 4.8 veces
  más RAM. Para una laptop con poca memoria, ese intercambio conviene.

### Lecciones de medición

- **La batería distorsiona los tiempos.** Parte de las primeras mediciones se
  hizo con batería, y en batería Windows reduce la frecuencia del CPU. En una
  ejecución con batería confirmada, la ingesta de train_numeric tardó 501 s;
  conectada tardó 55 s. Esa ejecución no registraba tiempo de CPU, así que no se
  puede separar cuánto fue frecuencia reducida y cuánto pausas. Por eso cada
  medición registra ahora el estado de energía y la carga del sistema, y el
  benchmark no corre sin cargador. Los tiempos de las primeras ejecuciones no se
  usan para comparar.
- **El tiempo de CPU detecta pausas externas.** Una medición de train_date tardó
  700 s de reloj pero solo 85.5 s de CPU, lo mismo que las demás. El proceso
  estuvo detenido unos 10 minutos por algo ajeno, como una suspensión, el disco o
  el antivirus. Repetida tres veces, la misma configuración tardó entre 75 y
  83 s. El registro guarda la proporción entre CPU y reloj, y el pipeline avisa
  si un paso estuvo en pausa.

### Validación de datos

La validación revisa 35 reglas sobre los datos crudos y el modelo. Si una regla
de severidad "error" falla, el pipeline termina con código 2 y no publica nada:
es una compuerta de calidad. Fuente: `resultados/registro_calidad_datos.csv`.

| Categoría | Ejemplos de reglas |
|---|---|
| Esquema | Todas las columnas siguen la convención L#_S#_F#; existen Id y Response |
| Unicidad | Sin Id duplicados ni nulos en ningún archivo |
| Consistencia | Los 3 archivos tienen las mismas piezas; cada estación con datos tiene fecha |
| Validez | Response solo vale 0 o 1; marcas de tiempo finitas y no negativas |
| Completitud | Piezas vacías, piezas sin fecha, columnas sin valores, estaciones con poco volumen |
| Conciliación | El modelo tiene las mismas piezas y fallas que la fuente; sin llaves huérfanas |

Resultado con el dataset real: 0 errores. Hallazgos de advertencia:

| Hallazgo | Afectados |
|---|---|
| Piezas con resultado pero sin ningún dato ni fecha | 582 de 1,183,747 |
| Columnas categóricas sin ningún valor | 163 de 2,140 |
| Estaciones con menos de 1,000 piezas | 2 de 52: L3_S46 con 1 y L3_S42 con 15 |
| Pieza-estación con fecha pero sin medición numérica | 19, todas en L3_S42 |
| Piezas con datos cuya ruta no pasa por la línea 3 | 7 |

Las pruebas corrompen datos a propósito para comprobar que la compuerta funciona:
un Id duplicado, un Response inválido y una columna mal nombrada deben detener
el pipeline.

### KPIs globales

Fuente: `resultados/kpi_global.csv`.

| KPI | Valor |
|---|---|
| Piezas | 1,183,747 |
| Piezas con falla en inspección final | 6,879 |
| % falla | 0.581 % |
| PPM | 5,811 |
| Piezas sin ninguna medición ni fecha | 582 (0.05 %) |
| Estaciones con datos | 52 en 4 líneas |
| Rutas distintas (secuencia de líneas) | 12, más "Sin ruta" |
| Estaciones visitadas por pieza (mediana) | 13 |

### Semanas estimadas

El ciclo semanal se estimó con la autocorrelación de la producción:

| Resultado | Valor |
|---|---|
| Duración estimada de una semana | 16.79 unidades |
| Fuerza del ciclo (autocorrelación) | 0.25, umbral mínimo 0.20 |
| Rango de tiempo del dataset | 0 a 1,718.5 unidades |
| Periodos resultantes | 103 |

La estimación coincide con la hipótesis de la comunidad de Kaggle de 16.8
unidades por semana. Se obtuvo de forma independiente. El ciclo es débil, apenas
por encima del umbral, así que las semanas se deben leer como aproximadas.

### Hallazgos de calidad

- **Pareto por ruta.** Dos rutas concentran el 84.2 % de las fallas: L0-L3 con
  el 59.1 % y L1-L2-L3 con el 25.1 %. Fuente: `resultados/pareto_ruta.csv`.
- **Estación con mayor exceso de fallas.** L3_S32 procesó 24,543 piezas con
  45,064 PPM, 7.8 veces la tasa global. Su intervalo de confianza de 95 % va de
  42,539 a 47,731 PPM, lejos de la tasa global.
- **Estaciones con señal estadística.** 5 de 52 estaciones tienen una tasa de
  falla significativamente mayor a la global: L3_S32, L1_S24, L2_S26, L2_S27 y
  L3_S38. Fuente: `resultados/estacion_exceso.csv`.
- **Tendencia: carta p contra carta p′ de Laney.** La carta p clásica marca 21
  semanas arriba del límite superior y 30 debajo del inferior. La variación real
  entre semanas es 2.81 veces la que supone el modelo binomial (sigma_z de
  Laney). Con la carta p′ de Laney, que ensancha los límites en esa proporción,
  quedan 7 semanas arriba y ninguna debajo. Esas 7 son las que vale investigar.
  Fuentes: `resultados/tendencia_semanal.csv` y `resultados/tendencia_laney.csv`.
- **Lead time.** La mediana del tiempo entre la primera y la última estación es
  4.93 unidades en piezas con falla y 3.69 en piezas sin falla: 34 % más. Con la
  semana estimada, una unidad equivale a unas 10 horas. Fuente:
  `resultados/lead_time.csv`.
- **Tiempo hasta la siguiente estación.** L1_S25 y L1_S24 tienen las medianas
  más largas. En L1_S24, que también tiene señal de exceso de fallas, las piezas
  con falla esperan una mediana de 28.5 unidades contra 19.9 de las que pasan.
  Fuente: `resultados/tiempo_estacion.csv`.

Las métricas por estación y de tiempo son asociaciones: el dataset solo registra
la inspección final y no dónde se originó la falla.

### Página de resultados

![Página de resultados](docs/img/pagina_resultados.png)

`web/construir.py` genera una página HTML con estos resultados a partir de
`resultados/`: Pareto, estaciones con detalle semanal, carta p y p′ de Laney,
tiempos, rendimiento, benchmark y compuerta de calidad. Solo contiene
resultados agregados.

```powershell
python web/construir.py   # crea web/dist/calidad-linea.html
```

## Validación del pipeline

Las pruebas usan datos sintéticos con patrones plantados a propósito: un ciclo
semanal conocido y una estación con más fallas. El pipeline debe recuperar ambos
patrones. Las pruebas verifican:

- **Totales:** piezas y fallas idénticas a la fuente.
- **Grano:** sin duplicados en las tablas de hechos.
- **Llaves:** dimensiones sin llaves repetidas ni huérfanas.
- **Conciliación:** la tabla agregada coincide con la de detalle.
- **Pareto:** las fallas por ruta suman el total.
- **Patrones:** se recupera el ciclo semanal plantado y la estación plantada sale con señal.

CI corre las pruebas y el pipeline completo en Linux y Windows.

## Limitaciones

- **Semanas estimadas.** Las fechas están anonimizadas. Las "semanas" son
  periodos de igual duración estimados con la autocorrelación de la producción,
  no semanas de calendario.
- **Sin estación de origen.** El dataset solo indica si la pieza falló la
  inspección final. Las métricas por estación miden asociación, no causa.
- **Estaciones que siempre van juntas.** Dos estaciones que siempre aparecen
  juntas en el recorrido no se pueden distinguir entre sí.
- **Dataset estático.** La automatización semanal simula la llegada de datos
  procesando una semana por ejecución.

## Desarrollo

```powershell
pip install -e ".[dev,postgres,excel]"
python -m ruff check src tests scripts web   # lint
python -m pytest -q                           # pruebas (las de PostgreSQL se omiten si no hay binarios)
python web/construir.py                       # página de resultados en web/dist/
```

El CI corre lint, pruebas y el pipeline con datos sintéticos en Linux y Windows,
con Python 3.11 y 3.12. Cada push a `main` que cambie `resultados/` o `web/`
vuelve a publicar la página en GitHub Pages.

## Licencia

El código está bajo licencia [MIT](LICENSE). Los datos no forman parte del
repositorio y se rigen por las reglas de la competencia de Kaggle.

## Datos y reglas de uso

Los datos son de [Bosch Production Line Performance](https://www.kaggle.com/competitions/bosch-production-line-performance)
y están sujetos a las reglas de esa competencia. Este repositorio no contiene
datos. Ver [docs/REGLAS_DATASET.md](docs/REGLAS_DATASET.md).

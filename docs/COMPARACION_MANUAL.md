# Fase 7: reporte manual contra reporte automático

El objetivo es responder con datos cuánto tiempo ahorra la automatización. El
lado automático ya está medido. El lado manual se tiene que medir con un
cronómetro: no se estima ni se inventa.

## Lado automático (medido)

Fuente: `resultados/ejecuciones_reporte.csv`, escrito por cada ejecución.

| Ejecución | Semana | Total | Datos | Excel | Tabla dinámica | PDF | Correo |
|---|---|---|---|---|---|---|---|
| Solo reporte | 42 | 5.7 s | 0.20 s | 0.09 s | 4.41 s | 0.89 s | 0.01 s |
| Solo reporte | 1 | 5.7 s | 0.31 s | 0.09 s | 4.37 s | 0.85 s | sin envío |
| Con actualización de datos y validación | 1 | 147.1 s | 0.22 s | 0.09 s | 4.28 s | 0.90 s | 0.01 s |

En la ejecución con actualización, 141.4 s fueron el modelo y la compuerta de
calidad. Las tres ejecuciones se hicieron con la laptop en batería, así que los
tiempos con cargador serán iguales o menores.

## Lado manual (por medir)

Una persona con Excel intermedio parte de una extracción semanal ya filtrada.
Es el caso más favorable para el proceso manual, porque los CSV originales,
de varios GB, no se pueden abrir en Excel.

Cronometrar cada paso por separado y anotarlo en `resultados/tiempos_manual.csv`:

| Paso | Qué hace la persona |
|---|---|
| 1. Consolidar | Abrir la extracción de la semana y unir piezas, fallas, estación y ruta |
| 2. KPIs | Calcular piezas, fallas, PPM, % falla y la variación contra la semana anterior |
| 3. Pareto | Agrupar fallas por ruta, ordenar y calcular el % acumulado |
| 4. Estaciones | Calcular fallas esperadas y exceso por estación |
| 5. Carta de control | Actualizar la serie de 12 semanas y los límites |
| 6. Tabla dinámica | Crear la tabla dinámica por línea, estación y ruta |
| 7. Gráficas y formato | Gráfica de tendencia, gráfica de Pareto y formato de entrega |
| 8. PDF y correo | Exportar a PDF, redactar el correo y adjuntar |

Reglas de la medición:

- **Tres semanas distintas.** Se reporta la mediana, no el mejor intento.
- **Los resultados deben cuadrar.** El PPM y el Pareto manuales se comparan contra
  el Excel automático de la misma semana. Una diferencia también es un hallazgo.
- **Se anota quién midió y la fecha.**

## Cómo se presenta el resultado

Ejemplo de redacción, una vez medido: "Hacer el reporte a mano tomó una mediana
de X minutos en tres semanas. El automático tarda 6 segundos y además valida 35
reglas de calidad de datos que a mano no se revisan".

Hasta medirlo, solo se puede afirmar lo que ya está medido: el reporte
automático tarda unos 6 segundos, y unos 2.5 minutos con actualización y
validación de datos.

# Cómo explicar el proyecto en 2 minutos

Guion para la entrevista de Practicante de Digitalización en Calidad. Son unas
300 palabras: a ritmo normal, dos minutos. Cada número es real y está en
`resultados/`.

## Guion

**El problema (20 s).** "En calidad, alguien junta cada semana datos de producción,
calcula PPM, arma un Pareto, actualiza una carta de control y manda un reporte. Lo
hice con datos reales de Bosch: el dataset público de líneas de producción que
Bosch liberó en Kaggle. Son 1.18 millones de piezas, 4 líneas, 52 estaciones y
más de 4,000 columnas, en archivos que no caben en la RAM de mi laptop."

**Lo que construí (40 s).** "Un pipeline en Python que lee los CSV por bloques
directamente del zip, los guarda en Parquet y arma un esquema estrella en DuckDB.
Antes de publicar nada pasa por una compuerta de calidad de 35 reglas: duplicados,
nulos, consistencia entre archivos y conciliación contra la fuente. Si una regla
grave falla, no se publica. Después, cada lunes, el Programador de tareas genera
un Excel con fórmulas y una tabla dinámica real, un PDF, y lo manda por correo. Si
algo falla, llega una alerta."

**Lo que encontró (30 s).** "La planta tiene 5,811 PPM. Dos rutas concentran el 84 %
de las fallas. La estación L3_S32 falla 7.8 veces más que el promedio, con intervalo
de confianza. Y la carta p clásica marcaba 21 semanas fuera de control; con la
carta p′ de Laney, que corrige la sobredispersión, quedan 7, que son las que vale
la pena investigar."

**Lo que aprendí (20 s).** "A medir antes de afirmar. Con un experimento 2×2 bajé la
RAM de la ingesta del archivo más grande de 2.7 GB a 600 MB, y descubrí que mis primeros tiempos estaban
distorsionados porque la laptop estaba con batería. Ahora cada medición registra
esas condiciones."

**Cierre (10 s).** "Es justo lo que pide el puesto: consolidar información,
automatizar reportes y cuidar la calidad de los datos. Me gustaría hacerlo con los
datos de su planta."

## Lo que NO debes decir

- **No digas que el dashboard de Power BI está terminado.** El modelo, Power Query y
  las medidas DAX están listos en `powerbi/`, pero la página la armas tú. Hasta
  entonces di: "tengo el modelo y las medidas DAX listos; las páginas las estoy
  armando".
- **No digas cuánto tiempo ahorra.** El lado manual no está medido. Di: "el
  automático tarda 6 segundos; estoy midiendo el manual con cronómetro".
- **No digas que una estación causa fallas.** Es asociación: el dataset solo
  registra la inspección final.
- **No digas fechas reales.** Las semanas son estimadas porque las fechas están
  anonimizadas.

## Preguntas probables

**¿Por qué DuckDB y no PostgreSQL?**
DuckDB es una base de datos analítica embebida: lee Parquet directo, trabaja por
columnas y, con un tope de memoria, escribe a disco lo que no cabe en lugar de
fallar. Para este volumen en una laptop es lo más simple. El SQL es casi estándar,
así que pasarlo a PostgreSQL o SQL Server para servir a Power BI es directo.

**¿Por qué dos tablas de hechos?**
Por el grano. `fact_pieza` tiene una fila por pieza y de ahí salen piezas y PPM sin
contar dos veces. `fact_pieza_estacion` tiene una fila por pieza y estación. Si
sumas piezas ahí, cuentas la misma pieza tantas veces como estaciones visitó.

**¿Cómo sabes que tus números están bien?**
Por tres caminos. Las pruebas usan datos sintéticos con patrones plantados y el
pipeline los recupera. La validación concilia el modelo contra la fuente. Y cada
KPI se calcula dos veces, en SQL y en Excel o DAX, y se comparan.

**¿Qué es la carta p′ de Laney?**
Con miles de piezas por semana, la carta p supone menos variación entre semanas
de la que hay. Laney mide esa variación real con el rango móvil de los z-scores,
sigma_z, y ensancha los límites en esa proporción. Aquí sigma_z es 2.81.

**¿Cómo convertiste las fechas anonimizadas en semanas?**
Una planta produce con ritmo semanal. Conté piezas por intervalo y calculé la
autocorrelación: el desfase con más parecido fue 16.79 unidades. La comunidad de
Kaggle había propuesto 16.8, y llegué a eso de forma independiente.

**¿Cómo creaste la tabla dinámica desde Python?**
openpyxl no puede crearlas. Uso Excel por COM con pywin32, en una instancia
invisible: creo la caché sobre una Tabla de Excel, agrego filas, columnas, valores
y un campo calculado de PPM. Si no hay Excel, el reporte sale sin esa hoja y queda
registrado.

**¿Cómo evitas que el reporte mande falsas alarmas?**
La alerta por estación compara cada estación contra su propia historia, pero
ajusta lo esperado por el movimiento de toda la planta esa semana. Sin ese ajuste,
una semana mala para todos disparaba hasta 27 alertas por la misma causa. Con él,
las alertas de las 99 semanas reportables bajan de 181 a 33, y si varias estaciones de una línea
alertan juntas se reportan como un solo evento de la línea.

**¿Qué pasa si los datos vienen mal?**
La compuerta de calidad detiene el pipeline con código 2 y manda una alerta. Las
pruebas lo comprueban duplicando un Id, poniendo un Response inválido y renombrando
una columna.

**¿Para qué PostgreSQL si ya tienes DuckDB?**
DuckDB procesa; PostgreSQL sirve a varias personas y a Power BI con usuarios,
permisos y actualización programada, y garantiza integridad con llaves y CHECKs.
Cargo con COPY y creo las llaves después. Al principio crear las llaves tardaba
38 minutos; darle a la sesión 512 MB de memoria lo bajó a 44 segundos.

**¿Qué harías con más tiempo?**
Terminar las tres páginas de Power BI conectadas a PostgreSQL, medir el reporte
manual con cronómetro y publicar el informe con actualización programada.

## Material para mostrar

- **Página de resultados**, generada con `web/construir.py`: gráficas
  interactivas, carta p y p′ de Laney y detalle por estación.
- **Un Excel y un PDF reales** de `data/reportes/semana_042/`.
- **CI en verde** en GitHub Actions, con Linux y Windows.

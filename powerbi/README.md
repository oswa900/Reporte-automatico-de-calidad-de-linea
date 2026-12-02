# Power BI: página 1 "Resumen ejecutivo" (MVP)

El reporte lo construyes tú en Power BI Desktop. Este archivo explica qué hacer y
por qué, para que puedas defender cada decisión.

## Formato de guardado

Guarda el reporte como **Proyecto de Power BI (.pbip)**: Archivo > Guardar como >
tipo "Proyecto de Power BI". Si la opción no aparece, actívala en Opciones >
Características en versión preliminar.

- **El .pbip va en Git.** Es texto: el modelo, las medidas DAX y Power Query quedan
  versionados y se ven los cambios en cada commit.
- **El .pbix NO va en Git.** Lleva datos importados del dataset, y las reglas de la
  competencia limitan redistribuirlos. Expórtalo para mostrarlo en la entrevista o
  compártelo de forma privada. El `.gitignore` ya lo excluye, junto con la caché
  de datos del .pbip.

## Paso 1. Cargar datos

1. Corre el pipeline para generar `data/gold/`.
2. Crea el parámetro `CarpetaGold` y las consultas de [power_query.pq](power_query.pq).
   Para el MVP solo necesitas `fact_pieza`, `dim_periodo` y `dim_ruta`.
3. Cierra y aplica.

## Paso 2. Relaciones

En la vista de modelo:

| Desde (muchos) | Hacia (uno) | Dirección de filtro |
|---|---|---|
| fact_pieza[periodo_key] | dim_periodo[periodo_key] | Única |
| fact_pieza[ruta_key] | dim_ruta[ruta_key] | Única |

Estas relaciones forman un esquema estrella: los filtros van de las dimensiones
hacia los hechos y nunca al revés. Así el resultado de cada medida es predecible.

Además, oculta las columnas `*_key` de la tabla de hechos. Quien usa el reporte
debe filtrar por las dimensiones, no por las llaves.

## Paso 3. Medidas

1. Crea una tabla vacía con Inicio > Especificar datos y nómbrala `_Medidas`.
2. Copia las medidas de las carpetas 1, 2 y 3 de [medidas.dax](medidas.dax).
3. Asígnales formato: % Falla en porcentaje, PPM en entero con separador de miles.

## Paso 4. Visuales de la página "Resumen ejecutivo"

| Zona | Visual | Campos |
|---|---|---|
| Arriba | 5 tarjetas | Piezas, Fallas, % Falla, PPM, Δ PPM vs semana anterior |
| Centro izquierda | Gráfico de líneas | Eje: dim_periodo[periodo]. Valores: PPM, PPM promedio, LCS PPM |
| Centro derecha | Columnas y líneas (Pareto) | Eje: dim_ruta[ruta], ordenado por Fallas descendente. Columnas: Fallas. Línea: % Acumulado ruta |
| Lateral | Segmentaciones | dim_periodo[periodo] como lista o rango. dim_ruta[ruta] |
| Pie de página | Cuadro de texto | "Semanas estimadas a partir de fechas anonimizadas. Ver README." |

En el gráfico de tendencia, excluye "Sin fecha" con un filtro de página donde
dim_periodo[periodo_key] sea mayor que 0.

## Paso 5. Conciliar antes de dar por buena la página

Compara las tarjetas, sin filtros, contra `resultados/kpi_global.csv`:

| Tarjeta | Columna del CSV |
|---|---|
| Piezas | piezas |
| Fallas | fallas |
| % Falla | pct_falla |
| PPM | ppm |

Deben coincidir exactamente. Si no coinciden, hay un error en el DAX o en el SQL.
Toma una captura de la comparación para el README: es evidencia de que el
reporte está validado.

## Paso 6. Capturas para el README

Guarda las capturas en `docs/img/` con estos nombres:

- `pbi_resumen.png`: la página completa sin filtros.
- `pbi_modelo.png`: la vista de modelo con las relaciones.

## Páginas 2 y 3

### Página 2: "Estaciones"

1. Carga también `dim_estacion`, `dim_linea` y `agg_estacion_periodo_ruta` con
   [power_query.pq](power_query.pq).
2. Agrega estas relaciones:
   - `agg_estacion_periodo_ruta[estacion_key]` → `dim_estacion[estacion_key]`
   - `agg_estacion_periodo_ruta[periodo_key]` → `dim_periodo[periodo_key]`
   - `agg_estacion_periodo_ruta[ruta_key]` → `dim_ruta[ruta_key]`
   - `dim_estacion[linea_key]` → `dim_linea[linea_key]`
3. Crea una jerarquía **Línea > Estación** con `dim_linea[linea]` y
   `dim_estacion[estacion]`. Es el drill-down de la página.
4. Agrega los visuales:
   - **Barras horizontales** con la jerarquía en el eje y [Exceso de fallas] como
     valor, con el drill-down activado.
   - **Gráfico de dispersión** con [Piezas en estación] en X, [Lift estación] en Y
     y la estación como detalle. Las estaciones con mucho volumen y lift alto son
     la prioridad.
   - **Tabla** con Estación, [PPM estación], [Fallas esperadas], [Exceso de fallas]
     y [Tiempo medio a siguiente estación].
5. **Concilia** contra `resultados/estacion_exceso.csv`. Sin filtros, L3_S32 debe
   dar 45,064 PPM y 7.75 veces.

### Página 3: "Tendencias"

1. Agrega un gráfico de líneas con `dim_periodo[periodo]` en el eje y [PPM],
   [PPM promedio], [LCS Laney PPM] y [LCI Laney PPM] como valores.
2. Agrega un filtro de página con `dim_periodo[periodo_key]` mayor que 0.
3. Agrega una tarjeta con [Laney sigma_z] y otra con la suma de
   [Semana fuera de control Laney] por semana.
4. **Concilia** contra `resultados/tendencia_laney.csv`: sigma_z de 2.81 y 7
   semanas fuera de control.

## Conectar a PostgreSQL en lugar de Parquet

Si el esquema se sirve en PostgreSQL (`python -m bosch_calidad.pipeline servir`):

1. Ve a Inicio > Obtener datos > Base de datos PostgreSQL.
2. Escribe el servidor y la base. Las tablas están en el esquema `calidad`.
3. Elige el modo de conexión:
   - **Importar** para las dimensiones y `fact_pieza`.
   - **Importar o DirectQuery** para `agg_estacion_periodo_ruta`.
4. Las vistas `calidad.v_*` traen los KPIs ya calculados, útiles para conciliar.

En Power Query, la consulta equivalente a una tabla es:

```
let
    Origen = PostgreSQL.Database("localhost:5432", "calidad"),
    fact_pieza = Origen{[Schema = "calidad", Item = "fact_pieza"]}[Data]
in
    fact_pieza
```

Con PostgreSQL, el informe publicado en Power BI Service se puede actualizar de
forma programada a través de un gateway. Con archivos Parquet locales eso no es
posible.

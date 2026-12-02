-- Dimensiones del esquema estrella.

CREATE OR REPLACE TABLE dim_linea AS
SELECT DISTINCT
    linea::INTEGER        AS linea_key,
    'L' || linea          AS linea
FROM stg_pieza_estacion
ORDER BY linea_key;

-- En el dataset cada número de estación pertenece a una sola línea (Python lo
-- valida antes de crear esta tabla), por eso el número sirve como llave.
CREATE OR REPLACE TABLE dim_estacion AS
SELECT DISTINCT
    estacion::INTEGER                                        AS estacion_key,
    'S' || lpad(estacion::VARCHAR, 2, '0')                   AS estacion,
    'L' || linea || '_S' || lpad(estacion::VARCHAR, 2, '0')  AS estacion_completa,
    linea::INTEGER                                           AS linea_key
FROM stg_pieza_estacion
ORDER BY estacion_key;

-- Ruta = secuencia de líneas por las que pasó la pieza, en orden de llegada.
-- Ej.: 'L0-L3'. Se ordena por la primera marca de tiempo en cada línea y, si no
-- hay fecha, por número de línea (se documenta como limitación).
CREATE OR REPLACE TABLE stg_pieza_ruta AS
WITH por_linea AS (
    SELECT id_pieza, linea, MIN(t_entrada) AS t_linea
    FROM stg_pieza_estacion
    GROUP BY id_pieza, linea
)
SELECT
    id_pieza,
    string_agg('L' || linea, '-' ORDER BY t_linea NULLS LAST, linea) AS ruta
FROM por_linea
GROUP BY id_pieza;

-- Llave de ruta asignada por volumen (1 = la ruta más común): estable entre
-- corridas con los mismos datos y fácil de leer en el Pareto.
-- ruta_key = 0 se reserva para piezas sin ninguna estación registrada.
CREATE OR REPLACE TABLE dim_ruta AS
SELECT
    ROW_NUMBER() OVER (ORDER BY COUNT(*) DESC, ruta)::INTEGER AS ruta_key,
    ruta,
    (length(ruta) - length(replace(ruta, '-', '')) + 1)::INTEGER AS n_lineas
FROM stg_pieza_ruta
GROUP BY ruta
UNION ALL
SELECT 0, 'Sin ruta', 0;

-- Periodos de igual duración ({ups} unidades) desde el inicio del dataset ({t0}).
-- periodo_key = 0 agrupa piezas sin ninguna marca de tiempo.
CREATE OR REPLACE TABLE dim_periodo AS
SELECT
    k::INTEGER                                  AS periodo_key,
    'Sem ' || lpad(k::VARCHAR, 3, '0')          AS periodo,
    {t0} + (k - 1) * {ups}                      AS t_desde,
    {t0} + k * {ups}                            AS t_hasta
FROM range(1, (SELECT CAST(floor((MAX(t_inicio) - {t0}) / {ups}) AS INTEGER) + 2
               FROM stg_pieza_tiempos)) AS r(k)
UNION ALL
SELECT 0, 'Sin fecha', NULL, NULL;

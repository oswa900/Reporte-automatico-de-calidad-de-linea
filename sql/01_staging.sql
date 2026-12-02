-- Une las tres fuentes (num, cat, fecha) en UNA fila por pieza y estación.
-- La lista de fuentes (UNION ALL) la arma Python con los archivos que existan en silver/.
-- Nota: los marcadores entre llaves se reemplazan en Python; no usarlos en comentarios.
CREATE OR REPLACE TABLE stg_pieza_estacion AS
WITH u AS (
    {union_fuentes}
)
SELECT
    id_pieza,
    linea,
    estacion,
    COALESCE(SUM(n_valores) FILTER (WHERE fuente = 'num'), 0)::INTEGER   AS n_num,
    COALESCE(SUM(n_valores) FILTER (WHERE fuente = 'cat'), 0)::INTEGER   AS n_cat,
    COALESCE(SUM(n_valores) FILTER (WHERE fuente = 'fecha'), 0)::INTEGER AS n_fecha,
    MIN(t_min) FILTER (WHERE fuente = 'fecha') AS t_entrada,
    MAX(t_max) FILTER (WHERE fuente = 'fecha') AS t_salida
FROM u
GROUP BY id_pieza, linea, estacion;

-- Resultado de la inspección final: viene solo en train_numeric (columna Response).
CREATE OR REPLACE TABLE stg_respuesta AS
SELECT Id AS id_pieza, Response::TINYINT AS falla
FROM read_parquet('{bronze}/train_numeric.parquet');

-- Inicio y fin de cada pieza: se usa para estimar el periodo y asignar semanas.
CREATE OR REPLACE TABLE stg_pieza_tiempos AS
SELECT
    id_pieza,
    MIN(t_entrada)   AS t_inicio,
    MAX(t_salida)    AS t_fin,
    COUNT(*)         AS n_estaciones,
    SUM(n_num)       AS n_mediciones
FROM stg_pieza_estacion
GROUP BY id_pieza;

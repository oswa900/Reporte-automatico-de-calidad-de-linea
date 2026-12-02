-- Tablas de hechos.

-- Grano: UNA fila por pieza. Es la fuente de "piezas procesadas" y "% falla":
-- cada pieza cuenta una sola vez aunque pase por 20 estaciones.
CREATE OR REPLACE TABLE fact_pieza AS
SELECT
    r.id_pieza,
    r.falla,
    COALESCE(dr.ruta_key, 0)                                      AS ruta_key,
    CASE WHEN t.t_inicio IS NULL THEN 0
         ELSE CAST(floor((t.t_inicio - {t0}) / {ups}) AS INTEGER) + 1
    END                                                           AS periodo_key,
    t.t_inicio,
    t.t_fin,
    t.t_fin - t.t_inicio                                          AS lead_time,
    COALESCE(t.n_estaciones, 0)                                   AS n_estaciones,
    COALESCE(t.n_mediciones, 0)                                   AS n_mediciones
FROM stg_respuesta r
LEFT JOIN stg_pieza_tiempos t  USING (id_pieza)
LEFT JOIN stg_pieza_ruta    pr USING (id_pieza)
LEFT JOIN dim_ruta          dr ON dr.ruta = pr.ruta;

-- Grano: UNA fila por pieza y estación. t_a_siguiente = tiempo desde que la
-- pieza entra a esta estación hasta que entra a la siguiente de su recorrido.
-- Ojo: sumar filas aquí cuenta una misma pieza varias veces.
CREATE OR REPLACE TABLE fact_pieza_estacion AS
SELECT
    s.id_pieza,
    s.estacion::INTEGER  AS estacion_key,
    p.periodo_key,
    p.ruta_key,
    p.falla,
    s.t_entrada,
    s.t_salida,
    LEAD(s.t_entrada) OVER (PARTITION BY s.id_pieza
                            ORDER BY s.t_entrada NULLS LAST, s.estacion)
        - s.t_entrada    AS t_a_siguiente,
    s.n_num,
    s.n_cat,
    s.n_fecha
FROM stg_pieza_estacion s
JOIN fact_pieza p USING (id_pieza);

-- Agregado para Power BI (grano estación x periodo x ruta). n_piezas y n_fallas
-- se pueden sumar DENTRO de una estación, pero NO entre estaciones para obtener
-- piezas totales (para eso está fact_pieza).
CREATE OR REPLACE TABLE agg_estacion_periodo_ruta AS
SELECT
    estacion_key,
    periodo_key,
    ruta_key,
    COUNT(*)                 AS n_piezas,
    SUM(falla)::INTEGER      AS n_fallas,
    SUM(t_a_siguiente)       AS suma_t_a_siguiente,
    COUNT(t_a_siguiente)     AS n_t_a_siguiente
FROM fact_pieza_estacion
GROUP BY ALL;

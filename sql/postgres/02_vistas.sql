-- Vistas de KPIs en PostgreSQL. Mismas fórmulas que sql/04_kpis.sql (DuckDB);
-- servir.py concilia los resultados de ambas bases después de cada carga.

CREATE OR REPLACE VIEW calidad.v_kpi_global AS
SELECT
    COUNT(*)                                        AS piezas,
    SUM(falla)::BIGINT                              AS fallas,
    100.0 * SUM(falla) / COUNT(*)                   AS pct_falla,
    1e6 * SUM(falla) / COUNT(*)                     AS ppm,
    COUNT(*) FILTER (WHERE periodo_key = 0)         AS piezas_sin_fecha
FROM calidad.fact_pieza;

CREATE OR REPLACE VIEW calidad.v_pareto_ruta AS
WITH b AS (
    SELECT r.ruta, COUNT(*) AS piezas, SUM(p.falla)::BIGINT AS fallas
    FROM calidad.fact_pieza p JOIN calidad.dim_ruta r USING (ruta_key)
    GROUP BY r.ruta
)
SELECT ruta, piezas, fallas,
       1e6 * fallas / piezas AS ppm,
       100.0 * fallas / NULLIF(SUM(fallas) OVER (), 0) AS pct_fallas,
       100.0 * SUM(fallas) OVER (ORDER BY fallas DESC, ruta ROWS UNBOUNDED PRECEDING)
             / NULLIF(SUM(fallas) OVER (), 0) AS pct_acumulado
FROM b
ORDER BY fallas DESC, ruta;

CREATE OR REPLACE VIEW calidad.v_tendencia_laney AS
WITH s AS (
    SELECT periodo_key, COUNT(*) AS piezas, SUM(falla)::BIGINT AS fallas
    FROM calidad.fact_pieza WHERE periodo_key > 0 GROUP BY periodo_key
), pb AS (SELECT SUM(fallas)::float8 / SUM(piezas) AS p FROM s),
z AS (
    SELECT s.*, pb.p,
           sqrt(pb.p * (1 - pb.p) / s.piezas) AS sigma_i,
           (s.fallas::float8 / s.piezas - pb.p) / sqrt(pb.p * (1 - pb.p) / s.piezas) AS z
    FROM s CROSS JOIN pb
), mr AS (
    SELECT *, abs(z - lag(z) OVER (ORDER BY periodo_key)) AS rango_movil FROM z
), sz AS (SELECT avg(rango_movil) / 1.128 AS sigma_z FROM mr)
SELECT d.periodo, mr.periodo_key, mr.piezas, mr.fallas,
       1e6 * mr.fallas / mr.piezas                              AS ppm,
       1e6 * mr.p                                               AS ppm_promedio,
       sz.sigma_z,
       1e6 * (mr.p + 3 * mr.sigma_i * sz.sigma_z)               AS ppm_lcs,
       1e6 * greatest(0, mr.p - 3 * mr.sigma_i * sz.sigma_z)    AS ppm_lci,
       (mr.fallas::float8 / mr.piezas) > mr.p + 3 * mr.sigma_i * sz.sigma_z AS fuera_de_control
FROM mr CROSS JOIN sz JOIN calidad.dim_periodo d USING (periodo_key)
ORDER BY mr.periodo_key;

-- Exceso por estación desde el agregado (no necesita el detalle de 14M filas).
CREATE OR REPLACE VIEW calidad.v_estacion_exceso AS
WITH g AS (SELECT SUM(falla)::float8 / COUNT(*) AS tasa FROM calidad.fact_pieza),
e AS (
    SELECT estacion_key, SUM(n_piezas)::BIGINT AS piezas, SUM(n_fallas)::BIGINT AS fallas
    FROM calidad.agg_estacion_periodo_ruta GROUP BY estacion_key
)
SELECT d.estacion_completa, e.piezas, e.fallas,
       e.piezas * g.tasa                     AS fallas_esperadas,
       e.fallas - e.piezas * g.tasa          AS exceso,
       1e6 * e.fallas / e.piezas             AS ppm,
       (e.fallas::float8 / e.piezas) / NULLIF(g.tasa, 0) AS lift
FROM e CROSS JOIN g JOIN calidad.dim_estacion d USING (estacion_key)
ORDER BY exceso DESC;

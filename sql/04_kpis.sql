-- Vistas de KPIs. Sirven para el reporte de Excel/PDF y para CONCILIAR contra
-- las medidas DAX de Power BI: el mismo número calculado por dos caminos.

CREATE OR REPLACE VIEW v_kpi_global AS
SELECT
    COUNT(*)                                         AS piezas,
    SUM(falla)::BIGINT                               AS fallas,
    100.0 * SUM(falla) / COUNT(*)                    AS pct_falla,
    1e6 * SUM(falla) / COUNT(*)                      AS ppm,
    COUNT(*) FILTER (WHERE periodo_key = 0)          AS piezas_sin_fecha,
    COUNT(*) FILTER (WHERE ruta_key = 0)             AS piezas_sin_ruta
FROM fact_pieza;

-- Pareto por ruta: cada pieza tiene exactamente una ruta, así que las fallas
-- por ruta suman el total y el % acumulado es válido.
-- Clase A = rutas que, en orden descendente, se necesitan para llegar al 80 %.
CREATE OR REPLACE VIEW v_pareto_ruta AS
WITH b AS (
    SELECT dr.ruta, COUNT(*) AS piezas, SUM(p.falla)::BIGINT AS fallas
    FROM fact_pieza p JOIN dim_ruta dr USING (ruta_key)
    GROUP BY dr.ruta
), c AS (
    SELECT *,
        1e6 * fallas / piezas AS ppm,
        100.0 * fallas / NULLIF(SUM(fallas) OVER (), 0) AS pct_fallas,
        100.0 * SUM(fallas) OVER (ORDER BY fallas DESC, ruta ROWS UNBOUNDED PRECEDING)
              / NULLIF(SUM(fallas) OVER (), 0) AS pct_acumulado
    FROM b
)
SELECT *,
    CASE WHEN pct_acumulado - pct_fallas < 80 THEN 'A' ELSE 'B/C' END AS clase
FROM c
ORDER BY fallas DESC, ruta;

-- Estaciones: la falla se detecta en la inspección FINAL, no en la estación.
-- Contar "fallas por estación" premia a las estaciones con más volumen. Por eso
-- se compara la tasa de cada estación contra la global:
--   esperadas = piezas_S x tasa_global
--   exceso    = fallas_S - esperadas
--   lift      = tasa_S / tasa_global
--   Wilson 95 %: intervalo de confianza de tasa_S; hay "señal" si su límite
--   inferior queda arriba de la tasa global.
-- Es una ASOCIACIÓN, no prueba de que la estación cause la falla.
CREATE OR REPLACE VIEW v_estacion_exceso AS
WITH g AS (SELECT SUM(falla)::DOUBLE / COUNT(*) AS tasa FROM fact_pieza),
e AS (
    SELECT estacion_key, COUNT(*) AS piezas, SUM(falla)::BIGINT AS fallas
    FROM fact_pieza_estacion GROUP BY estacion_key
), w AS (
    SELECT e.*, g.tasa AS tasa_global, fallas::DOUBLE / piezas AS tasa, 1.96 AS z
    FROM e CROSS JOIN g
), ic AS (
    SELECT *,
        (tasa + z*z/(2*piezas)) / (1 + z*z/piezas) AS centro,
        z * sqrt(tasa*(1-tasa)/piezas + z*z/(4.0*piezas*piezas)) / (1 + z*z/piezas) AS medio
    FROM w
)
SELECT
    d.estacion_completa,
    ic.estacion_key,
    ic.piezas,
    ic.fallas,
    ic.piezas * ic.tasa_global                  AS fallas_esperadas,
    ic.fallas - ic.piezas * ic.tasa_global      AS exceso,
    1e6 * ic.tasa                               AS ppm,
    ic.tasa / NULLIF(ic.tasa_global, 0)         AS lift,
    1e6 * (ic.centro - ic.medio)                AS ppm_ic_inf,
    1e6 * (ic.centro + ic.medio)                AS ppm_ic_sup,
    (ic.centro - ic.medio) > ic.tasa_global     AS senal
FROM ic JOIN dim_estacion d USING (estacion_key)
ORDER BY exceso DESC;

-- Tendencia semanal con límites de una carta p (control estadístico):
--   p_barra = fallas totales / piezas totales
--   LCS/LCI = p_barra +/- 3 * sqrt(p_barra (1 - p_barra) / n_semana)
CREATE OR REPLACE VIEW v_tendencia_semanal AS
WITH s AS (
    SELECT periodo_key, COUNT(*) AS piezas, SUM(falla)::BIGINT AS fallas
    FROM fact_pieza WHERE periodo_key > 0 GROUP BY periodo_key
), pb AS (SELECT SUM(fallas)::DOUBLE / SUM(piezas) AS p FROM s),
x AS (
    SELECT s.*, pb.p, 3 * sqrt(pb.p * (1 - pb.p) / s.piezas) AS tres_sigma
    FROM s CROSS JOIN pb
)
SELECT
    d.periodo,
    x.periodo_key,
    x.piezas,
    x.fallas,
    1e6 * x.fallas / x.piezas                    AS ppm,
    1e6 * x.p                                    AS ppm_promedio,
    1e6 * (x.p + x.tres_sigma)                   AS ppm_lcs,
    1e6 * greatest(0, x.p - x.tres_sigma)        AS ppm_lci,
    (x.fallas::DOUBLE / x.piezas) > x.p + x.tres_sigma AS fuera_de_control,
    -- Debajo del límite inferior: la semana fue MEJOR de lo esperado (vale investigarla también).
    (x.fallas::DOUBLE / x.piezas) < x.p - x.tres_sigma AS debajo_lci
FROM x JOIN dim_periodo d USING (periodo_key)
ORDER BY x.periodo_key;

-- Carta p' de Laney. Con subgrupos grandes (miles de piezas por semana) la carta p
-- clásica tiene límites tan estrechos que casi cualquier variación entre semanas sale
-- "fuera de control" (sobredispersión). Laney mide cuánta variación real hay ENTRE
-- semanas y ensancha los límites en esa proporción:
--   z_i     = (p_i - p_barra) / sigma_i,   sigma_i = sqrt(p_barra (1 - p_barra) / n_i)
--   sigma_z = promedio(|z_i - z_(i-1)|) / 1.128          (rango móvil de los z)
--   LCS/LCI = p_barra +/- 3 * sigma_i * sigma_z
-- sigma_z = 1 equivale a la carta p clásica; sigma_z > 1 indica sobredispersión.
CREATE OR REPLACE VIEW v_tendencia_laney AS
WITH s AS (
    SELECT periodo_key, COUNT(*) AS piezas, SUM(falla)::BIGINT AS fallas
    FROM fact_pieza WHERE periodo_key > 0 GROUP BY periodo_key
), pb AS (SELECT SUM(fallas)::DOUBLE / SUM(piezas) AS p FROM s),
z AS (
    SELECT s.*, pb.p,
        sqrt(pb.p * (1 - pb.p) / s.piezas)                                   AS sigma_i,
        (s.fallas::DOUBLE / s.piezas - pb.p) / sqrt(pb.p * (1 - pb.p) / s.piezas) AS z
    FROM s CROSS JOIN pb
), mr AS (
    SELECT *, abs(z - LAG(z) OVER (ORDER BY periodo_key)) AS rango_movil FROM z
), sz AS (SELECT AVG(rango_movil) / 1.128 AS sigma_z FROM mr)
SELECT
    d.periodo,
    mr.periodo_key,
    mr.piezas,
    mr.fallas,
    1e6 * mr.fallas / mr.piezas                                       AS ppm,
    1e6 * mr.p                                                        AS ppm_promedio,
    sz.sigma_z,
    1e6 * (mr.p + 3 * mr.sigma_i * sz.sigma_z)                        AS ppm_lcs,
    1e6 * greatest(0, mr.p - 3 * mr.sigma_i * sz.sigma_z)             AS ppm_lci,
    (mr.fallas::DOUBLE / mr.piezas) > mr.p + 3 * mr.sigma_i * sz.sigma_z AS fuera_de_control,
    (mr.fallas::DOUBLE / mr.piezas) < mr.p - 3 * mr.sigma_i * sz.sigma_z AS debajo_lci
FROM mr CROSS JOIN sz JOIN dim_periodo d USING (periodo_key)
ORDER BY mr.periodo_key;

-- PPM semanal por estación (para el detalle de cada estación en el reporte).
CREATE OR REPLACE VIEW v_estacion_semana AS
SELECT
    d.estacion_completa,
    a.estacion_key,
    a.periodo_key,
    SUM(a.n_piezas)::BIGINT  AS piezas,
    SUM(a.n_fallas)::BIGINT  AS fallas
FROM agg_estacion_periodo_ruta a
JOIN dim_estacion d USING (estacion_key)
WHERE a.periodo_key > 0
GROUP BY ALL
ORDER BY a.estacion_key, a.periodo_key;

-- Lead time de la pieza (primera a última marca de tiempo), separado por resultado.
-- Pregunta de negocio: ¿las piezas que fallan pasan más tiempo en la línea?
CREATE OR REPLACE VIEW v_lead_time AS
SELECT
    falla,
    COUNT(*)                              AS piezas,
    quantile_cont(lead_time, 0.25)        AS p25,
    median(lead_time)                     AS mediana,
    quantile_cont(lead_time, 0.75)        AS p75,
    quantile_cont(lead_time, 0.90)        AS p90,
    AVG(lead_time)                        AS promedio
FROM fact_pieza
WHERE lead_time IS NOT NULL
GROUP BY falla
ORDER BY falla;

-- Tiempo desde que la pieza entra a una estación hasta que entra a la siguiente.
-- La mediana resiste a las piezas que se quedan días esperando (cola, retrabajo).
CREATE OR REPLACE VIEW v_tiempo_estacion AS
SELECT
    d.estacion_completa,
    f.estacion_key,
    COUNT(*)                                  AS piezas,
    median(f.t_a_siguiente)                   AS mediana,
    quantile_cont(f.t_a_siguiente, 0.90)      AS p90,
    median(f.t_a_siguiente) FILTER (WHERE f.falla = 1) AS mediana_falla,
    median(f.t_a_siguiente) FILTER (WHERE f.falla = 0) AS mediana_ok
FROM fact_pieza_estacion f
JOIN dim_estacion d USING (estacion_key)
WHERE f.t_a_siguiente IS NOT NULL
GROUP BY ALL
HAVING COUNT(*) >= 1000
ORDER BY mediana DESC;

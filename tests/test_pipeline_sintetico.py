"""Prueba de punta a punta con datos sintéticos que tienen patrones conocidos.

Si el pipeline está bien, debe recuperar lo que se plantó en sintetico.py:
totales exactos, el ciclo semanal y la estación con más fallas.
"""
import duckdb
import pytest

from bosch_calidad.modelo import construir
from bosch_calidad.pipeline import paso_ingesta, paso_transformar
from bosch_calidad.sintetico import generar


@pytest.fixture(scope="module")
def modelo(tmp_path_factory):
    from bosch_calidad.config import cargar_config
    raiz = tmp_path_factory.mktemp("e2e")
    cfg = cargar_config(raiz=raiz)
    cfg.crear_directorios()
    verdad = generar(cfg.raw, n_piezas=6000, semanas=8, ups=16.8)
    paso_ingesta(cfg, forzar=True)
    paso_transformar(cfg, forzar=True)
    _, est = construir(cfg)
    con = duckdb.connect(str(cfg.warehouse), read_only=True)
    yield con, verdad, est, cfg
    con.close()


def q(con, sql):
    return con.execute(sql).fetchall()


def test_totales_coinciden_con_la_fuente(modelo):
    con, verdad, _, _ = modelo
    piezas, fallas = q(con, "SELECT piezas, fallas FROM v_kpi_global")[0]
    assert piezas == verdad["n_piezas"]
    assert fallas == verdad["fallas"]


def test_grano_de_las_tablas_de_hechos(modelo):
    con, *_ = modelo
    assert q(con, "SELECT COUNT(*) - COUNT(DISTINCT id_pieza) FROM fact_pieza")[0][0] == 0
    assert q(con, """SELECT COUNT(*) FROM (SELECT id_pieza, estacion_key FROM fact_pieza_estacion
                     GROUP BY ALL HAVING COUNT(*) > 1)""")[0][0] == 0


def test_llaves_de_dimensiones_unicas_y_sin_huerfanos(modelo):
    con, *_ = modelo
    for dim, llave in [("dim_estacion", "estacion_key"), ("dim_ruta", "ruta_key"),
                       ("dim_periodo", "periodo_key"), ("dim_linea", "linea_key")]:
        assert q(con, f"SELECT COUNT(*) - COUNT(DISTINCT {llave}) FROM {dim}")[0][0] == 0
    assert q(con, """SELECT COUNT(*) FROM fact_pieza f
                     LEFT JOIN dim_periodo d USING (periodo_key) WHERE d.periodo_key IS NULL""")[0][0] == 0
    assert q(con, """SELECT COUNT(*) FROM fact_pieza f
                     LEFT JOIN dim_ruta d USING (ruta_key) WHERE d.ruta_key IS NULL""")[0][0] == 0


def test_agregado_concilia_con_hechos(modelo):
    con, *_ = modelo
    dif = q(con, """SELECT COUNT(*) FROM (
            SELECT estacion_key, COUNT(*) n, SUM(falla) f FROM fact_pieza_estacion GROUP BY 1) a
          JOIN (SELECT estacion_key, SUM(n_piezas) n, SUM(n_fallas) f
                FROM agg_estacion_periodo_ruta GROUP BY 1) b USING (estacion_key)
          WHERE a.n <> b.n OR a.f <> b.f""")[0][0]
    assert dif == 0


def test_pareto_suma_el_total_y_termina_en_100(modelo):
    con, verdad, *_ = modelo
    total, ultimo = q(con, "SELECT SUM(fallas), MAX(pct_acumulado) FROM v_pareto_ruta")[0]
    assert total == verdad["fallas"]
    assert abs(ultimo - 100) < 1e-9


def test_recupera_ciclo_semanal_plantado(modelo):
    _, _, est, _ = modelo
    assert est.metodo == "autocorrelacion"
    assert abs(est.unidades_por_semana - 16.8) < 0.2


def test_detecta_la_estacion_con_mas_fallas(modelo):
    con, *_ = modelo
    senal = dict(q(con, "SELECT estacion_completa, senal FROM v_estacion_exceso"))
    assert senal["L1_S11"] is True
    # Las estaciones por las que pasa todo el mundo no pueden destacar.
    assert senal["L3_S30"] is False


def test_rutas_en_orden_de_llegada(modelo):
    con, *_ = modelo
    rutas = {r for (r,) in q(con, "SELECT ruta FROM dim_ruta")}
    assert {"L0-L3", "L1-L3", "L2-L3", "L3"} <= rutas


def test_exporta_gold_para_power_bi(modelo):
    *_, cfg = modelo
    for t in ["dim_estacion", "dim_ruta", "dim_periodo", "fact_pieza", "agg_estacion_periodo_ruta"]:
        assert (cfg.gold / f"{t}.parquet").exists()


def test_laney_ensancha_los_limites_por_sigma_z(modelo):
    """LCS de Laney - p_barra = sigma_z x (LCS de la carta p - p_barra), semana por semana."""
    con, *_ = modelo
    filas = q(con, """
        SELECT l.sigma_z, l.ppm_lcs - l.ppm_promedio, p.ppm_lcs - p.ppm_promedio
        FROM v_tendencia_laney l JOIN v_tendencia_semanal p USING (periodo_key)""")
    assert filas
    for sigma_z, ancho_laney, ancho_p in filas:
        assert sigma_z > 0
        assert abs(ancho_laney - sigma_z * ancho_p) < 1e-6 * max(1.0, ancho_p)


def test_estacion_semana_concilia_con_totales_por_estacion(modelo):
    con, *_ = modelo
    dif = q(con, """
        SELECT COUNT(*) FROM (SELECT estacion_key, SUM(piezas) n, SUM(fallas) f FROM v_estacion_semana GROUP BY 1) a
        JOIN (SELECT estacion_key, COUNT(*) n, SUM(falla) f FROM fact_pieza_estacion
              WHERE periodo_key > 0 GROUP BY 1) b USING (estacion_key)
        WHERE a.n <> b.n OR a.f <> b.f""")[0][0]
    assert dif == 0


def test_lead_time_y_tiempo_por_estacion(modelo):
    con, verdad, *_ = modelo
    lt = q(con, "SELECT falla, piezas, p25, mediana, p75, p90 FROM v_lead_time ORDER BY falla")
    assert [r[0] for r in lt] == [0, 1]
    assert sum(r[1] for r in lt) == verdad["n_piezas"]
    for _, _, p25, med, p75, p90 in lt:
        assert 0 <= p25 <= med <= p75 <= p90
    # En el sintético cada estación está a 0.05 unidades de la siguiente.
    for _, med in q(con, "SELECT estacion_completa, mediana FROM v_tiempo_estacion"):
        assert abs(med - 0.05) < 1e-3

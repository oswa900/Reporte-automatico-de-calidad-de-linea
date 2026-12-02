"""Carga a PostgreSQL: integridad, conciliación e idempotencia, en un servidor temporal."""
import pytest

psycopg = pytest.importorskip("psycopg")

from bosch_calidad.config import cargar_config  # noqa: E402
from bosch_calidad.modelo import construir  # noqa: E402
from bosch_calidad.pipeline import paso_ingesta, paso_transformar  # noqa: E402
from bosch_calidad.servir import cargar_postgres  # noqa: E402
from bosch_calidad.sintetico import generar  # noqa: E402

from pg_temporal import PostgresTemporal, encontrar_bin  # noqa: E402

pytestmark = pytest.mark.skipif(encontrar_bin() is None, reason="sin binarios de PostgreSQL")


@pytest.fixture(scope="module")
def pg_uri():
    with PostgresTemporal() as uri:
        yield uri


@pytest.fixture(scope="module")
def cfg(tmp_path_factory):
    c = cargar_config(raiz=tmp_path_factory.mktemp("pg"))
    c.crear_directorios()
    generar(c.raw, n_piezas=3000, semanas=6)
    paso_ingesta(c, forzar=True)
    paso_transformar(c, forzar=True)
    construir(c)
    return c


def test_carga_concilia_con_duckdb(cfg, pg_uri):
    res, m = cargar_postgres(cfg, pg_uri, incluir_detalle=True)
    assert all(t["concilia"] for t in res.tablas.values())
    assert res.kpi_duckdb == res.kpi_postgres
    assert res.tablas["fact_pieza"]["filas"] == 3000
    with psycopg.connect(pg_uri) as c:
        assert c.execute("SELECT COUNT(*) FROM calidad.carga WHERE concilia").fetchone()[0] >= 1
        sigma = c.execute("SELECT DISTINCT round(sigma_z::numeric, 9) FROM calidad.v_tendencia_laney").fetchall()
        assert len(sigma) == 1 and sigma[0][0] > 0


def test_la_base_rechaza_llaves_huerfanas_y_valores_invalidos(cfg, pg_uri):
    cargar_postgres(cfg, pg_uri)
    with psycopg.connect(pg_uri) as c:
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            c.execute("INSERT INTO calidad.fact_pieza VALUES (999999999, 0, 9999, 1, 1, 2, 1, 1, 1)")
        c.rollback()
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute("INSERT INTO calidad.fact_pieza VALUES (999999998, 7, 1, 1, 1, 2, 1, 1, 1)")
        c.rollback()


def test_recargar_es_idempotente(cfg, pg_uri):
    r1, _ = cargar_postgres(cfg, pg_uri)
    r2, _ = cargar_postgres(cfg, pg_uri)
    assert {t: v["filas"] for t, v in r1.tablas.items()} == {t: v["filas"] for t, v in r2.tablas.items()}


def test_una_llave_huerfana_hace_fallar_toda_la_carga(cfg, pg_uri):
    """Las llaves se crean después del COPY, pero la integridad sigue garantizada."""
    import duckdb

    from bosch_calidad.servir import cargar_postgres as cargar
    con = duckdb.connect(str(cfg.warehouse))
    id_pieza, original = con.execute("SELECT id_pieza, ruta_key FROM fact_pieza ORDER BY id_pieza LIMIT 1").fetchone()
    con.execute("UPDATE fact_pieza SET ruta_key = 9999 WHERE id_pieza = ?", [id_pieza])
    con.close()
    try:
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            cargar(cfg, pg_uri)
    finally:
        con = duckdb.connect(str(cfg.warehouse))
        con.execute("UPDATE fact_pieza SET ruta_key = ? WHERE id_pieza = ?", [original, id_pieza])
        con.close()

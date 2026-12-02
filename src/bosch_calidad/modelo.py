"""Paso 3. Modelo: silver -> esquema estrella en DuckDB -> gold (Parquet para Power BI).

Por qué DuckDB como base de datos analítica:
- Es una base de datos SQL embebida (un solo archivo .duckdb, sin servidor).
- Lee Parquet directamente y trabaja por columnas: agregar 30 millones de filas
  en una laptop toma segundos.
- Con memory_limit, lo que no cabe en RAM se escribe en disco temporal en lugar
  de tirar el proceso. Eso es lo que permite procesar el dataset con poca RAM.
- El SQL es casi estándar: las mismas consultas se pasan a PostgreSQL o SQL Server
  con cambios menores (se documenta en docs/).

Por qué se exporta gold a Parquet: Power BI Desktop lo lee de forma nativa
(Parquet.Document), sin instalar drivers ODBC. Es el camino más corto y estable
para el MVP.
"""
from __future__ import annotations

from pathlib import Path

import duckdb

from .config import RAIZ_REPO, Config
from .medicion import Medicion, medir, tamano_mb
from .periodos import EstimacionPeriodo, estimar_unidades_por_semana

DIR_SQL = RAIZ_REPO / "sql"
FUENTES = {"num": "pieza_estacion_num", "cat": "pieza_estacion_cat", "fecha": "pieza_estacion_fecha"}
TABLAS_GOLD = ["dim_linea", "dim_estacion", "dim_ruta", "dim_periodo",
               "fact_pieza", "agg_estacion_periodo_ruta"]
VISTAS_KPI = ["v_kpi_global", "v_pareto_ruta", "v_estacion_exceso", "v_tendencia_semanal",
              "v_tendencia_laney", "v_estacion_semana", "v_lead_time", "v_tiempo_estacion"]


def _ruta_sql(p: Path) -> str:
    """Ruta como literal SQL (barras normales y comillas escapadas)."""
    return Path(p).resolve().as_posix().replace("'", "''")


def _ejecutar(con: duckdb.DuckDBPyConnection, archivo: str, **params) -> None:
    sql = (DIR_SQL / archivo).read_text(encoding="utf-8")
    for clave, valor in params.items():
        sql = sql.replace("{" + clave + "}", str(valor))
    con.execute(sql)


def conectar(cfg: Config) -> duckdb.DuckDBPyConnection:
    cfg.warehouse.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(cfg.warehouse))
    tmp = cfg.warehouse.parent / "tmp_duckdb"
    tmp.mkdir(exist_ok=True)
    con.execute(f"SET memory_limit = '{cfg.memory_limit}'")
    con.execute(f"SET threads = {int(cfg.threads)}")
    con.execute(f"SET temp_directory = '{_ruta_sql(tmp)}'")
    con.execute("SET preserve_insertion_order = false")  # menos RAM en agregaciones grandes
    return con


def construir(cfg: Config) -> tuple[list[Medicion], EstimacionPeriodo]:
    mediciones: list[Medicion] = []
    if not (cfg.bronze / "train_numeric.parquet").exists():
        raise FileNotFoundError("Falta bronze/train_numeric.parquet: trae la columna Response.")
    disponibles = {f: cfg.silver / f"{n}.parquet" for f, n in FUENTES.items()
                   if (cfg.silver / f"{n}.parquet").exists()}
    if "fecha" not in disponibles:
        raise FileNotFoundError("Falta silver de train_date: sin fechas no hay periodos ni tiempos.")
    union = "\n    UNION ALL BY NAME\n    ".join(
        f"SELECT *, '{f}' AS fuente FROM read_parquet('{_ruta_sql(p)}')" for f, p in disponibles.items())

    con = conectar(cfg)
    try:
        with medir("modelo_staging") as m:
            _ejecutar(con, "01_staging.sql", union_fuentes=union, bronze=_ruta_sql(cfg.bronze))
            m.filas = con.execute("SELECT COUNT(*) FROM stg_pieza_estacion").fetchone()[0]
            m.nota = f"fuentes: {', '.join(disponibles)}"
        mediciones.append(m)

        # Supuesto del modelo: cada número de estación pertenece a una sola línea.
        repetidas = con.execute("""
            SELECT estacion FROM stg_pieza_estacion
            GROUP BY estacion HAVING COUNT(DISTINCT linea) > 1""").fetchall()
        if repetidas:
            raise ValueError(f"Estaciones en más de una línea: {repetidas[:10]}; "
                             "cambiar la llave de dim_estacion a (línea, estación).")

        tiempos = con.execute(
            "SELECT t_inicio FROM stg_pieza_tiempos WHERE t_inicio IS NOT NULL").fetchnumpy()["t_inicio"]
        if cfg.periodo_modo == "auto":
            est = estimar_unidades_por_semana(tiempos, respaldo=cfg.unidades_por_semana_respaldo)
        else:
            est = EstimacionPeriodo(cfg.unidades_por_semana_respaldo, "fijo", 0.0, "modo fijo en config")
        t0 = float(tiempos.min()) if len(tiempos) else 0.0
        params = {"t0": f"{t0:.4f}", "ups": f"{est.unidades_por_semana:.4f}"}

        with medir("modelo_estrella") as m:
            _ejecutar(con, "02_dimensiones.sql", **params)
            _ejecutar(con, "03_hechos.sql", **params)
            _ejecutar(con, "04_kpis.sql")
            m.filas = con.execute("SELECT COUNT(*) FROM fact_pieza_estacion").fetchone()[0]
            m.nota = f"periodo: {est.unidades_por_semana} u/semana ({est.metodo})"
        mediciones.append(m)

        con.execute("""CREATE OR REPLACE TABLE meta_modelo AS
            SELECT now() AS construido, ? AS unidades_por_semana, ? AS metodo_periodo,
                   ? AS fuerza_ciclo, ? AS detalle_periodo, ? AS t0""",
                    [est.unidades_por_semana, est.metodo, est.fuerza, est.detalle, t0])

        with medir("exportar_gold") as m:
            cfg.gold.mkdir(parents=True, exist_ok=True)
            for t in TABLAS_GOLD + ["meta_modelo"]:
                destino = _ruta_sql(cfg.gold / f"{t}.parquet")
                con.execute(f"COPY {t} TO '{destino}' (FORMAT parquet, COMPRESSION zstd)")
            cfg.resultados.mkdir(parents=True, exist_ok=True)
            for v in VISTAS_KPI:
                destino = _ruta_sql(cfg.resultados / f"{v.removeprefix('v_')}.csv")
                con.execute(f"COPY (SELECT * FROM {v}) TO '{destino}' (HEADER, DELIMITER ',')")
            m.mb_salida = tamano_mb(cfg.gold)
            m.filas = len(TABLAS_GOLD)
        mediciones.append(m)
    finally:
        con.close()
    return mediciones, est

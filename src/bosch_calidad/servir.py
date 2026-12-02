"""Capa de servicio: copia el esquema estrella de DuckDB a PostgreSQL.

    python -m bosch_calidad.pipeline servir --pg "postgresql://usuario@localhost:5432/calidad"
    (o la variable de entorno PG_URI)

Por qué PostgreSQL además de DuckDB:
- DuckDB es excelente para PROCESAR (un archivo, una laptop). PostgreSQL es un
  servidor: varias personas y Power BI se conectan a la vez, con usuarios y permisos.
- Power BI Desktop trae conector nativo a PostgreSQL y permite actualización
  programada con gateway; DuckDB necesita un driver ODBC aparte.
- PostgreSQL GARANTIZA la integridad (llaves primarias y foráneas, CHECKs).

Cómo se carga:
1. Se crean las tablas sin llaves (sql/postgres/01_esquema.sql), en una transacción.
2. Cada tabla se exporta de DuckDB a un CSV temporal y entra con COPY, el método de
   carga masiva de PostgreSQL (mucho más rápido que INSERT fila por fila).
3. DESPUÉS se crean llaves primarias, foráneas e índices (03_llaves.sql): validar una
   llave foránea sobre la tabla llena es una sola pasada, en vez de una búsqueda por
   fila durante el COPY. Medido en el detalle de 14.4 millones de filas: ver README.
4. Se crean las vistas de KPIs (sql/postgres/02_vistas.sql).
5. Se CONCILIA: filas y fallas de cada tabla en PostgreSQL contra DuckDB, y el KPI
   global de ambas vistas. Si algo no cuadra, la transacción se revierte completa.
"""
from __future__ import annotations

import json
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import duckdb

from .config import RAIZ_REPO, Config
from .medicion import Medicion, medir
from .modelo import _ruta_sql

DIR_SQL_PG = RAIZ_REPO / "sql" / "postgres"

# Orden de carga: primero dimensiones, después hechos (por las llaves foráneas).
TABLAS = {
    "dim_linea": ["linea_key", "linea"],
    "dim_estacion": ["estacion_key", "estacion", "estacion_completa", "linea_key"],
    "dim_ruta": ["ruta_key", "ruta", "n_lineas"],
    "dim_periodo": ["periodo_key", "periodo", "t_desde", "t_hasta"],
    "fact_pieza": ["id_pieza", "falla", "ruta_key", "periodo_key", "t_inicio", "t_fin", "lead_time",
                   "n_estaciones", "n_mediciones"],
    "agg_estacion_periodo_ruta": ["estacion_key", "periodo_key", "ruta_key", "n_piezas", "n_fallas",
                                  "suma_t_a_siguiente", "n_t_a_siguiente"],
}
DETALLE = {"fact_pieza_estacion": ["id_pieza", "estacion_key", "periodo_key", "ruta_key", "falla", "t_entrada",
                                   "t_salida", "t_a_siguiente", "n_num", "n_cat", "n_fecha"]}
# Columna cuya suma se concilia en cada tabla (además del número de filas)
SUMA_CONTROL = {"fact_pieza": "falla", "agg_estacion_periodo_ruta": "n_fallas", "fact_pieza_estacion": "falla"}


class NoConcilia(RuntimeError):
    pass


@dataclass
class ResultadoCarga:
    tablas: dict
    segundos: float
    kpi_duckdb: tuple
    kpi_postgres: tuple
    fases: dict


def _control(con, tabla: str, es_pg: bool) -> tuple[int, int]:
    col = SUMA_CONTROL.get(tabla)
    esquema = "calidad." if es_pg else ""
    sql = f"SELECT COUNT(*), {f'COALESCE(SUM({col}), 0)' if col else '0'} FROM {esquema}{tabla}"
    fila = con.execute(sql).fetchone()
    return int(fila[0]), int(fila[1])


def _sentencias(sql: str) -> list[str]:
    """Separa un archivo SQL en sentencias (sin comentarios); los archivos de llaves no tienen ';' internos."""
    limpio = "\n".join(fila for fila in sql.splitlines() if not fila.strip().startswith("--"))
    return [x.strip() for x in limpio.split(";") if x.strip()]


def cargar_postgres(cfg: Config, uri: str, incluir_detalle: bool = False,
                    memoria_llaves: str = "512MB") -> tuple[ResultadoCarga, Medicion]:
    import psycopg

    tablas = dict(TABLAS, **(DETALLE if incluir_detalle else {}))
    duck = duckdb.connect(str(cfg.warehouse), read_only=True)
    t0 = time.perf_counter()
    controles: dict[str, dict] = {}
    fases: dict[str, float] = {}
    try:
        with medir("servir_postgres") as m, tempfile.TemporaryDirectory() as tmp, psycopg.connect(uri) as pg:
            with pg.transaction():
                pg.execute((DIR_SQL_PG / "01_esquema.sql").read_text(encoding="utf-8"))
                t_fase = time.perf_counter()
                for tabla, cols in tablas.items():
                    csv = Path(tmp) / f"{tabla}.csv"
                    duck.execute(f"COPY (SELECT {', '.join(cols)} FROM {tabla}) TO '{_ruta_sql(csv)}' "
                                 "(FORMAT csv, HEADER false, NULL '')")
                    with pg.cursor() as cur, open(csv, "rb") as f:
                        with cur.copy(f"COPY calidad.{tabla} ({', '.join(cols)}) FROM STDIN "
                                      "WITH (FORMAT csv, NULL '')") as cp:
                            while bloque := f.read(1 << 20):
                                cp.write(bloque)
                    origen, destino = _control(duck, tabla, False), _control(pg, tabla, True)
                    controles[tabla] = {"filas": destino[0], "suma_control": destino[1], "concilia": origen == destino}
                    if origen != destino:
                        raise NoConcilia(f"{tabla}: DuckDB {origen} contra PostgreSQL {destino}")
                fases["copy"] = round(time.perf_counter() - t_fase, 2)
                t_fase = time.perf_counter()
                # Memoria de la sesión para crear índices y validar llaves foráneas: los valores por
                # defecto (64 MB y 4 MB) obligan a ordenar y cruzar millones de filas en disco.
                pg.execute(f"SET LOCAL maintenance_work_mem = '{memoria_llaves}'")
                pg.execute(f"SET LOCAL work_mem = '{memoria_llaves}'")
                archivos = ["03_llaves.sql"] + (["04_llaves_detalle.sql"] if incluir_detalle else [])
                fases["sentencias"] = {}
                for archivo in archivos:
                    for sentencia in _sentencias((DIR_SQL_PG / archivo).read_text(encoding="utf-8")):
                        t_s = time.perf_counter()
                        pg.execute(sentencia)
                        fases["sentencias"][" ".join(sentencia.split())[:70]] = round(time.perf_counter() - t_s, 2)
                fases["llaves"] = round(time.perf_counter() - t_fase, 2)
                pg.execute((DIR_SQL_PG / "02_vistas.sql").read_text(encoding="utf-8"))
                kpi_d = duck.execute("SELECT piezas, fallas, round(ppm, 6) FROM v_kpi_global").fetchone()
                kpi_p = pg.execute("SELECT piezas, fallas, round(ppm::numeric, 6) FROM calidad.v_kpi_global").fetchone()
                kpi_d = (int(kpi_d[0]), int(kpi_d[1]), float(kpi_d[2]))
                kpi_p = (int(kpi_p[0]), int(kpi_p[1]), float(kpi_p[2]))
                if kpi_d != kpi_p:
                    raise NoConcilia(f"KPI global: DuckDB {kpi_d} contra PostgreSQL {kpi_p}")
                segundos = round(time.perf_counter() - t0, 2)
                pg.execute("INSERT INTO calidad.carga (tablas, segundos, concilia) VALUES (%s, %s, true)",
                           [json.dumps({"tablas": controles, "fases": fases}), segundos])
            pg.execute("ANALYZE")   # estadísticas para el planificador, fuera de la transacción
            m.filas = sum(c["filas"] for c in controles.values())
            m.nota = f"{len(controles)} tablas a PostgreSQL, conciliadas"
    finally:
        duck.close()
    return ResultadoCarga(controles, segundos, kpi_d, kpi_p, fases), m

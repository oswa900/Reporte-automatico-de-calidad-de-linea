"""Paso 4. Validación de datos: reglas de calidad y registro auditable.

Cómo funciona:
- Cada regla es una consulta que devuelve cuántos registros revisó, cuántos no
  cumplen y un ejemplo para poder investigar.
- Se registran TODAS las reglas, también las que pasan. En una auditoría importa
  tanto lo que se encontró como lo que se revisó.
- Severidad:
    error        el dato no es confiable; el pipeline se detiene (compuerta de calidad)
    advertencia  anomalía conocida o tolerable; se reporta y se sigue
    info         dato descriptivo para el registro
- El registro se guarda en el warehouse (tabla dq_registro, última ejecución) y se
  AGREGA a resultados/registro_calidad_datos.csv (historial de ejecuciones).

Categorías (dimensiones clásicas de calidad de datos): esquema, unicidad,
completitud, validez, consistencia y conciliación.
"""
from __future__ import annotations

import csv
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import duckdb
import pyarrow.parquet as pq

from .config import Config
from .esquema import agrupar_por_estacion
from .medicion import Medicion, medir
from .modelo import _ruta_sql, conectar

ARCHIVOS = ["train_numeric", "train_date", "train_categorical"]
# Reglas cuyos ejemplos son Id de piezas. El registro público (resultados/) no los
# publica: los datos no son redistribuibles y un Id es un dato individual de pieza.
# El ejemplo completo queda en el warehouse local (tabla dq_registro) para investigar.
REGLAS_CON_IDS = ("UNI-", "CON-IDS-", "COM-PIEZA-VACIA", "CON-FECHA-SIN-NUM", "CON-NUM-SIN-FECHA",
                  "CON-CAT-SIN-FECHA")
OMITIDO = "omitido: Id de pieza"


def ejemplo_publico(id_regla: str, ejemplo: str) -> str:
    return OMITIDO if ejemplo and id_regla.startswith(REGLAS_CON_IDS) else ejemplo
VOLUMEN_MINIMO_ESTACION = 1000   # debajo de esto la tasa de una estación es poco confiable


@dataclass
class Hallazgo:
    fecha_ejecucion: str
    id_regla: str
    categoria: str
    severidad: str
    descripcion: str
    n_revisados: int
    n_afectados: int
    pct_afectados: float
    resultado: str          # OK / HALLAZGO
    ejemplo: str


class Validador:
    def __init__(self, con: duckdb.DuckDBPyConnection, cfg: Config):
        self.con, self.cfg = con, cfg
        self.fecha = datetime.now().isoformat(timespec="seconds")
        self.hallazgos: list[Hallazgo] = []

    def bronze(self, archivo: str) -> str:
        return f"read_parquet('{_ruta_sql(self.cfg.bronze / f'{archivo}.parquet')}')"

    def registrar(self, id_regla, categoria, severidad, descripcion, n_revisados, n_afectados, ejemplo=""):
        n_revisados, n_afectados = int(n_revisados or 0), int(n_afectados or 0)
        self.hallazgos.append(Hallazgo(
            self.fecha, id_regla, categoria, severidad, descripcion, n_revisados, n_afectados,
            round(100 * n_afectados / n_revisados, 4) if n_revisados else 0.0,
            "HALLAZGO" if n_afectados > 0 else "OK", str(ejemplo or "")[:200]))

    def sql(self, id_regla, categoria, severidad, descripcion, consulta):
        """La consulta debe devolver una fila: (n_revisados, n_afectados, ejemplo)."""
        n_rev, n_af, ej = self.con.execute(consulta).fetchone()
        self.registrar(id_regla, categoria, severidad, descripcion, n_rev, n_af, ej)

    # ------------------------------------------------------------------ reglas
    def esquema(self):
        for a in ARCHIVOS:
            cols = pq.ParquetFile(self.cfg.bronze / f"{a}.parquet").schema_arrow.names
            _, desconocidas = agrupar_por_estacion(cols)
            self.registrar(f"ESQ-{a}", "esquema", "error",
                           f"{a}: columnas que no siguen L#_S#_F#/D#", len(cols), len(desconocidas),
                           ", ".join(desconocidas[:5]))
            faltan = [c for c in (["Id", "Response"] if a == "train_numeric" else ["Id"]) if c not in cols]
            self.registrar(f"ESQ-LLAVE-{a}", "esquema", "error",
                           f"{a}: faltan columnas llave", 1, len(faltan), ", ".join(faltan))

    def unicidad_y_conteos(self):
        filas = {}
        for a in ARCHIVOS:
            self.sql(f"UNI-{a}", "unicidad", "error", f"{a}: Id duplicado o nulo", f"""
                -- COUNT(DISTINCT) ignora nulos: la diferencia cuenta duplicados Y nulos.
                SELECT COUNT(*), COUNT(*) - COUNT(DISTINCT Id),
                       (SELECT string_agg(Id::VARCHAR, ', ') FROM (SELECT Id FROM {self.bronze(a)}
                        GROUP BY Id HAVING COUNT(*) > 1 LIMIT 5))
                FROM {self.bronze(a)}""")
            filas[a] = self.con.execute(f"SELECT COUNT(*) FROM {self.bronze(a)}").fetchone()[0]
        distintos = len(set(filas.values()))
        self.registrar("CON-FILAS", "consistencia", "error",
                       "Los 3 archivos tienen el mismo número de piezas", len(filas),
                       0 if distintos == 1 else len(filas), str(filas))
        for a in ARCHIVOS[1:]:
            self.sql(f"CON-IDS-{a}", "consistencia", "error",
                     f"Ids de train_numeric y {a} son el mismo conjunto", f"""
                WITH n AS (SELECT Id FROM {self.bronze('train_numeric')}),
                     o AS (SELECT Id FROM {self.bronze(a)}),
                     d AS ((SELECT Id FROM n EXCEPT SELECT Id FROM o)
                           UNION ALL (SELECT Id FROM o EXCEPT SELECT Id FROM n))
                SELECT (SELECT COUNT(*) FROM n), (SELECT COUNT(*) FROM d),
                       (SELECT string_agg(Id::VARCHAR, ', ') FROM (SELECT Id FROM d LIMIT 5))""")

    def validez(self):
        self.sql("VAL-RESPONSE", "validez", "error", "Response solo puede ser 0 o 1", f"""
            SELECT COUNT(*), COUNT(*) FILTER (WHERE Response IS NULL OR Response NOT IN (0, 1)),
                   string_agg(DISTINCT Response::VARCHAR, ', ') FILTER (WHERE Response NOT IN (0, 1))
            FROM {self.bronze('train_numeric')}""")
        self.sql("VAL-FECHAS", "validez", "error", "Marcas de tiempo finitas y no negativas", """
            SELECT COUNT(*), COUNT(*) FILTER (WHERE t_entrada < 0 OR NOT isfinite(t_entrada)
                                              OR t_salida < t_entrada),
                   MIN(t_entrada)::VARCHAR || ' a ' || MAX(t_salida)::VARCHAR
            FROM stg_pieza_estacion WHERE t_entrada IS NOT NULL""")
        self.sql("VAL-TASA", "validez", "info", "Tasa de falla global (referencia)", """
            SELECT COUNT(*), SUM(falla), round(1e6 * SUM(falla) / COUNT(*)) || ' PPM' FROM fact_pieza""")

    def completitud(self):
        self.sql("COM-PIEZA-VACIA", "completitud", "advertencia",
                 "Piezas con resultado pero sin ninguna medición, atributo ni fecha", """
            SELECT COUNT(*), COUNT(*) FILTER (WHERE ruta_key = 0),
                   (SELECT string_agg(id_pieza::VARCHAR, ', ') FROM (SELECT id_pieza FROM fact_pieza
                    WHERE ruta_key = 0 LIMIT 5)) FROM fact_pieza""")
        self.sql("COM-SIN-FECHA", "completitud", "advertencia",
                 "Piezas sin marca de tiempo (no se pueden asignar a una semana)", """
            SELECT COUNT(*), COUNT(*) FILTER (WHERE periodo_key = 0), NULL FROM fact_pieza""")
        self.sql("COM-VOLUMEN-ESTACION", "completitud", "advertencia",
                 f"Estaciones con menos de {VOLUMEN_MINIMO_ESTACION} piezas (tasa poco confiable)", f"""
            WITH e AS (SELECT estacion_key, COUNT(*) n FROM fact_pieza_estacion GROUP BY 1)
            SELECT COUNT(*), COUNT(*) FILTER (WHERE n < {VOLUMEN_MINIMO_ESTACION}),
                   string_agg(d.estacion_completa || '=' || n, ', ' ORDER BY n)
                       FILTER (WHERE n < {VOLUMEN_MINIMO_ESTACION})
            FROM e JOIN dim_estacion d USING (estacion_key)""")
        for a in ARCHIVOS:
            self.sql(f"COM-COLUMNA-VACIA-{a}", "completitud", "advertencia",
                     f"{a}: columnas sin ningún valor", f"""
                SELECT COUNT(*), COUNT(*) FILTER (WHERE null_percentage >= 100),
                       string_agg(column_name, ', ') FILTER (WHERE null_percentage >= 100)
                FROM dq_perfil_columnas WHERE archivo = '{a}'""")
            self.sql(f"COM-CELDAS-{a}", "completitud", "info",
                     f"{a}: % de celdas vacías (el dataset es disperso por diseño)", f"""
                SELECT COUNT(*), 0, round(AVG(null_percentage), 1) || ' % vacías en promedio'
                FROM dq_perfil_columnas WHERE archivo = '{a}'""")

    def consistencia(self):
        casos = [
            ("CON-FECHA-SIN-NUM", "fecha pero sin ninguna medición numérica", "n_fecha > 0 AND n_num = 0"),
            ("CON-NUM-SIN-FECHA", "medición numérica pero sin fecha", "n_num > 0 AND n_fecha = 0"),
            ("CON-CAT-SIN-FECHA", "atributo categórico pero sin fecha", "n_cat > 0 AND n_fecha = 0"),
        ]
        for id_regla, texto, cond in casos:
            self.sql(id_regla, "consistencia", "advertencia", f"Pieza-estación con {texto}", f"""
                SELECT COUNT(*), COUNT(*) FILTER (WHERE {cond}),
                       (SELECT string_agg(id_pieza || '@S' || estacion, ', ')
                        FROM (SELECT * FROM stg_pieza_estacion WHERE {cond} LIMIT 5))
                FROM stg_pieza_estacion""")
        self.sql("CON-RUTA-SIN-L3", "consistencia", "advertencia",
                 "Piezas con datos cuya ruta no pasa por la línea 3 (donde termina casi todo)", """
            SELECT COUNT(*) FILTER (WHERE p.ruta_key <> 0),
                   COUNT(*) FILTER (WHERE p.ruta_key <> 0 AND r.ruta NOT LIKE '%L3%'),
                   string_agg(DISTINCT r.ruta, ', ') FILTER (WHERE p.ruta_key <> 0 AND r.ruta NOT LIKE '%L3%')
            FROM fact_pieza p JOIN dim_ruta r USING (ruta_key)""")
        self.sql("CON-TIEMPO-EN-ESTACION", "consistencia", "info",
                 "Pieza-estación con más de una marca de tiempo distinta", """
            SELECT COUNT(*), COUNT(*) FILTER (WHERE t_salida > t_entrada), NULL
            FROM stg_pieza_estacion WHERE t_entrada IS NOT NULL""")

    def conciliacion(self):
        self.sql("CNC-PIEZAS", "conciliación", "error",
                 "fact_pieza tiene exactamente las piezas de la fuente", f"""
            SELECT (SELECT COUNT(*) FROM {self.bronze('train_numeric')}),
                   abs((SELECT COUNT(*) FROM {self.bronze('train_numeric')}) - (SELECT COUNT(*) FROM fact_pieza)),
                   NULL""")
        self.sql("CNC-FALLAS", "conciliación", "error",
                 "Fallas del modelo = suma de Response en la fuente", f"""
            SELECT (SELECT SUM(Response) FROM {self.bronze('train_numeric')}),
                   abs((SELECT SUM(Response) FROM {self.bronze('train_numeric')}) - (SELECT SUM(falla) FROM fact_pieza)),
                   NULL""")
        self.sql("CNC-AGREGADO", "conciliación", "error",
                 "El agregado de Power BI concilia con el detalle por estación", """
            WITH a AS (SELECT estacion_key, COUNT(*) n, SUM(falla) f FROM fact_pieza_estacion GROUP BY 1),
                 b AS (SELECT estacion_key, SUM(n_piezas) n, SUM(n_fallas) f FROM agg_estacion_periodo_ruta GROUP BY 1)
            SELECT COUNT(*), COUNT(*) FILTER (WHERE a.n IS DISTINCT FROM b.n OR a.f IS DISTINCT FROM b.f),
                   string_agg(estacion_key::VARCHAR, ', ') FILTER (WHERE a.n IS DISTINCT FROM b.n)
            FROM a FULL JOIN b USING (estacion_key)""")
        for hecho, llave, dim in [("fact_pieza", "periodo_key", "dim_periodo"),
                                  ("fact_pieza", "ruta_key", "dim_ruta"),
                                  ("fact_pieza_estacion", "estacion_key", "dim_estacion")]:
            self.sql(f"CNC-HUERFANOS-{hecho}-{llave}", "conciliación", "error",
                     f"{hecho}.{llave} sin registro en {dim}", f"""
                SELECT COUNT(*), COUNT(*) FILTER (WHERE d.{llave} IS NULL),
                       string_agg(DISTINCT h.{llave}::VARCHAR, ', ') FILTER (WHERE d.{llave} IS NULL)
                FROM {hecho} h LEFT JOIN {dim} d USING ({llave})""")


def perfilar(con: duckdb.DuckDBPyConnection, cfg: Config, columnas_por_grupo: int = 100) -> None:
    """Perfil por columna: % nulos, mínimo, máximo, promedio y desviación estándar.

    Por qué por grupos y no con SUMMARIZE: SUMMARIZE sobre las 4,268 columnas a la
    vez agotó el tope de 3 GB, porque crea estructuras de cuantiles y de valores
    distintos para todas las columnas al mismo tiempo. Por grupos de 100, Parquet
    solo lee esas columnas y la memoria queda acotada; en total se lee el archivo
    una sola vez.
    """
    con.execute("""CREATE OR REPLACE TABLE dq_perfil_columnas (
        archivo VARCHAR, column_name VARCHAR, n_total BIGINT, n_valores BIGINT,
        null_percentage DOUBLE, minimo VARCHAR, maximo VARCHAR, promedio DOUBLE, desv_est DOUBLE)""")
    for a in ARCHIVOS:
        ruta = cfg.bronze / f"{a}.parquet"
        esquema = pq.ParquetFile(ruta).schema_arrow
        cols = [f for f in esquema if f.name != "Id"]
        for i in range(0, len(cols), columnas_por_grupo):
            grupo = cols[i:i + columnas_por_grupo]
            exprs = ["COUNT(*)"]
            for f in grupo:
                c = f'"{f.name}"'
                numerica = not str(f.type).startswith("string")
                exprs += [f"COUNT({c})", f"MIN({c})::VARCHAR", f"MAX({c})::VARCHAR",
                          f"AVG({c})::DOUBLE" if numerica else "NULL::DOUBLE",
                          f"STDDEV_SAMP({c})::DOUBLE" if numerica else "NULL::DOUBLE"]
            fila = con.execute(f"SELECT {', '.join(exprs)} FROM read_parquet('{_ruta_sql(ruta)}')").fetchone()
            total = fila[0]
            registros = []
            for j, f in enumerate(grupo):
                n, mn, mx, prom, de = fila[1 + 5 * j: 6 + 5 * j]
                registros.append((a, f.name, total, n, 100.0 * (total - n) / total if total else 0.0,
                                  mn, mx, prom, de))
            con.executemany("INSERT INTO dq_perfil_columnas VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", registros)


def validar(cfg: Config, perfil: bool = True) -> tuple[list[Hallazgo], Medicion]:
    con = conectar(cfg)
    try:
        with medir("validacion") as m:
            if perfil or not con.execute(
                    "SELECT COUNT(*) FROM information_schema.tables "
                    "WHERE table_name = 'dq_perfil_columnas'").fetchone()[0]:
                perfilar(con, cfg)
            v = Validador(con, cfg)
            v.esquema()
            v.unicidad_y_conteos()
            v.validez()
            v.completitud()
            v.consistencia()
            v.conciliacion()
            filas = [asdict(h) for h in v.hallazgos]
            con.execute("CREATE OR REPLACE TABLE dq_registro AS SELECT * FROM (VALUES " +
                        ", ".join("(" + ", ".join("?" * len(filas[0])) + ")" for _ in filas) +
                        ") AS t(" + ", ".join(filas[0]) + ")",
                        [x for f in filas for x in f.values()])
            con.execute(f"COPY dq_perfil_columnas TO '{_ruta_sql(cfg.gold / 'dq_perfil_columnas.parquet')}' "
                        "(FORMAT parquet)")
            con.execute(f"COPY dq_registro TO '{_ruta_sql(cfg.gold / 'dq_registro.parquet')}' (FORMAT parquet)")
            m.filas = len(v.hallazgos)
            errores = sum(h.severidad == "error" and h.resultado == "HALLAZGO" for h in v.hallazgos)
            m.nota = f"{len(v.hallazgos)} reglas, {errores} errores"
    finally:
        con.close()
    guardar_registro(v.hallazgos, cfg.resultados / "registro_calidad_datos.csv")
    return v.hallazgos, m


def guardar_registro(hallazgos: list[Hallazgo], destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    nuevo = not destino.exists()
    with open(destino, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(asdict(hallazgos[0])))
        if nuevo:
            w.writeheader()
        w.writerows({**asdict(h), "ejemplo": ejemplo_publico(h.id_regla, h.ejemplo)} for h in hallazgos)


def hay_errores(hallazgos: list[Hallazgo]) -> bool:
    return any(h.severidad == "error" and h.resultado == "HALLAZGO" for h in hallazgos)

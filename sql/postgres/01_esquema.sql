-- Esquema estrella en PostgreSQL (capa de servicio para Power BI y consultas SQL).
--
-- Las tablas se crean SIN llaves primarias, foráneas ni índices: esos van en
-- 03_llaves.sql y se crean DESPUÉS de la carga. Es la práctica estándar para
-- cargas masivas:
--   - Con las llaves desde el inicio, COPY verifica la llave foránea fila por fila
--     (14 millones de búsquedas individuales en el detalle) y mantiene cada índice
--     en cada inserción.
--   - Al crear la llave foránea sobre la tabla ya cargada, PostgreSQL valida todas
--     las filas en una sola pasada. La integridad queda igual de garantizada: si
--     hay una llave huérfana, ALTER TABLE falla y la transacción completa se revierte.
-- Los CHECK sí van aquí: se evalúan por fila sin buscar en otra tabla y son baratos.

CREATE SCHEMA IF NOT EXISTS calidad;

DROP TABLE IF EXISTS calidad.fact_pieza_estacion, calidad.agg_estacion_periodo_ruta, calidad.fact_pieza,
    calidad.dim_estacion, calidad.dim_linea, calidad.dim_ruta, calidad.dim_periodo, calidad.carga CASCADE;

CREATE TABLE calidad.dim_linea (
    linea_key   INTEGER NOT NULL,
    linea       TEXT NOT NULL
);

CREATE TABLE calidad.dim_estacion (
    estacion_key       INTEGER NOT NULL,
    estacion           TEXT NOT NULL,
    estacion_completa  TEXT NOT NULL,
    linea_key          INTEGER NOT NULL
);

CREATE TABLE calidad.dim_ruta (
    ruta_key   INTEGER NOT NULL,
    ruta       TEXT NOT NULL,
    n_lineas   INTEGER NOT NULL CHECK (n_lineas >= 0)
);

CREATE TABLE calidad.dim_periodo (
    periodo_key  INTEGER NOT NULL,
    periodo      TEXT NOT NULL,
    t_desde      DOUBLE PRECISION,
    t_hasta      DOUBLE PRECISION,
    CHECK (t_hasta IS NULL OR t_hasta > t_desde)
);

CREATE TABLE calidad.fact_pieza (
    id_pieza      BIGINT NOT NULL,
    falla         SMALLINT NOT NULL CHECK (falla IN (0, 1)),
    ruta_key      INTEGER NOT NULL,
    periodo_key   INTEGER NOT NULL,
    t_inicio      REAL,
    t_fin         REAL,
    lead_time     REAL CHECK (lead_time IS NULL OR lead_time >= 0),
    n_estaciones  INTEGER NOT NULL,
    n_mediciones  INTEGER NOT NULL
);

CREATE TABLE calidad.agg_estacion_periodo_ruta (
    estacion_key        INTEGER NOT NULL,
    periodo_key         INTEGER NOT NULL,
    ruta_key            INTEGER NOT NULL,
    n_piezas            INTEGER NOT NULL CHECK (n_piezas > 0),
    n_fallas            INTEGER NOT NULL CHECK (n_fallas BETWEEN 0 AND n_piezas),
    suma_t_a_siguiente  DOUBLE PRECISION,
    n_t_a_siguiente     INTEGER NOT NULL
);

-- Detalle pieza x estación (opcional: ~14 millones de filas en el dataset real).
CREATE TABLE calidad.fact_pieza_estacion (
    id_pieza       BIGINT NOT NULL,
    estacion_key   INTEGER NOT NULL,
    periodo_key    INTEGER NOT NULL,
    ruta_key       INTEGER NOT NULL,
    falla          SMALLINT NOT NULL,
    t_entrada      REAL,
    t_salida       REAL,
    t_a_siguiente  REAL,
    n_num          INTEGER NOT NULL,
    n_cat          INTEGER NOT NULL,
    n_fecha        INTEGER NOT NULL
);

-- Bitácora de cargas: cuándo, cuánto y si concilió con DuckDB.
CREATE TABLE calidad.carga (
    id           SERIAL PRIMARY KEY,
    cargado      TIMESTAMPTZ NOT NULL DEFAULT now(),
    tablas       JSONB NOT NULL,
    segundos     DOUBLE PRECISION NOT NULL,
    concilia     BOOLEAN NOT NULL
);

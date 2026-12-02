-- Llaves e índices, creados DESPUÉS de la carga (ver 01_esquema.sql).
-- Cada ALTER TABLE valida todas las filas existentes: una llave duplicada o
-- huérfana hace fallar la carga completa.

ALTER TABLE calidad.dim_linea    ADD PRIMARY KEY (linea_key), ADD UNIQUE (linea);
ALTER TABLE calidad.dim_estacion ADD PRIMARY KEY (estacion_key), ADD UNIQUE (estacion_completa);
ALTER TABLE calidad.dim_ruta     ADD PRIMARY KEY (ruta_key), ADD UNIQUE (ruta);
ALTER TABLE calidad.dim_periodo  ADD PRIMARY KEY (periodo_key), ADD UNIQUE (periodo);
ALTER TABLE calidad.fact_pieza   ADD PRIMARY KEY (id_pieza);
ALTER TABLE calidad.agg_estacion_periodo_ruta ADD PRIMARY KEY (estacion_key, periodo_key, ruta_key);

ALTER TABLE calidad.dim_estacion
    ADD FOREIGN KEY (linea_key) REFERENCES calidad.dim_linea (linea_key);
ALTER TABLE calidad.fact_pieza
    ADD FOREIGN KEY (ruta_key)    REFERENCES calidad.dim_ruta (ruta_key),
    ADD FOREIGN KEY (periodo_key) REFERENCES calidad.dim_periodo (periodo_key);
ALTER TABLE calidad.agg_estacion_periodo_ruta
    ADD FOREIGN KEY (estacion_key) REFERENCES calidad.dim_estacion (estacion_key),
    ADD FOREIGN KEY (periodo_key)  REFERENCES calidad.dim_periodo (periodo_key),
    ADD FOREIGN KEY (ruta_key)     REFERENCES calidad.dim_ruta (ruta_key);

CREATE INDEX ix_fact_pieza_periodo ON calidad.fact_pieza (periodo_key);
CREATE INDEX ix_fact_pieza_ruta    ON calidad.fact_pieza (ruta_key);

-- Llaves del detalle pieza x estación (solo si se cargó con --detalle).
ALTER TABLE calidad.fact_pieza_estacion
    ADD PRIMARY KEY (id_pieza, estacion_key),
    ADD FOREIGN KEY (id_pieza)     REFERENCES calidad.fact_pieza (id_pieza),
    ADD FOREIGN KEY (estacion_key) REFERENCES calidad.dim_estacion (estacion_key);

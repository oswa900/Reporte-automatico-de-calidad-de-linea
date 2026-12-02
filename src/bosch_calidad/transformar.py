"""Paso 2. Transformación: Parquet bronze (ancho) -> silver (largo, pieza x estación).

Por qué pasar a formato largo:
- El formato ancho tiene ~4,200 columnas entre los 3 archivos y la mayoría de las
  celdas están vacías (cada pieza solo pasa por algunas estaciones).
- Para calidad la pregunta no es "cuánto midió el feature F3850", sino "por qué
  estaciones pasó la pieza, cuándo y con qué resultado". Eso es UNA fila por
  pieza y estación, que es justo el grano de la tabla de hechos del modelo.

Qué se calcula por pieza y estación, según la fuente:
- numeric:      n_valores = cuántas mediciones tiene la pieza en esa estación
- categorical:  n_valores = cuántos atributos categóricos no vacíos
- date:         n_valores, t_min y t_max = primera y última marca de tiempo

Se procesa por lotes (iter_batches) y estación por estación, así que la RAM
depende de lote_filas x columnas de UNA estación, no del archivo completo.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .esquema import agrupar_por_estacion
from .ingesta import tipo_de_archivo
from .medicion import Medicion, medir, tamano_mb

ESQUEMA_SILVER = pa.schema([
    ("id_pieza", pa.int64()),
    ("linea", pa.int8()),
    ("estacion", pa.int16()),
    ("n_valores", pa.int16()),
    ("t_min", pa.float32()),
    ("t_max", pa.float32()),
])

FUENTE = {"numeric": "num", "categorical": "cat", "date": "fecha"}


def _resumir_lote(lote: pa.RecordBatch, grupos: dict, tipo: str) -> pa.Table | None:
    ids = lote.column(lote.schema.get_field_index("Id")).to_numpy()
    partes = []
    for (linea, estacion), indices in grupos.items():
        if tipo == "categorical":
            presentes = np.column_stack(
                [lote.column(i).is_valid().to_numpy(zero_copy_only=False) for i in indices])
            n = presentes.sum(axis=1)
            t_min = t_max = None
        else:
            x = np.column_stack(
                [lote.column(i).to_numpy(zero_copy_only=False) for i in indices]).astype(np.float32)
            hay = ~np.isnan(x)
            n = hay.sum(axis=1)
            if tipo == "date":
                # np.nanmin avisa cuando una fila está toda vacía; con +/-inf
                # se evita el aviso y después se filtran esas filas por n > 0.
                t_min = np.where(hay, x, np.inf).min(axis=1)
                t_max = np.where(hay, x, -np.inf).max(axis=1)
            else:
                t_min = t_max = None
        filas = n > 0
        k = int(filas.sum())
        if k == 0:
            continue
        nulos = pa.nulls(k, pa.float32())
        partes.append(pa.table({
            "id_pieza": pa.array(ids[filas], pa.int64()),
            "linea": pa.array(np.full(k, linea, np.int8)),
            "estacion": pa.array(np.full(k, estacion, np.int16)),
            "n_valores": pa.array(n[filas].astype(np.int16)),
            "t_min": nulos if t_min is None else pa.array(t_min[filas], pa.float32()),
            "t_max": nulos if t_max is None else pa.array(t_max[filas], pa.float32()),
        }, schema=ESQUEMA_SILVER))
    return pa.concat_tables(partes) if partes else None


def transformar(ruta_bronze: Path, destino_dir: Path, lote_filas: int = 50_000,
                forzar: bool = False) -> Medicion:
    ruta_bronze = Path(ruta_bronze)
    tipo = tipo_de_archivo(ruta_bronze.stem)
    destino = Path(destino_dir) / f"pieza_estacion_{FUENTE[tipo]}.parquet"

    if destino.exists() and not forzar:
        m = Medicion(paso="transformacion", archivo=ruta_bronze.stem,
                     nota="omitido: ya existe (usar --forzar)")
        m.filas = pq.ParquetFile(destino).metadata.num_rows
        m.mb_salida = tamano_mb(destino)
        return m

    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(".parquet.tmp")
    pf = pq.ParquetFile(ruta_bronze)
    grupos, desconocidas = agrupar_por_estacion(pf.schema_arrow.names)

    with medir("transformacion", ruta_bronze.stem) as m:
        filas_salida = 0
        with pq.ParquetWriter(temporal, ESQUEMA_SILVER, compression="zstd") as escritor:
            for lote in pf.iter_batches(batch_size=lote_filas):
                tabla = _resumir_lote(lote, grupos, tipo)
                if tabla is not None:
                    escritor.write_table(tabla)
                    filas_salida += tabla.num_rows
        temporal.replace(destino)
        m.filas = filas_salida
        m.mb_entrada = tamano_mb(ruta_bronze)
        m.mb_salida = tamano_mb(destino)
        m.nota = (f"{pf.metadata.num_rows} piezas, {len(grupos)} estaciones"
                  + (f", columnas fuera de convención: {desconocidas[:5]}" if desconocidas else ""))
    return m

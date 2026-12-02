"""Paso 1. Ingesta: CSV comprimido de Kaggle -> Parquet "bronze" con tipos.

Decisiones (para defender en entrevista):

1. Se lee el CSV DENTRO del zip, en bloques (streaming). Nunca se descomprime a
   disco ni se carga completo en RAM. La memoria depende del tamaño del bloque,
   no del tamaño del archivo.
2. Los tipos se fijan desde el encabezado, no se "adivinan" por bloque. Si pyarrow
   infiriera tipos por bloque, una columna vacía en el bloque 1 y con datos en el
   bloque 2 rompería el esquema a la mitad del archivo.
3. float32 en lugar de float64: las mediciones vienen con 3 decimales y las fechas
   con 2. float32 tiene ~7 dígitos significativos, suficiente, y usa la mitad de RAM.
4. Bronze es una copia FIEL (mismas filas y columnas). Las transformaciones van en
   pasos posteriores; así, si una regla de negocio cambia, no hay que volver a
   leer los CSV originales, que es el paso más lento.
5. El tamaño del bloque de LECTURA (RAM al leer el CSV) es independiente del
   tamaño del GRUPO DE FILAS de Parquet. Si cada bloque de 8 MB se escribiera como
   su propio grupo, un archivo de 2,141 columnas terminaría con cientos de miles
   de fragmentos de columna (medido: 685,120 y 56 MB de metadatos), lentos de
   escribir y de leer. Por eso los bloques se acumulan hasta `filas_por_grupo`.
6. Se escribe a un archivo temporal y se renombra al final: si la ejecución se
   interrumpe, no queda un Parquet a medias que otro paso lea como válido.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pyarrow as pa
import pyarrow.csv as pv
import pyarrow.parquet as pq

from .medicion import Medicion, medir, tamano_mb


def tipo_de_archivo(nombre: str) -> str:
    n = nombre.lower()
    for clave in ("numeric", "categorical", "date"):
        if clave in n:
            return clave
    raise ValueError(f"No reconozco el tipo de archivo: {nombre}")


def _abrir(ruta: Path) -> io.BufferedIOBase:
    """Abre un .csv o el único .csv dentro de un .zip, como flujo de bytes."""
    ruta = Path(ruta)
    if ruta.suffix.lower() != ".zip":
        return open(ruta, "rb")
    z = zipfile.ZipFile(ruta)
    miembros = [m for m in z.namelist() if m.lower().endswith(".csv")]
    if len(miembros) != 1:
        raise ValueError(f"{ruta.name}: se esperaba 1 CSV dentro del zip, hay {miembros}")
    return z.open(miembros[0])


def leer_encabezado(ruta: Path) -> list[str]:
    with _abrir(ruta) as f:
        return f.readline().decode("utf-8").strip().split(",")


def esquema_para(columnas: list[str], tipo: str) -> dict[str, pa.DataType]:
    tipos: dict[str, pa.DataType] = {}
    for c in columnas:
        if c == "Id":
            tipos[c] = pa.int64()
        elif c == "Response":
            tipos[c] = pa.int8()
        elif tipo == "categorical":
            tipos[c] = pa.string()
        else:
            tipos[c] = pa.float32()
    return tipos


def ingerir(ruta_zip: Path, destino_dir: Path, block_size_mb: int = 32,
            forzar: bool = False, hilos: bool = True,
            filas_por_grupo: int = 25_000) -> Medicion:
    ruta_zip = Path(ruta_zip)
    nombre = ruta_zip.name.split(".")[0]            # train_numeric
    tipo = tipo_de_archivo(nombre)
    destino = Path(destino_dir) / f"{nombre}.parquet"

    if destino.exists() and not forzar:
        m = Medicion(paso="ingesta", archivo=nombre, nota="omitido: ya existe (usar --forzar)")
        m.mb_salida = tamano_mb(destino)
        m.filas = pq.ParquetFile(destino).metadata.num_rows
        return m

    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(".parquet.tmp")
    columnas = leer_encabezado(ruta_zip)

    with medir("ingesta", nombre) as m:
        lector = pv.open_csv(
            _abrir(ruta_zip),
            # use_threads=True deja que pyarrow lea varios bloques a la vez: más RAM
            # a cambio de velocidad. Ver scripts/benchmark_ingesta.py.
            read_options=pv.ReadOptions(block_size=block_size_mb * 1024 * 1024,
                                        use_threads=hilos),
            convert_options=pv.ConvertOptions(
                column_types=esquema_para(columnas, tipo),
                strings_can_be_null=True,   # "" en categóricos = sin dato
            ),
        )
        filas = 0
        pendientes: list[pa.RecordBatch] = []
        n_pendientes = 0
        with pq.ParquetWriter(temporal, lector.schema, compression="zstd") as escritor:
            for lote in lector:
                pendientes.append(lote)
                n_pendientes += lote.num_rows
                filas += lote.num_rows
                if n_pendientes >= filas_por_grupo:
                    escritor.write_table(pa.Table.from_batches(pendientes))   # 1 grupo de filas
                    pendientes, n_pendientes = [], 0
            if pendientes:
                escritor.write_table(pa.Table.from_batches(pendientes))
        temporal.replace(destino)
        m.filas = filas
        m.mb_entrada = tamano_mb(ruta_zip)
        m.mb_salida = tamano_mb(destino)
        m.nota = (f"{len(columnas)} columnas, bloque {block_size_mb} MB, "
                  f"hilos={'sí' if hilos else 'no'}, grupos de {filas_por_grupo:,} filas")
    return m

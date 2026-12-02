"""Benchmark de la ingesta: experimento 2x2 de RAM contra tiempo.

Factores:
  lectura  "hilos_32": pyarrow con hilos y bloques de 32 MB
           "1hilo_8":  sin hilos y bloques de 8 MB
  grupos   "por_bloque": cada bloque leído se escribe como un grupo de Parquet
           "25k":        se acumulan bloques hasta 25,000 filas por grupo

Para cada archivo y configuración se mide:
  - ingesta: tiempo, CPU y pico de RAM (proceso nuevo por configuración)
  - relectura: tiempo de recorrer el Parquet resultante por lotes, que es lo que
    pagan la transformación y la validación

Condiciones: en batería Windows reduce la frecuencia del CPU, así que el script
se niega a correr sin cargador (usar --permitir-bateria para forzarlo; el estado
queda registrado en cada fila).

Uso:
    python scripts/benchmark_ingesta.py                       # los 3 archivos
    python scripts/benchmark_ingesta.py train_categorical
"""
from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pyarrow.parquet as pq

from bosch_calidad.config import cargar_config
from bosch_calidad.descargar import buscar_crudo
from bosch_calidad.ingesta import ingerir
from bosch_calidad.medicion import estado_energia, medir

LECTURA = {"hilos_32": {"hilos": True, "bloque": 32}, "1hilo_8": {"hilos": False, "bloque": 8}}
GRUPOS = {"por_bloque": 1, "25k": 25_000}
CONFIGS = {f"{l}__{g}": {**LECTURA[l], "grupo": GRUPOS[g], "lectura": l, "grupos": g}
           for l in LECTURA for g in GRUPOS}
ARCHIVOS = ["train_numeric", "train_date", "train_categorical"]


def correr_una(nombre_cfg: str, archivo: str) -> dict:
    cfg = cargar_config()
    c = CONFIGS[nombre_cfg]
    trabajo = cfg.raiz / "data" / "benchmark" / nombre_cfg
    shutil.rmtree(trabajo, ignore_errors=True)
    trabajo.mkdir(parents=True)
    try:
        with medir("benchmark", archivo) as m:
            r = ingerir(buscar_crudo(cfg.raw, archivo), trabajo / "bronze", c["bloque"],
                        forzar=True, hilos=c["hilos"], filas_por_grupo=c["grupo"])
        pf = pq.ParquetFile(trabajo / "bronze" / f"{archivo}.parquet")
        t0 = time.perf_counter()
        for _ in pf.iter_batches(batch_size=cfg.lote_filas):
            pass
        relectura = round(time.perf_counter() - t0, 2)
        return {"config": nombre_cfg, "archivo": archivo, "lectura": c["lectura"],
                "grupos": c["grupos"], "segundos_ingesta": m.segundos,
                "cpu_segundos": m.cpu_segundos, "pico_proceso_mb": m.pico_proceso_mb,
                "segundos_relectura": relectura, "grupos_parquet": pf.metadata.num_row_groups,
                "mb_metadatos": round(pf.metadata.serialized_size / 1024**2, 1),
                "mb_parquet": round((trabajo / "bronze" / f"{archivo}.parquet").stat().st_size / 1024**2, 1),
                "filas": r.filas, "energia": m.energia,
                "cpu_sistema_inicio_pct": m.cpu_sistema_inicio_pct}
    finally:
        shutil.rmtree(trabajo, ignore_errors=True)


def main() -> int:
    args = [a for a in sys.argv[1:]]
    if len(args) >= 3 and args[0] == "--una":
        print("RESULTADO " + json.dumps(correr_una(args[1], args[2])))
        return 0
    permitir = "--permitir-bateria" in args
    archivos = [a for a in args if not a.startswith("--")] or ARCHIVOS
    energia = estado_energia()
    if energia.startswith("batería") and not permitir:
        print(f"[benchmark] El equipo está en {energia}. Conecta el cargador o usa --permitir-bateria.")
        return 1
    destino = cargar_config().resultados / "benchmark_ingesta.csv"
    filas = []
    for archivo in archivos:
        for nombre in CONFIGS:
            print(f"[benchmark] {archivo} / {nombre} ...", flush=True)
            p = subprocess.run([sys.executable, __file__, "--una", nombre, archivo],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            linea = next((l for l in p.stdout.splitlines() if l.startswith("RESULTADO ")), None)
            if p.returncode != 0 or linea is None:
                print(p.stdout[-2000:], p.stderr[-2000:])
                return 1
            r = json.loads(linea.removeprefix("RESULTADO "))
            print(f"[benchmark]   ingesta {r['segundos_ingesta']} s, relectura {r['segundos_relectura']} s, "
                  f"pico {r['pico_proceso_mb']} MB, {r['grupos_parquet']} grupos, {r['energia']}", flush=True)
            filas.append(r)
    nuevo = not destino.exists()
    with open(destino, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        if nuevo:
            w.writeheader()
        w.writerows(filas)
    print(f"[benchmark] {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

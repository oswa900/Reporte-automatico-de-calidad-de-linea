"""Generador de datos SINTÉTICOS con el mismo formato que el dataset de Bosch.

Uso exclusivo: pruebas automáticas y CI (GitHub Actions no tiene los datos reales
ni debe tenerlos). Nada de lo que sale de aquí es un resultado del proyecto.

Se generan patrones CONOCIDOS para que las pruebas verifiquen que el pipeline los
encuentra:
- Un ciclo semanal de producción de `ups` unidades (5 días con producción, 2 sin).
- Una estación (S11) con tasa de falla mayor a las demás.
- Rutas con proporciones fijas.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import numpy as np

# línea -> estaciones
LINEAS = {0: [0, 1, 2], 1: [10, 11], 2: [20, 21], 3: [30, 31, 32]}
RUTAS = [((0, 3), 0.60), ((1, 3), 0.25), ((2, 3), 0.10), ((3,), 0.05)]
FEATURES_POR_ESTACION = 3


def _columnas():
    num, fecha, cat = [], [], []
    n = 0
    for linea, estaciones in LINEAS.items():
        for s in estaciones:
            for _ in range(FEATURES_POR_ESTACION):
                num.append((f"L{linea}_S{s}_F{n}", linea, s))
                fecha.append((f"L{linea}_S{s}_D{n + 1}", linea, s))
                n += 2
            cat.append((f"L{linea}_S{s}_F{n}", linea, s))
            n += 2
    return num, fecha, cat


def _zip_csv(destino: Path, encabezado: list[str], filas) -> None:
    buf = io.StringIO()
    buf.write(",".join(encabezado) + "\n")
    for f in filas:
        buf.write(",".join(f) + "\n")
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(destino.name.removesuffix(".zip"), buf.getvalue())


def generar(destino_dir: Path, n_piezas: int = 6000, semanas: int = 8, ups: float = 16.8,
            tasa_base: float = 0.005, tasa_s11: float = 0.06, semilla: int = 7) -> dict:
    rng = np.random.default_rng(semilla)
    destino_dir = Path(destino_dir)
    destino_dir.mkdir(parents=True, exist_ok=True)
    num, fecha, cat = _columnas()

    ids = np.sort(rng.choice(np.arange(1, n_piezas * 3), size=n_piezas, replace=False))
    ruta_idx = rng.choice(len(RUTAS), size=n_piezas, p=[p for _, p in RUTAS])
    dia = ups / 7
    inicio = (rng.integers(0, semanas, n_piezas) * ups
              + rng.integers(0, 5, n_piezas) * dia          # solo lunes a viernes
              + rng.uniform(0, dia * 0.9, n_piezas))

    filas_num, filas_fecha, filas_cat = [], [], []
    respuesta = np.zeros(n_piezas, dtype=int)
    for i in range(n_piezas):
        lineas = RUTAS[ruta_idx[i]][0]
        visitadas = [s for linea in lineas for s in LINEAS[linea]]
        tasa = tasa_s11 if 11 in visitadas else tasa_base
        respuesta[i] = int(rng.random() < tasa)
        t_est = {s: round(inicio[i] + k * 0.05, 2) for k, s in enumerate(visitadas)}

        fn = [str(ids[i])]
        for _, _, s in num:
            fn.append(f"{rng.normal(0, 0.1):.3f}" if s in t_est and rng.random() > 0.2 else "")
        fn.append(str(respuesta[i]))
        filas_num.append(fn)

        filas_fecha.append([str(ids[i])] + [f"{t_est[s]:.2f}" if s in t_est else "" for _, _, s in fecha])
        filas_cat.append([str(ids[i])] + [f"T{rng.integers(1, 4)}" if s in t_est and rng.random() > 0.5 else ""
                                          for _, _, s in cat])

    _zip_csv(destino_dir / "train_numeric.csv.zip", ["Id"] + [c for c, _, _ in num] + ["Response"], filas_num)
    _zip_csv(destino_dir / "train_date.csv.zip", ["Id"] + [c for c, _, _ in fecha], filas_fecha)
    _zip_csv(destino_dir / "train_categorical.csv.zip", ["Id"] + [c for c, _, _ in cat], filas_cat)
    return {"n_piezas": n_piezas, "fallas": int(respuesta.sum()), "ups": ups, "ids": ids,
            "ruta_idx": ruta_idx, "respuesta": respuesta}

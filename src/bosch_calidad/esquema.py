"""Interpretación de los nombres de columna del dataset.

Convención de Bosch en Kaggle:  L{línea}_S{estación}_F{feature}  (numérico y
categórico) y  L{línea}_S{estación}_D{feature}  (fecha de esa medición).
Ejemplo: L3_S32_F3850 es la medición 3850, tomada en la estación 32 de la línea 3.

No se escribe a mano la lista de líneas o estaciones: se deriva del encabezado.
Así, si el archivo trae algo distinto a lo esperado, la validación lo detecta en
lugar de que el código lo oculte.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

PATRON = re.compile(r"^L(\d+)_S(\d+)_([FD])(\d+)$")
COLUMNAS_LLAVE = {"Id", "Response"}


@dataclass(frozen=True)
class Columna:
    nombre: str
    linea: int
    estacion: int
    tipo: str      # "F" medición, "D" fecha
    feature: int


def parsear(nombre: str) -> Columna | None:
    m = PATRON.match(nombre)
    if not m:
        return None
    return Columna(nombre, int(m[1]), int(m[2]), m[3], int(m[4]))


def agrupar_por_estacion(columnas: list[str]) -> tuple[dict[tuple[int, int], list[int]], list[str]]:
    """Devuelve {(línea, estación): [índices de columna]} y la lista de columnas
    que no siguen la convención (excepto Id y Response)."""
    grupos: dict[tuple[int, int], list[int]] = {}
    desconocidas: list[str] = []
    for i, nombre in enumerate(columnas):
        if nombre in COLUMNAS_LLAVE:
            continue
        col = parsear(nombre)
        if col is None:
            desconocidas.append(nombre)
            continue
        grupos.setdefault((col.linea, col.estacion), []).append(i)
    return dict(sorted(grupos.items())), desconocidas

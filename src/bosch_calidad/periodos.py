"""Conversión de las fechas anonimizadas a "semanas".

Problema: Bosch reescaló las marcas de tiempo (valores ~0 a ~1,700 sin unidad).
No se sabe a qué hora o día real corresponden.

Idea: una planta no produce igual todos los días (fines de semana, turnos). Si
contamos piezas por intervalo de tiempo, ese volumen debe repetirse con un ciclo
semanal. La autocorrelación mide qué tanto se parece la serie a sí misma
desplazada k unidades; el desplazamiento con mayor parecido (dentro de un rango
razonable) es la duración estimada de una "semana" en unidades del dataset.

Limitación que se declara en el README: las "semanas" son periodos de igual
duración alineados al inicio del dataset, NO semanas de calendario. Sirven para
ver tendencias y comparar periodos, no para decir "la semana 12 de 2015".
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class EstimacionPeriodo:
    unidades_por_semana: float
    metodo: str          # "autocorrelacion" o "respaldo"
    fuerza: float        # valor de la autocorrelación en el pico (0 a 1)
    detalle: str


def autocorrelacion(serie: np.ndarray) -> np.ndarray:
    x = serie.astype(float) - serie.mean()
    n = len(x)
    f = np.fft.rfft(x, n=2 * n)                 # relleno con ceros: sin efecto circular
    acf = np.fft.irfft(f * np.conj(f))[:n]
    return acf / acf[0] if acf[0] > 0 else acf


def estimar_unidades_por_semana(tiempos: np.ndarray, ancho_bin: float = 0.1,
                                rango: tuple[float, float] = (5.0, 40.0),
                                fuerza_minima: float = 0.2,
                                respaldo: float = 16.8) -> EstimacionPeriodo:
    t = np.asarray(tiempos, dtype=float)
    t = t[np.isfinite(t)]
    if len(t) < 1000:
        return EstimacionPeriodo(respaldo, "respaldo", 0.0,
                                 f"muy pocos tiempos ({len(t)}) para estimar")
    bordes = np.arange(t.min(), t.max() + ancho_bin, ancho_bin)
    conteo, _ = np.histogram(t, bins=bordes)
    acf = autocorrelacion(conteo)
    lo, hi = int(rango[0] / ancho_bin), min(int(rango[1] / ancho_bin), len(acf) - 2)
    if hi <= lo:
        return EstimacionPeriodo(respaldo, "respaldo", 0.0, "serie más corta que el rango buscado")
    k = lo + int(np.argmax(acf[lo:hi + 1]))
    fuerza = float(acf[k])
    # Interpolación parabólica alrededor del pico para precisión menor a un bin.
    y0, y1, y2 = acf[k - 1], acf[k], acf[k + 1]
    den = y0 - 2 * y1 + y2
    desplazamiento = 0.5 * (y0 - y2) / den if den != 0 else 0.0
    periodo = (k + desplazamiento) * ancho_bin
    if fuerza < fuerza_minima:
        return EstimacionPeriodo(respaldo, "respaldo", fuerza,
                                 f"ciclo débil (acf={fuerza:.2f} en {periodo:.2f}); se usa respaldo")
    return EstimacionPeriodo(round(periodo, 2), "autocorrelacion", round(fuerza, 3),
                             f"pico de acf={fuerza:.2f} en {periodo:.2f} unidades "
                             f"(búsqueda {rango[0]}-{rango[1]}, bin {ancho_bin})")

"""Medición de tiempo y memoria de cada paso del pipeline.

Por qué un hilo que muestrea la memoria: el pico de RAM es lo que decide si un
proceso cabe en la laptop, y el valor final de RSS no lo muestra (al terminar la
memoria ya se liberó). En Windows además se lee `peak_wset`, el pico exacto que
lleva el sistema operativo; en Linux (CI) se usa el máximo muestreado.
"""
from __future__ import annotations

import csv
import os
import platform
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import psutil

MB = 1024 * 1024


def estado_energia() -> str:
    """'corriente' o 'batería NN %'. En batería Windows reduce la frecuencia del
    CPU: una medición de tiempo sin este dato no se puede comparar con otra."""
    b = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    if b is None:
        return "sin batería"
    return "corriente" if b.power_plugged else f"batería {b.percent:.0f} %"


def carga_cpu_otros() -> float:
    """% de CPU del sistema en el instante previo al paso (procesos ajenos incluidos)."""
    return psutil.cpu_percent(interval=0.2)


@dataclass
class Medicion:
    paso: str
    archivo: str = ""
    inicio: str = ""
    segundos: float = 0.0
    cpu_segundos: float = 0.0
    rss_pico_mb: float = 0.0        # pico muestreado durante ESTE paso
    pico_proceso_mb: float = 0.0    # Windows: pico del proceso desde que arrancó
    filas: int = 0
    mb_entrada: float = 0.0
    mb_salida: float = 0.0
    equipo: str = field(default_factory=lambda: f"{platform.system()} {platform.machine()}, "
                        f"{psutil.cpu_count(logical=True)} hilos, "
                        f"{psutil.virtual_memory().total / 1024**3:.1f} GB RAM")
    cpu_sobre_reloj: float = 0.0    # < 0.5 en un paso de 1 hilo = el proceso estuvo en pausa
    energia: str = field(default_factory=estado_energia)
    cpu_sistema_inicio_pct: float = 0.0
    nota: str = ""


@contextmanager
def medir(paso: str, archivo: str = "", intervalo: float = 0.05):
    """Uso:  with medir("ingesta", "train_numeric") as m:  ...; m.filas = n"""
    proc = psutil.Process(os.getpid())
    m = Medicion(paso=paso, archivo=archivo, inicio=datetime.now().isoformat(timespec="seconds"),
                 cpu_sistema_inicio_pct=carga_cpu_otros())
    pico = [proc.memory_info().rss]
    alto = threading.Event()

    def muestrear():
        while not alto.wait(intervalo):
            try:
                pico[0] = max(pico[0], proc.memory_info().rss)
            except psutil.Error:
                return

    hilo = threading.Thread(target=muestrear, daemon=True)
    cpu0 = proc.cpu_times()
    t0 = time.perf_counter()
    hilo.start()
    try:
        yield m
    finally:
        alto.set()
        hilo.join()
        m.segundos = round(time.perf_counter() - t0, 2)
        cpu1 = proc.cpu_times()
        m.cpu_segundos = round((cpu1.user - cpu0.user) + (cpu1.system - cpu0.system), 2)
        # Un paso que calcula en un hilo debería tener cpu/reloj cercano a 1. Si es
        # mucho menor, el proceso estuvo detenido (suspensión, disco, antivirus) y
        # su tiempo de reloj no se debe comparar con otros.
        m.cpu_sobre_reloj = round(m.cpu_segundos / m.segundos, 2) if m.segundos > 0 else 0.0
        info = proc.memory_info()
        m.rss_pico_mb = round(max(pico[0], info.rss) / MB, 1)
        # El pico del sistema es exacto pero acumulado: si un mismo proceso corre
        # varios pasos, el de un paso anterior "contamina" al siguiente. Por eso
        # se guarda aparte y no reemplaza al pico muestreado.
        if hasattr(info, "peak_wset"):
            m.pico_proceso_mb = round(info.peak_wset / MB, 1)


def tamano_mb(*rutas: Path) -> float:
    total = 0
    for r in rutas:
        r = Path(r)
        if r.is_dir():
            total += sum(p.stat().st_size for p in r.rglob("*") if p.is_file())
        elif r.exists():
            total += r.stat().st_size
    return round(total / MB, 1)


def guardar(mediciones: list[Medicion], destino: Path) -> None:
    """Agrega las mediciones a un CSV (historial de corridas).

    Si el CSV existe con columnas de una versión anterior, se migra: las filas
    viejas se conservan y las columnas nuevas quedan vacías. Así el historial no
    se pierde cuando se agrega un campo a Medicion.
    """
    destino.parent.mkdir(parents=True, exist_ok=True)
    campos = list(asdict(mediciones[0]).keys())
    filas_previas: list[dict] = []
    reescribir = not destino.exists()
    if destino.exists():
        with open(destino, newline="", encoding="utf-8") as f:
            lector = csv.DictReader(f)
            if lector.fieldnames != campos:
                filas_previas = list(lector)
                reescribir = True
    if reescribir:
        with open(destino, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore")
            w.writeheader()
            w.writerows(filas_previas)
    with open(destino, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=campos)
        for m in mediciones:
            w.writerow(asdict(m))

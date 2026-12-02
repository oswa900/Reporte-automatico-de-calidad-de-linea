"""Servidor PostgreSQL temporal para pruebas, sin tocar ninguna instalación.

Busca initdb/pg_ctl en:
    PG_BIN (variable de entorno), el PATH, C:/Program Files/PostgreSQL/*/bin,
    /usr/lib/postgresql/*/bin (Ubuntu y los runners de GitHub Actions).
Crea un clúster en una carpeta temporal con ruta ASCII (initdb falla con rutas
que tienen acentos), lo arranca en un puerto libre con autenticación local
"trust" y lo detiene al final. Si no hay binarios, las pruebas se omiten.
"""
from __future__ import annotations

import glob
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path


def encontrar_bin() -> Path | None:
    candidatos = []
    if os.environ.get("PG_BIN"):
        candidatos.append(Path(os.environ["PG_BIN"]))
    if shutil.which("initdb"):
        candidatos.append(Path(shutil.which("initdb")).parent)
    candidatos += [Path(p) for p in sorted(glob.glob("C:/Program Files/PostgreSQL/*/bin"), reverse=True)]
    candidatos += [Path(p) for p in sorted(glob.glob("/usr/lib/postgresql/*/bin"), reverse=True)]
    for c in candidatos:
        if (c / ("initdb.exe" if os.name == "nt" else "initdb")).exists():
            return c
    return None


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class PostgresTemporal:
    def __init__(self):
        self.bin = encontrar_bin()
        if self.bin is None:
            raise RuntimeError("No se encontraron binarios de PostgreSQL (initdb)")
        base = Path(os.environ.get("TEMP", tempfile.gettempdir()))
        try:
            str(base).encode("ascii")
        except UnicodeEncodeError:
            base = Path(tempfile.gettempdir())
        self.dir = Path(tempfile.mkdtemp(prefix="pg_calidad_", dir=base))
        self.datos = self.dir / "datos"
        self.puerto = _puerto_libre()

    def _exe(self, nombre: str) -> str:
        return str(self.bin / (nombre + (".exe" if os.name == "nt" else "")))

    def __enter__(self) -> str:
        subprocess.run([self._exe("initdb"), "-D", str(self.datos), "-U", "postgres", "--auth=trust",
                        "--encoding=UTF8", "--no-locale"], check=True, capture_output=True)
        # La salida de pg_ctl va a un archivo y NO a una tubería: en Windows el proceso
        # postgres hereda la tubería y subprocess esperaría para siempre a que se cierre.
        with open(self.dir / "pg_ctl.log", "wb") as salida:
            subprocess.run([self._exe("pg_ctl"), "-D", str(self.datos), "-l", str(self.dir / "pg.log"), "-w",
                            "-o", f"-p {self.puerto} -c listen_addresses=127.0.0.1", "start"],
                           check=True, stdout=salida, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=120)
        uri = f"postgresql://postgres@127.0.0.1:{self.puerto}/postgres"
        import psycopg
        for _ in range(50):
            try:
                psycopg.connect(uri).close()
                break
            except psycopg.OperationalError:
                time.sleep(0.2)
        return uri

    def __exit__(self, *exc):
        subprocess.run([self._exe("pg_ctl"), "-D", str(self.datos), "-m", "fast", "stop"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=120)
        shutil.rmtree(self.dir, ignore_errors=True)
        return False

"""Paso 0. Descarga de los archivos de la competencia con la API oficial de Kaggle.

Requisitos (los hace la persona, no el código):
1. Cuenta de Kaggle y aceptar las reglas en la pestaña "Rules" de la competencia.
2. Token de API en %USERPROFILE%\\.kaggle\\kaggle.json (Settings > API > Create New Token).

Los datos NO se suben al repositorio: quien clone el repo los descarga con este
script bajo su propia aceptación de las reglas. Se guarda un manifiesto con
tamaño y SHA-256 para poder demostrar que se trabajó con los archivos originales.
"""
from __future__ import annotations

import csv
import hashlib
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from .config import Config


def sha256(ruta: Path, bloque: int = 8 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        while chunk := f.read(bloque):
            h.update(chunk)
    return h.hexdigest()


def buscar_crudo(raw: Path, base: str) -> Path | None:
    """Devuelve raw/base.csv.zip o raw/base.csv, el que exista."""
    for sufijo in (".csv.zip", ".csv"):
        p = Path(raw) / f"{base}{sufijo}"
        if p.exists():
            return p
    return None


def _comando_kaggle() -> list[str]:
    exe = shutil.which("kaggle") or str(Path(sys.executable).parent / "kaggle")
    return [exe]


def descargar(cfg: Config, forzar: bool = False) -> list[Path]:
    cfg.raw.mkdir(parents=True, exist_ok=True)
    rutas = []
    for archivo in cfg.archivos:
        base = archivo.removesuffix(".zip").removesuffix(".csv")       # train_numeric
        existente = buscar_crudo(cfg.raw, base)
        if existente and not forzar:
            print(f"[descarga] ya existe {existente.name}, se omite")
            rutas.append(existente)
            continue
        # Kaggle lista el archivo como .csv.zip o .csv según la competencia: se prueban ambos.
        errores = []
        for nombre_kaggle in (archivo, archivo.removesuffix(".zip")):
            cmd = _comando_kaggle() + ["competitions", "download", cfg.competencia,
                                       "-f", nombre_kaggle, "-p", str(cfg.raw)]
            print(f"[descarga] kaggle {' '.join(cmd[1:])}")
            # utf-8 explícito: la barra de progreso de Kaggle trae caracteres que la
            # codificación por defecto de Windows (cp1252) no puede leer.
            r = subprocess.run(cmd, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            if r.returncode == 0:
                break
            errores.append((r.stderr or r.stdout).strip())
        else:
            msg = "\n".join(errores)
            if "403" in msg or "rules" in msg.lower():
                msg += ("\n-> Acepta las reglas en https://www.kaggle.com/competitions/"
                        f"{cfg.competencia}/rules con tu cuenta y vuelve a intentar.")
            if "401" in msg or "kaggle.json" in msg:
                msg += "\n-> Falta o es inválido el token en ~/.kaggle/kaggle.json."
            raise RuntimeError(msg)
        descargado = buscar_crudo(cfg.raw, base)
        if not descargado:
            raise FileNotFoundError(f"La descarga terminó pero no encuentro {base}.csv(.zip) en {cfg.raw}")
        rutas.append(descargado)

    manifiesto = cfg.resultados / "manifiesto_descarga.csv"
    manifiesto.parent.mkdir(parents=True, exist_ok=True)
    with open(manifiesto, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["archivo", "mb", "sha256", "fecha_verificacion"])
        for r in rutas:
            w.writerow([r.name, round(r.stat().st_size / 1024**2, 1), sha256(r),
                        datetime.now().isoformat(timespec="seconds")])
    print(f"[descarga] manifiesto en {manifiesto}")
    return rutas

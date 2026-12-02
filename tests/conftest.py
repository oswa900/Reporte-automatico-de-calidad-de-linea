from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from bosch_calidad.config import cargar_config


@pytest.fixture
def cfg(tmp_path: Path):
    """Config apuntando a una raíz temporal: las pruebas nunca tocan data/ real."""
    c = cargar_config(raiz=tmp_path)
    c.crear_directorios()
    return c


def escribir_zip(ruta: Path, texto: str) -> Path:
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(ruta.name.removesuffix(".zip"), texto)
    return ruta

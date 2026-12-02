"""Carga de config/config.toml y resolución de rutas.

Todas las rutas se resuelven contra una "raíz" para que el mismo código sirva
para el repo real, para las pruebas (raíz temporal) y para el Programador de
tareas de Windows (que arranca en otro directorio de trabajo).
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

RAIZ_REPO = Path(__file__).resolve().parents[2]


@dataclass
class Config:
    raiz: Path
    raw: Path
    bronze: Path
    silver: Path
    gold: Path
    warehouse: Path
    resultados: Path
    competencia: str
    archivos: list[str]
    block_size_mb: int = 32
    lote_filas: int = 50_000
    hilos_ingesta: bool = True
    filas_por_grupo: int = 25_000
    memory_limit: str = "3GB"
    threads: int = 4
    periodo_modo: str = "auto"
    unidades_por_semana_respaldo: float = 16.8
    reporte_salida: Path | None = None
    logs: Path | None = None
    semanas_tendencia: int = 12
    extra: dict = field(default_factory=dict)

    def crear_directorios(self) -> None:
        for p in (self.raw, self.bronze, self.silver, self.gold, self.resultados):
            p.mkdir(parents=True, exist_ok=True)
        self.warehouse.parent.mkdir(parents=True, exist_ok=True)


def cargar_config(ruta: Path | None = None, raiz: Path | None = None) -> Config:
    raiz = Path(raiz) if raiz else RAIZ_REPO
    ruta = Path(ruta) if ruta else RAIZ_REPO / "config" / "config.toml"
    with open(ruta, "rb") as f:
        c = tomllib.load(f)
    r = c["rutas"]
    return Config(
        raiz=raiz,
        raw=raiz / r["raw"],
        bronze=raiz / r["bronze"],
        silver=raiz / r["silver"],
        gold=raiz / r["gold"],
        warehouse=raiz / r["warehouse"],
        resultados=raiz / r["resultados"],
        competencia=c["kaggle"]["competencia"],
        archivos=list(c["kaggle"]["archivos"]),
        block_size_mb=int(c["ingesta"]["block_size_mb"]),
        lote_filas=int(c["ingesta"]["lote_filas"]),
        hilos_ingesta=bool(c["ingesta"].get("hilos", True)),
        filas_por_grupo=int(c["ingesta"].get("filas_por_grupo", 25_000)),
        memory_limit=str(c["duckdb"]["memory_limit"]),
        threads=int(c["duckdb"]["threads"]),
        periodo_modo=str(c["periodos"]["modo"]),
        unidades_por_semana_respaldo=float(c["periodos"]["unidades_por_semana_respaldo"]),
        reporte_salida=raiz / c.get("reporte", {}).get("salida", "data/reportes"),
        logs=raiz / c.get("reporte", {}).get("logs", "data/logs"),
        semanas_tendencia=int(c.get("reporte", {}).get("semanas_tendencia", 12)),
    )

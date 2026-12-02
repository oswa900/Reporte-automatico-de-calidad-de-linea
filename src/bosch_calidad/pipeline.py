"""Línea de comandos del pipeline.

    python -m bosch_calidad.pipeline descargar
    python -m bosch_calidad.pipeline ingesta      [--forzar]
    python -m bosch_calidad.pipeline transformar  [--forzar]
    python -m bosch_calidad.pipeline modelo
    python -m bosch_calidad.pipeline validar
    python -m bosch_calidad.pipeline servir --pg postgresql://usuario@host:5432/base   (o PG_URI)
    python -m bosch_calidad.pipeline todo         [--forzar]
    python -m bosch_calidad.pipeline todo --sintetico   # demo/CI con datos falsos

Cada paso guarda sus métricas (tiempo, RAM, filas, MB) en
resultados/metricas_ejecucion.csv. Si la validación encuentra errores, el proceso
termina con código 2 (compuerta de calidad: no se publica nada). Con --sintetico todo se escribe bajo
data/sintetico/ para que nunca se mezcle con resultados reales.
"""
from __future__ import annotations

import argparse
import sys

from .config import RAIZ_REPO, Config, cargar_config
from .descargar import buscar_crudo, descargar
from .ingesta import ingerir
from .medicion import Medicion, guardar
from .modelo import construir
from .transformar import transformar
from .validacion import hay_errores, validar

ORDEN = ["train_numeric", "train_date", "train_categorical"]


def paso_ingesta(cfg: Config, forzar: bool) -> list[Medicion]:
    out = []
    for nombre in ORDEN:
        zip_ = buscar_crudo(cfg.raw, nombre)
        if zip_ is None:
            print(f"[ingesta] no existe {nombre}.csv(.zip) en {cfg.raw}, se omite")
            continue
        m = ingerir(zip_, cfg.bronze, cfg.block_size_mb, forzar, hilos=cfg.hilos_ingesta,
                    filas_por_grupo=cfg.filas_por_grupo)
        print(f"[ingesta] {nombre}: {m.filas:,} filas, {m.segundos}s, pico {m.rss_pico_mb} MB. {m.nota}")
        out.append(m)
    return out


def paso_transformar(cfg: Config, forzar: bool) -> list[Medicion]:
    out = []
    for nombre in ORDEN:
        bronze = cfg.bronze / f"{nombre}.parquet"
        if not bronze.exists():
            continue
        m = transformar(bronze, cfg.silver, cfg.lote_filas, forzar)
        print(f"[transformar] {nombre}: {m.filas:,} filas pieza-estación, {m.segundos}s, "
              f"pico {m.rss_pico_mb} MB. {m.nota}")
        out.append(m)
    return out


def paso_modelo(cfg: Config) -> list[Medicion]:
    meds, est = construir(cfg)
    for m in meds:
        print(f"[modelo] {m.paso}: {m.filas:,} filas, {m.segundos}s, pico {m.rss_pico_mb} MB. {m.nota}")
    print(f"[modelo] periodo: {est.unidades_por_semana} unidades/semana ({est.metodo}). {est.detalle}")
    return meds


def paso_validar(cfg: Config) -> tuple[list[Medicion], bool]:
    hallazgos, m = validar(cfg)
    print(f"[validar] {m.nota}, {m.segundos}s, pico {m.rss_pico_mb} MB")
    for h in hallazgos:
        if h.resultado == "HALLAZGO":
            print(f"[validar]   {h.severidad.upper():11} {h.id_regla}: {h.descripcion} -> "
                  f"{h.n_afectados:,} de {h.n_revisados:,}. {h.ejemplo[:80]}")
    return [m], hay_errores(hallazgos)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="bosch-calidad", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paso", choices=["descargar", "ingesta", "transformar", "modelo", "validar", "servir", "todo"])
    ap.add_argument("--forzar", action="store_true", help="rehacer aunque ya existan salidas")
    ap.add_argument("--sintetico", action="store_true", help="usar datos sintéticos (demo/CI)")
    ap.add_argument("--pg", help="URI de PostgreSQL para el paso servir (por defecto, la variable PG_URI)")
    ap.add_argument("--detalle", action="store_true", help="servir también fact_pieza_estacion (millones de filas)")
    args = ap.parse_args(argv)

    if args.sintetico:
        from .sintetico import generar
        cfg = cargar_config(raiz=RAIZ_REPO / "data" / "sintetico")
        cfg.crear_directorios()
        if not (cfg.raw / "train_numeric.csv.zip").exists() or args.forzar:
            generar(cfg.raw)
            print(f"[sintetico] datos falsos generados en {cfg.raw}")
        args.forzar = True
    else:
        cfg = cargar_config()
        cfg.crear_directorios()

    from .medicion import estado_energia
    if estado_energia().startswith("batería"):
        print(f"[aviso] Equipo en {estado_energia()}: los tiempos medidos no son comparables "
              "con corridas conectadas a la corriente.")

    meds: list[Medicion] = []
    if args.paso == "descargar":
        if args.sintetico:
            print("[descarga] no aplica con --sintetico")
        else:
            descargar(cfg, args.forzar)
        return 0
    if args.paso in ("ingesta", "todo"):
        meds += paso_ingesta(cfg, args.forzar)
    if args.paso in ("transformar", "todo"):
        meds += paso_transformar(cfg, args.forzar)
    if args.paso in ("modelo", "todo"):
        meds += paso_modelo(cfg)
    if args.paso == "servir":
        import os

        from .servir import cargar_postgres
        uri = args.pg or os.environ.get("PG_URI")
        if not uri:
            print("[servir] falta la URI: usa --pg o la variable de entorno PG_URI")
            return 1
        res, m = cargar_postgres(cfg, uri, incluir_detalle=args.detalle)
        for t, c in res.tablas.items():
            print(f"[servir] {t}: {c['filas']:,} filas, concilia={c['concilia']}")
        print(f"[servir] KPI global DuckDB={res.kpi_duckdb} PostgreSQL={res.kpi_postgres}, {res.segundos}s "
              f"(COPY {res.fases.get('copy')}s, llaves {res.fases.get('llaves')}s)")
        meds.append(m)
    errores = False
    if args.paso in ("validar", "todo"):
        m, errores = paso_validar(cfg)
        meds += m
    for m in meds:
        if m.segundos > 10 and m.cpu_sobre_reloj < 0.5:
            print(f"[aviso] {m.paso} {m.archivo}: CPU/reloj = {m.cpu_sobre_reloj}. El proceso estuvo "
                  "en pausa (suspensión, disco o antivirus); su tiempo de reloj no es comparable.")
    if meds:
        guardar(meds, cfg.resultados / "metricas_ejecucion.csv")
        print(f"[metricas] {cfg.resultados / 'metricas_ejecucion.csv'}")
    if errores:
        print("[validar] COMPUERTA DE CALIDAD: hay errores; revisar resultados/registro_calidad_datos.csv")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

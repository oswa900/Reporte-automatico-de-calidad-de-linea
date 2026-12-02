"""Orquestación del reporte semanal: lo que ejecuta el Programador de tareas.

    python -m bosch_calidad.reporte                    # la siguiente semana pendiente
    python -m bosch_calidad.reporte --semana 42        # una semana concreta (re-ejecutable)
    python -m bosch_calidad.reporte --actualizar       # antes corre pipeline + compuerta de calidad
    python -m bosch_calidad.reporte --sin-dinamica     # sin Excel COM (por ejemplo, en Linux)
    python -m bosch_calidad.reporte --no-enviar        # genera archivos pero no envía ni guarda .eml

Simulación de la operación semanal: el dataset es histórico y no recibe datos
nuevos. data/reportes/estado.json guarda la última semana reportada; cada
ejecución sin --semana reporta la siguiente, como si hubiera pasado una semana.
Re-ejecutar una semana regenera sus archivos (idempotente).

Cada ejecución, exitosa o no, deja:
    data/logs/reporte.log               log detallado (rotativo)
    data/logs/ejecuciones.jsonl         una línea JSON por ejecución
    resultados/ejecuciones_reporte.csv  tiempos por paso (evidencia para la fase 7)
Si falla, se envía (o se guarda) una alerta y el proceso termina con código != 0,
lo que el Programador de tareas registra como "última ejecución: error".

Códigos de salida: 0 ok o sin semanas nuevas · 1 error · 2 compuerta de calidad cerrada.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
import time
import traceback
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from ..config import Config, cargar_config
from ..medicion import estado_energia
from .correo import ConfigCorreo, entregar, mensaje_alerta, mensaje_reporte
from .datos import cargar, semanas_reportables, serie_semanal
from .excel import construir_excel
from .pdf import construir_pdf
from .tabla_dinamica import agregar_tabla_dinamica

log = logging.getLogger("bosch_calidad.reporte")


class CompuertaCerrada(RuntimeError):
    """La validación de datos encontró errores: no se publica el reporte."""


def configurar_log(carpeta: Path) -> Path:
    carpeta.mkdir(parents=True, exist_ok=True)
    archivo = carpeta / "reporte.log"
    raiz = logging.getLogger("bosch_calidad")
    raiz.setLevel(logging.INFO)
    if not any(isinstance(h, RotatingFileHandler) and Path(h.baseFilename) == archivo.resolve() for h in raiz.handlers):
        h = RotatingFileHandler(archivo, maxBytes=1_000_000, backupCount=5, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
        raiz.addHandler(h)
        consola = logging.StreamHandler(sys.stdout)
        consola.setFormatter(logging.Formatter("[reporte] %(message)s"))
        raiz.addHandler(consola)
    return archivo


def _leer_estado(ruta: Path) -> dict:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _guardar_estado(ruta: Path, estado: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(estado, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ruta)


def siguiente_semana(cfg: Config, estado: dict) -> int | None:
    import duckdb
    con = duckdb.connect(str(cfg.warehouse), read_only=True)
    try:
        validas = semanas_reportables(serie_semanal(con))
    finally:
        con.close()
    ultima = estado.get("ultima_semana")
    pendientes = [k for k in validas if ultima is None or k > ultima]
    return pendientes[0] if pendientes else None


def _registrar(cfg: Config, reg: dict) -> None:
    cfg.logs.mkdir(parents=True, exist_ok=True)
    with open(cfg.logs / "ejecuciones.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(reg, ensure_ascii=False, default=str) + "\n")
    destino = cfg.resultados / "ejecuciones_reporte.csv"
    campos = ["inicio", "semana", "estado", "segundos_total", "s_actualizar", "s_datos", "s_excel", "s_tabla_dinamica",
              "s_pdf", "s_correo", "tabla_dinamica", "entrega", "energia", "error"]
    nuevo = not destino.exists()
    destino.parent.mkdir(parents=True, exist_ok=True)
    with open(destino, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore")
        if nuevo:
            w.writeheader()
        fila = {**reg, **{f"s_{k}": v for k, v in reg.get("pasos", {}).items()}}
        fila["entrega"] = (reg.get("entrega") or {}).get("modo", "")
        w.writerow(fila)


def ejecutar(cfg: Config, semana: int | None = None, actualizar: bool = False, dinamica: bool = True,
             enviar: bool = True, correo: ConfigCorreo | None = None) -> int:
    archivo_log = configurar_log(cfg.logs)
    correo = correo or ConfigCorreo.desde_entorno()
    t0 = time.perf_counter()
    reg = {"inicio": datetime.now().isoformat(timespec="seconds"), "semana": semana, "estado": "en curso",
           "pasos": {}, "energia": estado_energia(), "error": ""}

    def paso(nombre, funcion, *a, **k):
        t = time.perf_counter()
        resultado = funcion(*a, **k)
        reg["pasos"][nombre] = round(time.perf_counter() - t, 2)
        log.info("%s: %.2f s", nombre, reg["pasos"][nombre])
        return resultado

    codigo = 0
    try:
        if actualizar:
            def _actualizar():
                from ..pipeline import paso_ingesta, paso_modelo, paso_transformar, paso_validar
                paso_ingesta(cfg, False)
                paso_transformar(cfg, False)
                paso_modelo(cfg)
                _, errores = paso_validar(cfg)
                if errores:
                    raise CompuertaCerrada("La validación de datos encontró errores; ver resultados/registro_calidad_datos.csv")
            paso("actualizar", _actualizar)

        archivo_estado = cfg.reporte_salida / "estado.json"
        estado = _leer_estado(archivo_estado)
        automatica = semana is None
        if automatica:
            semana = siguiente_semana(cfg, estado)
            if semana is None:
                log.info("Sin semanas nuevas por reportar (última reportada: %s).", estado.get("ultima_semana"))
                reg["estado"] = "sin datos nuevos"
                return 0
        reg["semana"] = semana
        log.info("Reporte de la semana %s", semana)

        r = paso("datos", cargar, cfg.warehouse, semana, cfg.semanas_tendencia)
        carpeta = cfg.reporte_salida / f"semana_{semana:03d}"
        xlsx = carpeta / f"reporte_calidad_semana_{semana:03d}.xlsx"
        pdf = carpeta / f"reporte_calidad_semana_{semana:03d}.pdf"
        paso("excel", construir_excel, r, xlsx)
        if dinamica:
            res = paso("tabla_dinamica", agregar_tabla_dinamica, xlsx)
            reg["tabla_dinamica"] = res.get("tabla_dinamica", False)
            if not res.get("tabla_dinamica"):
                log.warning("Reporte sin tabla dinámica: %s", res.get("motivo"))
        else:
            reg["tabla_dinamica"] = False
        paso("pdf", construir_pdf, r, pdf)
        if enviar:
            msg = mensaje_reporte(r, correo, [xlsx, pdf])
            reg["entrega"] = paso("correo", entregar, msg, correo, cfg.reporte_salida / "bandeja_salida")
            log.info("Entrega: %s", reg["entrega"])
        if automatica:
            estado.update({"ultima_semana": semana, "actualizado": datetime.now().isoformat(timespec="seconds")})
            _guardar_estado(archivo_estado, estado)
        reg.update({"estado": "ok", "excel": str(xlsx), "pdf": str(pdf), "ppm": round(r.ppm, 1), "laney": r.laney.estado})
        log.info("Listo: %s y %s", xlsx.name, pdf.name)
    except Exception as e:  # noqa: BLE001 - toda falla termina en alerta + código de salida
        codigo = 2 if isinstance(e, CompuertaCerrada) else 1
        reg.update({"estado": "compuerta cerrada" if codigo == 2 else "error", "error": f"{type(e).__name__}: {e}"})
        log.error("Falló el reporte: %s", reg["error"])
        log.debug(traceback.format_exc())
        detalle = "\n".join(traceback.format_exc().strip().splitlines()[-8:])
        try:
            reg["alerta"] = entregar(mensaje_alerta(reg["error"], detalle, archivo_log, correo), correo,
                                     cfg.reporte_salida / "bandeja_salida", alerta=True)
            log.error("Alerta: %s", reg["alerta"])
        except Exception as e2:  # noqa: BLE001 - si ni la alerta sale, queda en el log
            log.critical("Tampoco se pudo entregar la alerta: %s", e2)
    finally:
        reg["segundos_total"] = round(time.perf_counter() - t0, 2)
        _registrar(cfg, reg)
    return codigo


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bosch_calidad.reporte", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--semana", type=int, help="semana a reportar (por defecto, la siguiente pendiente)")
    ap.add_argument("--actualizar", action="store_true", help="correr pipeline y compuerta de calidad antes")
    ap.add_argument("--sin-dinamica", action="store_true", help="no crear la tabla dinámica con Excel")
    ap.add_argument("--no-enviar", action="store_true", help="no enviar ni guardar el correo")
    ap.add_argument("--reiniciar", action="store_true", help="olvidar la última semana reportada")
    ap.add_argument("--historial-alertas", action="store_true",
                    help="escribir resultados/alertas_estacion_historico.csv (alertas por semana con y sin ajuste)")
    args = ap.parse_args(argv)
    cfg = cargar_config()
    if args.historial_alertas:
        from .datos import historial_alertas
        filas = historial_alertas(cfg.warehouse)
        destino = cfg.resultados / "alertas_estacion_historico.csv"
        with open(destino, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(filas[0]))
            w.writeheader()
            w.writerows(filas)
        print(f"[reporte] {destino}: {len(filas)} semanas, {sum(r['alertas_sin_ajuste'] for r in filas)} alertas sin ajuste, "
              f"{sum(r['alertas_con_ajuste'] for r in filas)} con ajuste")
        return 0
    if args.reiniciar:
        (cfg.reporte_salida / "estado.json").unlink(missing_ok=True)
    return ejecutar(cfg, args.semana, args.actualizar, not args.sin_dinamica, not args.no_enviar)


if __name__ == "__main__":
    sys.exit(main())

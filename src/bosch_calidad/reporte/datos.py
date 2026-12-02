"""Datos y KPIs de una semana, leídos del warehouse de DuckDB.

Decisión importante: los límites de control de la semana N se calculan SOLO con
las semanas 1..N. Así se comportaría el reporte en planta, donde no se conoce el
futuro. La vista SQL v_tendencia_laney usa toda la historia (vista retrospectiva);
una prueba verifica que ambas coinciden cuando N es la última semana.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

MIN_PIEZAS_SEMANA = 1000      # semanas con menos piezas (bordes del dataset) no se reportan
MIN_PIEZAS_ESTACION = 200     # debajo de esto la tasa de una estación en una semana es ruido
MIN_SEMANAS_HISTORIA = 8      # semanas con datos que necesita una estación para tener sus propios límites
Z95 = 1.96


@dataclass
class Laney:
    p_barra: float
    sigma_z: float
    lcs: float
    lci: float
    estado: str          # "arriba", "debajo" o "en control"


@dataclass
class ReporteSemana:
    semana: int
    etiqueta: str
    piezas: int
    fallas: int
    ppm: float
    ppm_anterior: float | None
    ppm_promedio_4: float | None
    laney: Laney
    tendencia: list[dict] = field(default_factory=list)       # últimas semanas: semana, piezas, fallas, ppm, lcs, lci, estado
    pareto: list[dict] = field(default_factory=list)          # ruta, piezas, fallas, ppm, pct, acumulado
    estaciones: list[dict] = field(default_factory=list)      # top por exceso de fallas en la semana
    datos_dinamica: list[dict] = field(default_factory=list)  # línea, estación, ruta, piezas, fallas (fuente de la tabla dinámica)
    calidad_datos: dict = field(default_factory=dict)         # resumen de la última validación

    semanas_disponibles: list[int] = field(default_factory=list)
    alertas_estacion: list[dict] = field(default_factory=list)  # estaciones arriba de SU límite de Laney

    @property
    def delta_ppm(self) -> float | None:
        return None if self.ppm_anterior is None else self.ppm - self.ppm_anterior


def laney_hasta(serie: list[tuple[int, int, int]], semana: int) -> Laney:
    """Carta p' de Laney con las semanas <= semana. serie: [(semana, piezas, fallas)] ordenada."""
    hist = [(k, n, f) for k, n, f in serie if k <= semana]
    if len(hist) < 2:
        raise ValueError("Laney necesita al menos 2 semanas de historia")
    p = sum(f for _, _, f in hist) / sum(n for _, n, _ in hist)
    z = [((f / n) - p) / math.sqrt(p * (1 - p) / n) for _, n, f in hist]
    sigma_z = sum(abs(b - a) for a, b in zip(z, z[1:], strict=False)) / (len(z) - 1) / 1.128
    _, n, f = hist[-1]
    sigma_i = math.sqrt(p * (1 - p) / n)
    lcs = p + 3 * sigma_i * sigma_z
    lci = max(0.0, p - 3 * sigma_i * sigma_z)
    tasa = f / n
    estado = "arriba" if tasa > lcs else "debajo" if tasa < lci else "en control"
    return Laney(p, sigma_z, lcs, lci, estado)


def alertas_por_estacion(series: dict[str, list[tuple[int, int, int]]], semana: int,
                         factor_planta: float = 1.0) -> list[dict]:
    """Estaciones que empeoraron MÁS que la planta esta semana.

    Cada estación se compara contra su propia historia (semanas <= semana) con la
    carta p' de Laney, pero su tasa esperada se ajusta por el movimiento de la planta:

        esperada = tasa histórica de la estación x factor_planta
        factor_planta = tasa de la planta esta semana / tasa histórica de la planta

    Sin el ajuste, una semana mala para toda la planta dispara decenas de alertas por
    la misma causa (medido: 181 alertas en el histórico contra 33 con ajuste). Con él,
    solo alerta la estación que se separó del resto.
    """
    alertas = []
    for nombre, serie in series.items():
        hist = [(k, n, f) for k, n, f in serie if k <= semana and n > 0]
        actual = next(((k, n, f) for k, n, f in hist if k == semana), None)
        if actual is None or actual[1] < MIN_PIEZAS_ESTACION or len(hist) < MIN_SEMANAS_HISTORIA:
            continue
        p = sum(f for _, _, f in hist) / sum(n for _, n, _ in hist)
        if p <= 0 or p >= 1:
            continue
        lan = laney_hasta(hist, semana)
        _, n, f = actual
        esperada = min(0.999, p * factor_planta)
        lcs = esperada + 3 * math.sqrt(esperada * (1 - esperada) / n) * lan.sigma_z
        if f / n > lcs:
            alertas.append({"estacion": nombre, "piezas": n, "fallas": f, "ppm": 1e6 * f / n,
                            "ppm_historico": 1e6 * p, "ppm_esperado": 1e6 * esperada, "ppm_lcs": 1e6 * lcs,
                            "veces_su_historia": (f / n) / p, "veces_esperado": (f / n) / esperada,
                            "semanas_historia": len(hist)})
    return sorted(alertas, key=lambda a: a["veces_esperado"], reverse=True)


def resumir_alertas(alertas: list[dict], umbral_grupo: int = 4) -> list[str]:
    """Una línea por alerta, pero si una línea tiene umbral_grupo o más estaciones
    alertando a la vez, se resume en una sola (es un evento de esa línea o rama)."""
    por_linea: dict[str, list[dict]] = {}
    for a in alertas:
        por_linea.setdefault(a["estacion"].split("_")[0], []).append(a)
    lineas = []
    for linea, grupo in por_linea.items():
        if len(grupo) >= umbral_grupo:
            nombres = sorted(a["estacion"].split("_")[1] for a in grupo)
            lineas.append(f"{linea}: {len(grupo)} estaciones a la vez ({', '.join(nombres)}). Revisar la línea o la rama.")
        else:
            lineas += [f"{a['estacion']}: {a['ppm']:,.0f} PPM, {a['veces_esperado']:.1f} veces lo esperado "
                       f"({a['ppm_esperado']:,.0f} con el ajuste de la planta)" for a in grupo]
    return lineas


def wilson_inferior(f: int, n: int, z: float = Z95) -> float:
    if n == 0:
        return 0.0
    p = f / n
    centro = (p + z * z / (2 * n)) / (1 + z * z / n)
    medio = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centro - medio


def serie_semanal(con: duckdb.DuckDBPyConnection) -> list[tuple[int, int, int]]:
    return [tuple(r) for r in con.execute("""
        SELECT periodo_key, COUNT(*)::BIGINT, SUM(falla)::BIGINT FROM fact_pieza
        WHERE periodo_key > 0 GROUP BY 1 ORDER BY 1""").fetchall()]


def semanas_reportables(serie: list[tuple[int, int, int]]) -> list[int]:
    return [k for k, n, _ in serie if n >= MIN_PIEZAS_SEMANA]


def historial_alertas(warehouse: Path) -> list[dict]:
    """Para cada semana reportable: cuántas estaciones alertan con y sin el ajuste de la planta.

    Es la evidencia de por qué el reporte ajusta por la planta (resultados/alertas_estacion_historico.csv).
    """
    con = duckdb.connect(str(warehouse), read_only=True)
    try:
        serie = serie_semanal(con)
        series_est: dict[str, list[tuple[int, int, int]]] = {}
        for nombre, k, en, ef in con.execute("""
                SELECT d.estacion_completa, a.periodo_key, SUM(a.n_piezas)::BIGINT, SUM(a.n_fallas)::BIGINT
                FROM agg_estacion_periodo_ruta a JOIN dim_estacion d USING (estacion_key)
                WHERE a.periodo_key > 0 GROUP BY 1, 2 ORDER BY 1, 2""").fetchall():
            series_est.setdefault(nombre, []).append((k, en, ef))
    finally:
        con.close()
    filas = []
    for semana in semanas_reportables(serie):
        hist = [x for x in serie if x[0] <= semana]
        tasa_hist = sum(x[2] for x in hist) / sum(x[1] for x in hist)
        n, f = next((x[1], x[2]) for x in serie if x[0] == semana)
        factor = (f / n) / tasa_hist if tasa_hist else 1.0
        sin = alertas_por_estacion(series_est, semana, 1.0)
        con_ajuste = alertas_por_estacion(series_est, semana, factor)
        filas.append({"semana": semana, "ppm": round(1e6 * f / n, 1), "factor_planta": round(factor, 3),
                      "alertas_sin_ajuste": len(sin), "alertas_con_ajuste": len(con_ajuste),
                      "estaciones_con_ajuste": " ".join(a["estacion"] for a in con_ajuste)})
    return filas


def cargar(warehouse: Path, semana: int, semanas_tendencia: int = 12) -> ReporteSemana:
    con = duckdb.connect(str(warehouse), read_only=True)
    try:
        serie = serie_semanal(con)
        validas = semanas_reportables(serie)
        if semana not in validas:
            raise ValueError(f"La semana {semana} no es reportable (menos de {MIN_PIEZAS_SEMANA} piezas o fuera de rango)")
        por_k = {k: (n, f) for k, n, f in serie}
        n, f = por_k[semana]
        anteriores = [k for k in validas if k < semana]
        ppm_ant = 1e6 * por_k[anteriores[-1]][1] / por_k[anteriores[-1]][0] if anteriores else None
        ult4 = anteriores[-4:]
        ppm_4 = (1e6 * sum(por_k[k][1] for k in ult4) / sum(por_k[k][0] for k in ult4)) if ult4 else None
        lan = laney_hasta(serie, semana) if semana > serie[0][0] else Laney(f / n, 1.0, 1.0, 0.0, "sin historia")

        tendencia = []
        for k in [k for k in validas if k <= semana][-semanas_tendencia:]:
            kn, kf = por_k[k]
            lk = laney_hasta(serie, k) if k > serie[0][0] else None
            tendencia.append({"semana": k, "piezas": kn, "fallas": kf, "ppm": 1e6 * kf / kn,
                              "lcs": 1e6 * lk.lcs if lk else None, "lci": 1e6 * lk.lci if lk else None,
                              "estado": lk.estado if lk else "sin historia"})

        pareto_rows = con.execute("""
            SELECT r.ruta, COUNT(*) AS piezas, SUM(p.falla)::BIGINT AS fallas
            FROM fact_pieza p JOIN dim_ruta r USING (ruta_key)
            WHERE p.periodo_key = ? GROUP BY r.ruta ORDER BY fallas DESC, piezas DESC""", [semana]).fetchall()
        total_f = sum(r[2] for r in pareto_rows) or 1
        acum, pareto = 0, []
        for ruta, pn, pf in pareto_rows:
            acum += pf
            pareto.append({"ruta": ruta, "piezas": pn, "fallas": pf, "ppm": 1e6 * pf / pn,
                           "pct": 100 * pf / total_f, "acumulado": 100 * acum / total_f})

        tasa = f / n
        est_rows = con.execute("""
            SELECT d.estacion_completa, l.linea, SUM(a.n_piezas)::BIGINT, SUM(a.n_fallas)::BIGINT
            FROM agg_estacion_periodo_ruta a JOIN dim_estacion d USING (estacion_key) JOIN dim_linea l USING (linea_key)
            WHERE a.periodo_key = ? GROUP BY 1, 2""", [semana]).fetchall()
        estaciones = []
        for nombre, linea, en, ef in est_rows:
            if en < MIN_PIEZAS_ESTACION:
                continue
            esperadas = en * tasa
            li = wilson_inferior(ef, en)
            estaciones.append({"estacion": nombre, "linea": linea, "piezas": en, "fallas": ef,
                               "ppm": 1e6 * ef / en, "esperadas": esperadas, "exceso": ef - esperadas,
                               "lift": (ef / en) / tasa if tasa else 0.0, "senal": li > tasa})
        estaciones.sort(key=lambda r: r["exceso"], reverse=True)

        dinamica = [{"linea": r[0], "estacion": r[1], "ruta": r[2], "piezas": r[3], "fallas": r[4]}
                    for r in con.execute("""
            SELECT l.linea, d.estacion_completa, r.ruta, SUM(a.n_piezas)::BIGINT, SUM(a.n_fallas)::BIGINT
            FROM agg_estacion_periodo_ruta a
            JOIN dim_estacion d USING (estacion_key) JOIN dim_linea l USING (linea_key) JOIN dim_ruta r USING (ruta_key)
            WHERE a.periodo_key = ? GROUP BY 1, 2, 3 ORDER BY 1, 2, 3""", [semana]).fetchall()]

        series_est: dict[str, list[tuple[int, int, int]]] = {}
        for nombre, k, en, ef in con.execute("""
                SELECT d.estacion_completa, a.periodo_key, SUM(a.n_piezas)::BIGINT, SUM(a.n_fallas)::BIGINT
                FROM agg_estacion_periodo_ruta a JOIN dim_estacion d USING (estacion_key)
                WHERE a.periodo_key BETWEEN 1 AND ? GROUP BY 1, 2 ORDER BY 1, 2""", [semana]).fetchall():
            series_est.setdefault(nombre, []).append((k, en, ef))
        hist_planta = [(k, kn, kf) for k, kn, kf in serie if k <= semana]
        tasa_hist_planta = sum(x[2] for x in hist_planta) / sum(x[1] for x in hist_planta)
        alertas = alertas_por_estacion(series_est, semana, (f / n) / tasa_hist_planta if tasa_hist_planta else 1.0)

        dq = {}
        if con.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'dq_registro'").fetchone()[0]:
            fila_dq = con.execute("""
                SELECT COUNT(*),
                       COUNT(*) FILTER (WHERE severidad = 'error' AND resultado = 'HALLAZGO'),
                       COUNT(*) FILTER (WHERE severidad = 'advertencia' AND resultado = 'HALLAZGO'),
                       MAX(fecha_ejecucion) FROM dq_registro""").fetchone()
            dq = dict(zip(["reglas", "errores", "advertencias", "fecha"], fila_dq, strict=True))
        etiqueta = con.execute("SELECT periodo FROM dim_periodo WHERE periodo_key = ?", [semana]).fetchone()[0]
    finally:
        con.close()

    return ReporteSemana(semana, etiqueta, n, f, 1e6 * f / n, ppm_ant, ppm_4, lan, tendencia, pareto,
                         estaciones[:10], dinamica, dq, validas, alertas_estacion=alertas)

"""PDF del reporte semanal con matplotlib (dos páginas A4 horizontales).

Página 1: KPIs de la semana, tendencia con límites de Laney y Pareto por ruta.
Página 2: estaciones con más fallas de las esperadas y calidad de datos.

Se genera con matplotlib y no con Excel para que funcione en cualquier equipo
(también en CI) y siempre igual. El backend "Agg" no necesita pantalla, así
que corre desde el Programador de tareas.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402

from .datos import ReporteSemana, resumir_alertas  # noqa: E402

TINTA, GRIS, REJILLA = "#121a22", "#4b5866", "#e7ebef"
AZUL, NARANJA, APAGADO = "#257de0", "#f47230", "#b6c0ca"
A4_H = (11.69, 8.27)


def _fmt(n: float, d: int = 0) -> str:
    return f"{n:,.{d}f}"


def _estilo(ax) -> None:
    for lado in ("top", "right"):
        ax.spines[lado].set_visible(False)
    for lado in ("left", "bottom"):
        ax.spines[lado].set_color("#d2d9e0")
    ax.tick_params(colors=GRIS, labelsize=8)
    ax.grid(axis="y", color=REJILLA, linewidth=0.8)
    ax.set_axisbelow(True)


def _kpi(fig, x: float, y: float, etiqueta: str, valor: str, nota: str = "") -> None:
    fig.text(x, y + 0.045, etiqueta, fontsize=8.5, color=GRIS)
    fig.text(x, y, valor, fontsize=19 if len(valor) <= 12 else 15, color=TINTA, fontweight="bold")
    if nota:
        fig.text(x, y - 0.03, nota, fontsize=8, color=GRIS)


def construir_pdf(r: ReporteSemana, destino: Path) -> Path:
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.family": "DejaVu Sans", "axes.titlesize": 10, "axes.titleweight": "bold",
                         "axes.titlecolor": TINTA, "axes.titlelocation": "left"})
    temporal = destino.with_suffix(".tmp.pdf")
    with PdfPages(temporal) as pdf:
        # ---------------- Página 1 ----------------
        fig = plt.figure(figsize=A4_H)
        fig.text(0.05, 0.93, f"Reporte semanal de calidad · {r.etiqueta}", fontsize=17, fontweight="bold", color=TINTA)
        fig.text(0.05, 0.895, "Dataset Bosch Production Line Performance (Kaggle). Semanas estimadas a partir de fechas "
                              "anonimizadas. Fallas en la inspección final.", fontsize=8.5, color=GRIS)
        delta = r.delta_ppm
        estado = {"arriba": "Fuera, arriba", "debajo": "Fuera, abajo",
                  "en control": "En control", "sin historia": "Sin historia"}[r.laney.estado]
        _kpi(fig, 0.05, 0.80, "PPM de la semana", _fmt(r.ppm),
             f"{'+' if delta and delta > 0 else ''}{_fmt(delta)} vs semana anterior" if delta is not None else "")
        _kpi(fig, 0.25, 0.80, "Piezas", _fmt(r.piezas))
        _kpi(fig, 0.40, 0.80, "Fallas", _fmt(r.fallas), f"{100 * r.fallas / r.piezas:.3f} %")
        _kpi(fig, 0.55, 0.80, "Promedio 4 semanas", _fmt(r.ppm_promedio_4) if r.ppm_promedio_4 else "-", "PPM")
        _kpi(fig, 0.73, 0.80, "Carta p′ de Laney", estado,
             "" if r.laney.estado == "sin historia" else f"LCS {_fmt(1e6 * r.laney.lcs)} PPM · σz {r.laney.sigma_z:.2f}")

        ax = fig.add_axes([0.06, 0.12, 0.52, 0.56])
        sem = [t["semana"] for t in r.tendencia]
        ax.plot(sem, [t["ppm"] for t in r.tendencia], color=AZUL, linewidth=2, marker="o", markersize=3.5, label="PPM")
        lcs = [(t["semana"], t["lcs"]) for t in r.tendencia if t["lcs"] is not None]
        if lcs:
            ax.step([s for s, _ in lcs], [v for _, v in lcs], where="mid", color="#7a8794", linewidth=1, label="Límites de Laney")
            ax.step([t["semana"] for t in r.tendencia if t["lci"] is not None],
                    [t["lci"] for t in r.tendencia if t["lci"] is not None], where="mid", color="#7a8794", linewidth=1)
        fuera = [t for t in r.tendencia if t["estado"] in ("arriba", "debajo")]
        if fuera:
            ax.scatter([t["semana"] for t in fuera], [t["ppm"] for t in fuera], marker="D", s=40, color=NARANJA,
                       zorder=3, label="Fuera de control")
        ax.scatter([r.semana], [r.ppm], s=90, facecolor="none", edgecolor=TINTA, linewidth=1.5, zorder=4)
        ax.annotate(f"Sem {r.semana}: {_fmt(r.ppm)}", (r.semana, r.ppm), textcoords="offset points", xytext=(-10, 12),
                    ha="right", fontsize=8, color=TINTA)
        ax.set_title(f"PPM de las últimas {len(sem)} semanas estimadas", pad=22)
        ax.legend(frameon=False, fontsize=8, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, borderaxespad=0.2)
        _estilo(ax)

        ax2 = fig.add_axes([0.66, 0.12, 0.30, 0.56])
        top = r.pareto[:6]
        rutas = [p["ruta"] for p in top][::-1]
        ax2.barh(rutas, [p["fallas"] for p in top][::-1], color=AZUL, height=0.55)
        for i, p in enumerate(top[::-1]):
            ax2.text(p["fallas"], i, f"  {p['fallas']} · {p['pct']:.0f} %", va="center", fontsize=8, color=TINTA)
        ax2.set_xlim(0, max([p["fallas"] for p in top] + [1]) * 1.35)
        ax2.set_title("Fallas por ruta en la semana", pad=22)
        _estilo(ax2)
        ax2.grid(axis="x", color=REJILLA)
        ax2.grid(axis="y", visible=False)
        fig.text(0.05, 0.03, "Página 1 de 2 · Generado automáticamente por bosch_calidad.reporte", fontsize=7.5, color=GRIS)
        pdf.savefig(fig)
        plt.close(fig)

        # ---------------- Página 2 ----------------
        fig = plt.figure(figsize=A4_H)
        fig.text(0.05, 0.93, "Estaciones con más fallas de las esperadas", fontsize=15, fontweight="bold", color=TINTA)
        fig.text(0.05, 0.895, "Esperadas = piezas de la estación × tasa de falla de la semana. Señal = límite inferior de "
                              "Wilson al 95 % arriba de esa tasa. Es asociación, no causa.", fontsize=8.5, color=GRIS)
        ax = fig.add_axes([0.05, 0.40, 0.90, 0.46])
        ax.axis("off")
        cab = ["Estación", "Piezas", "Fallas", "Esperadas", "Exceso", "Veces la tasa", "Señal"]
        filas = [[e["estacion"], _fmt(e["piezas"]), _fmt(e["fallas"]), _fmt(e["esperadas"], 1), f"{e['exceso']:+.1f}",
                  f"{e['lift']:.2f}×", "sí" if e["senal"] else "no"] for e in r.estaciones] or [["Sin estaciones con volumen suficiente"] + [""] * 6]
        t = ax.table(cellText=filas, colLabels=cab, loc="upper left", cellLoc="right", colLoc="right")
        t.auto_set_font_size(False)
        t.set_fontsize(9)
        t.scale(1, 1.45)
        for (fila, col), celda in t.get_celld().items():
            celda.set_edgecolor("#d2d9e0")
            celda.set_linewidth(0.6)
            if col == 0:
                celda.set_text_props(ha="left")
            if fila == 0:
                celda.set_facecolor(REJILLA)
                celda.set_text_props(fontweight="bold", color=TINTA)
            elif col == 6 and celda.get_text().get_text() == "sí":
                celda.set_facecolor("#f8d7d3")
        dq = r.calidad_datos
        texto = (f"Calidad de datos: {dq.get('reglas')} reglas revisadas, {dq.get('errores')} errores y "
                 f"{dq.get('advertencias')} advertencias en la validación del {str(dq.get('fecha'))[:16].replace('T', ' ')}." if dq
                 else "Calidad de datos: sin registro de validación en el warehouse.")
        if r.alertas_estacion:
            fig.text(0.05, 0.37, "Alerta temprana: estaciones que empeoraron más que la planta", fontsize=10.5,
                     fontweight="bold", color=TINTA)
            for i, linea in enumerate(resumir_alertas(r.alertas_estacion)[:4]):
                fig.text(0.07, 0.345 - i * 0.022, "• " + linea, fontsize=9, color=TINTA)
        else:
            fig.text(0.05, 0.37, "Alerta temprana: ninguna estación empeoró más que la planta esta semana.",
                     fontsize=10, color=TINTA)
        fig.text(0.05, 0.22, texto, fontsize=10, color=TINTA)
        fig.text(0.05, 0.18, "El detalle por línea, estación y ruta está en la tabla dinámica del Excel adjunto.",
                 fontsize=9, color=GRIS)
        fig.text(0.05, 0.03, "Página 2 de 2 · Generado automáticamente por bosch_calidad.reporte", fontsize=7.5, color=GRIS)
        pdf.savefig(fig)
        plt.close(fig)
        info = pdf.infodict()
        info["Title"] = f"Reporte semanal de calidad {r.etiqueta}"
        info["Author"] = "bosch_calidad.reporte"
    temporal.replace(destino)
    return destino

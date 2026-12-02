"""Libro de Excel del reporte semanal (openpyxl).

Hojas:
    Resumen      KPIs con fórmulas vivas (PPM, % falla y variación se calculan en Excel)
    Tendencia    PPM de las últimas semanas con límites de Laney y gráfica de líneas nativa
    Pareto       fallas por ruta con % acumulado y gráfica de barras nativa
    Estaciones   estaciones con más fallas de las esperadas, con barras de datos y semáforo
    Datos        detalle línea x estación x ruta como Tabla de Excel ("tbl_datos"),
                 fuente de la tabla dinámica que agrega tabla_dinamica.py

Por qué fórmulas y no valores: quien recibe el reporte puede auditar cada número
desde Excel. Si cambia un dato de origen, el KPI se recalcula.
"""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.formatting.rule import CellIsRule, DataBarRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from .datos import ReporteSemana

TINTA = "121A22"
GRIS = "4B5866"
AZUL = "257DE0"
NARANJA = "F47230"
FONDO_CAB = "E7EBEF"
ROJO_SUAVE = "F8D7D3"
VERDE_SUAVE = "D7F0DC"
AMBAR_SUAVE = "FDEFC8"

TITULO = Font(name="Calibri", size=18, bold=True, color=TINTA)
SUBTITULO = Font(name="Calibri", size=11, color=GRIS)
CAB = Font(name="Calibri", size=10, bold=True, color=TINTA)
NORMAL = Font(name="Calibri", size=11, color=TINTA)
GRANDE = Font(name="Calibri", size=20, bold=True, color=TINTA)
LINEA = Border(bottom=Side(style="thin", color="D2D9E0"))
RELLENO_CAB = PatternFill("solid", fgColor=FONDO_CAB)


def _cabecera(ws, fila: int, columnas: list[str], anchos: list[int] | None = None) -> None:
    for i, c in enumerate(columnas, start=1):
        cel = ws.cell(row=fila, column=i, value=c)
        cel.font, cel.fill, cel.border = CAB, RELLENO_CAB, LINEA
        cel.alignment = Alignment(horizontal="left" if i == 1 else "right", vertical="center")
    if anchos:
        for i, w in enumerate(anchos, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w


def _hoja_resumen(wb: Workbook, r: ReporteSemana) -> None:
    ws = wb.active
    ws.title = "Resumen"
    ws.sheet_view.showGridLines = False
    ws["A1"] = f"Reporte semanal de calidad · {r.etiqueta}"
    ws["A1"].font = TITULO
    ws["A2"] = ("Dataset Bosch Production Line Performance (Kaggle). Semanas estimadas a partir de fechas anonimizadas. "
                "Fallas en la inspección final.")
    ws["A2"].font = SUBTITULO
    sin_hist = r.laney.estado == "sin historia"
    filas = [
        ("Piezas procesadas", r.piezas, "#,##0"),
        ("Piezas con falla", r.fallas, "#,##0"),
        ("PPM", "=B6/B5*1000000", "#,##0"),
        ("% falla", "=B6/B5", "0.000%"),
        ("PPM semana anterior", round(r.ppm_anterior, 1) if r.ppm_anterior is not None else None, "#,##0"),
        ("Variación vs semana anterior", "=IF(B9=\"\",\"\",B7-B9)", "+#,##0;-#,##0;0"),
        ("PPM promedio últimas 4 semanas", round(r.ppm_promedio_4, 1) if r.ppm_promedio_4 is not None else None, "#,##0"),
        ("Límite superior de Laney (PPM)", None if sin_hist else round(1e6 * r.laney.lcs, 1), "#,##0"),
        ("Límite inferior de Laney (PPM)", None if sin_hist else round(1e6 * r.laney.lci, 1), "#,##0"),
        ("sigma_z de Laney", None if sin_hist else round(r.laney.sigma_z, 3), "0.000"),
        ("Estado de la semana", "=IF(B12=\"\",\"Sin historia\",IF(B7>B12,\"Arriba del límite\",IF(B7<B13,\"Debajo del límite\",\"En control\")))", None),
    ]
    _cabecera(ws, 4, ["Indicador", "Valor"], [36, 20])
    for i, (nombre, valor, formato) in enumerate(filas, start=5):
        ws.cell(row=i, column=1, value=nombre).font = NORMAL
        c = ws.cell(row=i, column=2, value=valor)
        c.font = GRANDE if nombre == "PPM" else NORMAL
        c.alignment = Alignment(horizontal="right")
        if formato:
            c.number_format = formato
        for col in (1, 2):
            ws.cell(row=i, column=col).border = LINEA
    # Semáforo del estado
    ws.conditional_formatting.add("B15", FormulaRule(formula=['B15="Arriba del límite"'], fill=PatternFill("solid", fgColor=ROJO_SUAVE)))
    ws.conditional_formatting.add("B15", FormulaRule(formula=['B15="En control"'], fill=PatternFill("solid", fgColor=VERDE_SUAVE)))
    ws.conditional_formatting.add("B15", FormulaRule(formula=['B15="Debajo del límite"'], fill=PatternFill("solid", fgColor=AMBAR_SUAVE)))
    ws.conditional_formatting.add("B10", CellIsRule(operator="greaterThan", formula=["0"], font=Font(color="B42318")))

    dq = r.calidad_datos
    ws["A18"] = "Calidad de datos (última validación)"
    ws["A18"].font = CAB
    if dq:
        for fila, (nombre, valor) in enumerate([("Reglas revisadas", dq.get("reglas")), ("Errores", dq.get("errores")),
                                                 ("Advertencias", dq.get("advertencias")),
                                                 ("Fecha", str(dq.get("fecha")))], start=19):
            ws.cell(row=fila, column=1, value=nombre)
            ws.cell(row=fila, column=2, value=valor)
        ws.conditional_formatting.add("B20", CellIsRule(operator="greaterThan", formula=["0"], fill=PatternFill("solid", fgColor=ROJO_SUAVE)))
    else:
        ws["A19"] = "Sin registro de validación en el warehouse"
    ws["A24"] = ("Las métricas por estación son asociaciones: el dataset solo registra la inspección final. "
                 "La tabla dinámica está en la hoja Dinámica.")
    ws["A24"].font = SUBTITULO
    ws.freeze_panes = "A5"


def _hoja_tendencia(wb: Workbook, r: ReporteSemana) -> None:
    ws = wb.create_sheet("Tendencia")
    _cabecera(ws, 1, ["Semana", "Piezas", "Fallas", "PPM", "LCS Laney", "LCI Laney", "Estado"], [10, 12, 10, 12, 12, 12, 16])
    for i, t in enumerate(r.tendencia, start=2):
        ws.cell(row=i, column=1, value=t["semana"])
        ws.cell(row=i, column=2, value=t["piezas"]).number_format = "#,##0"
        ws.cell(row=i, column=3, value=t["fallas"]).number_format = "#,##0"
        ws.cell(row=i, column=4, value=f"=C{i}/B{i}*1000000").number_format = "#,##0"
        ws.cell(row=i, column=5, value=round(t["lcs"], 1) if t["lcs"] is not None else None).number_format = "#,##0"
        ws.cell(row=i, column=6, value=round(t["lci"], 1) if t["lci"] is not None else None).number_format = "#,##0"
        ws.cell(row=i, column=7, value=t["estado"])
    fin = 1 + len(r.tendencia)
    ws.conditional_formatting.add(f"G2:G{fin}", FormulaRule(formula=['G2="arriba"'], fill=PatternFill("solid", fgColor=ROJO_SUAVE)))
    graf = LineChart()
    graf.title = "PPM semanal y límites de Laney"
    graf.y_axis.title = "PPM"
    graf.x_axis.title = "Semana"
    graf.height, graf.width = 9, 20
    graf.add_data(Reference(ws, min_col=4, max_col=6, min_row=1, max_row=fin), titles_from_data=True)
    graf.set_categories(Reference(ws, min_col=1, min_row=2, max_row=fin))
    colores = [AZUL, "7A8794", "7A8794"]
    for serie, color in zip(graf.series, colores, strict=True):
        serie.graphicalProperties.line.solidFill = color
        serie.graphicalProperties.line.width = 22000 if color == AZUL else 12000
        serie.smooth = False
    ws.add_chart(graf, "I2")
    ws.freeze_panes = "A2"


def _hoja_pareto(wb: Workbook, r: ReporteSemana) -> None:
    ws = wb.create_sheet("Pareto")
    _cabecera(ws, 1, ["Ruta", "Piezas", "Fallas", "PPM", "% de fallas", "% acumulado"], [16, 12, 10, 12, 12, 12])
    for i, p in enumerate(r.pareto, start=2):
        ws.cell(row=i, column=1, value=p["ruta"])
        ws.cell(row=i, column=2, value=p["piezas"]).number_format = "#,##0"
        ws.cell(row=i, column=3, value=p["fallas"]).number_format = "#,##0"
        ws.cell(row=i, column=4, value=f"=C{i}/B{i}*1000000").number_format = "#,##0"
        ws.cell(row=i, column=5, value=f"=C{i}/SUM($C$2:$C${1 + len(r.pareto)})").number_format = "0.0%"
        ws.cell(row=i, column=6, value=f"=SUM($C$2:C{i})/SUM($C$2:$C${1 + len(r.pareto)})").number_format = "0.0%"
    fin = 1 + len(r.pareto)
    ws.conditional_formatting.add(f"C2:C{fin}", DataBarRule(start_type="num", start_value=0, end_type="max", color=AZUL))
    graf = BarChart()
    graf.title = "Fallas por ruta"
    graf.y_axis.title = "Fallas"
    graf.height, graf.width = 8, 16
    graf.add_data(Reference(ws, min_col=3, min_row=1, max_row=fin), titles_from_data=True)
    graf.set_categories(Reference(ws, min_col=1, min_row=2, max_row=fin))
    graf.series[0].graphicalProperties.solidFill = AZUL
    graf.legend = None
    ws.add_chart(graf, "H2")


def _hoja_estaciones(wb: Workbook, r: ReporteSemana) -> None:
    ws = wb.create_sheet("Estaciones")
    _cabecera(ws, 1, ["Estación", "Línea", "Piezas", "Fallas", "Esperadas", "Exceso", "Veces la tasa", "Señal"],
              [14, 8, 12, 10, 12, 10, 14, 8])
    for i, e in enumerate(r.estaciones, start=2):
        ws.cell(row=i, column=1, value=e["estacion"])
        ws.cell(row=i, column=2, value=e["linea"])
        ws.cell(row=i, column=3, value=e["piezas"]).number_format = "#,##0"
        ws.cell(row=i, column=4, value=e["fallas"]).number_format = "#,##0"
        ws.cell(row=i, column=5, value=round(e["esperadas"], 2)).number_format = "#,##0.0"
        ws.cell(row=i, column=6, value=f"=D{i}-E{i}").number_format = "+#,##0.0;-#,##0.0;0"
        ws.cell(row=i, column=7, value=round(e["lift"], 3)).number_format = '0.00"×"'
        ws.cell(row=i, column=8, value="sí" if e["senal"] else "no")
    fin = max(2, 1 + len(r.estaciones))
    ws.conditional_formatting.add(f"F2:F{fin}", DataBarRule(start_type="num", start_value=0, end_type="max", color=NARANJA))
    ws.conditional_formatting.add(f"H2:H{fin}", FormulaRule(formula=['H2="sí"'], fill=PatternFill("solid", fgColor=ROJO_SUAVE)))
    ws.cell(row=fin + 2, column=1, value=("Estaciones con al menos 200 piezas en la semana. Esperadas = piezas × tasa de falla de la semana. "
                                          "Señal = límite inferior de Wilson al 95 % sobre la tasa de la semana.")).font = SUBTITULO


def _hoja_alertas(wb: Workbook, r: ReporteSemana) -> None:
    ws = wb.create_sheet("Alertas")
    ws["A1"] = "Alerta temprana: estaciones que empeoraron más que la planta esta semana"
    ws["A1"].font = CAB
    ws["A2"] = ("Esperado = tasa histórica de la estación × (tasa de la planta esta semana / su tasa histórica). "
                "Límite con la carta p' de Laney de la estación. Mínimo 200 piezas en la semana y 8 semanas de historia.")
    ws["A2"].font = SUBTITULO
    _cabecera(ws, 4, ["Estación", "Piezas", "Fallas", "PPM semana", "PPM esperado", "LCS ajustado",
                      "Veces lo esperado", "PPM histórico"], [14, 10, 10, 12, 14, 14, 16, 14])
    if not r.alertas_estacion:
        ws.cell(row=5, column=1, value="Ninguna estación empeoró más que la planta esta semana.").font = NORMAL
        return
    for i, a in enumerate(r.alertas_estacion, start=5):
        ws.cell(row=i, column=1, value=a["estacion"])
        ws.cell(row=i, column=2, value=a["piezas"]).number_format = "#,##0"
        ws.cell(row=i, column=3, value=a["fallas"]).number_format = "#,##0"
        ws.cell(row=i, column=4, value=f"=C{i}/B{i}*1000000").number_format = "#,##0"
        ws.cell(row=i, column=5, value=round(a["ppm_esperado"], 1)).number_format = "#,##0"
        ws.cell(row=i, column=6, value=round(a["ppm_lcs"], 1)).number_format = "#,##0"
        ws.cell(row=i, column=7, value=f"=D{i}/E{i}").number_format = '0.00"×"'
        ws.cell(row=i, column=8, value=round(a["ppm_historico"], 1)).number_format = "#,##0"
    fin = 4 + len(r.alertas_estacion)
    ws.conditional_formatting.add(f"G5:G{fin}", DataBarRule(start_type="num", start_value=0, end_type="max", color=NARANJA))


def _hoja_datos(wb: Workbook, r: ReporteSemana) -> str:
    ws = wb.create_sheet("Datos")
    columnas = ["Línea", "Estación", "Ruta", "Piezas", "Fallas"]
    _cabecera(ws, 1, columnas, [8, 14, 16, 12, 10])
    for i, d in enumerate(r.datos_dinamica, start=2):
        ws.cell(row=i, column=1, value=d["linea"])
        ws.cell(row=i, column=2, value=d["estacion"])
        ws.cell(row=i, column=3, value=d["ruta"])
        ws.cell(row=i, column=4, value=d["piezas"])
        ws.cell(row=i, column=5, value=d["fallas"])
    fin = max(2, 1 + len(r.datos_dinamica))
    rango = f"A1:E{fin}"
    tabla = Table(displayName="tbl_datos", ref=rango)
    tabla.tableStyleInfo = TableStyleInfo(name="TableStyleLight9", showRowStripes=True)
    ws.add_table(tabla)
    ws.freeze_panes = "A2"
    return rango


def construir_excel(r: ReporteSemana, destino: Path) -> Path:
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    _hoja_resumen(wb, r)
    _hoja_tendencia(wb, r)
    _hoja_pareto(wb, r)
    _hoja_estaciones(wb, r)
    _hoja_alertas(wb, r)
    _hoja_datos(wb, r)
    wb.properties.title = f"Reporte semanal de calidad {r.etiqueta}"
    wb.properties.creator = "bosch_calidad.reporte"
    temporal = destino.with_suffix(".tmp.xlsx")
    wb.save(temporal)
    temporal.replace(destino)
    return destino

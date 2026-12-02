"""Tabla dinámica REAL en el libro del reporte, creada con Excel por COM (pywin32).

Por qué COM: openpyxl y xlsxwriter escriben archivos .xlsx pero no saben crear
tablas dinámicas (necesitan la caché que solo calcula Excel). En una planta el
reporte se genera en una PC con Windows y Office, así que automatizar Excel es
válido. Fuera de Windows, o sin Excel, el reporte sigue sin la tabla dinámica y
lo registra en el log (degradación controlada, no un error).

La tabla dinámica:
    origen    Tabla de Excel tbl_datos (hoja Datos)
    filas     Línea > Estación
    columnas  Ruta
    valores   Suma de Fallas, Suma de Piezas y el campo calculado PPM = Fallas / Piezas * 1e6
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

log = logging.getLogger(__name__)

# Constantes de Excel (enumeraciones del modelo de objetos)
XL_DATABASE = 1
XL_ROW_FIELD, XL_COLUMN_FIELD = 1, 2
XL_SUM = -4157
XL_PIVOT_TABLE_VERSION = 6        # Excel 2016+


def disponible() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import win32com.client  # noqa: F401
        return True
    except ImportError:
        return False


def agregar_tabla_dinamica(libro: Path, pdf_resumen: Path | None = None) -> dict:
    """Abre el libro con Excel, agrega la hoja 'Dinámica' y guarda.

    Si se pasa pdf_resumen, Excel también exporta la hoja Resumen a ese PDF
    (útil para comparar con el PDF de matplotlib). Devuelve un dict con el resultado.
    """
    if not disponible():
        return {"tabla_dinamica": False, "motivo": "Excel COM no disponible en este equipo"}
    import pythoncom
    import win32com.client as win32

    libro = Path(libro).resolve()
    pythoncom.CoInitialize()
    excel = None
    try:
        excel = win32.DispatchEx("Excel.Application")     # instancia propia, no toca el Excel del usuario
        excel.Visible = False
        excel.DisplayAlerts = False
        wb = excel.Workbooks.Open(str(libro))
        try:
            ws_datos = wb.Worksheets("Datos")
            origen = ws_datos.ListObjects("tbl_datos").Range
            ws_din = wb.Worksheets.Add()
            ws_din.Name = "Dinámica"
            ws_din.Move(None, wb.Worksheets(wb.Worksheets.Count))   # al final (Before=None, After=última)
            cache = wb.PivotCaches().Create(SourceType=XL_DATABASE, SourceData=origen, Version=XL_PIVOT_TABLE_VERSION)
            pt = cache.CreatePivotTable(TableDestination=ws_din.Range("A3"), TableName="dt_fallas",
                                        DefaultVersion=XL_PIVOT_TABLE_VERSION)
            pt.PivotFields("Línea").Orientation = XL_ROW_FIELD
            pt.PivotFields("Línea").Position = 1
            pt.PivotFields("Estación").Orientation = XL_ROW_FIELD
            pt.PivotFields("Estación").Position = 2
            pt.PivotFields("Ruta").Orientation = XL_COLUMN_FIELD
            f = pt.AddDataField(pt.PivotFields("Fallas"), "Suma de Fallas", XL_SUM)
            f.NumberFormat = "#,##0"
            pz = pt.AddDataField(pt.PivotFields("Piezas"), "Suma de Piezas", XL_SUM)
            pz.NumberFormat = "#,##0"
            pt.CalculatedFields().Add("PPM", "=Fallas/Piezas*1000000", True)
            ppm = pt.AddDataField(pt.PivotFields("PPM"), "PPM ", XL_SUM)
            ppm.NumberFormat = "#,##0"
            pt.RowAxisLayout(1)            # diseño tabular
            pt.TableStyle2 = "PivotStyleLight9"
            ws_din.Range("A1").Value = "Tabla dinámica: fallas, piezas y PPM por línea, estación y ruta. Fuente: tbl_datos."
            ws_din.Range("A1").Font.Bold = True
            filas = pt.TableRange1.Rows.Count
            if pdf_resumen is not None:
                wb.Worksheets("Resumen").ExportAsFixedFormat(0, str(Path(pdf_resumen).resolve()))
            wb.Worksheets("Resumen").Activate()     # el libro abre en el resumen
            wb.Save()
        finally:
            wb.Close(SaveChanges=False)
        return {"tabla_dinamica": True, "filas_tabla_dinamica": int(filas)}
    except Exception as e:  # noqa: BLE001 - se registra y el reporte continúa sin tabla dinámica
        log.warning("No se pudo crear la tabla dinámica: %s", e)
        return {"tabla_dinamica": False, "motivo": f"{type(e).__name__}: {e}"}
    finally:
        if excel is not None:
            excel.Quit()
        pythoncom.CoUninitialize()

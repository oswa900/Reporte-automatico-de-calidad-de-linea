"""Reporte semanal automático: datos de la semana -> Excel (con tabla dinámica) + PDF -> correo.

Módulos:
    datos.py          consultas al warehouse y KPIs de una semana (incluye carta p' de Laney)
    excel.py          libro de Excel con fórmulas, gráficas y formato condicional (openpyxl)
    tabla_dinamica.py tabla dinámica real vía Excel COM (solo Windows con Excel instalado)
    pdf.py            PDF de dos páginas con matplotlib
    correo.py         correo con adjuntos por SMTP, o .eml en una bandeja local
    ejecutar.py       orquestación, estado semanal, registro de ejecuciones y alertas
"""

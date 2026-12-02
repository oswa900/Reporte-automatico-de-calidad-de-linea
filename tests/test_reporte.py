"""Pruebas del reporte semanal sobre un warehouse sintético."""
import json
import smtplib

import duckdb
import pytest
from openpyxl import load_workbook

from bosch_calidad.config import cargar_config
from bosch_calidad.modelo import construir
from bosch_calidad.pipeline import paso_ingesta, paso_transformar
from bosch_calidad.reporte import datos as datos_mod
from bosch_calidad.reporte import ejecutar as ejecutar_mod
from bosch_calidad.reporte import tabla_dinamica
from bosch_calidad.reporte.correo import ConfigCorreo, entregar, mensaje_reporte
from bosch_calidad.reporte.datos import cargar, laney_hasta, serie_semanal
from bosch_calidad.reporte.ejecutar import ejecutar
from bosch_calidad.reporte.excel import construir_excel
from bosch_calidad.reporte.pdf import construir_pdf
from bosch_calidad.sintetico import generar


@pytest.fixture(autouse=True)
def umbrales_chicos(monkeypatch):
    # El sintético tiene ~750 piezas por semana; en producción el umbral es 1,000.
    monkeypatch.setattr(datos_mod, "MIN_PIEZAS_SEMANA", 100)
    monkeypatch.setattr(datos_mod, "MIN_PIEZAS_ESTACION", 50)


@pytest.fixture(scope="module")
def cfg(tmp_path_factory):
    raiz = tmp_path_factory.mktemp("reporte")
    c = cargar_config(raiz=raiz)
    c.crear_directorios()
    generar(c.raw, n_piezas=6000, semanas=8)
    paso_ingesta(c, forzar=True)
    paso_transformar(c, forzar=True)
    construir(c)
    return c


@pytest.fixture
def sin_correo():
    return ConfigCorreo()     # sin SMTP: todo va a la bandeja local


def test_laney_en_python_coincide_con_la_vista_sql(cfg):
    con = duckdb.connect(str(cfg.warehouse), read_only=True)
    serie = serie_semanal(con)
    ultima = con.execute("""SELECT sigma_z, ppm_lcs, ppm_lci FROM v_tendencia_laney
                            ORDER BY periodo_key DESC LIMIT 1""").fetchone()
    con.close()
    lan = laney_hasta(serie, serie[-1][0])
    assert lan.sigma_z == pytest.approx(ultima[0], rel=1e-9)
    assert 1e6 * lan.lcs == pytest.approx(ultima[1], rel=1e-9)
    assert 1e6 * lan.lci == pytest.approx(ultima[2], rel=1e-9, abs=1e-9)


def test_datos_de_la_semana_concilian(cfg):
    r = cargar(cfg.warehouse, 3)
    con = duckdb.connect(str(cfg.warehouse), read_only=True)
    n, f = con.execute("SELECT COUNT(*), SUM(falla) FROM fact_pieza WHERE periodo_key = 3").fetchone()
    con.close()
    assert (r.piezas, r.fallas) == (n, f)
    assert sum(p["fallas"] for p in r.pareto) == f
    assert r.pareto[-1]["acumulado"] == pytest.approx(100)
    assert r.ppm_anterior is not None and r.laney.estado in {"arriba", "debajo", "en control"}
    # La fuente de la tabla dinámica suma lo mismo que el agregado por estación
    por_est = {}
    for d in r.datos_dinamica:
        por_est[d["estacion"]] = por_est.get(d["estacion"], 0) + d["piezas"]
    for e in r.estaciones:
        assert por_est[e["estacion"]] == e["piezas"]


def test_excel_tiene_formulas_tabla_y_graficas(cfg, tmp_path):
    r = cargar(cfg.warehouse, 4)
    xlsx = construir_excel(r, tmp_path / "r.xlsx")
    wb = load_workbook(xlsx)
    assert wb.sheetnames == ["Resumen", "Tendencia", "Pareto", "Estaciones", "Alertas", "Datos"]
    assert wb["Resumen"]["B7"].value == "=B6/B5*1000000"          # PPM calculado en Excel
    assert wb["Resumen"]["B5"].value == r.piezas
    assert "tbl_datos" in wb["Datos"].tables
    assert len(wb["Tendencia"]._charts) == 1 and len(wb["Pareto"]._charts) == 1
    assert wb["Datos"].max_row == 1 + len(r.datos_dinamica)


def test_pdf_de_dos_paginas(cfg, tmp_path):
    pdf = construir_pdf(cargar(cfg.warehouse, 4), tmp_path / "r.pdf")
    contenido = pdf.read_bytes()
    assert contenido.startswith(b"%PDF")
    assert contenido.count(b"/Type /Page\n") + contenido.count(b"/Type /Page ") + contenido.count(b"/Type /Page>") >= 2 or \
        contenido.count(b"/Type /Page") - contenido.count(b"/Type /Pages") == 2


def test_tabla_dinamica_se_omite_sin_excel(monkeypatch, tmp_path):
    monkeypatch.setattr(tabla_dinamica, "disponible", lambda: False)
    res = tabla_dinamica.agregar_tabla_dinamica(tmp_path / "no_importa.xlsx")
    assert res["tabla_dinamica"] is False and "no disponible" in res["motivo"]


def test_correo_a_bandeja_y_por_smtp(cfg, tmp_path, monkeypatch):
    r = cargar(cfg.warehouse, 4)
    xlsx = construir_excel(r, tmp_path / "r.xlsx")
    pdf = construir_pdf(r, tmp_path / "r.pdf")
    msg = mensaje_reporte(r, ConfigCorreo(), [xlsx, pdf])
    assert "PPM" in msg["Subject"] and len(list(msg.iter_attachments())) == 2

    res = entregar(msg, ConfigCorreo(), tmp_path / "bandeja")
    assert res["modo"] == "bandeja" and res["archivo"].endswith(".eml")

    enviados = []

    class SMTPFalso:
        def __init__(self, host, port, timeout):
            enviados.append(("conexion", host, port))
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def starttls(self):
            enviados.append("starttls")
        def login(self, u, p):
            enviados.append(("login", u))
        def send_message(self, m, to_addrs):
            enviados.append(("envio", tuple(to_addrs), m["Subject"]))

    monkeypatch.setattr(smtplib, "SMTP", SMTPFalso)
    cfg_smtp = ConfigCorreo(host="smtp.planta.example", usuario="bot", contrasena="x", para=["calidad@planta.example"])
    res = entregar(msg, cfg_smtp, tmp_path / "bandeja")
    assert res == {"modo": "smtp", "destinatarios": 1}
    assert ("envio", ("calidad@planta.example",), msg["Subject"]) in enviados and "starttls" in enviados


def test_cada_ejecucion_reporta_la_siguiente_semana(cfg, sin_correo):
    (cfg.reporte_salida / "estado.json").unlink(missing_ok=True)
    assert ejecutar(cfg, dinamica=False, correo=sin_correo) == 0
    primera = json.loads((cfg.reporte_salida / "estado.json").read_text())["ultima_semana"]
    assert ejecutar(cfg, dinamica=False, correo=sin_correo) == 0
    segunda = json.loads((cfg.reporte_salida / "estado.json").read_text())["ultima_semana"]
    assert segunda > primera
    assert (cfg.reporte_salida / f"semana_{segunda:03d}" / f"reporte_calidad_semana_{segunda:03d}.xlsx").exists()
    # Re-ejecutar una semana concreta no mueve el estado (idempotente)
    assert ejecutar(cfg, semana=primera, dinamica=False, correo=sin_correo) == 0
    assert json.loads((cfg.reporte_salida / "estado.json").read_text())["ultima_semana"] == segunda
    registros = (cfg.logs / "ejecuciones.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert json.loads(registros[-1])["estado"] == "ok"


def test_sin_semanas_nuevas_termina_bien(cfg, sin_correo):
    ultima = max(k for k, n, _ in serie_semanal(duckdb.connect(str(cfg.warehouse), read_only=True)))
    (cfg.reporte_salida / "estado.json").write_text(json.dumps({"ultima_semana": ultima}))
    assert ejecutar(cfg, dinamica=False, correo=sin_correo) == 0
    reg = json.loads((cfg.logs / "ejecuciones.jsonl").read_text(encoding="utf-8").strip().splitlines()[-1])
    assert reg["estado"] == "sin datos nuevos"


def test_una_falla_genera_alerta_y_codigo_1(cfg, sin_correo):
    antes = set((cfg.reporte_salida / "bandeja_salida").glob("*-alerta.eml")) if (cfg.reporte_salida / "bandeja_salida").exists() else set()
    assert ejecutar(cfg, semana=999, dinamica=False, correo=sin_correo) == 1
    despues = set((cfg.reporte_salida / "bandeja_salida").glob("*-alerta.eml"))
    assert despues - antes, "debe quedar una alerta en la bandeja"
    reg = json.loads((cfg.logs / "ejecuciones.jsonl").read_text(encoding="utf-8").strip().splitlines()[-1])
    assert reg["estado"] == "error" and "999" in reg["error"]


def test_compuerta_cerrada_no_publica_y_devuelve_2(cfg, sin_correo, monkeypatch):
    import bosch_calidad.pipeline as pipeline
    monkeypatch.setattr(pipeline, "paso_validar", lambda c: ([], True))   # la validación reporta errores
    monkeypatch.setattr(pipeline, "paso_modelo", lambda c: [])
    assert ejecutar(cfg, semana=4, actualizar=True, dinamica=False, correo=sin_correo) == 2
    reg = json.loads((cfg.logs / "ejecuciones.jsonl").read_text(encoding="utf-8").strip().splitlines()[-1])
    assert reg["estado"] == "compuerta cerrada"


def test_alerta_temprana_detecta_una_estacion_que_empeora():
    from bosch_calidad.reporte.datos import alertas_por_estacion
    estable = [(k, 1000, 5) for k in range(1, 12)]
    empeora = [(k, 1000, 5) for k in range(1, 11)] + [(11, 1000, 40)]
    alertas = alertas_por_estacion({"L0_S00": estable, "L0_S01": empeora}, 11)
    assert [a["estacion"] for a in alertas] == ["L0_S01"]
    assert alertas[0]["veces_su_historia"] > 3
    # Sin historia suficiente no hay alerta, aunque la semana sea mala
    assert alertas_por_estacion({"L0_S02": [(10, 1000, 5), (11, 1000, 40)]}, 11) == []


def test_alerta_ignora_un_movimiento_de_toda_la_planta():
    from bosch_calidad.reporte.datos import alertas_por_estacion
    # Todas las estaciones suben 8 veces juntas: es la planta, no una estación.
    series = {f"L0_S{i:02d}": [(k, 1000, 5) for k in range(1, 11)] + [(11, 1000, 40)] for i in range(5)}
    assert len(alertas_por_estacion(series, 11, factor_planta=1.0)) == 5
    assert alertas_por_estacion(series, 11, factor_planta=8.0) == []


def test_resumen_agrupa_una_linea_completa():
    from bosch_calidad.reporte.datos import resumir_alertas
    base = {"piezas": 1000, "fallas": 40, "ppm": 40000, "ppm_esperado": 5000, "veces_esperado": 8.0}
    alertas = [dict(base, estacion=f"L3_S{i}") for i in (39, 40, 41, 45)] + [dict(base, estacion="L2_S27")]
    lineas = resumir_alertas(alertas)
    assert any(l.startswith("L3: 4 estaciones") for l in lineas)
    assert any(l.startswith("L2_S27:") for l in lineas)


def test_historial_de_alertas_cubre_todas_las_semanas(cfg):
    from bosch_calidad.reporte.datos import historial_alertas, semanas_reportables
    filas = historial_alertas(cfg.warehouse)
    con = duckdb.connect(str(cfg.warehouse), read_only=True)
    assert [f["semana"] for f in filas] == semanas_reportables(serie_semanal(con))
    con.close()
    assert all(f["alertas_con_ajuste"] >= 0 and f["factor_planta"] > 0 for f in filas)

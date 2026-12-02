"""La validación debe pasar con datos limpios y DETENER el pipeline con datos corruptos.

Una prueba de calidad de datos que nunca falla no prueba nada: por eso aquí se
corrompen datos a propósito y se verifica que la regla correcta lo detecte.
"""
import zipfile

from bosch_calidad.config import cargar_config
from bosch_calidad.modelo import construir
from bosch_calidad.pipeline import main, paso_ingesta, paso_transformar
from bosch_calidad.sintetico import generar
from bosch_calidad.validacion import hay_errores, validar


def _preparar(tmp_path, corromper=None):
    cfg = cargar_config(raiz=tmp_path)
    cfg.crear_directorios()
    generar(cfg.raw, n_piezas=1500, semanas=6)
    if corromper:
        corromper(cfg.raw / "train_numeric.csv.zip")
    paso_ingesta(cfg, forzar=True)
    paso_transformar(cfg, forzar=True)
    construir(cfg)
    return cfg


def _reescribir_csv(ruta_zip, funcion):
    with zipfile.ZipFile(ruta_zip) as z:
        nombre = z.namelist()[0]
        lineas = z.read(nombre).decode().splitlines()
    lineas = funcion(lineas)
    with zipfile.ZipFile(ruta_zip, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(nombre, "\n".join(lineas) + "\n")


def _por_id(hallazgos):
    return {h.id_regla: h for h in hallazgos}


def test_datos_limpios_pasan_la_compuerta(tmp_path):
    cfg = _preparar(tmp_path)
    hallazgos, _ = validar(cfg)
    errores = [h for h in hallazgos if h.severidad == "error" and h.resultado == "HALLAZGO"]
    assert errores == []
    assert len(hallazgos) >= 20
    assert (cfg.resultados / "registro_calidad_datos.csv").exists()


def test_id_duplicado_es_error(tmp_path):
    cfg = _preparar(tmp_path, lambda z: _reescribir_csv(z, lambda filas: filas + [filas[1]]))
    hallazgos, _ = validar(cfg)
    r = _por_id(hallazgos)
    assert r["UNI-train_numeric"].resultado == "HALLAZGO"
    assert r["CON-FILAS"].resultado == "HALLAZGO"
    assert hay_errores(hallazgos)


def test_response_invalido_es_error(tmp_path):
    def poner_un_2(lineas):
        partes = lineas[1].split(",")
        partes[-1] = "2"
        lineas[1] = ",".join(partes)
        return lineas
    cfg = _preparar(tmp_path, lambda z: _reescribir_csv(z, poner_un_2))
    r = _por_id(validar(cfg)[0])
    assert r["VAL-RESPONSE"].resultado == "HALLAZGO"
    assert r["VAL-RESPONSE"].n_afectados == 1


def test_columna_fuera_de_convencion_es_error(tmp_path):
    def renombrar(lineas):
        lineas[0] = lineas[0].replace("L0_S0_F0,", "columna_rara,", 1)
        return lineas
    cfg = _preparar(tmp_path, lambda z: _reescribir_csv(z, renombrar))
    r = _por_id(validar(cfg)[0])
    assert r["ESQ-train_numeric"].resultado == "HALLAZGO"
    assert "columna_rara" in r["ESQ-train_numeric"].ejemplo


def test_cli_devuelve_codigo_2_si_hay_errores(tmp_path, monkeypatch):
    cfg = _preparar(tmp_path, lambda z: _reescribir_csv(z, lambda filas: filas + [filas[1]]))
    monkeypatch.setattr("bosch_calidad.pipeline.cargar_config", lambda *a, **k: cfg)
    assert main(["validar"]) == 2


def test_registro_publico_no_publica_ids_de_pieza(tmp_path):
    import csv

    import duckdb
    cfg = _preparar(tmp_path, lambda z: _reescribir_csv(z, lambda filas: filas + [filas[1]]))   # Id duplicado
    hallazgos, _ = validar(cfg)
    duplicado = _por_id(hallazgos)["UNI-train_numeric"]
    assert duplicado.ejemplo                                    # el warehouse local sí guarda el Id
    filas = list(csv.DictReader(open(cfg.resultados / "registro_calidad_datos.csv", encoding="utf-8")))
    publico = next(f for f in filas if f["id_regla"] == "UNI-train_numeric")
    assert publico["ejemplo"] == "omitido: Id de pieza"
    con = duckdb.connect(str(cfg.warehouse), read_only=True)
    assert con.execute("SELECT ejemplo FROM dq_registro WHERE id_regla = 'UNI-train_numeric'").fetchone()[0]
    con.close()

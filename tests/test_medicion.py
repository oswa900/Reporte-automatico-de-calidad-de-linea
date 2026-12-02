import csv

from bosch_calidad.medicion import Medicion, estado_energia, guardar, medir


def test_historial_de_metricas_se_migra_al_agregar_columnas(tmp_path):
    destino = tmp_path / "metricas.csv"
    destino.write_text("paso,segundos\nviejo,1.5\n", encoding="utf-8")
    guardar([Medicion(paso="nuevo", segundos=2.0)], destino)
    filas = list(csv.DictReader(open(destino, encoding="utf-8")))
    assert [f["paso"] for f in filas] == ["viejo", "nuevo"]
    assert "energia" in filas[0] and filas[0]["energia"] == ""


def test_medir_registra_tiempo_ram_y_energia():
    with medir("prueba") as m:
        sum(range(100_000))
    assert m.segundos >= 0 and m.rss_pico_mb > 0
    assert m.energia == estado_energia()

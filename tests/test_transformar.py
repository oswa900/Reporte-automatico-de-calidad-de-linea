import math

import pyarrow.parquet as pq

from bosch_calidad.ingesta import ingerir
from bosch_calidad.transformar import transformar

from conftest import escribir_zip


def _filas(tmp_path, nombre, texto):
    z = escribir_zip(tmp_path / f"{nombre}.csv.zip", texto)
    ingerir(z, tmp_path / "bronze")
    transformar(tmp_path / "bronze" / f"{nombre}.parquet", tmp_path / "silver", lote_filas=2)
    fuente = {"train_numeric": "num", "train_date": "fecha", "train_categorical": "cat"}[nombre]
    t = pq.read_table(tmp_path / "silver" / f"pieza_estacion_{fuente}.parquet").to_pylist()
    return {(r["id_pieza"], r["estacion"]): r for r in t}


def test_fechas_min_max_por_pieza_y_estacion(tmp_path):
    texto = ("Id,L0_S0_D1,L0_S0_D3,L0_S1_D5,L3_S30_D7\n"
             "1,10.5,10.7,11.0,\n"
             "2,,,,20.0\n"
             "3,,,,\n")
    r = _filas(tmp_path, "train_date", texto)
    assert set(r) == {(1, 0), (1, 1), (2, 30)}          # la pieza 3 no tiene fechas: no aparece
    assert r[(1, 0)]["n_valores"] == 2
    assert math.isclose(r[(1, 0)]["t_min"], 10.5, abs_tol=1e-4)
    assert math.isclose(r[(1, 0)]["t_max"], 10.7, abs_tol=1e-4)
    assert r[(2, 30)]["linea"] == 3


def test_numericos_cuentan_mediciones_y_no_tienen_tiempo(tmp_path):
    texto = "Id,L0_S0_F0,L0_S0_F2,L0_S1_F4,Response\n1,0.1,0.2,,0\n2,,,0.3,1\n"
    r = _filas(tmp_path, "train_numeric", texto)
    assert r[(1, 0)]["n_valores"] == 2
    assert (1, 1) not in r
    assert r[(2, 1)]["n_valores"] == 1
    assert r[(2, 1)]["t_min"] is None


def test_categoricos_cuentan_valores_no_vacios(tmp_path):
    r = _filas(tmp_path, "train_categorical", "Id,L0_S0_F1,L0_S0_F3\n1,T1,\n2,,\n")
    assert r == {(1, 0): r[(1, 0)]} and r[(1, 0)]["n_valores"] == 1

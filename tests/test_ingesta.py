import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from bosch_calidad.ingesta import ingerir, tipo_de_archivo

from conftest import escribir_zip

NUM = "Id,L0_S0_F0,L0_S1_F2,Response\n1,0.1,,0\n2,,-0.25,1\n3,,,0\n"
CAT = "Id,L0_S0_F1\n1,T1\n2,\n3,T16777232\n"


def test_tipo_de_archivo():
    assert tipo_de_archivo("train_numeric") == "numeric"
    with pytest.raises(ValueError):
        tipo_de_archivo("otra_cosa")


def test_ingesta_desde_zip_conserva_filas_y_fija_tipos(tmp_path):
    z = escribir_zip(tmp_path / "train_numeric.csv.zip", NUM)
    m = ingerir(z, tmp_path / "bronze", block_size_mb=1)
    t = pq.read_table(tmp_path / "bronze" / "train_numeric.parquet")
    assert m.filas == 3 == t.num_rows
    assert t.schema.field("Id").type == pa.int64()
    assert t.schema.field("Response").type == pa.int8()
    assert t.schema.field("L0_S0_F0").type == pa.float32()
    assert t.column("L0_S1_F2").null_count == 2


def test_ingesta_csv_sin_comprimir(tmp_path):
    p = tmp_path / "train_numeric.csv"
    p.write_text(NUM)
    assert ingerir(p, tmp_path / "bronze").filas == 3


def test_categoricos_vacios_son_nulos(tmp_path):
    z = escribir_zip(tmp_path / "train_categorical.csv.zip", CAT)
    ingerir(z, tmp_path / "bronze")
    col = pq.read_table(tmp_path / "bronze" / "train_categorical.parquet").column("L0_S0_F1")
    assert col.to_pylist() == ["T1", None, "T16777232"]


def test_tipos_estables_aunque_el_primer_bloque_este_vacio(tmp_path):
    # La columna F0 está vacía en las primeras miles de filas y luego trae datos.
    # Con inferencia por bloque esto fallaría; con tipos fijos debe funcionar.
    filas = [f"{i},,0" for i in range(1, 20001)] + ["20001,1.5,1"]
    z = escribir_zip(tmp_path / "train_numeric.csv.zip",
                     "Id,L0_S0_F0,Response\n" + "\n".join(filas) + "\n")
    m = ingerir(z, tmp_path / "bronze", block_size_mb=1)
    assert m.filas == 20001


def test_no_reprocesa_si_ya_existe_salvo_forzar(tmp_path):
    z = escribir_zip(tmp_path / "train_numeric.csv.zip", NUM)
    ingerir(z, tmp_path / "bronze")
    assert "omitido" in ingerir(z, tmp_path / "bronze").nota
    assert ingerir(z, tmp_path / "bronze", forzar=True).nota.startswith("4 columnas")
    assert ingerir(z, tmp_path / "bronze", forzar=True, hilos=False).filas == 3
    assert not list((tmp_path / "bronze").glob("*.tmp"))

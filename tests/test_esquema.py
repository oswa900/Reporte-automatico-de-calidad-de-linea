from bosch_calidad.esquema import agrupar_por_estacion, parsear


def test_parsear_columna_medicion_y_fecha():
    c = parsear("L3_S32_F3850")
    assert (c.linea, c.estacion, c.tipo, c.feature) == (3, 32, "F", 3850)
    assert parsear("L0_S0_D1").tipo == "D"


def test_parsear_rechaza_nombres_fuera_de_convencion():
    assert parsear("Id") is None
    assert parsear("L3_S32_X1") is None
    assert parsear("l3_s32_f1") is None


def test_agrupar_por_estacion_ignora_llaves_y_reporta_desconocidas():
    cols = ["Id", "L0_S0_F0", "L0_S0_F2", "L0_S1_F4", "rara", "Response"]
    grupos, desconocidas = agrupar_por_estacion(cols)
    assert grupos == {(0, 0): [1, 2], (0, 1): [3]}
    assert desconocidas == ["rara"]


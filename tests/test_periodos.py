import numpy as np

from bosch_calidad.periodos import estimar_unidades_por_semana


def _produccion(ups, semanas=20, n=50_000, seed=0):
    rng = np.random.default_rng(seed)
    dia = ups / 7
    return (rng.integers(0, semanas, n) * ups + rng.integers(0, 5, n) * dia
            + rng.uniform(0, dia, n))


def test_recupera_un_ciclo_semanal_conocido():
    for ups in (12.0, 16.8, 25.0):
        e = estimar_unidades_por_semana(_produccion(ups))
        assert e.metodo == "autocorrelacion"
        assert abs(e.unidades_por_semana - ups) < 0.2, (ups, e)


def test_sin_ciclo_usa_respaldo():
    t = np.random.default_rng(1).uniform(0, 300, 50_000)
    e = estimar_unidades_por_semana(t, respaldo=16.8)
    assert e.metodo == "respaldo" and e.unidades_por_semana == 16.8


def test_pocos_datos_usa_respaldo():
    e = estimar_unidades_por_semana(np.array([1.0, 2.0, 3.0]), respaldo=10)
    assert e.metodo == "respaldo" and e.unidades_por_semana == 10

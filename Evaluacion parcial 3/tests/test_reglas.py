"""Pruebas del reglamento (funciones puras)."""
from datetime import date

from rayen import reglas

HOY = date(2026, 10, 18)


def test_vencimiento_es_14_dias():
    assert reglas.calcular_vencimiento(HOY) == date(2026, 11, 1)


def test_multa_200_por_dia_de_atraso():
    assert reglas.calcular_multa(date(2026, 10, 12), HOY) == 6 * 200
    assert reglas.calcular_multa(date(2026, 10, 20), HOY) == 0


def test_socio_al_dia_puede_prestar():
    socio = {"multa_pendiente": 0, "activo": 1}
    assert reglas.evaluar_elegibilidad(socio, [], HOY)["puede_prestar"]


def test_multa_bloquea_prestamo():
    r = reglas.evaluar_elegibilidad({"multa_pendiente": 1500, "activo": 1}, [], HOY)
    assert not r["puede_prestar"] and "multa" in r["motivos"][0]


def test_limite_de_tres_prestamos():
    activos = [{"titulo": f"L{i}", "fecha_vencimiento": "2026-11-01"} for i in range(3)]
    r = reglas.evaluar_elegibilidad({"multa_pendiente": 0, "activo": 1}, activos, HOY)
    assert not r["puede_prestar"] and "máximo" in r["motivos"][0]


def test_renovacion_bloqueada_por_lista_de_espera():
    p = {"fecha_vencimiento": "2026-10-22", "renovaciones": 0}
    assert not reglas.evaluar_renovacion(p, True, 0, HOY)["puede_renovar"]
    assert reglas.evaluar_renovacion(p, False, 0, HOY)["puede_renovar"]

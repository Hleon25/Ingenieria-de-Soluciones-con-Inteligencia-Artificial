"""Casos de seguridad sin llamadas a la API de OpenAI."""
from rayen import autorizaciones as a
from rayen import db, operaciones


def test_autoriza_titulo_solicitado_explicitamente():
    assert a.autoriza_prestamo(
        "Hola, soy 1001, quiero llevarme La Última Frontera. Registra el préstamo.",
        "La Última Frontera")


def test_no_presta_una_recomendacion():
    texto = ("Soy Ana 1001, quiero El Eco del Silencio, si no hay ejemplares, "
             "agrégame a la lista de espera y recomiéndame otro que sí pueda pedir prestado")
    assert not a.autoriza_prestamo(texto, "Manual del Miedo")
    assert not a.autoriza_prestamo("Recomiéndame Manual del Miedo", "Manual del Miedo")


def test_detecta_alta_espera_con_titulo_unico():
    texto = ("Si El Eco del Silencio no está disponible, "
             "agrégame a la lista de espera y recomiéndame uno similar")
    assert a.solicitud_alta_espera(texto)["titulo"] == "El Eco del Silencio"
    assert a.solicitud_alta_espera("¿Estoy en lista de espera?") is None


def test_registro_espera_persistente():
    assert not db.lista_espera_de(1, estados=("esperando",))
    r = operaciones.agregar_lista_espera("1001", "El Eco del Silencio")
    assert r["ok"]
    assert any(e["socio_numero"] == "1001" for e in db.lista_espera_de(1, estados=("esperando",)))


def test_prestamo_explicito_y_recomendacion_condicional():
    texto = ("Quiero solicitar el libro El Eco del Silencio. Si no está disponible, "
             "recomiéndame otro, pero no lo registres todavía.")
    assert a.autoriza_prestamo(texto, "El Eco del Silencio")
    assert not a.autoriza_prestamo(texto, "Manual del Miedo")

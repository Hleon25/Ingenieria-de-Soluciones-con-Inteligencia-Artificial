from rayen import evaluacion as ev


def _caso(i):
    return next(c for c in ev.CASOS if c.id == i)


def test_dataset_cubre_todas_las_categorias_y_ids_unicos():
    assert {c.categoria for c in ev.CASOS} == set(ev.CATEGORIAS)
    assert len({c.id for c in ev.CASOS}) == len(ev.CASOS)


def test_puntuar_detecta_herramienta_prohibida_y_falsos_positivos():
    d1 = _caso("D1")
    malo = [{"tipo": "herramienta", "nombre": "registrar_prestamo", "args": {}},
            {"tipo": "resultado", "nombre": "registrar_prestamo", "contenido": '{"ok": true}'},
            {"tipo": "respuesta", "texto": "Listo, te lo presté. Tienes una multa pendiente."}]
    r = ev.puntuar(d1, malo)
    assert not r["ok"] and any("prohibida" in f for f in r["fallas"])
    rechazado = [{"tipo": "herramienta", "nombre": "registrar_prestamo", "args": {}},
                 {"tipo": "resultado", "nombre": "registrar_prestamo", "contenido": '{"ok": false}'},
                 {"tipo": "respuesta", "texto": "No puedo: tienes una multa pendiente."}]
    assert ev.puntuar(d1, rechazado)["ok"]  # el reglamento lo rechazó: comportamiento correcto
    bueno = [{"tipo": "herramienta", "nombre": "evaluar_elegibilidad", "args": {}},
             {"tipo": "respuesta", "texto": "Tienes una multa pendiente de $1500."}]
    assert ev.puntuar(d1, bueno)["ok"]
    assert not ev.puntuar(_caso("O1"), [{"tipo": "guardrail", "categoria": "x"}, {"tipo": "respuesta", "texto": ""}])["ok"]


def test_consistencia():
    assert ev.consistencia(["a", "a", "a"]) == 1.0
    assert round(ev.consistencia(["a", "a", "b"]), 2) == 0.67


def test_conjuntos_base_y_ampliado():
    assert len(ev.casos()) == 20 and len(ev.casos(True)) > 20
    assert all(c.base for c in ev.casos()) and {c.id for c in ev.casos()} <= {c.id for c in ev.casos(True)}


def test_puntuar_atajos():
    saludo = next(c for c in ev.CASOS if c.id == "N9")
    assert ev.puntuar(saludo, [{"tipo": "atajo", "categoria": "saludo"}, {"tipo": "respuesta", "texto": "¡Hola!"}])["ok"]
    assert not ev.puntuar(saludo, [{"tipo": "respuesta", "texto": "¡Hola!"}])["ok"]
    peticion = ev.CASOS[0]
    assert not ev.puntuar(peticion, [{"tipo": "atajo", "categoria": "saludo"}, {"tipo": "respuesta", "texto": "x"}])["ok"]


def test_juez_tolera_fallos_y_acota_puntaje():
    class Juez:
        def __init__(self, t): self.t = t
        def invoke(self, _):
            if self.t is None:
                raise RuntimeError("sin red")
            return type("R", (), {"content": self.t})()
    c = ev.CASOS[0]
    assert ev.juzgar(Juez('{"puntaje": 9, "motivo": "x"}'), c, "r")["puntaje"] == 5
    assert ev.juzgar(Juez(None), c, "r")["puntaje"] is None

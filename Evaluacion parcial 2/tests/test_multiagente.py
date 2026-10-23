"""Pruebas de la orquestación multi-agente jerárquica (Manager + trabajadores), sin API keys.

Un único modelo guionado atiende a todos los agentes en el orden en que son invocados:
Manager -> trabajador -> Manager -> ... Así se verifica el cableado real del grafo.
"""
from langchain_core.messages import AIMessage

from rayen import agente as ag
from rayen import correo, db
from tests.test_agente import ModeloGuionado, llamada


def _tipos(eventos):
    return [e["tipo"] for e in eventos]


def test_manager_delega_en_trabajadores_y_registra_efectos_reales():
    modelo = ModeloGuionado(guion=[
        # Manager: identifica y delega la validación
        AIMessage("", tool_calls=[llamada("consultar_socio", 1, numero_socio="1001")]),
        AIMessage("", tool_calls=[llamada("delegar_consulta", 2, tarea="Revisa elegibilidad de 1001 y disponibilidad de 'Manual del Miedo'")]),
        # Trabajador de consulta
        AIMessage("", tool_calls=[llamada("evaluar_elegibilidad", 3, numero_socio="1001"),
                                  llamada("consultar_disponibilidad", 4, libro="Manual del Miedo")]),
        AIMessage("1001 puede pedir libros; Manual del Miedo tiene ejemplares."),
        # Manager: delega la escritura
        AIMessage("", tool_calls=[llamada("delegar_circulacion", 5, tarea="Registra el préstamo de 'Manual del Miedo' al socio 1001")]),
        # Trabajador de circulación
        AIMessage("", tool_calls=[llamada("registrar_prestamo", 6, numero_socio="1001", libro="Manual del Miedo")]),
        AIMessage("Préstamo registrado."),
        # Manager: delega el correo
        AIMessage("", tool_calls=[llamada("delegar_comunicaciones", 7, tarea="Confirma por correo al socio 1001 el préstamo de 'Manual del Miedo'")]),
        AIMessage("", tool_calls=[llamada("enviar_correo", 8, numero_socio="1001", asunto="Préstamo", cuerpo="Listo.")]),
        AIMessage("Correo enviado."),
        AIMessage("Listo, Ana: llevas 'Manual del Miedo'. Te envié la confirmación."),
    ])
    agente = ag.crear_agente(llm=modelo, modo="jerarquico")
    eventos = list(ag.ejecutar_turno(agente, "h1", "Soy 1001, quiero llevarme el libro Manual del Miedo"))

    delegaciones = [e["agente"] for e in eventos if e["tipo"] == "delegacion"]
    assert delegaciones == ["consulta", "circulacion", "comunicaciones"]
    assert _tipos(eventos).count("informe") == 3
    # Las herramientas de los trabajadores quedan etiquetadas con su agente
    prestamo = next(e for e in eventos if e.get("nombre") == "registrar_prestamo" and e["tipo"] == "herramienta")
    assert prestamo["agente"] == "circulacion"
    # Efectos reales en SQLite y bandeja
    assert any(p["titulo"] == "Manual del Miedo" for p in db.prestamos_activos("1001"))
    assert len(correo.listar_bandeja()) == 1
    # La respuesta final es la del Manager, no la de un trabajador
    assert eventos[-1]["tipo"] == "respuesta" and "llevas" in eventos[-1]["texto"]


def test_autorizacion_usa_el_mensaje_real_del_socio_no_la_orden_del_manager():
    """El Manager redacta una orden de préstamo, pero el socio solo pidió una recomendación."""
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("delegar_circulacion", 1,
                                          tarea="Registra el préstamo de 'Manual del Miedo' al socio 1001")]),
        AIMessage("", tool_calls=[llamada("registrar_prestamo", 2, numero_socio="1001", libro="Manual del Miedo")]),
        AIMessage("No se pudo registrar."),
        AIMessage("Te recomiendo Manual del Miedo; no registré ningún préstamo."),
    ])
    agente = ag.crear_agente(llm=modelo, modo="jerarquico")
    eventos = list(ag.ejecutar_turno(agente, "h2",
        "Soy 1001. Recomiéndame un libro similar que pueda pedir prestado."))
    assert not any(p["titulo"] == "Manual del Miedo" for p in db.prestamos_activos("1001"))
    rechazo = [e for e in eventos if e["tipo"] == "resultado" and e["nombre"] == "registrar_prestamo"]
    assert rechazo and "NO AUTORIZADO" in rechazo[0]["contenido"]


def test_manager_puede_pedir_retrabajo_al_mismo_trabajador():
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("delegar_consulta", 1, tarea="Busca libros de misterio")]),
        AIMessage("Sin resultados claros."),                       # informe insuficiente
        AIMessage("", tool_calls=[llamada("delegar_consulta", 2, tarea="Busca de nuevo: novelas de suspenso en el catálogo")]),
        AIMessage("", tool_calls=[llamada("buscar_catalogo", 3, consulta="suspenso")]),
        AIMessage("Encontré opciones de suspenso."),
        AIMessage("Te sugiero revisar el estante de suspenso."),
    ])
    agente = ag.crear_agente(llm=modelo, modo="jerarquico")
    eventos = list(ag.ejecutar_turno(agente, "h3", "Recomiéndame algo de misterio"))
    assert [e["agente"] for e in eventos if e["tipo"] == "delegacion"] == ["consulta", "consulta"]
    assert eventos[-1]["tipo"] == "respuesta"


def test_trabajador_no_tiene_herramientas_de_otro_agente():
    from rayen import multiagente
    nombres = {nombre: {t.name for t in herr} for nombre, herr in multiagente.HERRAMIENTAS_POR_AGENTE.items()}
    assert "registrar_prestamo" in nombres["circulacion"] and "registrar_prestamo" not in nombres["consulta"]
    assert "enviar_correo" in nombres["comunicaciones"] and "enviar_correo" not in nombres["circulacion"]
    # Cada una de las 12 herramientas tiene exactamente un dueño (el Manager conserva 2)
    from rayen.herramientas import TODAS
    asignadas = [t.name for herr in multiagente.HERRAMIENTAS_POR_AGENTE.values() for t in herr]
    asignadas += [t.name for t in multiagente.HERRAMIENTAS_MANAGER]
    assert sorted(asignadas) == sorted(t.name for t in TODAS)


def test_modo_unico_sigue_funcionando():
    modelo = ModeloGuionado(guion=[AIMessage("Hola, soy Rayen.")])
    agente = ag.crear_agente(llm=modelo, modo="unico")
    eventos = list(ag.ejecutar_turno(agente, "u1", "Hola"))
    assert eventos[-1]["tipo"] == "respuesta" and not any(e["tipo"] == "delegacion" for e in eventos)


def test_memoria_rechaza_socio_inexistente():
    """Regresión: el Manager llegó a pasar 'socio_actual' como número y se guardó el recuerdo bajo esa clave."""
    from rayen import memoria
    r = memoria.guardar("socio_actual", "Le gusta la ciencia ficción")
    assert r["ok"] is False and memoria.listar("socio_actual") == []

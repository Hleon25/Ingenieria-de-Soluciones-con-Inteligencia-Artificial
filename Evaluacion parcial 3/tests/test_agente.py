"""Pruebas de orquestación del agente con un LLM simulado (sin API keys).

El modelo falso sigue un guion de llamadas a herramientas, igual que lo haría
el LLM real. Así se verifica el cableado de LangChain: herramientas reales,
middleware de memoria, checkpointer y traducción a eventos para la interfaz.
"""
import json
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from rayen import agente as ag
from rayen import correo, memoria


class ModeloGuionado(BaseChatModel):
    guion: list
    vistos: list = []

    @property
    def _llm_type(self) -> str:
        return "guionado"

    def bind_tools(self, tools: Any, **kwargs: Any):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.vistos.append(messages)
        return ChatResult(generations=[ChatGeneration(message=self.guion.pop(0))])


def llamada(nombre, i, **args):
    return {"name": nombre, "args": args, "id": f"call_{i}", "type": "tool_call"}


def test_flujo_sin_stock_con_plan_memoria_y_correo():
    """El supervisor delega en Recepción, Operaciones y Notificaciones; re-planifica al
    descubrir que no hay stock. Mismo escenario que antes, ahora vía arquitectura jerárquica."""
    memoria.guardar("1001", "Le gusta la ciencia ficción espacial")
    modelo = ModeloGuionado(guion=[
        # Supervisor: plan inicial
        AIMessage("", tool_calls=[llamada("planificar_tareas", 1, pasos=[
            "Identificar socio y verificar disponibilidad", "Evaluar elegibilidad",
            "Registrar préstamo o inscribir en espera", "Enviar correo"])]),
        # Supervisor: delega en Recepción
        AIMessage("", tool_calls=[llamada("delegar_recepcion", 2,
            instruccion="Identificar al socio y verificar disponibilidad de El Eco del Silencio",
            numero_socio="1001")]),
        # Recepción (sub-agente efímero): consulta socio + disponibilidad
        AIMessage("", tool_calls=[llamada("consultar_socio", 3, numero_socio="1001"),
                                  llamada("consultar_disponibilidad", 4, libro="El Eco del Silencio")]),
        AIMessage("Ana Torres identificada, sin multa. El Eco del Silencio sin ejemplares disponibles."),
        # Supervisor: re-plan al ver que no hay stock (adaptación)
        AIMessage("", tool_calls=[llamada("planificar_tareas", 5, pasos=[
            "Inscribir en lista de espera", "Buscar alternativa disponible", "Enviar correo"])]),
        # Supervisor: delega en Operaciones la inscripción en espera
        AIMessage("", tool_calls=[llamada("delegar_operaciones", 6, accion="espera",
            numero_socio="1001", libro="El Eco del Silencio")]),
        # Operaciones (sub-agente efímero): agrega a lista de espera
        AIMessage("", tool_calls=[llamada("agregar_lista_espera", 7,
            numero_socio="1001", libro="El Eco del Silencio")]),
        AIMessage("Inscrita en la lista de espera, posición 1."),
        # Supervisor: delega en Notificaciones el correo
        AIMessage("", tool_calls=[llamada("delegar_notificaciones", 8, numero_socio="1001",
            instruccion="Enviar correo avisando que quedó en lista de espera")]),
        # Notificaciones (sub-agente efímero): envía el correo
        AIMessage("", tool_calls=[llamada("enviar_correo", 9, numero_socio="1001",
            asunto="Lista de espera", cuerpo="Quedaste en espera.")]),
        AIMessage("Correo enviado."),
        # Supervisor: respuesta final al socio
        AIMessage("Quedaste primera en la lista de espera. Te sugiero 'La Última Frontera' (estante A5)."),
    ])
    agente = ag.crear_agente(llm=modelo)
    eventos = list(ag.ejecutar_turno(agente, "t1", "Soy el socio 1001, quiero El Eco del Silencio"))
    tipos = [e["tipo"] for e in eventos]

    # Hubo plan, re-plan (adaptación), delegaciones, herramientas, memoria y respuesta final
    assert tipos.count("plan") == 2
    assert {"herramienta", "resultado", "memoria", "delegacion", "respuesta"} <= set(tipos)
    # Las 3 delegaciones esperadas quedaron registradas con su agente correspondiente
    agentes_delegados = {e["agente"] for e in eventos if e["tipo"] == "delegacion"}
    assert agentes_delegados == {"recepcion", "operaciones", "notificaciones"}
    # La memoria de largo plazo se inyectó en el prompt de sistema del supervisor
    ultimo_prompt = modelo.vistos[-1][0].content
    assert "SOCIO IDENTIFICADO: 1001" in ultimo_prompt and "ciencia ficción" in ultimo_prompt
    # Efectos reales: espera registrada y correo en la bandeja
    assert len(correo.listar_bandeja()) == 1


def test_memoria_corto_plazo_entre_turnos():
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("delegar_recepcion", 1,
            instruccion="Identificar al socio", numero_socio="1003")]),
        AIMessage("", tool_calls=[llamada("consultar_socio", 2, numero_socio="1003")]),
        AIMessage("Carla Muñoz identificada."),
        AIMessage("Hola Carla."),
        AIMessage("Claro, Carla."),
    ])
    agente = ag.crear_agente(llm=modelo)
    list(ag.ejecutar_turno(agente, "t2", "Soy 1003"))
    list(ag.ejecutar_turno(agente, "t2", "¿Qué libros tengo?"))
    # En el segundo turno el supervisor recibe la conversación anterior (checkpointer)
    contenidos = " ".join(str(m.content) for m in modelo.vistos[-1])
    assert "Soy 1003" in contenidos
    # ...y el socio sigue identificado aunque no se volvió a delegar en Recepción
    assert "SOCIO IDENTIFICADO: 1003" in modelo.vistos[-1][0].content


def test_memoria_largo_plazo_sobrevive_nueva_conversacion():
    memoria.guardar("1001", "Prefiere libros de inteligencia artificial")
    recuerdos = memoria.recordar("1001", "recomiéndame algo de inteligencia artificial")
    assert recuerdos and "inteligencia artificial" in recuerdos[0]["nota"]
    assert memoria.recordar("1002", "inteligencia artificial") == []  # aislada por socio


def test_regresion_no_prestar_libro_solo_recomendado():
    """El supervisor delega el préstamo de una recomendación; ControlEscriturasMiddleware
    (dentro del sub-agente de Operaciones) bloquea la escritura contra el texto verbatim."""
    from rayen import db
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("delegar_operaciones", 101, accion="prestamo",
            numero_socio="1001", libro="Manual del Miedo")]),
        AIMessage("", tool_calls=[llamada("registrar_prestamo", 102,
                                           numero_socio="1001", libro="Manual del Miedo")]),
        AIMessage("No se pudo registrar el préstamo: no autorizado."),
        AIMessage("Te recomiendo Manual del Miedo, no he registrado un préstamo."),
    ])
    agente = ag.crear_agente(llm=modelo)
    eventos = list(ag.ejecutar_turno(agente, "regresion-sin-autorizacion",
        "Soy 1001. Si no hay Eco, recomiéndame un libro similar que pueda pedir prestado."))
    assert not any(p["titulo"] == "Manual del Miedo" for p in db.prestamos_activos("1001"))
    rechazados = [e for e in eventos if e.get("tipo") == "resultado" and e.get("nombre") == "registrar_prestamo"]
    assert rechazados and "NO AUTORIZADO" in rechazados[0]["contenido"]
    # La delegación a Operaciones quedó registrada aunque el préstamo fuera bloqueado
    assert any(e["tipo"] == "delegacion" and e["agente"] == "operaciones" for e in eventos)


def test_regresion_supervisor_inscribe_espera_omitida():
    """Aunque el supervisor diga que inscribió, la base de datos debe confirmarlo."""
    from rayen import db
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("delegar_recepcion", 111,
            instruccion="Identificar al socio", numero_socio="1001")]),
        AIMessage("", tool_calls=[llamada("consultar_socio", 112, numero_socio="1001")]),
        AIMessage("Ana Torres identificada."),
        AIMessage("Te inscribí en lista de espera."),
    ])
    agente = ag.crear_agente(llm=modelo)
    eventos = list(ag.ejecutar_turno(agente, "regresion-espera",
        "Soy socia 1001. Si no está disponible El Eco del Silencio, agrégame a la lista de espera."))
    assert any(e["socio_numero"] == "1001" for e in db.lista_espera_de(1, estados=("esperando",)))
    assert any(e.get("tipo") == "resultado" and e.get("nombre") == "agregar_lista_espera" for e in eventos)


def test_control_escrituras_usa_mensaje_verbatim_no_la_instruccion_del_supervisor():
    """E1: la instrucción (parafraseada) que recibe el sub-agente de Operaciones puede
    describir un préstamo, pero la autorización se evalúa contra el mensaje verbatim del
    socio en el turno, no contra esa instrucción."""
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("registrar_prestamo", 1,
                                           numero_socio="1001", libro="Manual del Miedo")]),
        AIMessage("listo"),
    ])
    instruccion_parafraseada = "Acción solicitada: prestamo. Socio: 1001. Libro: Manual del Miedo."
    mensaje_verbatim = "Soy 1001, recomiéndame algo similar, no lo pidas todavía."
    resultado = ag._invocar_subagente(
        "operaciones", ag.HERRAMIENTAS_OPERACIONES, ag.PROMPT_OPERACIONES, modelo,
        instruccion_parafraseada, mensaje_verbatim, middleware=[ag.ControlEscriturasMiddleware()])
    assert resultado["ok"] is True  # el sub-agente corrió sin excepción
    paso = resultado["pasos"][0]
    assert paso["herramienta"] == "registrar_prestamo"
    assert "NO AUTORIZADO" in paso["resultado"]["mensaje"]


def test_socio_identificado_a_traves_de_delegar_recepcion():
    """Extensión de _socio_identificado: debe reconocer un consultar_socio exitoso
    aunque viaje embebido en el artifact de un ToolMessage delegar_recepcion."""
    mensajes = [
        HumanMessage("Soy 1001"),
        AIMessage("", tool_calls=[llamada("delegar_recepcion", 1, instruccion="identificar")]),
        ToolMessage(
            content=json.dumps({"agente": "recepcion", "ok": True, "resumen": "Ana Torres identificada."}),
            name="delegar_recepcion", tool_call_id="call_1",
            artifact={"pasos": [{"herramienta": "consultar_socio", "args": {"numero_socio": "1001"},
                                 "resultado": {"ok": True, "numero": "1001", "nombre": "Ana Torres"}}]},
        ),
    ]
    assert ag._socio_identificado(mensajes) == "1001"


def test_redelegacion_recepcion_alternativa_y_operaciones_espera():
    """Re-delegación en el mismo turno: Recepción (disponibilidad) -> Recepción otra vez
    (alternativa) -> Operaciones (espera), igual al diagrama de secuencia del README."""
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("delegar_recepcion", 1,
            instruccion="Verificar disponibilidad de El Eco del Silencio", numero_socio="1001")]),
        AIMessage("", tool_calls=[llamada("consultar_disponibilidad", 2, libro="El Eco del Silencio")]),
        AIMessage("Sin ejemplares disponibles."),
        AIMessage("", tool_calls=[llamada("delegar_recepcion", 3,
            instruccion="Buscar una alternativa disponible de ciencia ficción espacial")]),
        AIMessage("", tool_calls=[llamada("buscar_catalogo", 4,
                                          consulta="ciencia ficción espacial", cantidad=2)]),
        AIMessage("La Última Frontera disponible, estante A5."),
        AIMessage("", tool_calls=[llamada("delegar_operaciones", 5, accion="espera",
            numero_socio="1001", libro="El Eco del Silencio")]),
        AIMessage("", tool_calls=[llamada("agregar_lista_espera", 6,
            numero_socio="1001", libro="El Eco del Silencio")]),
        AIMessage("Inscrita, posición 1."),
        AIMessage("Quedaste en espera; mientras, te sugiero 'La Última Frontera' (estante A5)."),
    ])
    agente = ag.crear_agente(llm=modelo)
    eventos = list(ag.ejecutar_turno(agente, "redeleg-1",
        "Soy 1001, quiero El Eco del Silencio; si no hay, agrégame a la lista de espera."))
    delegaciones = [e["agente"] for e in eventos if e["tipo"] == "delegacion"]
    assert delegaciones == ["recepcion", "recepcion", "operaciones"]
    assert any(e["tipo"] == "resultado" and e["nombre"] == "agregar_lista_espera" for e in eventos)


def test_subagente_con_error_no_propaga_excepcion():
    """E6: si el sub-agente efímero falla (aquí, simulando un corte del proveedor a mitad
    de camino con un guion agotado), la tool de delegación devuelve ok=false, no lanza."""
    modelo_sin_guion = ModeloGuionado(guion=[])
    resultado = ag._invocar_subagente("recepcion", ag.HERRAMIENTAS_RECEPCION, ag.PROMPT_RECEPCION,
                                       modelo_sin_guion, "buscar algo", "hola")
    assert resultado == {"agente": "recepcion", "ok": False, "error": "IndexError"}


def test_turno_completo_sobrevive_a_fallo_de_subagente():
    """El turno completo no se rompe si una delegación falla a mitad de camino."""
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("delegar_recepcion", 1, instruccion="buscar algo")]),
        # el guion se agota aquí: tanto la sub-llamada de Recepción como, luego, el propio
        # supervisor intentarán tomar el siguiente paso del guion y fallarán.
    ])
    agente = ag.crear_agente(llm=modelo)
    eventos = list(ag.ejecutar_turno(agente, "fallo-subagente", "¿qué novelas tienen?"))
    assert eventos and eventos[-1]["tipo"] == "respuesta"


class _RateLimitError(Exception):
    """Nombre deliberado para que diagnostico.clasificar_error la reconozca como 429."""


def test_error_429_del_supervisor_produce_evento_legible():
    """E8 punto 4: un 429 a nivel del supervisor no debe romper ejecutar_turno; debe
    traducirse en un evento 'error' legible y terminar con una respuesta, no una excepción."""

    class ModeloQueFalla(BaseChatModel):
        @property
        def _llm_type(self) -> str:
            return "falla"

        def bind_tools(self, tools: Any, **kwargs: Any):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            raise _RateLimitError("429 rate limited")

    agente = ag.crear_agente(llm=ModeloQueFalla())
    eventos = list(ag.ejecutar_turno(agente, "fallo-429", "¿qué novelas tienen?"))
    errores = [e for e in eventos if e["tipo"] == "error"]
    assert errores and "límite del proveedor" in errores[0]["mensaje"]
    assert eventos[-1]["tipo"] == "respuesta"

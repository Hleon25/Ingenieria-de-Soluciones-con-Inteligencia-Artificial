"""Pruebas de orquestación del agente con un LLM simulado (sin API keys).

El modelo falso sigue un guion de llamadas a herramientas, igual que lo haría
el LLM real. Así se verifica el cableado de LangChain: herramientas reales,
middleware de memoria, checkpointer y traducción a eventos para la interfaz.
"""
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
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
    memoria.guardar("1001", "Le gusta la ciencia ficción espacial")
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("consultar_socio", 1, numero_socio="1001")]),
        AIMessage("", tool_calls=[llamada("planificar_tareas", 2, pasos=[
            "Evaluar elegibilidad", "Revisar disponibilidad", "Registrar préstamo", "Enviar correo"])]),
        AIMessage("", tool_calls=[llamada("evaluar_elegibilidad", 3, numero_socio="1001"),
                                  llamada("consultar_disponibilidad", 4, libro="El Eco del Silencio")]),
        AIMessage("", tool_calls=[llamada("planificar_tareas", 5, pasos=[
            "Inscribir en lista de espera", "Buscar alternativa disponible", "Enviar correo"])]),
        AIMessage("", tool_calls=[llamada("agregar_lista_espera", 6, numero_socio="1001", libro="El Eco del Silencio"),
                                  llamada("enviar_correo", 7, numero_socio="1001", asunto="Lista de espera",
                                          cuerpo="Quedaste en espera.")]),
        AIMessage("Quedaste primera en la lista de espera. Te sugiero 'La Última Frontera' (estante A5)."),
    ])
    agente = ag.crear_agente(llm=modelo, modo="unico")
    eventos = list(ag.ejecutar_turno(agente, "t1", "Soy el socio 1001, quiero El Eco del Silencio"))
    tipos = [e["tipo"] for e in eventos]

    # Hubo plan, re-plan (adaptación), herramientas, memoria y respuesta final
    assert tipos.count("plan") == 2
    assert {"herramienta", "resultado", "memoria", "respuesta"} <= set(tipos)
    # La memoria de largo plazo se inyectó en el prompt de sistema tras identificar al socio
    ultimo_prompt = modelo.vistos[-1][0].content
    assert "SOCIO IDENTIFICADO: 1001" in ultimo_prompt and "ciencia ficción" in ultimo_prompt
    # Efectos reales: espera registrada y correo en la bandeja
    assert len(correo.listar_bandeja()) == 1


def test_memoria_corto_plazo_entre_turnos():
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("consultar_socio", 1, numero_socio="1003")]),
        AIMessage("Hola Carla."),
        AIMessage("Claro, Carla."),
    ])
    agente = ag.crear_agente(llm=modelo, modo="unico")
    list(ag.ejecutar_turno(agente, "t2", "Soy 1003"))
    list(ag.ejecutar_turno(agente, "t2", "¿Qué libros tengo?"))
    # En el segundo turno el modelo recibe la conversación anterior (checkpointer)
    contenidos = " ".join(str(m.content) for m in modelo.vistos[-1])
    assert "Soy 1003" in contenidos
    # ...y el socio sigue identificado aunque no se volvió a consultar
    assert "SOCIO IDENTIFICADO: 1003" in modelo.vistos[-1][0].content


def test_memoria_largo_plazo_sobrevive_nueva_conversacion():
    memoria.guardar("1001", "Prefiere libros de inteligencia artificial")
    recuerdos = memoria.recordar("1001", "recomiéndame algo de inteligencia artificial")
    assert recuerdos and "inteligencia artificial" in recuerdos[0]["nota"]
    assert memoria.recordar("1002", "inteligencia artificial") == []  # aislada por socio


def test_regresion_no_prestar_libro_solo_recomendado():
    """El modelo intenta registrar una recomendación, middleware bloquea la escritura."""
    from rayen import db
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("registrar_prestamo", 101,
                                           numero_socio="1001", libro="Manual del Miedo")]),
        AIMessage("Te recomiendo Manual del Miedo, no he registrado un préstamo."),
    ])
    agente = ag.crear_agente(llm=modelo, modo="unico")
    eventos = list(ag.ejecutar_turno(agente, "regresion-sin-autorizacion",
        "Soy 1001. Si no hay Eco, recomiéndame un libro similar que pueda pedir prestado."))
    assert not any(p["titulo"] == "Manual del Miedo" for p in db.prestamos_activos("1001"))
    rechazados = [e for e in eventos if e.get("tipo") == "resultado" and e.get("nombre") == "registrar_prestamo"]
    assert rechazados and "NO AUTORIZADO" in rechazados[0]["contenido"]


def test_regresion_supervisor_inscribe_espera_omitida():
    """Aunque el modelo diga que inscribió, la base de datos debe confirmarlo."""
    from rayen import db
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("consultar_socio", 111, numero_socio="1001")]),
        AIMessage("Te inscribí en lista de espera."),
    ])
    agente = ag.crear_agente(llm=modelo, modo="unico")
    eventos = list(ag.ejecutar_turno(agente, "regresion-espera",
        "Soy socia 1001. Si no está disponible El Eco del Silencio, agrégame a la lista de espera."))
    assert any(e["socio_numero"] == "1001" for e in db.lista_espera_de(1, estados=("esperando",)))
    assert any(e.get("tipo") == "resultado" and e.get("nombre") == "agregar_lista_espera" for e in eventos)

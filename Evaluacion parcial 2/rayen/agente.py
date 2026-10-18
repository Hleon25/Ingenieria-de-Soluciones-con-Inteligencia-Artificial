"""Orquestación del agente con LangChain (`create_agent`, construido sobre LangGraph).

Piezas que se ensamblan aquí:

1. LLM (Groq por defecto, intercambiable por .env)        -> "el cerebro"
2. 12 herramientas (consulta, escritura, razonamiento)     -> "las manos"
3. MemoriaSocioMiddleware                                  -> "el fichero de socios"
   - detecta al socio identificado en la conversación
   - recupera por similitud semántica sus recuerdos de largo plazo
   - los inyecta en el prompt de sistema antes de cada llamada al LLM
4. SummarizationMiddleware                                 -> "la libreta que se resume"
   - cuando la conversación crece, resume lo antiguo y conserva lo reciente
5. Checkpointer (InMemorySaver)                            -> "la libreta del mostrador"
   - memoria de corto plazo: guarda el estado de cada conversación (thread_id)

Ciclo de cada turno (patrón ReAct): el LLM piensa -> pide herramientas ->
observa resultados -> ajusta su plan -> ... -> responde.
"""
from __future__ import annotations

import json
import re
from typing import Iterator, NotRequired

from langchain.agents import AgentState, create_agent
from langchain.agents.middleware import AgentMiddleware, SummarizationMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from . import config, db, memoria
from .herramientas import TODAS

PROMPT_SISTEMA = """Eres "Rayen", el bibliotecario virtual de la Biblioteca Pública Municipal Rayen (Chile).
Hoy es {hoy}. Atiendes a socios en español, con un tono cordial y respuestas breves.

IDENTIFICACIÓN
- Para préstamos, renovaciones, devoluciones o listas de espera necesitas el número de socio.
  Si no lo tienes, pídelo. Cuando el socio lo escriba, llama a consultar_socio.
- Las búsquedas y recomendaciones del catálogo no requieren identificación.

PLANIFICACIÓN
- Si la solicitud tiene más de una etapa, llama primero a planificar_tareas con los pasos en orden
  de prioridad (primero validar, luego escribir, al final notificar).
- Si un resultado cambia la situación (rechazo, sin stock, libro inexistente), vuelve a llamar a
  planificar_tareas con el plan ajustado antes de seguir.

REGLAS DE DECISIÓN
- Préstamo: evaluar_elegibilidad -> consultar_disponibilidad -> registrar_prestamo -> enviar_correo de confirmación.
- Socio no elegible: no registres nada; explica los motivos y envía un correo de aviso.
- Sin ejemplares: inscribe al socio con agregar_lista_espera, busca con buscar_catalogo una alternativa
  similar CON ejemplares disponibles y ofrécela; envía correo confirmando la espera.
- Libro inexistente: dilo claramente y sugiere alternativas con buscar_catalogo. Nunca inventes libros.
- Renovación: registrar_renovacion; si se rechaza, explica el motivo. Confirma por correo si se renovó.
- Devolución: registrar_devolucion; informa atraso y multa si existen. Si el resultado trae
  siguiente_en_espera, envía un correo a ESE socio avisando que su libro está reservado.
- Las herramientas de escritura validan el reglamento; si devuelven ok=false, respeta el motivo.

MEMORIA
- Usa los recuerdos del socio (si aparecen abajo) para personalizar recomendaciones.
- Cuando el socio exprese gustos, preferencias o algo útil para el futuro, llama a guardar_memoria
  con una nota breve. No guardes datos sensibles.

FORMATO
- Nunca muestres JSON ni nombres de herramientas al socio. Indica el estante al recomendar un libro.
{contexto_socio}"""


class EstadoRayen(AgentState):
    socio_actual: NotRequired[str]
    recuerdos: NotRequired[list]
    consulta_recuerdos: NotRequired[str]


def _socio_identificado(mensajes) -> str | None:
    """Último socio identificado con éxito mediante consultar_socio."""
    for m in reversed(mensajes):
        if isinstance(m, ToolMessage) and m.name == "consultar_socio":
            try:
                datos = json.loads(m.content)
            except (TypeError, json.JSONDecodeError):
                continue
            if datos.get("ok"):
                return datos["numero"]
    return None


def _ultimo_mensaje_humano(mensajes) -> str:
    for m in reversed(mensajes):
        if isinstance(m, HumanMessage):
            return m.content if isinstance(m.content, str) else str(m.content)
    return ""


class MemoriaSocioMiddleware(AgentMiddleware[EstadoRayen]):
    """Recupera la memoria de largo plazo del socio y la inyecta en el prompt."""

    state_schema = EstadoRayen

    def before_model(self, state, runtime):
        mensajes = state["messages"]
        socio = _socio_identificado(mensajes) or state.get("socio_actual")
        if not socio:
            return None
        consulta = _ultimo_mensaje_humano(mensajes)
        clave = f"{socio}|{consulta}"
        if clave == state.get("consulta_recuerdos") and socio == state.get("socio_actual"):
            return None  # ya se recuperó para este mensaje: no se repite la búsqueda
        recuerdos = memoria.recordar(socio, consulta, k=4)
        return {"socio_actual": socio, "recuerdos": recuerdos, "consulta_recuerdos": clave}

    def wrap_model_call(self, request, handler):
        estado = request.state or {}
        return handler(request.override(system_prompt=construir_prompt(
            estado.get("socio_actual"), estado.get("recuerdos") or [])))


def construir_prompt(socio_actual: str | None = None, recuerdos: list | None = None) -> str:
    contexto = ""
    if socio_actual:
        socio = db.obtener_socio(socio_actual)
        nombre = socio["nombre"] if socio else ""
        contexto = f"\nSOCIO IDENTIFICADO: {socio_actual} {nombre}"
        if recuerdos:
            contexto += "\nRECUERDOS DE ATENCIONES ANTERIORES (memoria de largo plazo):\n" + "\n".join(
                f"- {r['nota']} ({r['fecha']})" for r in recuerdos)
        else:
            contexto += "\n(Sin recuerdos previos de este socio.)"
    return PROMPT_SISTEMA.format(hoy=config.hoy().strftime("%d-%m-%Y"), contexto_socio=contexto)


def crear_agente(llm=None, checkpointer=None):
    llm = llm or config.get_llm()
    return create_agent(
        model=llm,
        tools=TODAS,
        system_prompt=construir_prompt(),
        middleware=[
            MemoriaSocioMiddleware(),
            SummarizationMiddleware(model=llm, trigger=("tokens", 4000), keep=("messages", 10)),
        ],
        checkpointer=checkpointer or InMemorySaver(),
    )


# ---------------------------------------------------------------------------
# Ejecución de un turno, traducida a "eventos" legibles (para la interfaz y los scripts)
# ---------------------------------------------------------------------------
def _texto(contenido) -> str:
    if isinstance(contenido, str):
        return contenido
    return "".join(p.get("text", "") for p in contenido if isinstance(p, dict))


def _limpiar(texto: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", texto).strip()


def ejecutar_turno(agente, thread_id: str, mensaje: str) -> Iterator[dict]:
    """Ejecuta un turno y va entregando lo que hace el agente, paso a paso.

    Tipos de evento: memoria, plan, herramienta, resultado, resumen, respuesta.
    """
    cfg = {"configurable": {"thread_id": thread_id}, "recursion_limit": 40}
    for actualizacion in agente.stream({"messages": [HumanMessage(mensaje)]}, cfg, stream_mode="updates"):
        for nodo, cambios in actualizacion.items():
            if not cambios:
                continue
            if "recuerdos" in cambios:
                yield {"tipo": "memoria", "socio": cambios.get("socio_actual"), "recuerdos": cambios["recuerdos"]}
            if "Summarization" in nodo and cambios.get("messages"):
                yield {"tipo": "resumen"}
                continue
            for m in cambios.get("messages", []) or []:
                if isinstance(m, AIMessage):
                    for llamada in m.tool_calls:
                        if llamada["name"] == "planificar_tareas":
                            yield {"tipo": "plan", "pasos": llamada["args"].get("pasos", [])}
                        else:
                            yield {"tipo": "herramienta", "nombre": llamada["name"], "args": llamada["args"]}
                    if not m.tool_calls and _texto(m.content).strip():
                        yield {"tipo": "respuesta", "texto": _limpiar(_texto(m.content))}
                elif isinstance(m, ToolMessage) and m.name != "planificar_tareas":
                    yield {"tipo": "resultado", "nombre": m.name, "contenido": m.content}

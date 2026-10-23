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

from . import autorizaciones, config, db, memoria, operaciones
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
- Sin ejemplares: si el socio pidió inscribirse en espera, usa agregar_lista_espera; busca con
  buscar_catalogo una alternativa CON ejemplares disponibles y OFRÉCELA.
- Una recomendación NUNCA autoriza un préstamo: NO uses registrar_prestamo para un libro recomendado
  a menos que el usuario solicite explícitamente ESE libro. Si pregunta qué podría pedir, solo informa.
- La autorización para una escritura se evalúa POR TURNO: nunca asumas que una intención pasada
  autoriza una operación nueva. Si el usuario acepta una sugerencia, solicita el título explícito.
- Antes de confirmar un préstamo, renovación, devolución, espera o correo, DEBES observar un resultado
  real de la herramienta con ok=true. Si falla o no fue llamada, NO afirmes que se hizo.
- Si pedían anotar una espera y el agente omitió la escritura, el orquestador la verificará al cierre.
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
    # Mensaje real del socio en este turno. Los trabajadores del modo jerárquico reciben una orden
    # redactada por el Manager; la autorización de escrituras se evalúa contra este texto, no contra esa orden.
    mensaje_usuario: NotRequired[str]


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


class ControlEscriturasMiddleware(AgentMiddleware[EstadoRayen]):
    """Barrera de autorización ANTES de que las herramientas escriban en SQLite."""

    state_schema = EstadoRayen

    def wrap_tool_call(self, request, handler):
        llamada = request.tool_call
        if llamada["name"] == "registrar_prestamo":
            estado = request.state or {}
            texto = estado.get("mensaje_usuario") or _ultimo_mensaje_humano(estado.get("messages", []))
            libro = str(llamada.get("args", {}).get("libro", ""))
            if not autorizaciones.autoriza_prestamo(texto, libro):
                return ToolMessage(
                    content=json.dumps({
                        "ok": False,
                        "mensaje": "PRÉSTAMO NO AUTORIZADO: el usuario no pidió expresamente "
                                   "el préstamo de ese título en el turno actual. "
                                   "Recomendar no significa prestar. Pregunta si desea ese título."
                    }, ensure_ascii=False),
                    name="registrar_prestamo",
                    tool_call_id=llamada["id"],
                )
        return handler(request)


class MemoriaSocioMiddleware(AgentMiddleware[EstadoRayen]):
    """Recupera la memoria de largo plazo del socio y la inyecta en el prompt."""

    state_schema = EstadoRayen

    def __init__(self, plantilla: str | None = None):
        super().__init__()
        self.plantilla = plantilla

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
            estado.get("socio_actual"), estado.get("recuerdos") or [], self.plantilla)))


def construir_prompt(socio_actual: str | None = None, recuerdos: list | None = None,
                     plantilla: str | None = None) -> str:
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
    return (plantilla or PROMPT_SISTEMA).format(hoy=config.hoy().strftime("%d-%m-%Y"), contexto_socio=contexto)


def crear_agente(llm=None, checkpointer=None, modo: str | None = None):
    """`modo`: "jerarquico" (Manager + 3 trabajadores, por defecto) o "unico" (un solo agente).

    Se puede fijar con la variable RAYEN_MODO_AGENTE. El modo único se conserva como
    línea base para comparar contra la orquestación jerárquica.
    """
    llm = llm or config.get_llm()
    modo = (modo or config.MODO_AGENTE).strip().lower()
    if modo == "jerarquico":
        from .multiagente import crear_agente_jerarquico
        return crear_agente_jerarquico(llm, checkpointer)
    if modo != "unico":
        raise ValueError(f"Modo de agente no admitido: {modo!r} (usa 'jerarquico' o 'unico').")
    return create_agent(
        model=llm,
        tools=TODAS,
        system_prompt=construir_prompt(),
        middleware=[
            ControlEscriturasMiddleware(),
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


def _agente_de(herramienta: str) -> str:
    from .multiagente import AGENTE_DE_HERRAMIENTA
    return AGENTE_DE_HERRAMIENTA.get(herramienta, "")


def _limpiar(texto: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", texto).strip()


def _socio_confirmado(agente, cfg: dict, eventos: list[dict]) -> str | None:
    """Solo considera socios verificados por herramientas o memoria del hilo."""
    for ev in reversed(eventos):
        if ev.get("tipo") == "resultado" and ev.get("nombre") == "consultar_socio":
            try:
                datos = json.loads(ev["contenido"])
            except (ValueError, TypeError):
                continue
            if datos.get("ok"):
                return str(datos["numero"])
    try:
        return agente.get_state(cfg).values.get("socio_actual")
    except (AttributeError, KeyError, TypeError):
        return None


def ejecutar_turno(agente, thread_id: str, mensaje: str) -> Iterator[dict]:
    """Ejecuta el agente, controla escrituras y verifica esperas solicitadas.

    Incluye un supervisor determinista: si se solicitó explícitamente entrar en
    lista de espera, pero el LLM omitió hacerlo, realiza la inscripción validada
    y registra la operación en la traza. No inventa éxitos de herramientas.
    """
    cfg = {"configurable": {"thread_id": thread_id}, "recursion_limit": 40}
    eventos: list[dict] = []
    respuesta = ""
    # subgraphs=True: en el modo jerárquico los trabajadores corren como subgrafos del Manager;
    # `ns` viene vacío para el agente principal y con valores para un trabajador.
    for ns, actualizacion in agente.stream({"messages": [HumanMessage(mensaje)]}, cfg,
                                           stream_mode="updates", subgraphs=True):
        for nodo, cambios in actualizacion.items():
            if not cambios:
                continue
            if ns:  # paso interno de un trabajador: se etiqueta con su agente; su texto no es la respuesta final
                for m in cambios.get("messages", []) or []:
                    if isinstance(m, AIMessage):
                        for llamada in m.tool_calls:
                            ev = {"tipo": "herramienta", "nombre": llamada["name"], "args": llamada["args"],
                                  "agente": _agente_de(llamada["name"])}
                            eventos.append(ev)
                            yield ev
                    elif isinstance(m, ToolMessage):
                        ev = {"tipo": "resultado", "nombre": m.name, "contenido": m.content,
                              "agente": _agente_de(m.name)}
                        eventos.append(ev)
                        yield ev
                continue
            if "recuerdos" in cambios:
                ev = {"tipo": "memoria", "socio": cambios.get("socio_actual"), "recuerdos": cambios["recuerdos"]}
                eventos.append(ev)
                yield ev
            if "Summarization" in nodo and cambios.get("messages"):
                ev = {"tipo": "resumen"}
                eventos.append(ev)
                yield ev
                continue
            for m in cambios.get("messages", []) or []:
                if isinstance(m, AIMessage):
                    for llamada in m.tool_calls:
                        if llamada["name"] == "planificar_tareas":
                            ev = {"tipo": "plan", "pasos": llamada["args"].get("pasos", [])}
                        elif llamada["name"].startswith("delegar_"):
                            ev = {"tipo": "delegacion", "agente": llamada["name"].removeprefix("delegar_"),
                                  "tarea": llamada["args"].get("tarea", "")}
                        else:
                            ev = {"tipo": "herramienta", "nombre": llamada["name"], "args": llamada["args"]}
                        eventos.append(ev)
                        yield ev
                    if not m.tool_calls and _texto(m.content).strip():
                        respuesta = _limpiar(_texto(m.content))
                elif isinstance(m, ToolMessage) and (m.name or "").startswith("delegar_"):
                    ev = {"tipo": "informe", "agente": m.name.removeprefix("delegar_"),
                          "texto": _texto(m.content)}
                    eventos.append(ev)
                    yield ev
                elif isinstance(m, ToolMessage) and m.name != "planificar_tareas":
                    ev = {"tipo": "resultado", "nombre": m.name, "contenido": m.content}
                    eventos.append(ev)
                    yield ev

    # Verificación de persistencia de lista de espera pedida *en este turno*.
    # Se realiza aun cuando el modelo diga que todo salió bien: SQLite manda.
    ficha = autorizaciones.solicitud_alta_espera(mensaje)
    if ficha and operaciones.disponibilidad(ficha["id"]).get("disponibles") == 0:
        socio = _socio_confirmado(agente, cfg, eventos)
        if socio:
            inscritos = db.lista_espera_de(ficha["id"], estados=("esperando", "notificado"))
            inscrito = any(e["socio_numero"] == socio for e in inscritos)
            if not inscrito:
                ev = {"tipo": "herramienta", "nombre": "agregar_lista_espera",
                      "args": {"numero_socio": socio, "libro": ficha["titulo"]}}
                eventos.append(ev)
                yield ev
                resultado = operaciones.agregar_lista_espera(socio, ficha["titulo"])
                ev = {"tipo": "resultado", "nombre": "agregar_lista_espera",
                      "contenido": json.dumps(resultado, ensure_ascii=False)}
                eventos.append(ev)
                yield ev
                if resultado.get("ok"):
                    respuesta += (f"\n\n✅ Verificado en base de datos: estás en la lista de espera de "
                                  f"'{ficha['titulo']}' (posición {resultado['posicion']}).")
                else:
                    # Si el modelo había afirmado éxito sin ejecutarlo, se reemplaza
                    # esa parte por el resultado verificable para evitar confusión.
                    respuesta = (f"⚠️ No se pudo confirmar tu inscripción en la lista de espera "
                                 f"de '{ficha['titulo']}': {resultado['mensaje']}\n\n"
                                 "Puedes solicitar una recomendación sin registrar préstamos adicionales.")
        else:
            respuesta += "\n\n⚠️ No se pudo verificar la inscripción: necesito confirmar tu número de socio."

    # La escritura debe aparecer como resultado exitoso, no solo como promesa del LLM.
    prestamos_ok = []
    for ev in eventos:
        if ev.get("tipo") == "resultado" and ev.get("nombre") == "registrar_prestamo":
            try:
                r = json.loads(ev["contenido"])
                if r.get("ok"):
                    prestamos_ok.append(r.get("titulo"))
            except (ValueError, TypeError, AttributeError):
                pass
    # No falsear una confirmación en el turno actual si la herramienta fue bloqueada.
    if re.search(r"\b(?:te he prestado|te preste|he registrado el prestamo|prestamo registrado)\b",
                 autorizaciones.normalizar(respuesta)) and not prestamos_ok:
        espera = ""
        if "✅ Verificado" in respuesta:
            espera = "\n\n✅ Verificado" + respuesta.split("✅ Verificado", 1)[1]
        respuesta = ("⚠️ No se registró un préstamo nuevo en esta solicitud. "
                     "Si deseas uno de los libros recomendados, pídelo expresamente por su título."
                     + espera)
    yield {"tipo": "respuesta", "texto": respuesta or "No se obtuvo una respuesta; revisa el historial de herramientas."}

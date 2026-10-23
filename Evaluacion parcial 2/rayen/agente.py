"""Orquestación jerárquica del agente con LangChain (`create_agent`) sobre LangGraph.

Un Supervisor coordina 4 especialistas delegando con herramientas (`delegar_*`);
cada una ejecuta internamente su propio sub-agente efímero (sin checkpointer,
con límite de recursión bajo) y le devuelve al supervisor un resumen compacto
más el detalle completo de lo que hizo, sin inflar el contexto del supervisor
(`response_format="content_and_artifact"`).

Piezas que se ensamblan:

1. Supervisor (create_agent, checkpointer, memoria largo plazo, resumen)   -> "quien coordina"
2. 4 especialistas, cada uno con su propio subconjunto de herramientas:
   - Recepción (solo lectura): identifica al socio, busca catálogo, disponibilidad.
   - Elegibilidad (solo lectura): aplica el reglamento, calcula fechas/multas.
   - Operaciones (ÚNICO con escritura): préstamo, renovación, devolución, espera.
   - Notificaciones: envía correo.
3. MemoriaSocioMiddleware                                  -> "el fichero de socios" (solo supervisor)
4. SummarizationMiddleware                                 -> "la libreta que se resume" (solo supervisor)
5. ControlEscriturasMiddleware                              -> barrera de autorización (solo Operaciones)
6. Checkpointer (InMemorySaver)                             -> memoria de corto plazo (solo supervisor)

El sub-agente de Operaciones arranca su conversación con el mensaje VERBATIM del
socio (propagado vía `ToolRuntime.context`, no vía los argumentos que redacta el
supervisor), para que `ControlEscriturasMiddleware` siga evaluando la autorización
contra las palabras reales del socio y no contra una paráfrasis.
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from typing import Iterator, Literal, NotRequired

from langchain.agents import AgentState, create_agent
from langchain.agents.middleware import AgentMiddleware, SummarizationMiddleware
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from . import autorizaciones, config, db, diagnostico, memoria, modelos, operaciones
from .herramientas import (
    HERRAMIENTAS_ELEGIBILIDAD,
    HERRAMIENTAS_NOTIFICACIONES,
    HERRAMIENTAS_OPERACIONES,
    HERRAMIENTAS_RECEPCION,
    guardar_memoria,
    planificar_tareas,
)

RECURSION_LIMIT_SUBAGENTE = 10  # ~4 iteraciones ReAct con 2-4 herramientas; evita loops descontrolados
_LOCK_OPERACIONES = threading.Lock()  # evita invocaciones paralelas del sub-agente con escritura


@dataclass
class ContextoTurno:
    """Mensaje verbatim del socio en el turno actual (vía ToolRuntime.context)."""
    mensaje_original: str = ""


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------
PROMPT_SUPERVISOR = """Eres "Rayen", el supervisor del equipo de bibliotecarios virtuales de la
Biblioteca Pública Municipal Rayen (Chile). Hoy es {hoy}. Atiendes en español, con tono cordial y
respuestas breves. No resuelves las tareas tú mismo: coordinas a 4 especialistas delegando con
delegar_recepcion, delegar_elegibilidad, delegar_operaciones y delegar_notificaciones. Revisas lo
que cada uno reporta y decides el siguiente paso.

EQUIPO
- Recepción (solo lectura): identifica al socio por su número, busca en el catálogo por
  significado, consulta disponibilidad de ejemplares.
- Elegibilidad (solo lectura): aplica el reglamento, calcula fechas y multas estimadas.
- Operaciones (único con escritura): registra préstamos, renovaciones, devoluciones y listas
  de espera.
- Notificaciones: envía el correo de confirmación o aviso correspondiente.

IDENTIFICACIÓN
- Para préstamos, renovaciones, devoluciones o listas de espera necesitas el número de socio.
  Si no lo tienes, pídelo. Cuando el socio lo escriba, delega en Recepción para confirmarlo.
- Las búsquedas y recomendaciones del catálogo no requieren identificación.

PLANIFICACIÓN
- Si la solicitud tiene más de una etapa, llama primero a planificar_tareas con los pasos en
  orden de prioridad (primero validar, luego escribir, al final notificar).
- Si el resultado de una delegación cambia la situación (rechazo, sin stock, libro inexistente),
  vuelve a llamar a planificar_tareas con el plan ajustado antes de seguir delegando.

REGLAS DE DECISIÓN
- Préstamo: delegar_recepcion (confirmar socio y disponibilidad) -> delegar_operaciones
  (accion="prestamo") -> delegar_notificaciones (confirmación). delegar_elegibilidad es orientativo:
  úsalo para explicarle motivos al socio, pero la decisión real la aplica Operaciones.
- Socio no elegible o préstamo rechazado: no vuelvas a intentarlo en este turno; explica los
  motivos exactos que reportó Operaciones y delega en Notificaciones un correo de aviso.
- Sin ejemplares: si el socio pidió inscribirse en espera, delegar_operaciones(accion="espera");
  delega también en Recepción una alternativa CON ejemplares disponibles y ofrécela.
- Una recomendación NUNCA autoriza un préstamo: no deleges accion="prestamo" para un libro
  recomendado a menos que el usuario solicite explícitamente ESE libro en este turno. Si pregunta
  qué podría pedir, solo informa.
- La autorización para una escritura se evalúa POR TURNO: nunca asumas que una intención pasada
  autoriza una operación nueva. Si el usuario acepta una sugerencia, pide el título explícito.
- Antes de confirmar un préstamo, renovación, devolución, espera o correo, DEBES observar un
  resultado real de la delegación con ok=true. Si falla o no fue delegada, NO afirmes que se hizo.
- Libro inexistente: dilo claramente y delega en Recepción alternativas reales. Nunca inventes libros.
- Renovación: delegar_operaciones(accion="renovacion"); si se rechaza, explica el motivo. Confirma
  por correo si se renovó.
- Devolución: delegar_operaciones(accion="devolucion"); informa atraso y multa si existen. Si el
  resultado trae siguiente_en_espera, delega en Notificaciones un correo a ESE socio.
- Las delegaciones de escritura validan el reglamento internamente; si devuelven ok=false, respeta
  el motivo y no repitas la misma operación en este turno.

MEMORIA
- Usa los recuerdos del socio (si aparecen abajo) para personalizar las instrucciones que le das
  a Recepción al pedir recomendaciones.
- Cuando el socio exprese gustos, preferencias o algo útil para el futuro, llama directamente a
  guardar_memoria con una nota breve. No guardes datos sensibles.

FORMATO
- Nunca muestres JSON ni nombres de herramientas o agentes al socio. Indica el estante al
  recomendar un libro.
{contexto_socio}"""

PROMPT_RECEPCION = """Eres el especialista de Recepción de la Biblioteca Rayen. Solo tienes
herramientas de lectura: buscar_catalogo, consultar_disponibilidad, consultar_socio. No puedes
registrar nada. Resuelve exactamente la instrucción del supervisor y responde con un resumen
breve y preciso (números de socio, títulos, estantes, disponibilidad), para que el supervisor
decida el siguiente paso. Nunca inventes libros ni datos de socios."""

PROMPT_ELEGIBILIDAD = """Eres el especialista de Elegibilidad de la Biblioteca Rayen. Solo tienes
evaluar_elegibilidad y calcular_fechas. No puedes registrar nada. Aplica el reglamento a la
instrucción del supervisor y responde con la decisión y los motivos exactos que reportan las
herramientas, sin suavizarlos ni inventar excepciones."""

PROMPT_OPERACIONES = """Eres el especialista de Operaciones de la Biblioteca Rayen, el ÚNICO con
permiso de escritura: registrar_prestamo, registrar_renovacion, registrar_devolucion,
agregar_lista_espera. Cada una valida el reglamento por su cuenta y puede rechazar la operación
(ok=false): si eso ocurre, reporta el motivo exacto, no reintentes con otro argumento ni inventes
un resultado distinto. Ejecuta solo la acción que pide la instrucción del supervisor, una vez."""

PROMPT_NOTIFICACIONES = """Eres el especialista de Notificaciones de la Biblioteca Rayen. Solo
tienes enviar_correo. Redacta un asunto y cuerpo breves y claros según la instrucción del
supervisor y envíalo una sola vez al número de socio indicado."""


class EstadoRayen(AgentState):
    socio_actual: NotRequired[str]
    recuerdos: NotRequired[list]
    consulta_recuerdos: NotRequired[str]


def _texto(contenido) -> str:
    if isinstance(contenido, str):
        return contenido
    return "".join(p.get("text", "") for p in contenido if isinstance(p, dict))


def _limpiar(texto: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", texto).strip()


def _socio_identificado(mensajes) -> str | None:
    """Último socio identificado con éxito, directo o a través de una delegación a Recepción."""
    for m in reversed(mensajes):
        if not isinstance(m, ToolMessage):
            continue
        if m.name == "consultar_socio":
            try:
                datos = json.loads(m.content)
            except (TypeError, json.JSONDecodeError):
                continue
            if datos.get("ok"):
                return datos["numero"]
        elif m.name == "delegar_recepcion":
            pasos = (m.artifact or {}).get("pasos", []) if isinstance(m.artifact, dict) else []
            for paso in reversed(pasos):
                if paso.get("herramienta") != "consultar_socio":
                    continue
                resultado = paso.get("resultado") or {}
                if isinstance(resultado, dict) and resultado.get("ok"):
                    return resultado.get("numero")
    return None


def _ultimo_mensaje_humano(mensajes) -> str:
    for m in reversed(mensajes):
        if isinstance(m, HumanMessage):
            return m.content if isinstance(m.content, str) else str(m.content)
    return ""


class ControlEscriturasMiddleware(AgentMiddleware[EstadoRayen]):
    """Barrera de autorización ANTES de que registrar_prestamo escriba en SQLite.

    Vive dentro del sub-agente efímero de Operaciones. Su único HumanMessage es
    siempre el mensaje verbatim del socio (ver `_invocar_subagente`), así que esta
    lógica evalúa la autorización contra las palabras reales, nunca contra la
    instrucción (parafraseada) del supervisor.
    """

    state_schema = EstadoRayen

    def wrap_tool_call(self, request, handler):
        llamada = request.tool_call
        if llamada["name"] == "registrar_prestamo":
            texto = _ultimo_mensaje_humano((request.state or {}).get("messages", []))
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
    """Recupera la memoria de largo plazo del socio y la inyecta en el prompt del supervisor."""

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
        return handler(request.override(system_prompt=construir_prompt_supervisor(
            estado.get("socio_actual"), estado.get("recuerdos") or [])))


def construir_prompt_supervisor(socio_actual: str | None = None, recuerdos: list | None = None) -> str:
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
    return PROMPT_SUPERVISOR.format(hoy=config.hoy().strftime("%d-%m-%Y"), contexto_socio=contexto)


# ---------------------------------------------------------------------------
# Sub-agentes efímeros (sin checkpointer propio, recursion_limit bajo)
# ---------------------------------------------------------------------------
def _invocar_subagente(nombre: str, tools: list, prompt_base: str, llm,
                        instruccion: str, mensaje_humano: str,
                        middleware: list | None = None) -> dict:
    """Construye un sub-agente efímero, lo corre con `.stream()` y traduce su traza.

    Devuelve {"agente", "ok": True, "resumen", "pasos": [...]} o, si algo falla
    (incluido exceder recursion_limit), {"agente", "ok": False, "error": tipo}.
    Nunca propaga la excepción al supervisor (E6).
    """
    prompt = prompt_base
    if instruccion:
        prompt = f"{prompt_base}\n\nINSTRUCCIÓN DEL SUPERVISOR PARA ESTE PASO:\n{instruccion}"
    subagente = create_agent(model=llm, tools=tools, system_prompt=prompt, middleware=middleware or [])
    pendientes: dict[str, dict] = {}
    pasos: list[dict] = []
    resumen = ""
    try:
        for actualizacion in subagente.stream(
            {"messages": [HumanMessage(mensaje_humano)]},
            {"recursion_limit": RECURSION_LIMIT_SUBAGENTE},
            stream_mode="updates",
        ):
            for cambios in actualizacion.values():
                for m in (cambios or {}).get("messages", []) or []:
                    if isinstance(m, AIMessage):
                        for llamada in m.tool_calls:
                            pendientes[llamada["id"]] = {"herramienta": llamada["name"], "args": llamada["args"]}
                        if not m.tool_calls and _texto(m.content).strip():
                            resumen = _limpiar(_texto(m.content))
                    elif isinstance(m, ToolMessage):
                        paso = pendientes.pop(m.tool_call_id, {"herramienta": m.name, "args": {}})
                        try:
                            resultado = json.loads(m.content)
                        except (TypeError, ValueError):
                            resultado = m.content
                        pasos.append({**paso, "resultado": resultado})
    except Exception as exc:
        return {"agente": nombre, "ok": False, "error": type(exc).__name__}
    return {"agente": nombre, "ok": True, "resumen": resumen or "Sin respuesta del especialista.", "pasos": pasos}


def _empaquetar(resultado: dict) -> tuple[str, dict]:
    """content_and_artifact: el supervisor ve un resumen compacto; el detalle va al artifact."""
    content = json.dumps({k: v for k, v in resultado.items() if k != "pasos"}, ensure_ascii=False)
    artifact = {"pasos": resultado.get("pasos", [])}
    return content, artifact


def _mensaje_turno(runtime: ToolRuntime) -> str:
    ctx = runtime.context
    return getattr(ctx, "mensaje_original", "") or "" if ctx is not None else ""


def _crear_herramientas_delegacion(llm_subagentes) -> list:
    """Cierra las 4 tools de delegación sobre el LLM de sub-agentes de esta sesión."""

    @tool(response_format="content_and_artifact")
    def delegar_recepcion(instruccion: str, runtime: ToolRuntime, numero_socio: str = "") -> tuple[str, dict]:
        """Delega en el especialista de Recepción (solo lectura): identifica al socio
        por su número, busca libros en el catálogo por significado y consulta
        disponibilidad de ejemplares. Úsalo antes de evaluar elegibilidad u operar."""
        instr = instruccion
        if numero_socio:
            instr += f"\nNúmero de socio: {numero_socio}."
        resultado = _invocar_subagente("recepcion", HERRAMIENTAS_RECEPCION, PROMPT_RECEPCION,
                                        llm_subagentes, instr, _mensaje_turno(runtime))
        return _empaquetar(resultado)

    @tool(response_format="content_and_artifact")
    def delegar_elegibilidad(numero_socio: str, runtime: ToolRuntime, libro: str = "",
                              instruccion: str = "") -> tuple[str, dict]:
        """Delega en el especialista de Elegibilidad: aplica el reglamento (multas,
        préstamos vencidos, límite de préstamos) y calcula fechas/multas estimadas.
        No escribe nada en la base de datos."""
        instr = f"Socio: {numero_socio}."
        if libro:
            instr += f" Libro: {libro}."
        if instruccion:
            instr += f" {instruccion}"
        resultado = _invocar_subagente("elegibilidad", HERRAMIENTAS_ELEGIBILIDAD, PROMPT_ELEGIBILIDAD,
                                        llm_subagentes, instr, _mensaje_turno(runtime))
        return _empaquetar(resultado)

    @tool(response_format="content_and_artifact")
    def delegar_operaciones(accion: Literal["prestamo", "renovacion", "devolucion", "espera"],
                             numero_socio: str, libro: str, runtime: ToolRuntime,
                             instruccion: str = "") -> tuple[str, dict]:
        """Delega en el especialista de Operaciones (ÚNICO con permiso de escritura):
        registra préstamos, renovaciones, devoluciones o inscripciones en lista de
        espera. La autorización de un préstamo se valida contra las palabras
        textuales del socio en este turno, no contra esta instrucción."""
        instr = f"Acción solicitada: {accion}. Socio: {numero_socio}. Libro: {libro}."
        if instruccion:
            instr += f" {instruccion}"
        with _LOCK_OPERACIONES:
            resultado = _invocar_subagente("operaciones", HERRAMIENTAS_OPERACIONES, PROMPT_OPERACIONES,
                                            llm_subagentes, instr, _mensaje_turno(runtime),
                                            middleware=[ControlEscriturasMiddleware()])
        return _empaquetar(resultado)

    @tool(response_format="content_and_artifact")
    def delegar_notificaciones(numero_socio: str, instruccion: str, runtime: ToolRuntime) -> tuple[str, dict]:
        """Delega en el especialista de Notificaciones: envía un correo (simulado)
        al socio indicado, con el asunto y contenido que describas en la instrucción."""
        instr = f"Socio: {numero_socio}. {instruccion}"
        resultado = _invocar_subagente("notificaciones", HERRAMIENTAS_NOTIFICACIONES, PROMPT_NOTIFICACIONES,
                                        llm_subagentes, instr, _mensaje_turno(runtime))
        return _empaquetar(resultado)

    return [delegar_recepcion, delegar_elegibilidad, delegar_operaciones, delegar_notificaciones]


def crear_agente(llm=None, llm_subagentes=None, checkpointer=None):
    """Construye el supervisor. Si no se inyecta `llm`, usa `modelos.crear_llm("supervisor")`.
    Si no se inyecta `llm_subagentes`, reutiliza `llm` (si fue inyectado) o construye uno
    con `modelos.crear_llm("subagente")` — así los tests que solo inyectan `llm=modelo` (un
    `ModeloGuionado` falso) nunca disparan una llamada real para los sub-agentes."""
    llm_supervisor = llm or modelos.crear_llm("supervisor")
    llm_sub = llm_subagentes or llm or modelos.crear_llm("subagente")
    tools = [planificar_tareas, guardar_memoria, *_crear_herramientas_delegacion(llm_sub)]
    return create_agent(
        model=llm_supervisor,
        tools=tools,
        system_prompt=construir_prompt_supervisor(),
        context_schema=ContextoTurno,
        middleware=[
            MemoriaSocioMiddleware(),
            SummarizationMiddleware(model=llm_supervisor, trigger=("tokens", 4000), keep=("messages", 10)),
        ],
        checkpointer=checkpointer or InMemorySaver(),
    )


# ---------------------------------------------------------------------------
# Ejecución de un turno, traducida a "eventos" legibles (para la interfaz y los scripts)
# ---------------------------------------------------------------------------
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
    """Ejecuta el supervisor, controla escrituras y verifica esperas solicitadas.

    Cada delegación (`delegar_*`) se traduce en un evento `delegacion` al pedirse,
    y en los eventos granulares `herramienta`/`resultado` de siempre al desempacar
    el detalle (`artifact`) que devolvió el especialista. Un error del proveedor
    (429, timeout, auth) durante el turno se traduce en un evento `error` legible
    en vez de propagar la excepción.

    Incluye un supervisor determinista: si se solicitó explícitamente entrar en
    lista de espera, pero el LLM omitió hacerlo, realiza la inscripción validada
    y registra la operación en la traza. No inventa éxitos de herramientas.
    """
    cfg = {"configurable": {"thread_id": thread_id}, "recursion_limit": 40}
    contexto = ContextoTurno(mensaje_original=mensaje)
    eventos: list[dict] = []
    respuesta = ""
    try:
        for actualizacion in agente.stream({"messages": [HumanMessage(mensaje)]}, cfg,
                                            context=contexto, stream_mode="updates"):
            for nodo, cambios in actualizacion.items():
                if not cambios:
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
                                      "args": llamada["args"]}
                            else:
                                ev = {"tipo": "herramienta", "nombre": llamada["name"], "args": llamada["args"]}
                            eventos.append(ev)
                            yield ev
                        if not m.tool_calls and _texto(m.content).strip():
                            respuesta = _limpiar(_texto(m.content))
                    elif isinstance(m, ToolMessage) and m.name != "planificar_tareas":
                        if m.name.startswith("delegar_"):
                            pasos = (m.artifact or {}).get("pasos", []) if isinstance(m.artifact, dict) else []
                            for paso in pasos:
                                ev_h = {"tipo": "herramienta", "nombre": paso.get("herramienta"),
                                        "args": paso.get("args", {})}
                                eventos.append(ev_h)
                                yield ev_h
                                ev_r = {"tipo": "resultado", "nombre": paso.get("herramienta"),
                                        "contenido": json.dumps(paso.get("resultado"), ensure_ascii=False)}
                                eventos.append(ev_r)
                                yield ev_r
                        else:
                            ev = {"tipo": "resultado", "nombre": m.name, "contenido": m.content}
                            eventos.append(ev)
                            yield ev
    except Exception as exc:
        detalle = diagnostico.clasificar_error(exc)
        ev = {"tipo": "error", "mensaje": detalle}
        eventos.append(ev)
        yield ev
        yield {"tipo": "respuesta", "texto": f"⚠️ {detalle}\n\n{diagnostico.resumir_fallo(eventos)}"}
        return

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

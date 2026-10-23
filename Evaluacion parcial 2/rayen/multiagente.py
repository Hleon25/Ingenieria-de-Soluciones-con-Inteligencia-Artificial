"""Orquestación multi-agente JERÁRQUICA: un Manager que delega en trabajadores especializados.

Equivale al modo `Process.hierarchical` visto en clases (CrewAI), construido con el mismo
LangChain/LangGraph del resto del proyecto:

    Manager (LLM propio, con memoria y resumen)
      |-- delegar_consulta         -> agente de Consulta      (catálogo, disponibilidad, reglamento)
      |-- delegar_circulacion      -> agente de Circulación   (préstamo, renovación, devolución, espera)
      `-- delegar_comunicaciones   -> agente de Comunicaciones (correo y memoria de largo plazo)

El Manager planifica, decide a quién delegar y en qué orden, REVISA el informe de cada trabajador
y puede volver a delegar (re-trabajo) si el resultado no basta. Cada trabajador solo conoce sus
herramientas, así que ninguno puede, por ejemplo, escribir en la base de datos sin ser el de Circulación.

Barreras que se conservan intactas: `ControlEscriturasMiddleware` (autorización por turno) y la
validación del reglamento en `operaciones.py`.
"""
from __future__ import annotations

from langchain.agents import create_agent
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import HumanMessage

from . import herramientas as h

# ---------------------------------------------------------------------------
# Reparto de las 12 herramientas: cada una tiene un único dueño
# ---------------------------------------------------------------------------
HERRAMIENTAS_POR_AGENTE = {
    "consulta": [h.buscar_catalogo, h.consultar_disponibilidad, h.evaluar_elegibilidad, h.calcular_fechas],
    "circulacion": [h.registrar_prestamo, h.registrar_renovacion, h.registrar_devolucion, h.agregar_lista_espera],
    "comunicaciones": [h.enviar_correo, h.guardar_memoria],
}
# El Manager identifica al socio él mismo: de ahí sale la memoria de largo plazo que inyecta su middleware.
HERRAMIENTAS_MANAGER = [h.consultar_socio, h.planificar_tareas]

AGENTE_DE_HERRAMIENTA = {t.name: nombre for nombre, herr in HERRAMIENTAS_POR_AGENTE.items() for t in herr}

PROMPT_CONSULTA = """Eres el agente de CONSULTA de la Biblioteca Rayen. Respondes a tu jefe (el Manager), no al socio.
Tu trabajo: buscar en el catálogo, revisar disponibilidad, evaluar elegibilidad y calcular fechas.
- Nunca inventes libros: usa solo lo que devuelvan tus herramientas.
- Termina con un INFORME breve y factual (qué encontraste, números, ejemplares, motivos). No escribes en la base de datos.
- El informe es para el Manager: NO hagas preguntas ni ofrezcas más ayuda al final. Si falta un dato, dilo como hecho ("falta el título exacto").
- evaluar_elegibilidad solo aplica a PRÉSTAMOS NUEVOS. No sirve para decidir renovaciones: si te piden evaluar una
  renovación, informa que eso lo decide el agente de Circulación y no inventes motivos.
- Cuando te pidan alternativas o recomendaciones, descarta los libros que el Manager indique que el socio ya tiene."""

PROMPT_CIRCULACION = """Eres el agente de CIRCULACIÓN de la Biblioteca Rayen. Respondes a tu jefe (el Manager), no al socio.
Tu trabajo: registrar préstamos, renovaciones, devoluciones y listas de espera, exactamente lo que se te encarga.
- Las herramientas validan el reglamento y la autorización: si devuelven ok=false, NO insistas ni lo evites; informa el motivo.
- No afirmes que algo se hizo sin haber visto un resultado con ok=true.
- Termina con un INFORME breve: qué se registró (o por qué no), con fechas, multas o siguiente en espera si existen.
- El informe es para el Manager: NO hagas preguntas ni ofrezcas más ayuda al final."""

PROMPT_COMUNICACIONES = """Eres el agente de COMUNICACIONES de la Biblioteca Rayen. Respondes a tu jefe (el Manager), no al socio.
Tu trabajo: redactar y enviar correos al socio (confirmaciones, avisos de rechazo, esperas, libros reservados)
y guardar preferencias en la memoria de largo plazo cuando se te pida.
- Correos cordiales, en español y breves; incluye solo hechos que el Manager te entregó.
- Guarda en la memoria SOLO gustos o preferencias de lectura (géneros, autores, temas) y solo cuando el Manager
  te lo pida. Nunca guardes rechazos, multas, préstamos ni estados de cuenta, ni datos sensibles.
- Termina con un INFORME breve: a quién enviaste qué o qué guardaste.
- El informe es para el Manager: NO hagas preguntas ni ofrezcas más ayuda al final."""


def _crear_trabajador(llm, prompt: str, herramientas: list, middleware: list | None = None):
    # checkpointer=False: cada delegación es una tarea nueva; el estado vive en el Manager.
    return create_agent(model=llm, tools=herramientas, system_prompt=prompt,
                        middleware=middleware or [], checkpointer=False)


def _texto_informe(resultado: dict) -> str:
    from .agente import _texto
    for m in reversed(resultado["messages"]):
        contenido = _texto(m.content).strip() if getattr(m, "type", "") == "ai" else ""
        if contenido:
            return contenido
    return "El agente no entregó informe."


def _crear_delegado(nombre: str, descripcion: str, trabajador):
    """Convierte a un trabajador en una herramienta del Manager (patrón 'subagentes como herramientas')."""

    @tool(f"delegar_{nombre}", description=descripcion)
    def delegar(tarea: str, runtime: ToolRuntime) -> str:
        from .agente import _ultimo_mensaje_humano
        # Se pasa el mensaje REAL del socio: la autorización de escrituras no depende de lo que redacte el Manager.
        original = _ultimo_mensaje_humano(runtime.state["messages"])
        socio = runtime.state.get("socio_actual")
        if socio:
            tarea = f"[Socio identificado: {socio}] {tarea}"
        resultado = trabajador.invoke(
            {"messages": [HumanMessage(tarea)], "mensaje_usuario": original},
            config=runtime.config)
        return _texto_informe(resultado)

    return delegar


PROMPT_MANAGER = """Eres "Rayen", el bibliotecario virtual de la Biblioteca Pública Municipal Rayen (Chile) y JEFE de un equipo
de tres agentes especializados. Hoy es {hoy}. Atiendes a socios en español, con un tono cordial y respuestas breves.
Tú hablas con el socio; tus agentes trabajan para ti y te entregan informes.

TU EQUIPO (delegas con herramientas; cada tarea debe ser autocontenida: incluye número de socio y título exacto)
- delegar_consulta: buscar en el catálogo, ver disponibilidad, evaluar elegibilidad del socio, calcular fechas.
- delegar_circulacion: registrar préstamo, renovación, devolución o lista de espera.
- delegar_comunicaciones: enviar correos al socio y guardar preferencias en su memoria.

IDENTIFICACIÓN
- Para préstamos, renovaciones, devoluciones o listas de espera necesitas el número de socio.
  Si no lo tienes, pídelo. Cuando el socio lo escriba, llama tú mismo a consultar_socio.
- Llama a consultar_socio SOLO y espera su resultado ANTES de delegar nada: así la tarea lleva el número real
  del socio (nunca escribas "socio_actual" ni un marcador en lugar del número).
- Las búsquedas y recomendaciones del catálogo no requieren identificación.

PLANIFICACIÓN Y SUPERVISIÓN
- Si la solicitud tiene más de una etapa, llama primero a planificar_tareas con los pasos en orden
  de prioridad (primero validar, luego escribir, al final notificar).
- Delega EN SECUENCIA, una acción a la vez: nunca pidas a comunicaciones un correo en el mismo paso que la acción
  que ese correo va a reportar. Espera el informe de consulta/circulación y recién entonces pide el correo, usando
  solo hechos de ese informe (nunca correos de "en proceso" ni de resultado supuesto).
- Lista de espera: solo si el socio pidió EXPRESAMENTE anotarse en la espera de ese libro. Nunca la registres
  por tu cuenta ni como reemplazo de un préstamo rechazado.
- Tú decides el orden y a quién delegar. REVISA cada informe: si es insuficiente o contradictorio,
  vuelve a delegar con instrucciones más precisas (re-trabajo). Si cambia la situación
  (rechazo, sin stock, libro inexistente), re-planifica antes de seguir.

REGLAS DE DECISIÓN
- Préstamo: consulta (elegibilidad + disponibilidad) -> circulación (registrar) -> comunicaciones (confirmar).
- Socio no elegible: no pidas registrar nada; explica los motivos y pide a comunicaciones un correo de aviso.
- Sin ejemplares: si el socio pidió inscribirse en espera, delega la espera a circulación; pide a consulta
  una alternativa CON ejemplares disponibles y OFRÉCELA.
- Una recomendación NUNCA autoriza un préstamo: no pidas a circulación registrar un libro recomendado
  a menos que el socio solicite explícitamente ESE libro. La autorización se evalúa POR TURNO.
- Antes de confirmar un préstamo, renovación, devolución, espera o correo al socio, DEBES haber recibido
  un informe que diga que se hizo. Si falló o no se delegó, NO afirmes que se hizo.
- Libro inexistente: dilo claramente y sugiere alternativas reales (consulta). Nunca inventes libros.
- Renovación: delega SIEMPRE a circulación (registrar renovación): el reglamento decide y devuelve el motivo
  real (vencido, ya renovado, multa o alguien en espera). El límite de 3 préstamos NO aplica a renovar. No
  expliques un rechazo con motivos que no vengan del informe de circulación. Aunque creas saber que se rechazará
  (p. ej. porque alguien espera el libro), igual delega: solo circulación aplica el reglamento. Confirma por
  correo si se renovó.
- Solicitudes con varias partes (ej. pedir un libro Y renovar otro): resuelve cada parte por separado con su
  propio flujo; que una parte falle no cambia el motivo de la otra.
- Devolución: circulación; informa atraso y multa si existen. Si el informe trae al siguiente en espera,
  pide a comunicaciones un correo a ESE socio avisando que su libro está reservado.

MEMORIA
- Usa los recuerdos del socio (si aparecen abajo) para personalizar recomendaciones.
- OBLIGATORIO: si el socio expresa gustos, géneros o autores preferidos (ej. "me encanta la ciencia ficción"),
  llama a delegar_comunicaciones para guardarlo en su memoria con una nota breve, en ese mismo turno y
  antes de responder (necesitas su número de socio; si ya está identificado, no lo vuelvas a pedir).
- Al recomendar, usa los recuerdos y NUNCA recomiendes un libro que el socio ya tiene en préstamo
  (su ficha lo indica); al pedir alternativas a consulta, dile qué títulos excluir.

FORMATO
- Nunca muestres JSON, nombres de herramientas ni de tus agentes al socio. Indica el estante al recomendar un libro.
{contexto_socio}"""


def crear_agente_jerarquico(llm, checkpointer=None):
    # Import diferido: agente.py importa este módulo solo cuando se pide el modo jerárquico.
    from langchain.agents.middleware import SummarizationMiddleware
    from langgraph.checkpoint.memory import InMemorySaver

    from .agente import ControlEscriturasMiddleware, MemoriaSocioMiddleware, construir_prompt

    consulta = _crear_trabajador(llm, PROMPT_CONSULTA, HERRAMIENTAS_POR_AGENTE["consulta"])
    circulacion = _crear_trabajador(llm, PROMPT_CIRCULACION, HERRAMIENTAS_POR_AGENTE["circulacion"],
                                    middleware=[ControlEscriturasMiddleware()])
    comunicaciones = _crear_trabajador(llm, PROMPT_COMUNICACIONES, HERRAMIENTAS_POR_AGENTE["comunicaciones"])

    delegados = [
        _crear_delegado("consulta", "Delega en el agente de CONSULTA: catálogo, disponibilidad, elegibilidad "
                        "y fechas. Recibe una tarea autocontenida; devuelve un informe.", consulta),
        _crear_delegado("circulacion", "Delega en el agente de CIRCULACIÓN: registrar préstamo, renovación, "
                        "devolución o lista de espera. Recibe una tarea autocontenida; devuelve un informe.", circulacion),
        _crear_delegado("comunicaciones", "Delega en el agente de COMUNICACIONES: enviar correo al socio o guardar "
                        "una preferencia en su memoria. Recibe una tarea autocontenida; devuelve un informe.", comunicaciones),
    ]
    return create_agent(
        model=llm,
        tools=HERRAMIENTAS_MANAGER + delegados,
        system_prompt=construir_prompt(plantilla=PROMPT_MANAGER),
        middleware=[
            MemoriaSocioMiddleware(plantilla=PROMPT_MANAGER),
            SummarizationMiddleware(model=llm, trigger=("tokens", 4000), keep=("messages", 10)),
        ],
        checkpointer=checkpointer or InMemorySaver(),
    )

"""Robustez ante límites del proveedor: reintentos, cuota agotada, cola y checkpointer persistente."""
import json
from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from rayen import agente as ag
from rayen import checkpoint
from rayen import observabilidad as obs
from tests.test_agente import ModeloGuionado, _RateLimitError, llamada


class ModeloFallaLuegoResponde(BaseChatModel):
    """Falla ``fallos`` veces con el error indicado y luego responde."""
    fallos: int = 1
    mensaje_error: str = "429 rate limited"
    llamadas: int = 0

    @property
    def _llm_type(self) -> str:
        return "falla-luego-ok"

    def bind_tools(self, tools: Any, **kwargs: Any):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.llamadas += 1
        if self.llamadas <= self.fallos:
            raise _RateLimitError(self.mensaje_error)
        return ChatResult(generations=[ChatGeneration(message=AIMessage("Tenemos varias novelas."))])


def test_un_429_transitorio_se_recupera_con_reintento(entorno):
    modelo = ModeloFallaLuegoResponde(fallos=1)
    ev = list(ag.ejecutar_turno(ag.crear_agente(llm=modelo), "r1", "¿qué novelas tienen?"))
    assert any(e["tipo"] == "reintento" for e in ev)
    assert ev[-1]["tipo"] == "respuesta" and "novelas" in ev[-1]["texto"]
    assert not any(e["tipo"] == "error" for e in ev)
    fila = obs.leer_jsonl(obs.ruta_solicitudes())[-1]
    assert fila["estado"] == "ok" and fila["reintentos"] == 1 and fila["errores_recuperados"] == ["rate_limit_429"]
    assert fila["errores"] == []


def test_si_se_agotan_los_reintentos_informa_el_error(entorno):
    ev = list(ag.ejecutar_turno(ag.crear_agente(llm=ModeloFallaLuegoResponde(fallos=99)), "r2", "¿qué novelas tienen?"))
    assert sum(e["tipo"] == "reintento" for e in ev) == 2
    assert any(e["tipo"] == "error" for e in ev) and ev[-1]["tipo"] == "respuesta"
    assert obs.leer_jsonl(obs.ruta_solicitudes())[-1]["estado"] == "error"


def test_cuota_agotada_no_se_reintenta_y_da_mensaje_distinto(entorno):
    modelo = ModeloFallaLuegoResponde(fallos=99, mensaje_error="429 insufficient_quota: You exceeded your current quota")
    ev = list(ag.ejecutar_turno(ag.crear_agente(llm=modelo), "r3", "¿qué novelas tienen?"))
    assert not any(e["tipo"] == "reintento" for e in ev) and modelo.llamadas == 1
    error = next(e for e in ev if e["tipo"] == "error")
    assert error["causa"] == "cuota_agotada" and "saldo" in error["mensaje"]


def test_no_reintenta_si_ya_hubo_escritura(entorno):
    """Después de una escritura un reintento podría duplicarla: se informa y se detiene."""
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("delegar_operaciones", 1, accion="espera", numero_socio="1001",
                                          libro="El Eco del Silencio")]),
        AIMessage("", tool_calls=[llamada("agregar_lista_espera", 2, numero_socio="1001", libro="El Eco del Silencio")]),
        AIMessage("Inscrita."),
    ])
    original = modelo._generate
    estado = {"n": 0}

    def generar(messages, stop=None, run_manager=None, **kw):
        estado["n"] += 1
        if estado["n"] == 4:  # tras la escritura, el supervisor recibe un 429
            raise _RateLimitError("429 rate limited")
        return original(messages, stop, run_manager, **kw)
    object.__setattr__(modelo, "_generate", generar)
    ev = list(ag.ejecutar_turno(ag.crear_agente(llm=modelo), "r4", "Soy 1001, agrégame a la lista de espera de El Eco del Silencio"))
    assert not any(e["tipo"] == "reintento" for e in ev)
    error = next(e for e in ev if e["tipo"] == "error")
    assert error["hubo_escritura"] is True


def test_checkpointer_sqlite_conserva_la_conversacion_tras_reiniciar(entorno, monkeypatch):
    monkeypatch.setenv("RAYEN_CHECKPOINTER", "sqlite")
    assert checkpoint.persistente()
    m1 = ModeloGuionado(guion=[AIMessage("Hola Ana, ¿qué libro buscas?")])
    list(ag.ejecutar_turno(ag.crear_agente(llm=m1), "hilo-persistente", "Busco algo de ciencia ficción"))
    # "reinicio": un agente nuevo con el mismo archivo ve el historial anterior
    m2 = ModeloGuionado(guion=[AIMessage("Claro, te sigo ayudando.")])
    agente2 = ag.crear_agente(llm=m2)
    list(ag.ejecutar_turno(agente2, "hilo-persistente", "¿y qué más?"))
    historial = agente2.get_state({"configurable": {"thread_id": "hilo-persistente"}}).values["messages"]
    textos = " ".join(str(m.content) for m in historial)
    assert "ciencia ficción" in textos and "te sigo ayudando" in textos
    checkpoint.vaciar()
    assert not agente2.get_state({"configurable": {"thread_id": "hilo-persistente"}}).values


def test_checkpointer_por_defecto_es_en_memoria(entorno, monkeypatch):
    monkeypatch.delenv("RAYEN_CHECKPOINTER", raising=False)
    assert not checkpoint.persistente()


# ---- fusión Recepción + Elegibilidad ----
def test_fusion_ofrece_tres_delegaciones_y_ajusta_el_prompt(entorno, monkeypatch):
    monkeypatch.setenv("RAYEN_FUSIONAR_CONSULTA", "1")
    herramientas = ag._crear_herramientas_delegacion(ModeloGuionado(guion=[]))
    assert [t.name for t in herramientas] == ["delegar_recepcion", "delegar_operaciones", "delegar_notificaciones"]
    prompt = ag.construir_prompt_supervisor()
    assert "delegar_elegibilidad" not in prompt and "elegibilidad según el reglamento" in prompt
    monkeypatch.delenv("RAYEN_FUSIONAR_CONSULTA")
    assert len(ag._crear_herramientas_delegacion(ModeloGuionado(guion=[]))) == 4
    assert "delegar_elegibilidad" in ag.construir_prompt_supervisor()


def test_fusion_recepcion_usa_herramientas_de_elegibilidad(entorno, monkeypatch):
    monkeypatch.setenv("RAYEN_FUSIONAR_CONSULTA", "1")
    modelo = ModeloGuionado(guion=[
        AIMessage("", tool_calls=[llamada("delegar_recepcion", 1, instruccion="¿Puede pedir préstamos?", numero_socio="1005")]),
        AIMessage("", tool_calls=[llamada("consultar_socio", 2, numero_socio="1005"),
                                  llamada("evaluar_elegibilidad", 3, numero_socio="1005")]),
        AIMessage("Elena tiene multa pendiente: no puede pedir préstamos."),
        AIMessage("No puedes pedir préstamos por tu multa."),
    ])
    ev = list(ag.ejecutar_turno(ag.crear_agente(llm=modelo), "f1", "¿Puede la socia 1005 pedir libros?"))
    nombres = [e["nombre"] for e in ev if e["tipo"] == "herramienta"]
    assert "evaluar_elegibilidad" in nombres and ev[-1]["tipo"] == "respuesta"

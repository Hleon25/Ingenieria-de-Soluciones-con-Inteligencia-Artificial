"""Callback de LangChain que mide cada llamada al LLM: latencia, tokens y errores.

Se adjunta al crear el modelo (``modelos.crear_llm``), así cubre al supervisor y a
los sub-agentes sin tocar su lógica. Los datos van a la solicitud en curso.
"""
from __future__ import annotations

import time

from langchain_core.callbacks import BaseCallbackHandler

from . import observabilidad as obs


class ObservadorLLM(BaseCallbackHandler):
    def __init__(self, rol: str):
        self.rol = rol
        self._inicios: dict = {}

    def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        self._inicios[run_id] = time.perf_counter()

    def on_llm_start(self, serialized, prompts, *, run_id, **kwargs):
        self._inicios[run_id] = time.perf_counter()

    def on_llm_end(self, response, *, run_id, **kwargs):
        dur = time.perf_counter() - self._inicios.pop(run_id, time.perf_counter())
        entrada = salida = 0
        try:
            msg = response.generations[0][0].message
            uso = getattr(msg, "usage_metadata", None) or {}
            entrada, salida = uso.get("input_tokens", 0), uso.get("output_tokens", 0)
        except (AttributeError, IndexError):
            uso_llm = (response.llm_output or {}).get("token_usage", {})
            entrada, salida = uso_llm.get("prompt_tokens", 0), uso_llm.get("completion_tokens", 0)
        obs.registrar_tokens(entrada, salida)
        sol = obs.solicitud_actual()
        obs.LOGGER.info("llm rol=%s duracion=%.3fs tokens_entrada=%s tokens_salida=%s",
                        self.rol, dur, entrada, salida)
        if sol is not None:
            sol.spans.append({"nombre": f"llm:{self.rol}", "padre": None, "duracion_s": round(dur, 4),
                              "estado": "ok", "tokens_entrada": entrada, "tokens_salida": salida})

    def on_llm_error(self, error, *, run_id, **kwargs):
        dur = time.perf_counter() - self._inicios.pop(run_id, time.perf_counter())
        tipo = obs.clasificar_excepcion(error)
        obs.registrar_error(tipo, f"rol={self.rol} duracion={dur:.3f}s")
        sol = obs.solicitud_actual()
        if sol is not None:
            sol.spans.append({"nombre": f"llm:{self.rol}", "padre": None, "duracion_s": round(dur, 4),
                              "estado": tipo})

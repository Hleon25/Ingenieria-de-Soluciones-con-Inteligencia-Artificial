"""Selección del LLM por rol (supervisor vs sub-agentes) para la arquitectura jerárquica.

Reutiliza la detección de proveedor de config.py. Sin variables RAYEN_SUPERVISOR_*/
RAYEN_SUBAGENTE_* en el .env, el comportamiento es idéntico al de config.get_llm()
para ambos roles — así ningún .env existente se rompe.
"""
from __future__ import annotations

import os
from typing import TYPE_CHECKING, Literal

from . import config

if TYPE_CHECKING:
    from langchain_openai import ChatOpenAI

Rol = Literal["supervisor", "subagente"]

_PREFIJOS = {"supervisor": "RAYEN_SUPERVISOR_", "subagente": "RAYEN_SUBAGENTE_"}
_SUFIJO_MODELO = {"supervisor": "RAYEN_MODELO_SUPERVISOR", "subagente": "RAYEN_MODELO_SUBAGENTES"}

# Proveedores donde una llamada real confirmó que el servidor acepta parallel_tool_calls=False
# (ver docs/evidencias o el README, sección "Configuración del modelo"). Mistral respondió 429
# en la verificación (inconcluso) y OpenAI no se pudo probar (sin key); ninguno se incluye aquí
# hasta confirmarlo. Donde no está confirmado, el Lock de delegar_operaciones es la única
# protección contra escrituras paralelas.
_PROVEEDORES_CON_PARALELO_CONFIRMADO = {"groq"}


def _proveedor_rol(rol: Rol) -> str:
    prefijo = _PREFIJOS[rol]
    return config._proveedor(prefijo + "PROVEEDOR", prefijo + "BASE_URL", config.proveedor_llm())


def _modelo_rol(rol: Rol, proveedor: str) -> str:
    return (os.getenv(_SUFIJO_MODELO[rol]) or os.getenv("LLM_MODEL")
            or ("gpt-4.1-mini" if proveedor == "openai" else "openai/gpt-oss-120b"))


def _key_rol(rol: Rol, proveedor: str) -> str | None:
    especifica = os.getenv(_PREFIJOS[rol] + "API_KEY")
    if especifica:
        return especifica
    if proveedor == "openai":
        return os.getenv("OPENAI_API_KEY") or os.getenv("LLM_API_KEY")
    if proveedor == "groq":
        return os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY")
    return os.getenv("LLM_API_KEY")


def _url_rol(rol: Rol, proveedor: str) -> str | None:
    return (os.getenv(_PREFIJOS[rol] + "BASE_URL") or os.getenv("LLM_BASE_URL")
            or {"groq": "https://api.groq.com/openai/v1"}.get(proveedor))


def crear_llm(rol: Rol, temperature: float = 0.0) -> "ChatOpenAI":
    """Construye el LLM del rol dado. Lanza RuntimeError si falta la API key."""
    from langchain_openai import ChatOpenAI

    proveedor = _proveedor_rol(rol)
    key = _key_rol(rol, proveedor)
    if not key:
        raise RuntimeError(f"Falta API key para el LLM del rol '{rol}'. Revisa el archivo .env.")
    opciones = dict(api_key=key, model=_modelo_rol(rol, proveedor),
                    timeout=float(os.getenv("LLM_TIMEOUT_SEGUNDOS", "45")),
                    max_retries=int(os.getenv("LLM_MAX_REINTENTOS", "2")))
    if config.enviar_temperature():
        opciones["temperature"] = temperature
    url = _url_rol(rol, proveedor)
    if url:
        opciones["base_url"] = url
    # Control de costo/cuota (IL3.4): tope de tokens de salida por rol y observador de métricas.
    tope = os.getenv("RAYEN_MAX_TOKENS_" + rol.upper())
    if tope:
        opciones["max_tokens"] = int(tope)
    from .callbacks_llm import ObservadorLLM
    opciones["callbacks"] = [ObservadorLLM(rol)]
    llm = ChatOpenAI(**opciones)
    if proveedor in _PROVEEDORES_CON_PARALELO_CONFIRMADO:
        llm = llm.bind(parallel_tool_calls=False)
    return llm

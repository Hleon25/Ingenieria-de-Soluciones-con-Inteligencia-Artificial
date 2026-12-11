"""Configuración de Biblioteca Rayen. Las credenciales se leen desde .env local.

Compatibilidad: .env antiguo con LLM_API_KEY + LLM_BASE_URL (Groq)
y MISTRAL_API_KEY sigue funcionando. Para OpenAI basta OPENAI_API_KEY
si se elige OpenAI para LLM y embeddings.
"""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def data_dir() -> Path:
    return Path(os.getenv("RAYEN_DATA_DIR", BASE_DIR / "data"))


def db_path() -> Path:
    return data_dir() / "biblioteca.db"


def indices_dir() -> Path:
    return data_dir() / "indices"


def outbox_dir() -> Path:
    return Path(os.getenv("RAYEN_OUTBOX_DIR", BASE_DIR / "outbox"))


def hoy() -> date:
    fijada = os.getenv("RAYEN_FECHA_HOY")
    return date.fromisoformat(fijada) if fijada else date.today()


DIAS_PRESTAMO = int(os.getenv("RAYEN_DIAS_PRESTAMO", 14))
MAX_PRESTAMOS_ACTIVOS = int(os.getenv("RAYEN_MAX_PRESTAMOS", 3))
MULTA_POR_DIA = int(os.getenv("RAYEN_MULTA_POR_DIA", 200))
MAX_RENOVACIONES = int(os.getenv("RAYEN_MAX_RENOVACIONES", 1))


def _proveedor(explicito: str, url: str, predeterminado: str) -> str:
    elegido = os.getenv(explicito, "").strip().lower()
    if elegido:
        if elegido not in ("openai", "groq", "mistral", "personalizado"):
            raise ValueError(f"Proveedor no admitido en {explicito}: {elegido}")
        return elegido
    base = os.getenv(url, "").lower()
    if "api.groq.com" in base:
        return "groq"
    if "api.mistral.ai" in base:
        return "mistral"
    if "api.openai.com" in base:
        return "openai"
    if base:
        return "personalizado"
    return predeterminado


def proveedor_llm() -> str:
    # Se prioriza la URL existente para no alterar proyectos de Groq anteriores.
    return _proveedor("LLM_PROVIDER", "LLM_BASE_URL", "openai" if os.getenv("OPENAI_API_KEY") else "groq")


def proveedor_embeddings() -> str:
    pred = "openai" if os.getenv("OPENAI_API_KEY") else "mistral"
    return _proveedor("EMB_PROVIDER", "EMB_BASE_URL", pred)


def _llm_key() -> str | None:
    if proveedor_llm() == "openai":
        return os.getenv("OPENAI_API_KEY") or os.getenv("LLM_API_KEY")
    if proveedor_llm() == "groq":
        return os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY")
    return os.getenv("LLM_API_KEY")


def _emb_key() -> str | None:
    if proveedor_embeddings() == "openai":
        return os.getenv("OPENAI_API_KEY") or os.getenv("EMB_API_KEY")
    if proveedor_embeddings() == "mistral":
        return os.getenv("EMB_API_KEY") or os.getenv("MISTRAL_API_KEY")
    return os.getenv("EMB_API_KEY")


def modelo_llm() -> str:
    return os.getenv("LLM_MODEL") or ("gpt-4.1-mini" if proveedor_llm() == "openai" else "openai/gpt-oss-120b")


def modelo_embeddings() -> str:
    return os.getenv("EMB_MODEL") or ("text-embedding-3-small" if proveedor_embeddings() == "openai" else "mistral-embed")


def url_llm() -> str | None:
    return os.getenv("LLM_BASE_URL") or ({"groq": "https://api.groq.com/openai/v1"}.get(proveedor_llm()))


def url_embeddings() -> str | None:
    return os.getenv("EMB_BASE_URL") or ({"mistral": "https://api.mistral.ai/v1"}.get(proveedor_embeddings()))


def credenciales_faltantes() -> list[str]:
    faltantes = []
    if not _llm_key():
        faltantes.append("OPENAI_API_KEY" if proveedor_llm() == "openai" else "LLM_API_KEY / GROQ_API_KEY")
    if not _emb_key():
        faltantes.append("OPENAI_API_KEY" if proveedor_embeddings() == "openai" else "MISTRAL_API_KEY / EMB_API_KEY")
    return list(dict.fromkeys(faltantes))


def firma_embeddings() -> str:
    """Identifica el espacio vectorial; cambiar de modelo debe rehacer FAISS."""
    return f"{proveedor_embeddings()}|{url_embeddings() or 'oficial'}|{modelo_embeddings()}"


def enviar_temperature() -> bool:
    """False si LLM_OMITIR_TEMPERATURE=1: algunos modelos solo admiten el valor por defecto."""
    return os.getenv("LLM_OMITIR_TEMPERATURE", "").strip().lower() not in ("1", "true", "si", "sí")


def get_llm(temperature: float = 0.0):
    from langchain_openai import ChatOpenAI

    if not _llm_key():
        raise RuntimeError("Falta API key para el LLM. Revisa el archivo .env.")
    opciones = dict(api_key=_llm_key(), model=modelo_llm(),
                    timeout=float(os.getenv("LLM_TIMEOUT_SEGUNDOS", "45")),
                    max_retries=int(os.getenv("LLM_MAX_REINTENTOS", "2")))
    if enviar_temperature():
        opciones["temperature"] = temperature
    if url_llm():
        opciones["base_url"] = url_llm()
    return ChatOpenAI(**opciones)


def get_embeddings():
    from langchain_openai import OpenAIEmbeddings

    if not _emb_key():
        raise RuntimeError("Falta API key para los embeddings. Revisa el archivo .env.")
    opciones = dict(api_key=_emb_key(), model=modelo_embeddings(),
                    timeout=float(os.getenv("EMB_TIMEOUT_SEGUNDOS", "45")),
                    max_retries=int(os.getenv("EMB_MAX_REINTENTOS", "2")))
    if url_embeddings():
        opciones["base_url"] = url_embeddings()
    if proveedor_embeddings() == "mistral":
        opciones["check_embedding_ctx_length"] = False
    return OpenAIEmbeddings(**opciones)

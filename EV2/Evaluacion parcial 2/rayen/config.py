"""Configuración central del agente de la Biblioteca "Rayen".

Todo lo que puede cambiar entre equipos o entornos (proveedor del LLM,
rutas, reglas del negocio) vive aquí, y se puede sobrescribir desde el `.env`.
Así el resto del código nunca depende de un proveedor específico.
"""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# ---------------------------------------------------------------------------
# Rutas (se leen en cada llamada para que las pruebas puedan redirigirlas)
# ---------------------------------------------------------------------------
def data_dir() -> Path:
    return Path(os.getenv("RAYEN_DATA_DIR", BASE_DIR / "data"))


def db_path() -> Path:
    return data_dir() / "biblioteca.db"


def indices_dir() -> Path:
    return data_dir() / "indices"


def outbox_dir() -> Path:
    return Path(os.getenv("RAYEN_OUTBOX_DIR", BASE_DIR / "outbox"))


# ---------------------------------------------------------------------------
# Fecha "de hoy": se puede fijar con RAYEN_FECHA_HOY=AAAA-MM-DD para que las
# pruebas y la demo sean reproducibles.
# ---------------------------------------------------------------------------
def hoy() -> date:
    fijada = os.getenv("RAYEN_FECHA_HOY")
    return date.fromisoformat(fijada) if fijada else date.today()


# ---------------------------------------------------------------------------
# Reglas del negocio (reglamento ficticio de la biblioteca)
# ---------------------------------------------------------------------------
DIAS_PRESTAMO = int(os.getenv("RAYEN_DIAS_PRESTAMO", 14))
MAX_PRESTAMOS_ACTIVOS = int(os.getenv("RAYEN_MAX_PRESTAMOS", 3))
MULTA_POR_DIA = int(os.getenv("RAYEN_MULTA_POR_DIA", 200))  # pesos chilenos
MAX_RENOVACIONES = int(os.getenv("RAYEN_MAX_RENOVACIONES", 1))


# ---------------------------------------------------------------------------
# Modelos: LLM (Groq por defecto) y embeddings (Mistral)
# Ambos usan la API compatible con OpenAI, por lo que cambiar de proveedor
# (por ejemplo a OpenAI) es solo cambiar variables en el .env.
# ---------------------------------------------------------------------------
def get_llm(temperature: float = 0.0):
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        base_url=os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1"),
        api_key=os.getenv("LLM_API_KEY"),
        model=os.getenv("LLM_MODEL", "openai/gpt-oss-120b"),
        temperature=temperature,
        max_retries=6,  # reintenta con espera si el plan gratuito limita la tasa
    )


def get_embeddings():
    from langchain_openai import OpenAIEmbeddings

    return OpenAIEmbeddings(
        base_url=os.getenv("EMB_BASE_URL", "https://api.mistral.ai/v1"),
        api_key=os.getenv("EMB_API_KEY") or os.getenv("MISTRAL_API_KEY"),
        model=os.getenv("EMB_MODEL", "mistral-embed"),
        check_embedding_ctx_length=False,
        max_retries=8,  # Mistral responde 429 "out of capacity" de forma intermitente
    )

"""Regresiones sin solicitar API externa; requiere dependencias de requirements.txt."""
from pathlib import Path
from unittest.mock import patch

from rayen import config, modelos
from rayen.indice_vectorial import IndiceVectorial

_VARS_ROL = (
    "RAYEN_SUPERVISOR_PROVEEDOR", "RAYEN_SUPERVISOR_API_KEY", "RAYEN_SUPERVISOR_BASE_URL",
    "RAYEN_SUBAGENTE_PROVEEDOR", "RAYEN_SUBAGENTE_API_KEY", "RAYEN_SUBAGENTE_BASE_URL",
    "RAYEN_MODELO_SUPERVISOR", "RAYEN_MODELO_SUBAGENTES",
)


class ModeloEmbeddingsFalso:
    def __init__(self, dimension, modelo):
        self.dimension = dimension
        self.model = modelo

    def _vector(self, texto):
        return [float((len(texto) + i) % 5 + 1) for i in range(self.dimension)]

    def embed_documents(self, textos):
        return [self._vector(texto) for texto in textos]

    def embed_query(self, texto):
        return self._vector(texto)


def test_credencial_unica_openai_y_proveedores(monkeypatch):
    for nombre in ("LLM_BASE_URL", "EMB_BASE_URL", "LLM_API_KEY", "EMB_API_KEY",
                   "MISTRAL_API_KEY", "GROQ_API_KEY", "LLM_MODEL", "EMB_MODEL"):
        monkeypatch.delenv(nombre, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "clave-falsa-solo-test")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("EMB_PROVIDER", "openai")
    assert config.credenciales_faltantes() == []
    assert config.modelo_llm() == "gpt-4.1-mini"
    assert config.modelo_embeddings() == "text-embedding-3-small"
    with patch("langchain_openai.ChatOpenAI") as chat, patch("langchain_openai.OpenAIEmbeddings") as emb:
        config.get_llm()
        config.get_embeddings()
        assert chat.call_args.kwargs["api_key"] == "clave-falsa-solo-test"
        assert emb.call_args.kwargs["api_key"] == "clave-falsa-solo-test"
        assert chat.call_args.kwargs["max_retries"] == 2


def test_crear_llm_por_rol_sin_variables_nuevas_usa_configuracion_generica(monkeypatch):
    """Sin RAYEN_SUPERVISOR_*/RAYEN_SUBAGENTE_*, ambos roles deben construirse igual
    que config.get_llm() hoy — ningún .env existente debería cambiar de comportamiento."""
    for nombre in ("LLM_BASE_URL", "EMB_BASE_URL", "LLM_API_KEY", "EMB_API_KEY",
                   "MISTRAL_API_KEY", "GROQ_API_KEY", "LLM_MODEL", "EMB_MODEL", *_VARS_ROL):
        monkeypatch.delenv(nombre, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "clave-falsa-solo-test")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    with patch("langchain_openai.ChatOpenAI") as chat:
        modelos.crear_llm("supervisor")
        modelos.crear_llm("subagente")
        assert chat.call_count == 2
        for llamada in chat.call_args_list:
            assert llamada.kwargs["api_key"] == "clave-falsa-solo-test"
            assert llamada.kwargs["model"] == "gpt-4.1-mini"


def test_crear_llm_por_rol_con_override_especifico(monkeypatch):
    """Con overrides por rol, supervisor y sub-agentes pueden usar proveedor/modelo
    distintos (p. ej. supervisor en OpenAI, sub-agentes gratis en Groq)."""
    for nombre in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "LLM_PROVIDER",
                   "OPENAI_API_KEY", *_VARS_ROL):
        monkeypatch.delenv(nombre, raising=False)
    monkeypatch.setenv("RAYEN_SUPERVISOR_PROVEEDOR", "openai")
    monkeypatch.setenv("RAYEN_SUPERVISOR_API_KEY", "clave-supervisor")
    monkeypatch.setenv("RAYEN_MODELO_SUPERVISOR", "gpt-5")
    monkeypatch.setenv("RAYEN_SUBAGENTE_PROVEEDOR", "groq")
    monkeypatch.setenv("RAYEN_SUBAGENTE_API_KEY", "clave-subagente")
    monkeypatch.setenv("RAYEN_MODELO_SUBAGENTES", "openai/gpt-oss-120b")
    with patch("langchain_openai.ChatOpenAI") as chat:
        modelos.crear_llm("supervisor")
        modelos.crear_llm("subagente")
        llamada_supervisor, llamada_subagente = chat.call_args_list
        assert llamada_supervisor.kwargs["api_key"] == "clave-supervisor"
        assert llamada_supervisor.kwargs["model"] == "gpt-5"
        assert llamada_subagente.kwargs["api_key"] == "clave-subagente"
        assert llamada_subagente.kwargs["model"] == "openai/gpt-oss-120b"
        assert llamada_subagente.kwargs["base_url"] == "https://api.groq.com/openai/v1"


def test_cambio_de_modelo_reconstruye_indice(tmp_path: Path):
    ruta = tmp_path / "vectores"
    anterior = IndiceVectorial(ModeloEmbeddingsFalso(4, "viejo"), ruta)
    anterior.agregar(["Ciencia ficcion"], [{"socio": "1001", "fecha": "2026-10-22"}])

    nuevo = IndiceVectorial(ModeloEmbeddingsFalso(6, "nuevo"), ruta)
    recuperados = nuevo.buscar("ficcion", filtro={"socio": "1001"})
    assert len(recuperados) == 1
    assert nuevo.indice.d == 6
    assert recuperados[0]["texto"] == "Ciencia ficcion"

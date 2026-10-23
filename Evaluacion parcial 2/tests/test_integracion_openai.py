"""Regresiones sin solicitar API externa; requiere dependencias de requirements.txt."""
from pathlib import Path
from unittest.mock import patch

from rayen import config
from rayen.indice_vectorial import IndiceVectorial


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


def test_cambio_de_modelo_reconstruye_indice(tmp_path: Path):
    ruta = tmp_path / "vectores"
    anterior = IndiceVectorial(ModeloEmbeddingsFalso(4, "viejo"), ruta)
    anterior.agregar(["Ciencia ficcion"], [{"socio": "1001", "fecha": "2026-10-22"}])

    nuevo = IndiceVectorial(ModeloEmbeddingsFalso(6, "nuevo"), ruta)
    recuperados = nuevo.buscar("ficcion", filtro={"socio": "1001"})
    assert len(recuperados) == 1
    assert nuevo.indice.d == 6
    assert recuperados[0]["texto"] == "Ciencia ficcion"

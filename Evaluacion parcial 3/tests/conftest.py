"""Configuración común de las pruebas: base de datos temporal, fecha fija y
embeddings falsos (para correr sin API keys ni internet)."""
import hashlib
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

FECHA_PRUEBAS = "2026-10-18"


class EmbeddingsPorPalabras:
    """Embedding de juguete: bolsa de palabras con hashing. Textos que comparten
    palabras quedan cerca. Suficiente para probar el flujo sin llamar a Mistral."""
    dim = 256

    def _vec(self, texto):
        v = [0.0] * self.dim
        for palabra in re.findall(r"\w+", texto.lower()):
            if len(palabra) > 3:
                v[int(hashlib.md5(palabra.encode()).hexdigest(), 16) % self.dim] += 1.0
        v[0] += 1e-6  # evita vectores nulos
        return v

    def embed_documents(self, textos):
        return [self._vec(t) for t in textos]

    def embed_query(self, texto):
        return self._vec(texto)


@pytest.fixture(autouse=True)
def entorno(tmp_path, monkeypatch):
    monkeypatch.setenv("RAYEN_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RAYEN_OUTBOX_DIR", str(tmp_path / "outbox"))
    monkeypatch.setenv("RAYEN_FECHA_HOY", FECHA_PRUEBAS)
    monkeypatch.setenv("RAYEN_PIN_ITERACIONES", "1000")  # hash rápido solo en pruebas
    monkeypatch.setenv("RAYEN_ESPERA_REINTENTO_S", "0")  # sin esperas reales en las pruebas
    monkeypatch.setenv("RAYEN_AUTENTICACION", "0")  # el .env local la activa; las pruebas parten sin sesión
    from rayen import catalogo, db
    db.inicializar(reiniciar=True)
    catalogo.configurar_embeddings(EmbeddingsPorPalabras())
    yield tmp_path

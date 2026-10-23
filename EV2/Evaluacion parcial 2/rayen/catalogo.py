"""Búsqueda semántica en el catálogo (evolución directa del RAG de la EP1).

Cada libro se representa con el mismo formato de texto usado en la EP1
("Título, de Autor (Estante X, Género). Sinopsis") y se indexa con los
embeddings de Mistral en un índice FAISS persistido en disco.
"""
from __future__ import annotations

from . import config, db
from .indice_vectorial import IndiceVectorial

_embeddings = None
_indice: IndiceVectorial | None = None


def configurar_embeddings(embeddings) -> None:
    """Permite inyectar otro modelo de embeddings (por ejemplo, uno falso en las pruebas)."""
    global _embeddings, _indice
    _embeddings, _indice = embeddings, None


def obtener_embeddings():
    global _embeddings
    if _embeddings is None:
        _embeddings = config.get_embeddings()
    return _embeddings


def texto_libro(libro: dict) -> str:
    return (f"{libro['titulo']}, de {libro['autor']} (Estante {libro['estante']}, "
            f"{libro['genero']}). {libro['sinopsis']}")


def indice() -> IndiceVectorial:
    global _indice
    if _indice is None:
        _indice = IndiceVectorial(obtener_embeddings(), config.indices_dir() / "catalogo")
        libros = db.listar_libros()
        _indice.reconstruir([texto_libro(l) for l in libros], [{"libro_id": l["id"]} for l in libros])
    return _indice


def buscar(consulta: str, k: int = 3) -> list[dict]:
    """Devuelve los k libros más afines en significado a la consulta."""
    libros = {l["id"]: l for l in db.listar_libros()}
    salida = []
    for r in indice().buscar(consulta, k=k):
        libro = libros.get(r["meta"]["libro_id"])
        if libro:
            salida.append({**libro, "similitud": round(r["score"], 3)})
    return salida

"""Índice vectorial mínimo sobre FAISS, persistido en disco.

Se usa para dos cosas: el catálogo (búsqueda semántica de libros) y la
memoria de largo plazo de los socios. Se implementa directamente sobre
`faiss-cpu` (en vez de `langchain_community.vectorstores.FAISS`) porque el
paquete `langchain-community` está en proceso de retiro; así el proyecto
no depende de un componente sin mantención.

Metáfora: los embeddings son el "sistema de clasificación" que asigna a cada
texto una coordenada de significado; FAISS es el "estante" donde se guardan
esas coordenadas y que permite encontrar las más cercanas a una pregunta.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import faiss
import numpy as np


def _normalizar(vectores: list[list[float]]) -> np.ndarray:
    arr = np.asarray(vectores, dtype="float32")
    faiss.normalize_L2(arr)  # con vectores normalizados, producto interno = similitud coseno
    return arr


class IndiceVectorial:
    def __init__(self, embeddings, carpeta: Path):
        self.embeddings = embeddings
        self.carpeta = Path(carpeta)
        self.indice: faiss.Index | None = None
        self.registros: list[dict] = []   # [{"texto": ..., "meta": {...}}]
        self.firma: str | None = None
        self.identificador_embeddings = self._id_embeddings()
        self._requiere_reindexar = False
        self._cache_consultas: dict[str, list[float]] = {}
        self._cargar()

    def _id_embeddings(self) -> str:
        # El nombre del modelo, la clase y el endpoint identifican el espacio vectorial.
        # No guardar jamás API keys.
        modelo = getattr(self.embeddings, "model", "sin-modelo")
        base = getattr(self.embeddings, "openai_api_base", None)
        return f"{type(self.embeddings).__module__}.{type(self.embeddings).__qualname__}|{base or 'predeterminado'}|{modelo}"

    def _asegurar_compatibilidad(self) -> None:
        if not self._requiere_reindexar:
            return
        originales = list(self.registros)
        self.indice, self.registros, self.firma = None, [], None
        self._requiere_reindexar = False
        if originales:
            self.agregar([r["texto"] for r in originales], [r["meta"] for r in originales])
        else:
            self.guardar()

    # -- persistencia -------------------------------------------------------
    def _cargar(self) -> None:
        archivo_idx, archivo_datos = self.carpeta / "indice.faiss", self.carpeta / "datos.json"
        if archivo_idx.exists() and archivo_datos.exists():
            self.indice = faiss.read_index(str(archivo_idx))
            datos = json.loads(archivo_datos.read_text(encoding="utf-8"))
            self.registros, self.firma = datos["registros"], datos.get("firma")
            self._requiere_reindexar = datos.get("modelo_embeddings") != self.identificador_embeddings

    def guardar(self) -> None:
        self.carpeta.mkdir(parents=True, exist_ok=True)
        if self.indice is not None:
            faiss.write_index(self.indice, str(self.carpeta / "indice.faiss"))
        (self.carpeta / "datos.json").write_text(
            json.dumps({"firma": self.firma, "registros": self.registros,
                        "modelo_embeddings": self.identificador_embeddings}, ensure_ascii=False, indent=1),
            encoding="utf-8")

    # -- operaciones --------------------------------------------------------
    def __len__(self) -> int:
        return len(self.registros)

    def agregar(self, textos: list[str], metadatos: list[dict] | None = None, guardar: bool = True) -> None:
        if not textos:
            return
        self._asegurar_compatibilidad()
        metadatos = metadatos or [{} for _ in textos]
        vectores = _normalizar(self.embeddings.embed_documents(textos))
        if self.indice is None:
            self.indice = faiss.IndexFlatIP(vectores.shape[1])
        self.indice.add(vectores)
        self.registros += [{"texto": t, "meta": m} for t, m in zip(textos, metadatos)]
        if guardar:
            self.guardar()

    def _vector_consulta(self, consulta: str) -> list[float]:
        """Embedding de la consulta con caché acotada: una misma pregunta no vuelve a pagar la API."""
        clave = " ".join(consulta.lower().split())
        if clave not in self._cache_consultas:
            if len(self._cache_consultas) >= 256:
                self._cache_consultas.pop(next(iter(self._cache_consultas)))
            self._cache_consultas[clave] = self.embeddings.embed_query(consulta)
        return self._cache_consultas[clave]

    def eliminar(self, filtro: dict) -> int:
        """Elimina los registros cuyos metadatos coinciden con ``filtro`` SIN volver a calcular
        embeddings (reconstruye los vectores guardados). Devuelve cuántos se borraron."""
        if self.indice is None or not self.registros:
            return 0
        conservar = [i for i, r in enumerate(self.registros)
                     if not all(r["meta"].get(c) == v for c, v in filtro.items())]
        borrados = len(self.registros) - len(conservar)
        if not borrados:
            return 0
        vectores = self.indice.reconstruct_n(0, self.indice.ntotal)
        nuevo = faiss.IndexFlatIP(vectores.shape[1])
        if conservar:
            nuevo.add(vectores[conservar])
        self.indice, self.registros = nuevo, [self.registros[i] for i in conservar]
        self.guardar()
        return borrados

    def buscar(self, consulta: str, k: int = 3, filtro: dict | None = None) -> list[dict]:
        """Devuelve los k textos más parecidos a la consulta (opcionalmente filtrados por metadatos)."""
        self._asegurar_compatibilidad()
        if self.indice is None or not self.registros:
            return []
        vector = _normalizar([self._vector_consulta(consulta)])
        # Se buscan todos y luego se filtra: el volumen es pequeño (biblioteca municipal).
        puntajes, posiciones = self.indice.search(vector, len(self.registros))
        resultados = []
        for score, pos in zip(puntajes[0], posiciones[0]):
            if pos < 0:
                continue
            reg = self.registros[pos]
            if filtro and any(reg["meta"].get(c) != v for c, v in filtro.items()):
                continue
            resultados.append({"score": float(score), "texto": reg["texto"], "meta": reg["meta"]})
            if len(resultados) == k:
                break
        return resultados

    def reconstruir(self, textos: list[str], metadatos: list[dict]) -> None:
        """Rehace el índice desde cero solo si el contenido cambió (según su firma)."""
        firma = hashlib.sha256(json.dumps([textos, metadatos], ensure_ascii=False).encode()).hexdigest()
        if (not self._requiere_reindexar and firma == self.firma
                and len(self.registros) == len(textos)):
            return
        self.indice, self.registros, self.firma = None, [], firma
        self._requiere_reindexar = False
        self.agregar(textos, metadatos, guardar=False)
        self.guardar()

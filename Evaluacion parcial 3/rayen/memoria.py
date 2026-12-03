"""Memoria de largo plazo de los socios ("el fichero de socios").

Cada recuerdo es una nota breve (gustos, preferencias, hechos relevantes de
atenciones anteriores) guardada como vector en un índice FAISS en disco.
Sobrevive a reinicios del programa y se recupera por SIGNIFICADO: si el socio
pregunta "¿algo para leer este fin de semana?", aparece el recuerdo
"le gusta la ciencia ficción" aunque no compartan palabras.

La memoria de corto plazo (la conversación en curso) la maneja el
checkpointer de LangGraph en `agente.py`.
"""
from __future__ import annotations

from datetime import datetime

from . import catalogo, config
from .indice_vectorial import IndiceVectorial

_indice: IndiceVectorial | None = None
_carpeta_actual = None


def _memoria() -> IndiceVectorial:
    global _indice, _carpeta_actual
    carpeta = config.indices_dir() / "memoria_socios"
    if _indice is None or _carpeta_actual != carpeta or _indice.embeddings is not catalogo.obtener_embeddings():
        _indice, _carpeta_actual = IndiceVectorial(catalogo.obtener_embeddings(), carpeta), carpeta
    return _indice


def guardar(numero_socio: str, nota: str) -> dict:
    nota = " ".join(nota.split())
    if not nota:
        return {"ok": False, "mensaje": "La nota está vacía."}
    ya = [r for r in listar(numero_socio) if r["nota"].lower() == nota.lower()]
    if ya:
        return {"ok": True, "mensaje": "Ese recuerdo ya estaba guardado."}
    fecha = config.hoy().isoformat()
    _memoria().agregar([nota], [{"socio": str(numero_socio), "fecha": fecha,
                                 "creado": datetime.now().isoformat(timespec="seconds")}])
    return {"ok": True, "mensaje": f"Recuerdo guardado para el socio {numero_socio}."}


def recordar(numero_socio: str, consulta: str, k: int = 4, similitud_minima: float = 0.0) -> list[dict]:
    """Recuerdos del socio más relacionados con la consulta actual."""
    resultados = _memoria().buscar(consulta or "preferencias del socio", k=k,
                                   filtro={"socio": str(numero_socio)})
    return [{"nota": r["texto"], "fecha": r["meta"]["fecha"], "similitud": round(r["score"], 3)}
            for r in resultados if r["score"] >= similitud_minima]


def listar(numero_socio: str | None = None) -> list[dict]:
    regs = _memoria().registros
    return [{"socio": r["meta"]["socio"], "nota": r["texto"], "fecha": r["meta"]["fecha"]}
            for r in regs if numero_socio is None or r["meta"]["socio"] == str(numero_socio)]


def borrar_socio(numero_socio: str) -> int:
    """Derecho al olvido: elimina todos los recuerdos de un socio. Devuelve cuántos se borraron."""
    from . import seguridad
    borrados = _memoria().eliminar({"socio": str(numero_socio)})
    seguridad.auditar("memoria_borrada", socio=str(numero_socio)[:2] + "**", recuerdos=borrados)
    return borrados


def borrar_todo() -> None:
    global _indice
    carpeta = config.indices_dir() / "memoria_socios"
    for archivo in ("indice.faiss", "datos.json"):
        (carpeta / archivo).unlink(missing_ok=True)
    _indice = None

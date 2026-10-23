"""Reglas DETERMINISTAS de autorización por intención del usuario.

No se decide con el modelo si una escritura de un título distinto está permitida.
El LLM propone la herramienta, pero esta capa verifica la petición del turno.
"""
from __future__ import annotations

import re
import unicodedata

from . import db


def normalizar(texto: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", texto or "")
    return " ".join(ascii_text.encode("ascii", "ignore").decode().lower().split())


def libro_solicitado(texto: str, libro: str) -> bool:
    """El título REAL de la ficha debe aparecer en el mensaje del usuario.

    No se confía en el título inventado por el LLM ni en ids arbitrarios.
    """
    ficha = db.buscar_libro(libro)
    if not ficha:
        return False
    return normalizar(ficha["titulo"]) in normalizar(texto)


def autoriza_prestamo(texto: str, libro: str) -> bool:
    """Un préstamo exige que el socio SOLICITE expresamente ese título.

    'Recomiéndame algo que pueda pedir' no autoriza registrar préstamos.
    Para aceptar una recomendación basta con pedirla usando el nombre del libro.
    """
    if not libro_solicitado(texto, libro):
        return False
    t = normalizar(texto)
    verbos_directos = (
        r"\b(?:quiero|quisiera|deseo|necesito)\s+(?:que\s+me\s+)?(?:llevarme|pedir|solicitar|sacar)\b",
        r"\b(?:prestame|presta|prestarme|registrar|registra|registres|solicito|me\s+llevo|me\s+prest[ae]s)\b",
    )
    directo = any(re.search(patron, t) for patron in verbos_directos)
    if not directo:
        return False
    # Preguntar por una posibilidad no equivale a solicitar una operación.
    if re.search(r"\b(?:puedo|podria|se puede)\s+(?:pedir|solicitar|llevarme)\b", t):
        if not re.search(r"\b(?:prestame|registra|registrar|registres|me llevo)\b", t):
            return False
    # "Recomiéndame..." NO es autorización por sí misma. Si la misma
    # petición *también* ordena un préstamo del título citado, sí es válido.
    if re.search(r"\b(?:recomiend\w*|sugier\w*)\b", t):
        ficha = db.buscar_libro(libro)
        titulo = re.escape(normalizar(ficha["titulo"]))
        peticion_directa_del_titulo = bool(re.search(
            r"\b(?:quiero|quisiera|deseo|necesito)\s+(?:que\s+me\s+)?"
            r"(?:llevarme|pedir|solicitar|sacar)\b.{0,65}" + titulo, t
        ))
        peticion_directa_del_titulo |= bool(re.search(
            r"\b(?:prestame|registra|registrar|registres|me llevo)\b.{0,65}" + titulo, t
        ))
        if not peticion_directa_del_titulo:
            return False
    return True


def solicitud_alta_espera(texto: str) -> dict | None:
    """Obtiene un único libro para inscripción expresamente solicitada.

    Si el texto menciona varios títulos se evita adivinar cuál inscribir.
    """
    t = normalizar(texto)
    pide_espera = bool(re.search(
        r"\b(?:agregame|anotame|inscribeme|incluyeme|registrame|ponme|sumame)\b", t
    )) and bool(re.search(r"\b(?:lista de espera|en espera|espera)\b", t))
    pide_espera |= bool(re.search(r"\b(?:quiero|quisiera)\s+(?:estar|entrar|anotarme)\s+(?:en|a)\s+(?:la\s+)?(?:lista de espera|espera)\b", t))
    if not pide_espera:
        return None
    libros = [l for l in db.listar_libros() if normalizar(l["titulo"]) in t]
    return libros[0] if len(libros) == 1 else None

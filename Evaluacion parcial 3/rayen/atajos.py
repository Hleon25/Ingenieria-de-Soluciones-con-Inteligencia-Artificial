"""Atajos deterministas: respuestas sin LLM para mensajes triviales (mejora 1: menos llamadas).

Solo actúan cuando el mensaje COMPLETO es un saludo, agradecimiento o despedida.
Si el mensaje trae cualquier otra cosa (un número de socio, un título, una petición)
no se activan y el agente decide como siempre. Medido en la línea base: un simple
"hola" costaba ~1.900 tokens de entrada y una llamada al LLM.
"""
from __future__ import annotations

import re

from .autorizaciones import normalizar

_SALUDO = re.compile(r"^(?:hola|holi|buenas|buen dia|buenos dias|buenas tardes|buenas noches|hey|ola)"
                     r"(?: rayen)?(?: que tal| como estas| como esta)?$")
_GRACIAS = re.compile(r"^(?:muchas |mil |muchisimas )?gracias(?: por todo| por la ayuda| rayen)?"
                      r"(?: eso es todo| es todo| nada mas)?$|^eso es todo(?: gracias)?$|^todo listo(?: gracias)?$")
_DESPEDIDA = re.compile(r"^(?:chao|chau|adios|hasta luego|hasta pronto|nos vemos|bye)(?: gracias)?$")

RESPUESTAS = {
    "saludo": "¡Hola! Soy Rayen, el asistente de la Biblioteca Municipal. Puedo recomendarte libros, "
              "registrar préstamos, renovaciones y devoluciones. Si vas a hacer un trámite, dime tu número de socio.",
    "gracias": "¡De nada! Si necesitas algo más de la biblioteca, aquí estoy.",
    "despedida": "¡Hasta pronto! Que disfrutes tu lectura.",
}


def respuesta_atajo(mensaje: str) -> tuple[str, str] | None:
    """Devuelve (tipo, respuesta) si el mensaje es trivial; None si debe atenderlo el agente."""
    t = re.sub(r"[^\w\s]", " ", normalizar(mensaje))
    t = " ".join(t.split())
    if not t or len(t.split()) > 6:
        return None
    for tipo, patron in (("saludo", _SALUDO), ("gracias", _GRACIAS), ("despedida", _DESPEDIDA)):
        if patron.match(t):
            return tipo, RESPUESTAS[tipo]
    return None

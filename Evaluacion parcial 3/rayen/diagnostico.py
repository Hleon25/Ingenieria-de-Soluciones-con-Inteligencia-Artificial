"""Diagnóstico de operaciones observadas en el turno ante fallos del LLM.

No reintenta el turno automáticamente. Esto evita repetir acciones no idempotentes.
"""
from __future__ import annotations

import json

ESCRITURAS = {
    "registrar_prestamo", "registrar_renovacion", "registrar_devolucion",
    "agregar_lista_espera", "enviar_correo", "guardar_memoria",
}


def escrituras_confirmadas(eventos: list[dict]) -> list[str]:
    """Solo enumera resultados de herramientas de escritura con ok=true observados."""
    resultados = []
    for evento in eventos:
        if evento.get("tipo") != "resultado" or evento.get("nombre") not in ESCRITURAS:
            continue
        try:
            dato = json.loads(evento.get("contenido", ""))
        except (TypeError, ValueError):
            continue
        if isinstance(dato, dict) and dato.get("ok") is True:
            nombre = evento["nombre"]
            titulo = dato.get("titulo")
            resultados.append(f"{nombre} ({titulo})" if titulo else nombre)
    return resultados


def clasificar_error(exc: Exception) -> str:
    """Traduce una excepción del proveedor de LLM a un mensaje legible para el socio.

    Evita mostrar el texto crudo de la excepción (puede incluir URLs o tokens).
    """
    clase = type(exc).__name__.lower()
    texto = str(exc)
    if "insufficient_quota" in texto or "exceeded your current quota" in texto:
        return "La cuenta del proveedor no tiene saldo o cuota disponible. Revisa tu plan y facturación."
    if "ratelimit" in clase or "429" in texto:
        return "Se alcanzó el límite del proveedor. Intenta de nuevo más tarde o cambia de modelo."
    if "authentication" in clase or "401" in texto:
        return "La clave API no fue aceptada. Revisa tu .env y tu cuenta de API."
    if "timeout" in clase or "connection" in clase:
        return "El proveedor no respondió a tiempo. Verifica la conexión y el modelo configurado."
    return "No se pudo completar este turno. Revisa los registros de la terminal."


def resumir_fallo(eventos: list[dict]) -> str:
    """Advierte qué acciones tuvieron confirmación y que el resto requiere conciliación."""
    hechos = escrituras_confirmadas(eventos)
    if hechos:
        return ("Operaciones confirmadas antes del error: " + ", ".join(hechos) + ". "
                "No repitas el turno completo sin revisar Datos y Correos.")
    if any(e.get("tipo") == "herramienta" and e.get("nombre") in ESCRITURAS for e in eventos):
        return ("Se intentó una operación de escritura, pero no se recibió su resultado. "
                "Comprueba Datos y Correos antes de reintentar.")
    return "No se observó una escritura confirmada en este turno."

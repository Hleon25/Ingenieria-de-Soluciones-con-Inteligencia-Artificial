"""Reglamento de la biblioteca como funciones puras (sin base de datos ni LLM).

Metáfora: es el "reglamento impreso" pegado detrás del mesón. El agente lo
consulta para razonar, y las operaciones de escritura lo vuelven a aplicar
como barrera de seguridad, de modo que el LLM nunca pueda saltarse una regla.
"""
from __future__ import annotations

from datetime import date, timedelta

from . import config


def calcular_vencimiento(desde: date, dias: int | None = None) -> date:
    return desde + timedelta(days=dias if dias is not None else config.DIAS_PRESTAMO)


def dias_de_atraso(fecha_vencimiento: date, fecha_referencia: date) -> int:
    return max(0, (fecha_referencia - fecha_vencimiento).days)


def calcular_multa(fecha_vencimiento: date, fecha_referencia: date) -> int:
    return dias_de_atraso(fecha_vencimiento, fecha_referencia) * config.MULTA_POR_DIA


def evaluar_elegibilidad(socio: dict, prestamos_activos: list[dict], hoy: date) -> dict:
    """¿Puede este socio llevarse un libro nuevo? Devuelve la decisión y los motivos."""
    motivos = []
    if not socio.get("activo", 1):
        motivos.append("la cuenta del socio está inactiva")
    if socio.get("multa_pendiente", 0) > 0:
        motivos.append(f"tiene una multa pendiente de ${socio['multa_pendiente']:,}".replace(",", "."))
    vencidos = [p for p in prestamos_activos
                if date.fromisoformat(p["fecha_vencimiento"]) < hoy]
    if vencidos:
        titulos = ", ".join(f"'{p['titulo']}'" for p in vencidos)
        motivos.append(f"tiene préstamos vencidos sin devolver ({titulos})")
    if len(prestamos_activos) >= config.MAX_PRESTAMOS_ACTIVOS:
        motivos.append(f"alcanzó el máximo de {config.MAX_PRESTAMOS_ACTIVOS} préstamos activos")
    return {"puede_prestar": not motivos, "motivos": motivos}


def evaluar_renovacion(prestamo: dict, hay_lista_espera: bool, multa_pendiente: int, hoy: date) -> dict:
    """¿Se puede renovar este préstamo?"""
    motivos = []
    if date.fromisoformat(prestamo["fecha_vencimiento"]) < hoy:
        motivos.append("el préstamo ya está vencido (debe devolverse)")
    if prestamo.get("renovaciones", 0) >= config.MAX_RENOVACIONES:
        motivos.append(f"ya usó el máximo de {config.MAX_RENOVACIONES} renovación(es)")
    if hay_lista_espera:
        motivos.append("otro socio está en lista de espera por este libro")
    if multa_pendiente > 0:
        motivos.append("tiene una multa pendiente")
    return {"puede_renovar": not motivos, "motivos": motivos}

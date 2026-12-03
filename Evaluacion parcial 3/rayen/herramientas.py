"""Las 12 herramientas del agente, en tres familias: consulta, escritura y razonamiento
(incluye `planificar_tareas` y `guardar_memoria`).

Cada herramienta es una función de Python con una descripción (docstring)
que el LLM lee para decidir cuándo usarla. Devuelven JSON compacto para
gastar pocos tokens (importante con los límites del plan gratuito de Groq).
"""
from __future__ import annotations

import json
from datetime import date, datetime

from langchain.tools import tool

from . import catalogo, config, correo, operaciones, reglas
from .observabilidad import observada


def _json(datos: dict | list) -> str:
    return json.dumps(datos, ensure_ascii=False)


# ===========================================================================
# CONSULTA
# ===========================================================================
@tool
@observada
def buscar_catalogo(consulta: str, cantidad: int = 3) -> str:
    """Busca libros del catálogo por significado (tema, género, autor o descripción libre).
    Úsala para recomendar o encontrar libros. Nunca recomiendes libros que no aparezcan aquí."""
    cantidad = max(1, min(int(cantidad), 5))
    resultados = []
    for libro in catalogo.buscar(consulta, k=cantidad):
        disp = operaciones.disponibilidad(libro["id"])
        resultados.append({
            "id": libro["id"], "titulo": libro["titulo"], "autor": libro["autor"],
            "genero": libro["genero"], "estante": libro["estante"], "sinopsis": libro["sinopsis"],
            "disponibles": disp["disponibles"], "similitud": libro["similitud"],
        })
    return _json(resultados)


@tool
@observada
def consultar_disponibilidad(libro: str) -> str:
    """Indica cuántos ejemplares de un libro (título o id) están disponibles, prestados o
    reservados, cuántas personas esperan y la fecha de la próxima devolución."""
    return _json(operaciones.disponibilidad(libro))


@tool
@observada
def consultar_socio(numero_socio: str) -> str:
    """Obtiene la ficha de un socio por su número: nombre, multa pendiente, préstamos
    activos (con vencimiento) y listas de espera. Úsala para identificar al socio."""
    return _json(operaciones.ficha_socio(numero_socio))


# ===========================================================================
# ESCRITURA
# ===========================================================================
@tool
@observada
def registrar_prestamo(numero_socio: str, libro: str) -> str:
    """Registra el préstamo de un libro (título o id) a un socio. Valida el reglamento:
    si no se puede, devuelve ok=false y el motivo."""
    return _json(operaciones.registrar_prestamo(numero_socio, libro))


@tool
@observada
def registrar_renovacion(numero_socio: str, libro: str) -> str:
    """Renueva un préstamo activo por 14 días más. Se rechaza si está vencido, si ya fue
    renovado, si otro socio espera el libro o si el socio tiene multa."""
    return _json(operaciones.registrar_renovacion(numero_socio, libro))


@tool
@observada
def registrar_devolucion(numero_socio: str, libro: str) -> str:
    """Registra la devolución de un libro. Calcula la multa por atraso y, si alguien está en
    lista de espera, reserva el ejemplar para esa persona (que debe ser notificada)."""
    return _json(operaciones.registrar_devolucion(numero_socio, libro))


@tool
@observada
def agregar_lista_espera(numero_socio: str, libro: str) -> str:
    """Inscribe a un socio en la lista de espera de un libro sin ejemplares disponibles."""
    return _json(operaciones.agregar_lista_espera(numero_socio, libro))


@tool
@observada
def enviar_correo(numero_socio: str, asunto: str, cuerpo: str) -> str:
    """Envía un correo (simulado) al email registrado del socio. Úsala para confirmar
    préstamos, renovaciones, devoluciones, esperas, avisos de multa o libros reservados."""
    return _json(correo.enviar(numero_socio, asunto, cuerpo))


# ===========================================================================
# RAZONAMIENTO
# ===========================================================================
@tool
@observada
def evaluar_elegibilidad(numero_socio: str) -> str:
    """Aplica el reglamento para decidir si un socio puede llevarse un libro nuevo
    (multas, préstamos vencidos, límite de 3 préstamos). Devuelve la decisión y los motivos."""
    return _json(operaciones.elegibilidad(numero_socio))


@tool
@observada
def calcular_fechas(fecha_vencimiento: str = "") -> str:
    """Cálculos de fechas del reglamento. Sin argumento: fecha de devolución de un préstamo
    nuevo hecho hoy. Con una fecha de vencimiento (DD-MM-AAAA): días restantes o días de
    atraso, multa estimada y nueva fecha si se renovara."""
    hoy = config.hoy()
    salida = {"hoy": hoy.strftime("%d-%m-%Y"), "dias_prestamo": config.DIAS_PRESTAMO,
              "multa_por_dia": config.MULTA_POR_DIA}
    if not fecha_vencimiento.strip():
        salida["vencimiento_prestamo_nuevo"] = reglas.calcular_vencimiento(hoy).strftime("%d-%m-%Y")
        return _json(salida)
    texto = fecha_vencimiento.strip()
    try:
        vence = (datetime.strptime(texto, "%d-%m-%Y").date() if "-" in texto and len(texto.split("-")[0]) <= 2
                 else date.fromisoformat(texto))
    except ValueError:
        return _json({"ok": False, "mensaje": "Formato de fecha inválido; usa DD-MM-AAAA."})
    atraso = reglas.dias_de_atraso(vence, hoy)
    salida.update({
        "fecha_vencimiento": vence.strftime("%d-%m-%Y"),
        "dias_restantes": max(0, (vence - hoy).days),
        "dias_atraso": atraso,
        "multa_estimada": reglas.calcular_multa(vence, hoy),
        "vencimiento_si_se_renueva": reglas.calcular_vencimiento(vence).strftime("%d-%m-%Y"),
    })
    return _json(salida)


@tool
@observada
def planificar_tareas(pasos: list[str]) -> str:
    """Registra tu plan antes de actuar: lista ordenada y priorizada de pasos para atender
    la solicitud. Si un resultado cambia la situación (rechazo, sin stock, libro inexistente),
    vuelve a llamarla con el plan ajustado."""
    pasos = [p.strip() for p in pasos if p and p.strip()]
    if not pasos:
        return _json({"ok": False, "mensaje": "El plan no tiene pasos."})
    return _json({"ok": True, "pasos": len(pasos), "mensaje": "Plan registrado. Ejecútalo en orden."})


# ===========================================================================
# MEMORIA DE LARGO PLAZO (escritura)
# ===========================================================================
@tool
@observada
def guardar_memoria(numero_socio: str, nota: str) -> str:
    """Guarda en la memoria de largo plazo un dato útil para futuras atenciones del socio:
    gustos, géneros o autores preferidos, o un hecho relevante (ej. 'espera El Eco del
    Silencio'). Una idea breve por nota. No guardes datos sensibles."""
    from . import memoria
    return _json(memoria.guardar(numero_socio, nota))


HERRAMIENTAS_CONSULTA = [buscar_catalogo, consultar_disponibilidad, consultar_socio]
HERRAMIENTAS_ESCRITURA = [registrar_prestamo, registrar_renovacion, registrar_devolucion,
                          agregar_lista_espera, enviar_correo, guardar_memoria]
HERRAMIENTAS_RAZONAMIENTO = [evaluar_elegibilidad, calcular_fechas, planificar_tareas]
TODAS = HERRAMIENTAS_CONSULTA + HERRAMIENTAS_ESCRITURA + HERRAMIENTAS_RAZONAMIENTO


# ===========================================================================
# AGRUPACIÓN POR SUB-AGENTE (arquitectura jerárquica)
#
# Estas listas no reemplazan las de arriba (las usa test_hay_12_herramientas_en_3_familias);
# son la agrupación real que usa rayen/agente.py para construir cada sub-agente.
# `planificar_tareas` y `guardar_memoria` quedan fuera: viven en el supervisor.
# ===========================================================================
HERRAMIENTAS_RECEPCION = [buscar_catalogo, consultar_disponibilidad, consultar_socio]
HERRAMIENTAS_ELEGIBILIDAD = [evaluar_elegibilidad, calcular_fechas]
HERRAMIENTAS_OPERACIONES = [registrar_prestamo, registrar_renovacion, registrar_devolucion,
                            agregar_lista_espera]
HERRAMIENTAS_NOTIFICACIONES = [enviar_correo]

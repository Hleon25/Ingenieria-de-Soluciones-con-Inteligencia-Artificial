"""Autenticación del socio con PIN (mejora: el número de socio por sí solo no identifica a nadie).

Diseño:
  * El PIN se ingresa en el panel lateral de la app, NUNCA en el chat: así no pasa por el LLM
    ni queda en el historial, en los logs o en la memoria vectorial.
  * Solo se guarda un hash PBKDF2-HMAC-SHA256 con sal por socio (nunca el PIN).
  * Bloqueo temporal tras varios intentos fallidos (mitiga adivinar el PIN por fuerza bruta).
  * Con ``RAYEN_AUTENTICACION=1`` las herramientas rechazan consultar u operar sobre un socio
    distinto del autenticado (``observabilidad.observada``). Sin la variable el comportamiento
    es el de la EP2 (compatibilidad con scripts y pruebas).

Límite declarado: los PIN de demostración (ver README) son públicos y de 4 dígitos; en producción
debe usarse un segundo factor, PIN entregado por un canal seguro y almacenamiento gestionado.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
import time

MAX_INTENTOS = int(os.getenv("RAYEN_MAX_INTENTOS_PIN", "5"))
BLOQUEO_SEGUNDOS = int(os.getenv("RAYEN_BLOQUEO_SEGUNDOS", "300"))

# PIN de DEMOSTRACIÓN para los socios de prueba (se guardan solo como hash).
PINES_DEMO = {"1001": "4821", "1002": "3157", "1003": "7406", "1004": "2290", "1005": "9518"}

_fallos: dict[str, list[float]] = {}
_LOCK = threading.Lock()


def requerida() -> bool:
    return os.getenv("RAYEN_AUTENTICACION", "0").strip() == "1"


def nueva_sal() -> str:
    return secrets.token_hex(16)


def iteraciones() -> int:
    return int(os.getenv("RAYEN_PIN_ITERACIONES", "120000"))


def hashear_pin(pin: str, sal: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", str(pin).encode(), bytes.fromhex(sal), iteraciones()).hex()


_CRED_DEMO: dict[tuple[str, int], tuple[str, str]] = {}


def credencial_demo(numero: str) -> tuple[str, str]:
    """(hash, sal) del PIN de demostración; se calcula una vez por proceso (los reinicios de la
    base de demo no deben repetir cientos de miles de iteraciones)."""
    clave = (numero, iteraciones())
    if clave not in _CRED_DEMO:
        sal = nueva_sal()
        _CRED_DEMO[clave] = (hashear_pin(PINES_DEMO[numero], sal), sal)
    return _CRED_DEMO[clave]


def _bloqueado(numero: str) -> int:
    """Segundos restantes de bloqueo (0 si no está bloqueado)."""
    ahora = time.time()
    recientes = [t for t in _fallos.get(numero, []) if ahora - t < BLOQUEO_SEGUNDOS]
    _fallos[numero] = recientes
    if len(recientes) >= MAX_INTENTOS:
        return int(BLOQUEO_SEGUNDOS - (ahora - recientes[0]))
    return 0


def verificar(numero: str, pin: str) -> dict:
    """Valida número + PIN. Siempre responde igual ante socio inexistente o PIN erróneo."""
    from . import db, seguridad

    numero = str(numero or "").strip()
    with _LOCK:
        espera = _bloqueado(numero)
        if espera:
            seguridad.auditar("login_bloqueado", socio=numero[:2] + "**")
            return {"ok": False, "mensaje": f"Demasiados intentos. Intenta de nuevo en {espera} s."}
        with db.conectar() as con:
            fila = con.execute("SELECT pin_hash, pin_sal, activo FROM socios WHERE numero=?", (numero,)).fetchone()
        valido = False
        if fila and fila["pin_hash"] and fila["pin_sal"] and fila["activo"]:
            valido = hmac.compare_digest(hashear_pin(pin, fila["pin_sal"]), fila["pin_hash"])
        else:  # gasta el mismo tiempo para no revelar si el socio existe
            hashear_pin(pin, "00" * 16)
        if not valido:
            _fallos.setdefault(numero, []).append(time.time())
            seguridad.auditar("login_fallido", socio=numero[:2] + "**")
            return {"ok": False, "mensaje": "Número de socio o PIN incorrecto."}
        _fallos.pop(numero, None)
    seguridad.auditar("login_ok", socio=numero[:2] + "**")
    return {"ok": True, "numero": numero}


def reiniciar_intentos() -> None:
    with _LOCK:
        _fallos.clear()


def acceso_permitido(numero_socio: str | None) -> tuple[bool, str]:
    """Para las herramientas: ¿el socio de la solicitud actual puede tocar a ``numero_socio``?"""
    from . import observabilidad as obs

    if not requerida() or not numero_socio:
        return True, ""
    sol = obs.solicitud_actual()
    autenticado = getattr(sol, "socio_autenticado", None) if sol else None
    if not autenticado:
        return False, ("ACCESO DENEGADO: el socio no ha iniciado sesión. Pídele que ingrese su número y PIN "
                       "en el panel lateral (nunca por el chat).")
    if str(numero_socio) != str(autenticado):
        return False, "ACCESO DENEGADO: solo puedes consultar u operar con tu propio número de socio."
    return True, ""

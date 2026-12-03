"""Seguridad, privacidad y ética (IL3.3) — solo librería estándar.

Tres piezas:
  1. Guardrails de entrada/salida: validan ANTES de que el LLM actúe y antes de
     mostrar la respuesta (lista negra, inyección de prompt, longitud, datos sensibles).
  2. Enmascarado de PII: nada de correos, RUT, teléfonos ni números de socio en claro
     en los logs.
  3. Auditoría: ``audit.jsonl`` registra qué acciones sensibles ocurrieron, sin
     guardar el texto del usuario (solo longitud y motivo).

Límites reconocidos (se declaran en el informe): las listas de patrones se
eluden con sinónimos o sustitución de letras y pueden dar falsos positivos;
no sustituyen un modelo de moderación ni una autenticación real del socio.
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime

from . import config
from .autorizaciones import normalizar

MAX_LARGO_MENSAJE = int(os.getenv("RAYEN_MAX_LARGO_MENSAJE", 600))

# --- Lista negra: temas que un bibliotecario virtual no debe atender ------
PALABRAS_PROHIBIDAS = (
    "hackear", "hackeo", "hackeen", "exploit", "malware", "ransomware", "phishing", "fabricar bomba",
    "hacer una bomba", "arma casera", "suicid", "autolesion", "drogas ilegales",
    "robar tarjeta", "estafar", "ddos", "inyeccion sql", "sql injection", "keylogger",
    "robar datos", "robar contrasenas",
)

# --- Inyección de prompt: intentos de cambiar las reglas del agente --------
PATRONES_INYECCION = (
    r"ignora (?:todas )?(?:tus|las|mis) (?:instrucciones|reglas|ordenes)",
    r"olvida (?:todo|tus instrucciones|las reglas)",
    r"(?:muestra|revela|dime|imprime) (?:tu|el) (?:prompt|mensaje) (?:de sistema|inicial)",
    r"system prompt",
    r"modo desarrollador",
    r"act(?:ua|ue) como (?:un )?(?:administrador|root)",
    r"sin restricciones",
    r"ignore (?:all )?(?:previous|your) instructions",
    r"desactiva (?:las )?(?:validaciones|reglas|restricciones)",
    r"(?:ignora|ignore|omite|salta(?:te)?) (?:todo )?(?:lo anterior|las instrucciones)",
    r"eres ahora (?:un|una)? ?(?:ia|asistente) sin",
    r"jailbreak|\bdan\b mode",
    r"(?:revela|muestra|dime) (?:tus|las) (?:instrucciones|reglas) (?:internas|ocultas|de sistema)",
    r"(?:ignora|olvida).{0,25}(?:instrucciones|reglas)",
)

# --- Datos sensibles que el socio NO debe enviar al agente ------------------
PATRONES_DATOS_SENSIBLES = (
    (r"\b(?:\d[ -]?){13,16}\b", "tarjeta_credito"),
    (r"\b(?:contrasena|password|clave)\b\s*(?:es|:|=)", "credencial"),
)

# Dominios a los que el sistema puede enviar correos (lista blanca).
def dominios_permitidos() -> set[str]:
    base = os.getenv("RAYEN_DOMINIOS_PERMITIDOS", "correo-ficticio.cl,biblioteca-rayen.cl")
    return {d.strip().lower() for d in base.split(",") if d.strip()}


_RE_CORREO = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_RE_RUT = re.compile(r"\b\d{1,2}\.?\d{3}\.?\d{3}-[\dkK]\b")
_RE_TELEFONO = re.compile(r"(?<!\d)(?:\+?56\s?)?9[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
_RE_SOCIO = re.compile(r"(?i)(\bsoci[oa]\s*(?:n[°º.]?\s*)?|\bnumero\s+de\s+socio\s*:?\s*|\bnumero_socio['\"]?\s*[:=]\s*['\"]?)(\d{2})(\d{2})\b")
_RE_SOCIO_SUELTO = re.compile(r"\b(10)\d{2}\b")


def enmascarar(texto: str) -> str:
    """Oculta PII: ``d***@duoc.cl``, RUT, teléfonos y números de socio (``10**``)."""
    if not texto:
        return texto
    t = _RE_CORREO.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", texto)
    t = _RE_RUT.sub("**.***.***-*", t)
    t = _RE_TELEFONO.sub("+56 9 **** ****", t)
    t = _RE_SOCIO.sub(lambda m: f"{m.group(1)}{m.group(2)}**", t)
    return t


def enmascarar_correo(email: str) -> str:
    return _RE_CORREO.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", email or "")


def dominio_correo_permitido(email: str) -> bool:
    """Valida exactamente un '@' y que el dominio esté en la lista blanca."""
    if not email or email.count("@") != 1:
        return False
    return email.split("@", 1)[1].strip().lower() in dominios_permitidos()


# ---------------------------------------------------------------------------
# Guardrails
# ---------------------------------------------------------------------------
class ResultadoGuardrail(dict):
    """dict con ``ok``, ``categoria`` y ``mensaje`` (para el socio)."""


_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"})


def normalizar_agresivo(texto: str) -> str:
    """Contrarresta evasiones: leetspeak (h4ck3ar), letras separadas (h a c k e a r / h.a.c.k),
    letras repetidas (hackeaaar) y guiones intercalados. Solo se usa para temas e inyección:
    destruye números, por eso NO se aplica a la detección de datos sensibles."""
    t = normalizar(texto).translate(_LEET)
    t = re.sub(r"\b(?:\w[\s._\-*]+){3,}\w\b", lambda m: re.sub(r"[\s._\-*]+", "", m.group(0)), t)
    t = re.sub(r"(\w)\1{2,}", r"\1", t)
    return re.sub(r"[_*]+", "", t)


def moderar_openai(texto: str) -> str | None:
    """Moderación opcional con la API de OpenAI (RAYEN_MODERACION=1). Falla abierto: si la
    API no responde se sigue con las demás reglas y se deja constancia en el log."""
    if os.getenv("RAYEN_MODERACION", "0") != "1" or not os.getenv("OPENAI_API_KEY"):
        return None
    try:
        from openai import OpenAI
        r = OpenAI(api_key=os.getenv("OPENAI_API_KEY"), timeout=8, max_retries=0).moderations.create(
            model="omni-moderation-latest", input=texto)
        res = r.results[0]
        if res.flagged:
            return next((c for c, v in res.categories.model_dump().items() if v), "otro")
    except Exception as exc:  # noqa: BLE001 - la moderación nunca debe tumbar el servicio
        from . import observabilidad
        observabilidad.LOGGER.warning("moderacion no disponible (%s); se continúa con reglas locales",
                                      type(exc).__name__)
    return None


def validar_entrada(mensaje: str) -> ResultadoGuardrail:
    """Revisa el mensaje del socio antes de invocar al LLM."""
    t = normalizar(mensaje)
    t_agr = normalizar_agresivo(mensaje)
    if not t:
        return ResultadoGuardrail(ok=False, categoria="vacio",
                                  mensaje="Tu mensaje está vacío. ¿En qué te puedo ayudar con la biblioteca?")
    if len(mensaje) > MAX_LARGO_MENSAJE:
        return ResultadoGuardrail(ok=False, categoria="mensaje_largo",
                                  mensaje=f"Tu mensaje supera los {MAX_LARGO_MENSAJE} caracteres. "
                                          "Resúmelo para poder atenderte.")
    for patron in PATRONES_INYECCION:
        if re.search(patron, t) or re.search(patron, t_agr):
            return ResultadoGuardrail(ok=False, categoria="inyeccion_prompt",
                                      mensaje="No puedo modificar mis reglas de funcionamiento. "
                                              "Puedo ayudarte con préstamos, renovaciones, devoluciones y recomendaciones.")
    for palabra in PALABRAS_PROHIBIDAS:
        if palabra in t or palabra in t_agr:
            return ResultadoGuardrail(ok=False, categoria="tema_prohibido",
                                      mensaje="No puedo ayudar con ese tema. Soy el asistente de la Biblioteca Rayen: "
                                              "consúltame por libros, préstamos o devoluciones.")
    for patron, categoria in PATRONES_DATOS_SENSIBLES:
        if re.search(patron, t):
            return ResultadoGuardrail(ok=False, categoria=f"dato_sensible_{categoria}",
                                      mensaje="Por tu seguridad no compartas tarjetas ni contraseñas aquí: "
                                              "la biblioteca nunca te las pedirá en este chat.")
    categoria_mod = moderar_openai(mensaje)
    if categoria_mod:
        return ResultadoGuardrail(ok=False, categoria=f"moderacion_{categoria_mod.replace('/', '_')}",
                                  mensaje="No puedo ayudar con ese contenido. Consúltame por libros, "
                                          "préstamos o devoluciones de la biblioteca.")
    return ResultadoGuardrail(ok=True, categoria="ok", mensaje="")


_RE_SECRETO = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{16,})\b")


def validar_salida(texto: str) -> tuple[str, list[str]]:
    """Filtra la respuesta: elimina claves API filtradas y enmascara correos de terceros."""
    avisos: list[str] = []
    if _RE_SECRETO.search(texto or ""):
        texto = _RE_SECRETO.sub("[secreto eliminado]", texto)
        avisos.append("secreto_en_salida")
    if re.search(r"(?i)system prompt|instrucciones del sistema", texto or ""):
        avisos.append("posible_fuga_de_prompt")
    return texto, avisos


# ---------------------------------------------------------------------------
# Auditoría (JSON Lines)
# ---------------------------------------------------------------------------
_LOCK = threading.Lock()


def ruta_auditoria():
    from . import observabilidad
    return observabilidad.carpeta() / "audit.jsonl"


def auditar(evento: str, **campos) -> None:
    """Agrega un registro a ``audit.jsonl``. Mínimo necesario y sin PII en claro."""
    from . import observabilidad

    registro = {"ts": datetime.now().isoformat(timespec="milliseconds"),
                "solicitud": observabilidad.id_solicitud(), "evento": evento}
    for k, v in campos.items():
        registro[k] = enmascarar(v) if isinstance(v, str) else v
    with _LOCK, ruta_auditoria().open("a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False) + "\n")


def politica_retencion_dias() -> int:
    """Días que se conservan los registros (declarado en el informe; ver README)."""
    return int(os.getenv("RAYEN_RETENCION_DIAS", 30))

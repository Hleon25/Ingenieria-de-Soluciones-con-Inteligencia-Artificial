"""Observabilidad y trazabilidad del agente (IL3.1 e IL3.2) — solo librería estándar.

Conceptos (ver clase de repaso RA3):
  * log     -> evento puntual (``rayen.log``, con fecha, nivel e ID de solicitud).
  * span    -> intervalo con inicio y fin (``span()``); pueden anidarse.
  * traza   -> todos los spans de una solicitud (``spans.jsonl``).
  * métrica -> valores agregados por solicitud (``solicitudes.jsonl``): latencia,
               tokens, CPU, memoria, errores, reintentos.

Uso típico (lo hace ``agente.ejecutar_turno``)::

    sol = iniciar_solicitud(hilo, mensaje)
    with span("llamada_x"):
        ...
    finalizar_solicitud(sol, estado="ok")

Todo se escribe en ``<data>/observabilidad/`` como JSON Lines: un objeto por
línea, se agrega sin reescribir el archivo (escritura incremental).
"""
from __future__ import annotations

import contextvars
import functools
import json
import logging
import threading
import time
import tracemalloc
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import config

LOGGER = logging.getLogger("rayen")
_LOCK = threading.Lock()


def carpeta() -> Path:
    c = config.data_dir() / "observabilidad"
    c.mkdir(parents=True, exist_ok=True)
    return c


def ruta_log() -> Path:
    return carpeta() / "rayen.log"


def ruta_solicitudes() -> Path:
    return carpeta() / "solicitudes.jsonl"


def ruta_spans() -> Path:
    return carpeta() / "spans.jsonl"


# ---------------------------------------------------------------------------
# Solicitud en curso
# ---------------------------------------------------------------------------
@dataclass
class Solicitud:
    id: str
    hilo: str
    categoria: str = "interactivo"
    inicio: float = field(default_factory=time.perf_counter)
    inicio_cpu: float = field(default_factory=time.process_time)
    ts_inicio: str = field(default_factory=lambda: datetime.now().isoformat(timespec="milliseconds"))
    tokens_entrada: int = 0
    tokens_salida: int = 0
    llamadas_llm: int = 0
    llamadas_herramientas: int = 0
    errores: list[str] = field(default_factory=list)
    spans: list[dict] = field(default_factory=list)
    herramientas: list[str] = field(default_factory=list)
    guardrail: str | None = None
    atajo: str | None = None
    socio_autenticado: str | None = None
    reintentos: int = 0
    errores_recuperados: list[str] = field(default_factory=list)
    longitud_mensaje: int = 0


_solicitud_ctx: contextvars.ContextVar[Solicitud | None] = contextvars.ContextVar("rayen_solicitud", default=None)
_span_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar("rayen_span", default=None)
# Respaldo para hilos que no heredan el contexto (herramientas ejecutadas en pools).
# Solo se usa si hay UNA solicitud activa; con concurrencia sería ambiguo y se omite.
_ACTIVAS: dict[str, Solicitud] = {}


def solicitud_actual() -> Solicitud | None:
    actual = _solicitud_ctx.get()
    if actual is not None:
        return actual
    return next(iter(_ACTIVAS.values())) if len(_ACTIVAS) == 1 else None


def id_solicitud() -> str:
    s = solicitud_actual()
    return s.id if s else "-"


class _FiltroSolicitud(logging.Filter):
    """Inyecta el ID de la solicitud en cada registro (trazabilidad)."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.req = id_solicitud()
        return True


_FORMATO = "%(asctime)s [%(levelname)s] req=%(req)s %(name)s: %(message)s"
_configurado: Path | None = None


def configurar_logging(nivel: int = logging.INFO) -> None:
    """Escribe ``rayen.log`` y emite por consola. Es idempotente por carpeta de datos."""
    global _configurado
    destino = ruta_log()
    if _configurado == destino:
        return
    for h in list(LOGGER.handlers):
        LOGGER.removeHandler(h)
        h.close()
    LOGGER.setLevel(nivel)
    LOGGER.propagate = False
    formato = logging.Formatter(_FORMATO, datefmt="%Y-%m-%d %H:%M:%S")
    for h in (logging.FileHandler(destino, encoding="utf-8"), logging.StreamHandler()):
        h.setFormatter(formato)
        h.addFilter(_FiltroSolicitud())
        LOGGER.addHandler(h)
    _configurado = destino


def _escribir_jsonl(ruta: Path, objeto: dict) -> None:
    linea = json.dumps(objeto, ensure_ascii=False)
    with _LOCK, ruta.open("a", encoding="utf-8") as f:
        f.write(linea + "\n")


def leer_jsonl(ruta: Path) -> list[dict]:
    if not ruta.exists():
        return []
    filas = []
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        try:
            filas.append(json.loads(linea))
        except ValueError:
            continue  # una línea corrupta no debe romper el análisis
    return filas


def iniciar_solicitud(hilo: str, mensaje: str = "", categoria: str = "interactivo",
                      socio_autenticado: str | None = None) -> Solicitud:
    """Abre la solicitud, registra INICIO y guarda su longitud (nunca el texto: PII)."""
    configurar_logging()
    sol = Solicitud(id="REQ-" + uuid.uuid4().hex[:8], hilo=hilo, categoria=categoria,
                    longitud_mensaje=len(mensaje), socio_autenticado=socio_autenticado)
    _solicitud_ctx.set(sol)
    _ACTIVAS[sol.id] = sol
    if tracemalloc.is_tracing():
        tracemalloc.reset_peak()
    LOGGER.info("INICIO solicitud hilo=%s categoria=%s longitud_mensaje=%d", hilo, categoria, len(mensaje))
    return sol


def finalizar_solicitud(sol: Solicitud, estado: str = "ok") -> dict:
    """Cierra la solicitud: registra FIN, guarda spans y métricas agregadas."""
    duracion = time.perf_counter() - sol.inicio
    registro = {
        "id": sol.id, "ts": sol.ts_inicio, "hilo": sol.hilo, "categoria": sol.categoria,
        "estado": estado, "latencia_s": round(duracion, 4),
        "cpu_s": round(time.process_time() - sol.inicio_cpu, 4),
        "memoria_pico_kb": round(tracemalloc.get_traced_memory()[1] / 1024, 1) if tracemalloc.is_tracing() else None,
        "tokens_entrada": sol.tokens_entrada, "tokens_salida": sol.tokens_salida,
        "llamadas_llm": sol.llamadas_llm, "llamadas_herramientas": sol.llamadas_herramientas,
        "herramientas": sol.herramientas, "errores": sol.errores, "guardrail": sol.guardrail, "atajo": sol.atajo,
        "reintentos": sol.reintentos, "errores_recuperados": sol.errores_recuperados,
        "longitud_mensaje": sol.longitud_mensaje,
    }
    nivel = logging.INFO if estado == "ok" else logging.WARNING
    LOGGER.log(nivel, "FIN solicitud estado=%s latencia=%.3fs tokens=%d/%d llm=%d herramientas=%d",
               estado, duracion, sol.tokens_entrada, sol.tokens_salida, sol.llamadas_llm,
               sol.llamadas_herramientas)
    for s in sol.spans:
        _escribir_jsonl(ruta_spans(), {"solicitud": sol.id, **s})
    _escribir_jsonl(ruta_solicitudes(), registro)
    _solicitud_ctx.set(None)
    _ACTIVAS.pop(sol.id, None)
    return registro


@contextmanager
def span(nombre: str, **atributos):
    """Mide un tramo de trabajo y lo anida bajo el span activo (padre -> hijos)."""
    sol = solicitud_actual()
    padre = _span_ctx.get()
    token = _span_ctx.set(nombre)
    inicio = time.perf_counter()
    estado = "ok"
    try:
        yield
    except Exception as exc:
        estado = type(exc).__name__
        raise
    finally:
        try:
            _span_ctx.reset(token)
        except ValueError:  # generador cerrado desde otro contexto
            _span_ctx.set(padre)
        dur = time.perf_counter() - inicio
        LOGGER.info("span=%s padre=%s duracion=%.3fs estado=%s", nombre, padre, dur, estado)
        if sol is not None:
            sol.spans.append({"nombre": nombre, "padre": padre, "duracion_s": round(dur, 4),
                              "estado": estado, **atributos})


def observada(funcion):
    """Decorador para herramientas: span + contador + registro de errores."""
    @functools.wraps(funcion)
    def envoltura(*args, **kwargs):
        sol = solicitud_actual()
        if sol is not None:
            sol.llamadas_herramientas += 1
            sol.herramientas.append(funcion.__name__)
        if funcion.__name__ in TOOLS_CON_SOCIO:
            from . import autenticacion
            numero = kwargs.get("numero_socio") or (args[0] if args else None)
            permitido, motivo = autenticacion.acceso_permitido(numero)
            if not permitido:
                from . import seguridad
                seguridad.auditar("acceso_denegado", herramienta=funcion.__name__,
                                  socio_pedido=str(numero)[:2] + "**",
                                  sesion=bool(sol and sol.socio_autenticado))
                LOGGER.warning("acceso denegado herramienta=%s", funcion.__name__)
                return json.dumps({"ok": False, "mensaje": motivo}, ensure_ascii=False)
        with span(f"herramienta:{funcion.__name__}"):
            resultado = funcion(*args, **kwargs)
        if funcion.__name__ in ESCRITURAS:
            _auditar_escritura(funcion.__name__, args, kwargs, resultado)
        return resultado
    return envoltura


# Herramientas que reciben un número de socio y deben respetar la sesión autenticada
# (enviar_correo queda fuera: el sistema avisa legítimamente a OTRO socio, el siguiente en espera).
TOOLS_CON_SOCIO = {"consultar_socio", "evaluar_elegibilidad", "registrar_prestamo", "registrar_renovacion",
                   "registrar_devolucion", "agregar_lista_espera", "guardar_memoria"}
ESCRITURAS = {"registrar_prestamo", "registrar_renovacion", "registrar_devolucion",
              "agregar_lista_espera", "enviar_correo", "guardar_memoria"}


def _auditar_escritura(nombre: str, args, kwargs, resultado) -> None:
    """Deja rastro de cada escritura: quién (seudonimizado), qué y con qué resultado."""
    from . import seguridad
    try:
        ok = bool(json.loads(resultado).get("ok"))
    except (TypeError, ValueError, AttributeError):
        ok = None
    socio = str(kwargs.get("numero_socio") or (args[0] if args else ""))
    seguridad.auditar("escritura", herramienta=nombre, socio=socio[:2] + "**" if socio else "",
                      libro=str(kwargs.get("libro", ""))[:60], ok=ok,
                      longitud_cuerpo=len(str(kwargs.get("cuerpo", ""))) or None)


def registrar_tokens(entrada: int, salida: int) -> None:
    sol = solicitud_actual()
    if sol is not None:
        sol.tokens_entrada += int(entrada or 0)
        sol.tokens_salida += int(salida or 0)
        sol.llamadas_llm += 1


def registrar_error(tipo: str, detalle: str = "") -> None:
    sol = solicitud_actual()
    if sol is not None:
        sol.errores.append(tipo)
    LOGGER.error("error tipo=%s %s", tipo, detalle)


def clasificar_excepcion(exc: BaseException) -> str:
    """Tipo de error normalizado para contar frecuencias (timeout, 429, auth...)."""
    nombre, texto = type(exc).__name__.lower(), str(exc)
    if "insufficient_quota" in texto or "exceeded your current quota" in texto:
        return "cuota_agotada"  # 429 de OpenAI por saldo: esperar NO lo resuelve
    if "ratelimit" in nombre or "429" in texto:
        return "rate_limit_429"
    if "timeout" in nombre:
        return "timeout"
    if "connection" in nombre:
        return "conexion"
    if "authentication" in nombre or "401" in texto:
        return "autenticacion"
    if "recursion" in nombre:
        return "limite_recursion"
    return type(exc).__name__


def activar_medicion_memoria() -> None:
    """Activa tracemalloc para reportar el pico de memoria por solicitud (algo de sobrecarga)."""
    if not tracemalloc.is_tracing():
        tracemalloc.start()


# ---------------------------------------------------------------------------
# Estadística simple para dashboard y scripts
# ---------------------------------------------------------------------------
def percentil(valores: list[float], p: float) -> float:
    """Percentil por interpolación lineal (p entre 0 y 100)."""
    if not valores:
        return 0.0
    v = sorted(valores)
    k = (len(v) - 1) * p / 100
    i = int(k)
    j = min(i + 1, len(v) - 1)
    return v[i] + (v[j] - v[i]) * (k - i)


# ---------------------------------------------------------------------------
# Retención: depuración automática de registros antiguos (minimización de datos)
# ---------------------------------------------------------------------------
def cerrar_logging() -> None:
    global _configurado
    for h in list(LOGGER.handlers):
        LOGGER.removeHandler(h)
        h.close()
    _configurado = None


def purgar_registros(dias: int | None = None) -> dict:
    """Elimina registros con más de ``dias`` días (por defecto RAYEN_RETENCION_DIAS=30).

    Aplica a solicitudes, auditoría, evaluaciones y spans (por solicitud) y a rayen.log.
    Devuelve cuántas filas se eliminaron por archivo.
    """
    from datetime import timedelta

    from . import seguridad

    dias = seguridad.politica_retencion_dias() if dias is None else dias
    limite = datetime.now() - timedelta(days=dias)
    eliminadas: dict[str, int] = {}

    def _fecha(texto: str):
        try:
            return datetime.fromisoformat(texto)
        except (TypeError, ValueError):
            return None

    def _depurar(ruta: Path, campo: str) -> set[str]:
        filas = leer_jsonl(ruta)
        if not filas:
            return set()
        vigentes = [f for f in filas if (_fecha(f.get(campo)) or datetime.now()) >= limite]
        eliminadas[ruta.name] = len(filas) - len(vigentes)
        if eliminadas[ruta.name]:
            ruta.write_text("".join(json.dumps(f, ensure_ascii=False) + "\n" for f in vigentes), encoding="utf-8")
        return {f.get("id") for f in vigentes}

    ids = _depurar(ruta_solicitudes(), "ts")
    _depurar(seguridad.ruta_auditoria(), "ts")
    _depurar(carpeta() / "evaluacion.jsonl", "fecha")
    spans = leer_jsonl(ruta_spans())
    if spans:
        vigentes = [s for s in spans if s.get("solicitud") in ids]
        eliminadas[ruta_spans().name] = len(spans) - len(vigentes)
        if eliminadas[ruta_spans().name]:
            ruta_spans().write_text("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in vigentes), encoding="utf-8")
    if ruta_log().exists():
        cerrar_logging()
        lineas = ruta_log().read_text(encoding="utf-8").splitlines()
        vigentes, vigente = [], True
        for linea in lineas:
            f = _fecha(linea[:19].replace(" ", "T")) if len(linea) > 19 and linea[4] == "-" else None
            if f is not None:
                vigente = f >= limite
            if vigente:
                vigentes.append(linea)
        eliminadas[ruta_log().name] = len(lineas) - len(vigentes)
        if eliminadas[ruta_log().name]:
            ruta_log().write_text("\n".join(vigentes) + ("\n" if vigentes else ""), encoding="utf-8")
        configurar_logging()
    LOGGER.info("purga de registros dias=%d eliminadas=%s", dias, eliminadas)
    return eliminadas

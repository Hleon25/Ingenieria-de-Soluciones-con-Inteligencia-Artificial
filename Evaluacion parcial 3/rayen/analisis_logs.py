"""Análisis de logs, spans y auditoría: patrones, anomalías y mejoras (IL3.2, IE3/IE6).

Cada hallazgo se vincula a una mejora concreta y a la métrica que la justifica.
"""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict

from . import observabilidad as obs
from . import seguridad

_RE_INICIO = re.compile(r"\[INFO\] req=(REQ-\w+) .*INICIO solicitud")
_RE_FIN = re.compile(r"req=(REQ-\w+) .*FIN solicitud")
_RE_NIVEL = re.compile(r"\[(INFO|WARNING|ERROR)\]")


def analizar() -> dict:
    sols = obs.leer_jsonl(obs.ruta_solicitudes())
    spans = obs.leer_jsonl(obs.ruta_spans())
    auditoria = obs.leer_jsonl(seguridad.ruta_auditoria())
    log = obs.ruta_log().read_text(encoding="utf-8").splitlines() if obs.ruta_log().exists() else []

    niveles = Counter(m.group(1) for l in log if (m := _RE_NIVEL.search(l)))
    iniciadas = {m.group(1) for l in log if (m := _RE_INICIO.search(l))}
    finalizadas = {m.group(1) for l in log if (m := _RE_FIN.search(l))}
    sin_fin = sorted(iniciadas - finalizadas)

    por_span = defaultdict(list)
    for s in spans:
        por_span[s["nombre"]].append(s["duracion_s"])
    tabla_spans = sorted(
        ({"span": k, "n": len(v), "media_s": round(statistics.mean(v), 3),
          "p95_s": round(obs.percentil(v, 95), 3), "max_s": round(max(v), 3)} for k, v in por_span.items()),
        key=lambda r: r["media_s"], reverse=True)

    lat = [s["latencia_s"] for s in sols]
    mediana = statistics.median(lat) if lat else 0
    mad = statistics.median(abs(x - mediana) for x in lat) if lat else 0
    umbral = mediana + 3 * (mad or 0.001) * 1.4826
    atipicas = [s for s in sols if s["latencia_s"] > umbral and len(lat) >= 5]

    errores = Counter(e for s in sols for e in s.get("errores", []))
    guardrails = Counter(s["guardrail"] for s in sols if s.get("guardrail"))
    por_cat = defaultdict(lambda: {"n": 0, "error": 0, "guardrail": 0})
    for s in sols:
        c = por_cat[s["categoria"]]
        c["n"] += 1
        c["error"] += s["estado"] == "error"
        c["guardrail"] += s["estado"] == "rechazada_guardrail"

    return {"solicitudes": len(sols), "niveles": dict(niveles), "sin_fin": sin_fin,
            "spans": tabla_spans, "atipicas": atipicas, "umbral_atipica_s": round(umbral, 3),
            "errores": dict(errores), "guardrails": dict(guardrails), "por_categoria": dict(por_cat),
            "escrituras_auditadas": sum(1 for a in auditoria if a["evento"] == "escritura"),
            "correos_bloqueados": sum(1 for a in auditoria if a["evento"] == "correo_bloqueado")}


def hallazgos(r: dict) -> list[dict]:
    """Convierte el análisis en filas {hallazgo, evidencia, mejora, metrica}."""
    filas = []
    if r["spans"]:
        top = next((s for s in r["spans"] if s["span"].startswith(("llm:", "subagente:", "herramienta:"))), r["spans"][0])
        filas.append({"hallazgo": f"Cuello de botella: `{top['span']}`",
                      "evidencia": f"media {top['media_s']} s, p95 {top['p95_s']} s en {top['n']} spans",
                      "mejora": "Acotar contexto/tokens de ese paso, cachear resultados repetidos o paralelizar si es independiente.",
                      "metrica": "Latencia p95 por span"})
    for tipo, n in sorted(r["errores"].items(), key=lambda x: -x[1]):
        mejora = {"rate_limit_429": "Backoff exponencial y límite de concurrencia (cola con escalonamiento).",
                  "timeout": "Aumentar timeout solo si el p95 lo justifica; reducir prompt; reintento acotado y sin repetir escrituras.",
                  "conexion": "Verificar red/proveedor y degradar con mensaje claro al socio."}.get(
            tipo, "Registrar contexto del fallo y añadir caso de prueba de regresión.")
        filas.append({"hallazgo": f"Error repetido `{tipo}`", "evidencia": f"{n} ocurrencia(s)",
                      "mejora": mejora, "metrica": "Frecuencia de errores por minuto"})
    for cat, n in sorted(r["guardrails"].items(), key=lambda x: -x[1]):
        filas.append({"hallazgo": f"Solicitudes rechazadas por guardrail `{cat}`", "evidencia": f"{n} rechazo(s)",
                      "mejora": "Revisar la regla (falsos positivos), registrar el motivo exacto y mostrar alternativa al socio.",
                      "metrica": "Tasa de rechazos por tipo"})
    if r["sin_fin"]:
        filas.append({"hallazgo": "Solicitudes sin línea FIN", "evidencia": ", ".join(r["sin_fin"][:5]),
                      "mejora": "Cerrar la solicitud en `finally` y alertar por abandono/cancelación.",
                      "metrica": "Solicitudes completadas vs. iniciadas"})
    if r["atipicas"]:
        ids = ", ".join(a["id"] for a in r["atipicas"][:5])
        filas.append({"hallazgo": "Latencias atípicas (outliers)", "evidencia": f"{len(r['atipicas'])} sobre {r['umbral_atipica_s']} s ({ids})",
                      "mejora": "Revisar la traza de esas solicitudes: reintentos, prompt largo o herramienta lenta.",
                      "metrica": "Latencia p95 / p99"})
    tasas = {c: v["error"] / v["n"] for c, v in r["por_categoria"].items() if v["n"]}
    if len(tasas) > 1 and max(tasas.values()) - min(tasas.values()) > 0.2:
        peor = max(tasas, key=tasas.get)
        filas.append({"hallazgo": f"Posible sesgo de desempeño: más errores en `{peor}`",
                      "evidencia": f"tasa de error {tasas[peor]:.0%} vs {min(tasas.values()):.0%} mínima",
                      "mejora": "Añadir ejemplos/reglas para esa categoría y re-evaluar.",
                      "metrica": "Tasa de error por tipo de consulta"})
    return filas


def a_markdown(r: dict) -> str:
    out = ["# Análisis de logs y trazas\n",
           f"- Solicitudes analizadas: **{r['solicitudes']}**",
           f"- Registros por nivel: {r['niveles']}",
           f"- Escrituras auditadas: {r['escrituras_auditadas']} · correos bloqueados por dominio: {r['correos_bloqueados']}\n",
           "## Spans más lentos\n", "| span | n | media (s) | p95 (s) | máx (s) |", "|---|---|---|---|---|"]
    out += [f"| {s['span']} | {s['n']} | {s['media_s']} | {s['p95_s']} | {s['max_s']} |" for s in r["spans"][:12]]
    out += ["\n## Hallazgos → mejora → métrica\n", "| Hallazgo | Evidencia | Mejora propuesta | Métrica que la justifica |", "|---|---|---|---|"]
    out += [f"| {h['hallazgo']} | {h['evidencia']} | {h['mejora']} | {h['metrica']} |" for h in hallazgos(r)]
    return "\n".join(out) + "\n"

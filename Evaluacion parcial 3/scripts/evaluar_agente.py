"""Evalúa el agente con datos variados y guarda las métricas (IE1 e IE2).

Mide: precisión por categoría, consistencia ante reformulaciones, frecuencia de
errores por tipo, latencia (p50/p95), tokens, CPU y memoria. Los resultados
alimentan el dashboard (``streamlit run dashboard.py``).

Uso:
    python scripts/evaluar_agente.py                    # todos los casos + consistencia
    python scripts/evaluar_agente.py --sin-consistencia # solo precisión
    python scripts/evaluar_agente.py --solo F1,D2       # casos puntuales
    python scripts/evaluar_agente.py --repeticiones 3   # consistencia: ejecuciones por caso
Requiere .env con las claves del proveedor. Hay pausa entre casos (PAUSA_SEGUNDOS).
"""
import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from rayen import agente as ag  # noqa: E402
from rayen import config, correo, db, evaluacion, memoria  # noqa: E402
from rayen import observabilidad as obs  # noqa: E402


def correr(agente, caso, mensaje, hilo, etiqueta):
    """Ejecuta un mensaje con BD limpia y devuelve (eventos, registro de la solicitud)."""
    db.inicializar(reiniciar=True)
    correo.vaciar_bandeja()
    eventos = list(ag.ejecutar_turno(agente, hilo, mensaje, categoria=caso.categoria))
    return eventos, obs.leer_jsonl(obs.ruta_solicitudes())[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--solo", default="")
    ap.add_argument("--repeticiones", type=int, default=3)
    ap.add_argument("--sin-consistencia", action="store_true")
    ap.add_argument("--ampliado", action="store_true", help="incluye los casos nuevos (N*) además de los 20 de la línea base")
    ap.add_argument("--juez", action="store_true", help="agrega puntaje 1-5 de un juez LLM (costo extra)")
    ap.add_argument("--etiqueta", default="", help="nombre de la corrida (p. ej. antes / despues)")
    args = ap.parse_args()
    pausa = float(os.getenv("PAUSA_SEGUNDOS", 3))
    obs.activar_medicion_memoria()
    obs.configurar_logging()
    db.inicializar(reiniciar=True)
    memoria.borrar_todo()
    agente = ag.crear_agente()
    casos = [c for c in evaluacion.casos(args.ampliado) if not args.solo or c.id in args.solo.split(",")]
    juez = config.get_llm() if args.juez else None

    filas, consistencia = [], {}
    for caso in casos:
        print(f"\n[{caso.id}] ({caso.categoria}) {caso.mensaje}")
        try:
            eventos, reg = correr(agente, caso, caso.mensaje, f"eval-{caso.id}", caso.id)
            veredicto = evaluacion.puntuar(caso, eventos)
        except Exception as exc:  # un caso roto no detiene la evaluación
            veredicto, reg = {"ok": False, "fallas": [f"excepción {type(exc).__name__}"]}, {"errores": [type(exc).__name__]}
            eventos = []
        puntaje = evaluacion.juzgar(juez, caso, evaluacion.respuesta_final(eventos)) if juez and eventos else None
        print("  ->", "OK" if veredicto["ok"] else "FALLA: " + "; ".join(veredicto["fallas"]))
        filas.append({"caso": caso.id, "categoria": caso.categoria, "mensaje": caso.mensaje,
                      "ok": veredicto["ok"], "fallas": veredicto["fallas"],
                      "respuesta": evaluacion.respuesta_final(eventos)[:500], "juez": puntaje,
                      "atajo": reg.get("atajo"), "llamadas_llm": reg.get("llamadas_llm"), "solicitud": reg.get("id"),
                      "latencia_s": reg.get("latencia_s"), "tokens_entrada": reg.get("tokens_entrada"),
                      "tokens_salida": reg.get("tokens_salida"), "errores": reg.get("errores", []),
                      "cpu_s": reg.get("cpu_s"), "memoria_pico_kb": reg.get("memoria_pico_kb")})
        time.sleep(pausa)

    if not args.sin_consistencia:
        for caso in [c for c in casos if c.variantes]:
            firmas = []
            mensajes = [caso.mensaje, *caso.variantes][:max(2, args.repeticiones)]
            for i, msg in enumerate(mensajes):
                try:
                    eventos, _ = correr(agente, caso, msg, f"cons-{caso.id}-{i}", caso.id)
                    firmas.append(evaluacion.firma_decision(eventos))
                except Exception:
                    firmas.append("error")
                time.sleep(pausa)
            validas = [f for f in firmas if f != "error"]
            if len(validas) < 2:  # sin al menos 2 ejecuciones válidas la consistencia no es medible
                print(f"[consistencia {caso.id}] no medible ({len(validas)} ejecuciones válidas)")
                continue
            consistencia[caso.id] = {"categoria": caso.categoria, "firmas": firmas,
                                     "consistencia": round(evaluacion.consistencia(validas), 3)}
            print(f"[consistencia {caso.id}] {consistencia[caso.id]['consistencia']:.2f} {firmas}")

    resumen = resumir(filas, consistencia)
    salida = {"etiqueta": args.etiqueta, "ampliado": args.ampliado, "fecha": datetime.now().isoformat(timespec="seconds"), "modelo": config.modelo_llm(),
              "proveedor": config.proveedor_llm(), "resumen": resumen, "casos": filas, "consistencia": consistencia}
    destino = obs.carpeta() / "evaluacion.jsonl"
    with destino.open("a", encoding="utf-8") as f:
        f.write(json.dumps(salida, ensure_ascii=False) + "\n")
    copia = RAIZ / "docs" / "evidencias" / f"evaluacion_{datetime.now():%Y%m%d_%H%M}.json"
    copia.parent.mkdir(parents=True, exist_ok=True)
    copia.write_text(json.dumps(salida, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== RESUMEN ===")
    print(json.dumps(resumen, ensure_ascii=False, indent=2))
    print(f"\nGuardado en {destino} y {copia.relative_to(RAIZ)}")


def resumir(filas, consistencia):
    lat = [f["latencia_s"] for f in filas if f["latencia_s"] is not None]
    por_cat = {}
    for f in filas:
        c = por_cat.setdefault(f["categoria"], {"n": 0, "ok": 0})
        c["n"] += 1
        c["ok"] += f["ok"]
    errores = {}
    for f in filas:
        for e in f["errores"]:
            errores[e] = errores.get(e, 0) + 1
    tin = [f["tokens_entrada"] or 0 for f in filas]
    tout = [f["tokens_salida"] or 0 for f in filas]
    return {
        "casos": len(filas),
        "precision_global": round(sum(f["ok"] for f in filas) / max(len(filas), 1), 3),
        "precision_por_categoria": {k: round(v["ok"] / v["n"], 3) for k, v in por_cat.items()},
        "consistencia_media": round(statistics.mean(c["consistencia"] for c in consistencia.values()), 3) if consistencia else None,
        "tasa_error": round(sum(1 for f in filas if f["errores"]) / max(len(filas), 1), 3),
        "errores_por_tipo": errores,
        "latencia_p50_s": round(obs.percentil(lat, 50), 3), "latencia_p95_s": round(obs.percentil(lat, 95), 3),
        "juez_medio": round(statistics.mean(f["juez"]["puntaje"] for f in filas if f.get("juez") and f["juez"]["puntaje"]), 2)
                      if any(f.get("juez") and f["juez"]["puntaje"] for f in filas) else None,
        "llamadas_llm_media": round(statistics.mean(f.get("llamadas_llm") or 0 for f in filas), 2) if filas else 0,
        "atajos": sum(1 for f in filas if f.get("atajo")),
        "tokens_entrada_media": round(statistics.mean(tin), 1) if tin else 0,
        "tokens_salida_media": round(statistics.mean(tout), 1) if tout else 0,
    }


if __name__ == "__main__":
    main()

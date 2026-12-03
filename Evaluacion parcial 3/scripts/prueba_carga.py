"""Prueba de escalabilidad (IL3.4): cola en serie vs. varias instancias en paralelo.

Usa solo consultas de LECTURA (independientes entre sí), por lo que es seguro
paralelizarlas. Las escrituras no se paralelizan: delegar_operaciones ya usa un
Lock y dos préstamos del mismo ejemplar son dependientes.

Cada trabajador crea su propio agente (diseño sin estado compartido: el estado
vive en SQLite/FAISS y en el checkpointer por hilo). Registra el tiempo total y
los errores 429 para proponer límites de concurrencia basados en datos.

Uso:  python scripts/prueba_carga.py [--n 8] [--trabajadores 1 2 4]
"""
import argparse
import json
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from rayen import agente as ag  # noqa: E402
from rayen import db  # noqa: E402
from rayen import observabilidad as obs  # noqa: E402

CONSULTAS = ["¿Qué novelas de ciencia ficción tienen?", "¿Tienen libros de misterio?",
             "Recomiéndame algo de historia.", "¿Hay libros sobre inteligencia artificial?",
             "Busco una novela romántica.", "¿Qué libros de terror tienen?",
             "Quiero algo de fantasía.", "¿Tienen biografías?"]


def procesar(i: int, consulta: str):
    agente = ag.crear_agente()  # sin estado compartido entre tareas
    inicio = time.perf_counter()
    eventos = list(ag.ejecutar_turno(agente, f"carga-{i}", consulta, categoria="carga"))
    return time.perf_counter() - inicio, any(e["tipo"] == "error" for e in eventos)


def ejecutar(n: int, trabajadores: int) -> dict:
    cola = deque(enumerate((CONSULTAS * ((n // len(CONSULTAS)) + 1))[:n]))
    inicio = time.perf_counter()
    resultados = []
    with ThreadPoolExecutor(max_workers=trabajadores) as pool:
        futuros = [pool.submit(procesar, i, c) for i, c in cola]
        resultados = [f.result() for f in futuros]
    total = time.perf_counter() - inicio
    return {"trabajadores": trabajadores, "tareas": n, "total_s": round(total, 2),
            "tareas_por_min": round(n / total * 60, 1),
            "latencia_p95_s": round(obs.percentil([r[0] for r in resultados], 95), 2),
            "errores": sum(r[1] for r in resultados)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--trabajadores", type=int, nargs="+", default=[1, 2, 4])
    a = ap.parse_args()
    obs.configurar_logging()
    db.inicializar(reiniciar=True)
    salidas = [ejecutar(a.n, t) for t in a.trabajadores]
    print(json.dumps(salidas, indent=2))
    destino = RAIZ / "docs" / "evidencias" / "prueba_carga.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(salidas, indent=2), encoding="utf-8")

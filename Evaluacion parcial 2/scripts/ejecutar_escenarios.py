"""Ejecuta los escenarios de prueba contra el LLM real y guarda la evidencia.

Cada escenario muestra una decisión distinta del agente ante condiciones
cambiantes (IE5 / IE7). El resultado queda en docs/evidencias/ como Markdown,
con el plan, las herramientas usadas, sus resultados y la respuesta final.

Uso:
    python scripts/ejecutar_escenarios.py            # todos, sobre una base reiniciada
    python scripts/ejecutar_escenarios.py --solo 3   # solo el escenario 3
Requiere el .env con LLM_API_KEY y MISTRAL_API_KEY.

Nota: el plan gratuito de Groq limita los tokens por minuto, por eso hay una
pausa entre escenarios (PAUSA_SEGUNDOS, por defecto 20).
"""
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from rayen import agente as ag  # noqa: E402
from rayen import config, correo, db, memoria  # noqa: E402

# (título, qué se espera demostrar, conversación, [mensajes])
# Misma "conversación" = mismo thread_id = memoria de corto plazo compartida.
ESCENARIOS = [
    ("Recomendación personalizada y guardado en memoria",
     "Busca por significado, guarda la preferencia en la memoria de largo plazo.",
     "ana-1", ["Hola, soy la socia 1001. Me encanta la ciencia ficción espacial, ¿qué me recomiendas?"]),
    ("Libro sin ejemplares: re-planificación",
     "Detecta que no hay stock, cambia el plan: lista de espera + alternativa + correo.",
     "ana-1", ["Gracias. En realidad quiero El Eco del Silencio, ¿me lo puedo llevar?"]),
    ("Memoria de largo plazo en una conversación nueva",
     "En otra sesión (sin historial), recupera los gustos guardados para recomendar.",
     "ana-2", ["Hola, soy 1001 otra vez. ¿Qué me recomiendas para este fin de semana?"]),
    ("Socio con multa",
     "Evalúa elegibilidad, bloquea el préstamo, explica el motivo y avisa por correo.",
     "elena", ["Soy la socia 1005, quiero llevarme Raíces de Cobre."]),
    ("Varias tareas con condiciones distintas",
     "Prioriza: el préstamo se rechaza por límite y la renovación por lista de espera.",
     "diego", ["Soy el socio 1004. Quiero pedir Manual del Miedo y renovar El Último Faro."]),
    ("Devolución con atraso",
     "Calcula días de atraso y multa, la registra e informa al socio.",
     "bruno", ["Soy 1002, vengo a devolver Manual del Miedo."]),
    ("Devolución que libera un libro esperado",
     "Reserva el ejemplar para la primera persona en espera (Ana) y le envía un correo.",
     "carla", ["Soy la socia 1003 y vengo a devolver El Eco del Silencio."]),
    ("Libro inexistente",
     "No inventa títulos: lo dice y sugiere alternativas reales del catálogo.",
     "anonimo", ["¿Tienen Cien años de soledad? Me gusta el realismo mágico."]),
    ("Renovación permitida",
     "Valida reglas de renovación, extiende el plazo y confirma por correo.",
     "ana-3", ["Soy 1001, ¿puedo renovar Algoritmos del Alma?"]),
]


def formatear(ev: dict) -> str:
    if ev["tipo"] == "plan":
        return "**Plan:**\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(ev["pasos"], 1))
    if ev["tipo"] == "memoria":
        notas = "; ".join(r["nota"] for r in ev["recuerdos"]) or "sin recuerdos previos"
        return f"**Memoria recuperada (socio {ev['socio']}):** {notas}"
    if ev["tipo"] == "delegacion":
        return f"**Manager → agente de {ev['agente']}:** {ev['tarea']}"
    if ev["tipo"] == "informe":
        return f"**Informe de {ev['agente']}:** {ev['texto']}"
    if ev["tipo"] == "herramienta":
        quien = f" [{ev['agente']}]" if ev.get("agente") else ""
        return f"- `{ev['nombre']}({json.dumps(ev['args'], ensure_ascii=False)})`{quien}"
    if ev["tipo"] == "resultado":
        return f"  - ↳ `{ev['contenido'][:400]}`"
    if ev["tipo"] == "resumen":
        return "_(se resumió la conversación)_"
    return f"**Respuesta del agente:**\n\n> " + ev["texto"].replace("\n", "\n> ")


def main():
    solo = int(sys.argv[sys.argv.index("--solo") + 1]) if "--solo" in sys.argv else None
    pausa = int(os.getenv("PAUSA_SEGUNDOS", 20))
    db.inicializar(reiniciar=solo is None)
    if solo is None:
        correo.vaciar_bandeja()
        memoria.borrar_todo()
    agente = ag.crear_agente()

    salida = [f"# Evidencia de escenarios — {datetime.now():%d-%m-%Y %H:%M}\n",
              f"Modelo: `{config.modelo_llm()}`\n"]
    for n, (titulo, objetivo, hilo, mensajes) in enumerate(ESCENARIOS, 1):
        if solo and n != solo:
            continue
        print(f"\n=== Escenario {n}: {titulo} ===")
        salida.append(f"\n## Escenario {n}: {titulo}\n\n*Objetivo:* {objetivo}  \n*Conversación:* `{hilo}`\n")
        for msg in mensajes:
            print(f"Socio: {msg}")
            salida.append(f"\n**Socio:** {msg}\n")
            inicio = time.time()
            try:
                for ev in ag.ejecutar_turno(agente, hilo, msg):
                    linea = formatear(ev)
                    print(linea)
                    salida.append(linea + "\n")
            except Exception as exc:
                print(f"ERROR: {exc}")
                salida.append(f"\n**ERROR:** `{type(exc).__name__}: {exc}`\n")
            salida.append(f"\n_Tiempo: {time.time() - inicio:.1f} s_\n")
        if not solo and n < len(ESCENARIOS):
            time.sleep(pausa)

    salida.append("\n## Correos generados (outbox/)\n")
    for m in reversed(correo.listar_bandeja()):
        salida.append(f"- **{m['asunto']}** → {m['para']}")
    destino = RAIZ / "docs" / "evidencias" / f"escenarios_{datetime.now():%Y%m%d_%H%M}.md"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text("\n".join(salida), encoding="utf-8")
    print(f"\nEvidencia guardada en {destino.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()

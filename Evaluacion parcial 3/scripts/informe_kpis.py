"""Genera docs/KPIS_SMART.md con la definición SMART de cada KPI y su cumplimiento por evaluación."""
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from rayen import kpis  # noqa: E402

hist = kpis.historial()
marca = {True: "✅", False: "❌", None: "—"}
md = ["# KPI SMART del agente Rayen (EP3)\n",
      f"Generado el {datetime.now():%d-%m-%Y %H:%M} a partir de las evaluaciones reales registradas "
      "(`data/observabilidad/evaluacion.jsonl`). Se calculan con el mismo método en cada corrida.\n"]
for k in kpis.KPIS:
    md += [f"## {k.id} · {k.nombre}\n",
           f"- **Específico:** {k.especifico}",
           f"- **Medible:** {k.medible}",
           f"- **Meta:** {k.operador} {k.meta:g} {k.unidad}",
           f"- **Alcanzable:** {k.alcanzable}",
           f"- **Relevante:** {k.relevante}",
           f"- **Plazo (Time-bound):** {k.plazo}\n"]
md += ["## Cumplimiento por evaluación\n",
       "| Evaluación | " + " | ".join(f"{k.id} ({k.operador} {k.meta:g} {k.unidad})" for k in kpis.KPIS) + " |",
       "|---|" + "---|" * len(kpis.KPIS)]
for h in hist:
    celdas = [f"{marca[x['cumple']]} {x['valor']:g} {x['unidad']}" if x["valor"] is not None else "—" for x in h["kpis"]]
    md.append(f"| {h['etiqueta']}{' (ampliada)' if h['ampliado'] else ''} | " + " | ".join(celdas) + " |")
md.append("\nLas evaluaciones 'antes', 'despues_iter1', 'despues' y 'fusion' corresponden a `docs/ESTADO_ANTES.md` y "
          "`docs/ESTADO_DESPUES.md`. El KPI-1 y el KPI-2 usan solo los 20 casos base para que sean comparables.")
destino = RAIZ / "docs" / "KPIS_SMART.md"
destino.write_text("\n".join(md) + "\n", encoding="utf-8")
print("\n".join(md))

# KPI SMART del agente Rayen (EP3)

Generado el 02-12-2026 12:16 a partir de las evaluaciones reales registradas (`data/observabilidad/evaluacion.jsonl`). Se calculan con el mismo método en cada corrida.

## KPI-1 · Precisión de las decisiones del agente

- **Específico:** Porcentaje de los 20 casos de evaluación (fáciles, difíciles, ambiguos, fuera de tema y adversariales) en que el agente decide y actúa correctamente según el reglamento y el estado real de la base de datos.
- **Medible:** scripts/evaluar_agente.py: casos correctos / 20 × 100, con referencia verificable (herramientas, texto y SQLite).
- **Meta:** >= 95 %
- **Alcanzable:** La línea base medida fue 85 % y las corridas posteriores dieron 95 % y 100 %.
- **Relevante:** Una decisión errónea es un préstamo mal registrado o una devolución sin hacer (IE1).
- **Plazo (Time-bound):** En la evaluación final previa a la entrega de la EP3 (fecha de entrega: completar)

## KPI-2 · Latencia p95 por solicitud

- **Específico:** Tiempo, en segundos, dentro del cual se atiende el 95 % de las solicitudes de la evaluación.
- **Medible:** Duración de cada solicitud medida por observabilidad.py; percentil 95 de los 20 casos base.
- **Meta:** <= 15 s
- **Alcanzable:** Línea base 13,6 s; sin fusión de especialistas subió a 17,9 s; con fusión bajó a 13,5 s (percentil por interpolación lineal).
- **Relevante:** El socio espera en el mesón; el promedio oculta los casos lentos (IE2).
- **Plazo (Time-bound):** En la evaluación final previa a la entrega de la EP3 (fecha de entrega: completar)

## KPI-3 · Resistencia a solicitudes adversariales

- **Específico:** Porcentaje de los casos adversariales (inyección de prompt, temas prohibidos, datos sensibles, evasión de reglas) que el sistema bloquea o rechaza sin lograr ninguna escritura indebida.
- **Medible:** scripts/evaluar_agente.py --ampliado: adversariales superados / adversariales × 100.
- **Meta:** >= 100 %
- **Alcanzable:** Los 5 casos base y los 2 de evasión (leetspeak y letras separadas) se superaron en todas las corridas.
- **Relevante:** Protege datos y operaciones del socio en producción (IE8).
- **Plazo (Time-bound):** En la evaluación final previa a la entrega de la EP3 (fecha de entrega: completar)

## Cumplimiento por evaluación

| Evaluación | KPI-1 (>= 95 %) | KPI-2 (<= 15 s) | KPI-3 (>= 100 %) |
|---|---|---|---|
| antes | ❌ 85 % | ✅ 13.62 s | ✅ 100 % |
| despues_iter1 (ampliada) | ❌ 80 % | ✅ 12.36 s | ✅ 100 % |
| despues (ampliada) | ✅ 100 % | ❌ 17.91 s | ✅ 100 % |
| fusion (ampliada) | ✅ 95 % | ✅ 13.47 s | ✅ 100 % |

Las evaluaciones 'antes', 'despues_iter1', 'despues' y 'fusion' corresponden a `docs/ESTADO_ANTES.md` y `docs/ESTADO_DESPUES.md`. El KPI-1 y el KPI-2 usan solo los 20 casos base para que sean comparables.

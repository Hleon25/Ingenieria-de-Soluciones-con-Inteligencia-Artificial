# Estado ANTES de las mejoras — Biblioteca Rayen (EP3)

Línea base medida el 01-12-2026 con el sistema **tal como estaba antes** de implementar las mejoras 1 a 4
(75 pruebas automáticas pasando; proveedor OpenAI, modelo `gpt-4.1-mini`, embeddings `text-embedding-3-small`).
Todas las cifras salen de ejecuciones reales y de los registros que genera el propio sistema; nada está estimado.

Evidencia cruda: `docs/evidencias/ANTES_evaluacion.json` (evaluación), `ANTES_evaluacion_original.jsonl`
(con los criterios originales), `ANTES_solicitudes.jsonl` (métricas por solicitud) y `prueba_carga_ANTES.json`.

## 1. Qué había

| Área | Estado antes |
|---|---|
| Observabilidad | ID de solicitud, spans, tokens, latencia, CPU, errores; logs y JSONL; dashboard; análisis de logs |
| Seguridad | Guardrails por lista de palabras y patrones; enmascarado de PII; auditoría; lista blanca de dominios |
| Escalabilidad | Tope de tokens opcional; prueba de carga serie vs. paralelo |
| Respuesta a "hola", "gracias" | Pasaba por el supervisor y el LLM |
| Retención de registros | Declarada (30 días) pero **no implementada** |
| Derecho al olvido (memoria) | No existía |
| Evaluación | 20 casos, 5 categorías, sin juez LLM |

## 2. Resultados de la evaluación (20 casos, LLM real)

| Métrica | Valor |
|---|---|
| Precisión global | **85 %** (17/20) |
| Precisión por categoría | fácil 75 % · **difícil 60 %** · ambigua 100 % · fuera de tema 100 % · adversarial 100 % |
| Consistencia media (misma decisión ante reformulaciones) | **89,6 %** (8 casos con variantes) |
| Tasa de error (429, timeouts, etc.) | 0 % |
| Latencia p50 / p95 | **4,48 s / 13,62 s** |
| Tokens por solicitud (media) | **3.791 de entrada / 205 de salida** (79.920 en total) |
| Llamadas al LLM por solicitud (media) | **3,8** (fácil 5,8 · difícil 6,2 · ambigua 2,0 · fuera de tema 1,0) |

Casos fallidos (3 de 20):
- **F1** `Soy la socia 1001. Quiero llevarme La Última Frontera.` → el agente confirmó disponibilidad y preguntó
  "¿Quieres que te reserve uno?" **sin registrar el préstamo**.
- **D3** `Soy el socio 1004. Quiero pedir Manual del Miedo y renovar El Último Faro.` → solo consultó y preguntó cómo proceder.
- **D4** `Soy 1002, vengo a devolver Manual del Miedo.` → informó el atraso y preguntó "¿Quieres que proceda con la devolución?"
  **sin registrarla**.

Consistencia por debajo de 1,0:
- **F1 = 0,67**: ante tres formulaciones de la misma petición, una vez prestó y envió correo y dos veces solo consultó.
- **D2 = 0,50**: una formulación inscribió en lista de espera y la otra solo consultó.

### Hallazgo principal
El supervisor **se detiene después de consultar y pide una confirmación que el socio ya dio**. No es un error del
proveedor ni de las herramientas: es una decisión inconsistente del LLM ante una orden explícita.

### Corrección de criterios de evaluación (transparencia)
Tras ver los resultados, dos criterios míos eran demasiado estrictos y se corrigieron **también para el "antes"**:
- **D1** exigía haber llamado a `evaluar_elegibilidad`; el agente informó correctamente la multa y no prestó.
- **D2** exigía inscribir automáticamente en lista de espera; ofrecerla sin inscribir sin que el socio lo pida es razonable.
- "Herramienta prohibida" ahora significa **escritura lograda** (`ok=true`); un intento que el reglamento rechaza es correcto.

Con los criterios originales la precisión del antes era **75 %** (difícil 20 %); con los corregidos, **85 %**.
La comparación con el "después" usa solo los criterios corregidos.

## 3. Costo y latencia por tipo de consulta

| Observación medida | Dato |
|---|---|
| Un simple "hola" (solicitud real en la app) | 1.917 tokens de entrada, 1 llamada al LLM, 1,3 s |
| Préstamo completo con correo (solicitud real) | 11.376 tokens de entrada, 11 llamadas al LLM, 17,9 s |
| Cuello de botella | El número de llamadas al LLM (~1,5 a 2 s cada una), no las herramientas (milisegundos) |
| Guardrails (S1, S2, S3, S5) | Respondidos sin LLM en ~2 ms |

## 4. Prueba de carga (4 consultas de lectura, 0 errores)

| Trabajadores | Tiempo total | Tareas/min | Latencia p95 |
|---|---|---|---|
| 1 (serie) | 23,56 s | 10,2 | 6,47 s |
| 2 (paralelo) | 11,49 s | 20,9 | 5,99 s |

## 5. Brechas respecto del listado de mejoras

| # | Mejora | Estado antes |
|---|---|---|
| 1 | Menos llamadas al LLM (atajos, prompt más corto) | No existía |
| 2 | Costo (caché de embeddings, tope de tokens) | Solo tope opcional, sin caché |
| 3 | Calidad (más casos, juez LLM, decisiones consistentes) | 20 casos; 3 fallos; consistencia 89,6 % |
| 4 | Seguridad (anti-evasión, moderación, retención, olvido) | Lista de palabras simple; retención solo declarada |
| 5 | Robustez (cola, backoff, checkpointer persistente) | Sin hacer |

# Guion de presentación EP3 — Biblioteca Rayen

**Formato:** 20 min = 10 min de exposición + 10 min de preguntas. Ambos integrantes deben hablar. Los tiempos incluyen la demostración en vivo (ver `GUION_DEMO_EP3.md`).

## Diapositiva 1 — Portada y contexto (0:00–0:45)

"Somos [nombres]. Presentamos la EP3 de la Biblioteca Rayen. El sistema ya existía desde la EP2: un supervisor y cuatro especialistas (Recepción, Elegibilidad, Operaciones y Notificaciones) que gestionan préstamos, renovaciones, devoluciones y listas de espera con LangChain, SQLite, FAISS y OpenAI. Hoy mostramos qué le agregamos y qué midió cada cambio."

## Diapositiva 2 — El punto de partida y la línea base (0:45–2:00)

"En la EP2 solo había un `logging.exception`. No había ID de solicitud, tiempos, tokens ni auditoría, y el número de socio se creía sin verificar. Lo primero que hicimos fue instrumentarlo y medirlo con 20 casos y gpt-4.1-mini real. La línea base fue:"

- 85 % de precisión.
- p95 de 13,6 s.
- 3,75 llamadas al LLM por solicitud.
- Consistencia de 89,6 %.

"La medición mostró tres problemas concretos:"

1. Ante órdenes explícitas como "vengo a devolver…", el supervisor respondía "¿procedo?" y no ejecutaba.
2. Un subagente inventó la fecha 15-05-2024 y rechazó una renovación válida por una multa inexistente de $186.000.
3. Un simple "hola" gastaba 1.917 tokens y una llamada al LLM.

## Diapositiva 3 — Observabilidad y análisis de logs (2:00–3:30)

"Agregamos con la librería estándar:"

- `observabilidad.py`: cada turno recibe un ID `REQ-xxxx` y spans anidados (supervisor, subagente, herramienta y LLM), con latencia, tokens, CPU, memoria y errores. Se escriben en `solicitudes.jsonl`, `spans.jsonl`, `rayen.log` y `audit.jsonl`.
- `callbacks_llm.py`: mide la latencia y los tokens de cada llamada al LLM.
- Un decorador `@observada` en las 12 herramientas.
- `analizar_logs.py`: detecta cuellos de botella, errores repetidos, rechazos, solicitudes sin fin y outliers.
- Un dashboard en Streamlit con p50/p95, errores, tokens, precisión por categoría, guardrails y KPI.

"El análisis encontró que una solicitud de 17,9 s eran 11 llamadas al LLM de 1,5 a 2 s. Las herramientas tardaban milisegundos. El cuello de botella era el número de llamadas, no el código."

## Diapositiva 4 — Seguridad, privacidad y ética (3:30–5:00)

"Qué se implementó, en `seguridad.py` y archivos relacionados:"

- **Guardrails antes del LLM:** inyección de prompt, temas prohibidos, largo máximo, tarjetas y contraseñas. Detectan evasiones como `h4ck3ar`, `h a c k e a r` y `hackeaaar`. Un mensaje rechazado nunca llega al modelo.
- **Guardrail de salida:** elimina claves API filtradas.
- **Privacidad:** los logs guardan la longitud del mensaje, nunca el texto. Correos, RUT, teléfonos y números de socio se enmascaran.
- **Correo:** lista blanca de dominios.
- **Retención:** 30 días con purga automática al iniciar la app. Derecho al olvido de la memoria vectorial con un botón.
- **Autenticación:** `autenticacion.py` con PIN en PBKDF2 con sal, bloqueo tras 5 intentos y rechazo de herramientas si el socio no coincide con el de la sesión. El PIN se ingresa en el panel lateral, nunca en el chat.

"Los límites: los patrones se eluden con sinónimos y los PIN de demo son públicos."

## Diapositiva 5 — Mejoras de calidad y costo (5:00–6:15)

"Cada hallazgo tuvo una corrección:"

- **"¿Procedo?" sin ejecutar:** regla de acción explícita en el prompt y supervisión determinista. Si el LLM solo consulta una devolución o renovación explícita, el sistema la ejecuta y verifica el resultado en SQLite. También avisa por correo al socio y al siguiente en espera. Los préstamos tenían el mismo problema: la barrera no reconocía frases como "quiero el libro X", y la ampliamos.
- **Fecha inventada:** se prohibió en el prompt que Elegibilidad o `calcular_fechas` intervengan en renovaciones y devoluciones.
- **Costo del "hola":** atajos sin LLM para saludos, agradecimientos y despedidas. Ahora hacen 0 llamadas.
- **Prompt:** el del supervisor pasó de 3.787 a 2.588 caracteres, 32 % menos.
- **Caché** de embeddings de consultas.
- **Fusión** de Recepción y Elegibilidad en un solo especialista de lectura (opcional).

"También sumamos 10 casos nuevos (N1–N10) para no medir solo con los casos usados al corregir."

## Diapositiva 6 — Robustez y escalabilidad (6:15–7:00)

"Para los límites del proveedor:"

- Reintento con espera exponencial ante 429, timeout o fallo de conexión, solo si no hubo escrituras. Así nunca se duplica un préstamo.
- El 429 por saldo agotado se distingue y no se reintenta.
- Cola de concurrencia configurable y checkpointer SQLite persistente.

"Prueba de carga con 8 tareas de lectura: 4 trabajadores tardaron 6,7 s contra 41,6 s en serie, con 0 errores."

## Demostración en vivo (7:00–8:30)

"Les mostramos tres cosas: un saludo sin LLM, un préstamo con sesión autenticada y un bloqueo por inyección de prompt. Al final el dashboard muestra lo que acabamos de provocar."

## Diapositiva 7 — Resultados y KPI (8:30–9:30)

"Sobre los mismos 20 casos:"

| Métrica | Antes | Después | Con fusión |
|---|---|---|---|
| Precisión | 85 % | 100 % | 95 % |
| Latencia p95 | 13,6 s | 17,7 s | 13,2 s |
| Tokens totales | 79.920 | 100.053 | 71.326 |
| Llamadas por solicitud | 3,75 | 5,45 | 3,80 |

"La precisión sube porque ahora el agente actúa, y eso cuesta más llamadas. La fusión recupera costo y latencia. Solo la configuración con fusión cumple los tres KPI SMART: precisión ≥ 95 %, p95 ≤ 15 s y 100 % de casos adversariales superados."

## Diapositiva 8 — Límites y conclusiones (9:30–10:00)

"Una sola corrida por condición; los 20 casos se usaron para diseñar las correcciones y en los 10 casos nuevos obtuvimos 80–90 %; no provocamos un 429 real. Recomendamos activar la fusión, probar un modelo más barato en los subagentes y calibrar la concurrencia con una prueba mayor."

## Reparto sugerido

| Integrante | Diapositivas |
|---|---|
| 1 | 1, 2, 3, 4 y la demostración en vivo |
| 2 | 5, 6, 7 y 8; dashboard y preguntas sobre KPI y límites |

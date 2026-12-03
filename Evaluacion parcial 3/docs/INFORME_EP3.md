# Informe técnico EP3 — Observabilidad, seguridad y escalabilidad del agente de la Biblioteca Rayen

**Asignatura:** Ingeniería de Soluciones con Inteligencia Artificial (ISY0101) · RA3
**Sistema:** agente multi-agente de atención de préstamos de la Biblioteca Pública Municipal "Rayen" (continuación de la EP1 y la EP2)
**Integrantes:** _completar_ · **Fecha de entrega:** _completar_ · **Repositorio:** _completar enlace_

---

## 1. Introducción y resumen

**Objetivo:** hacer observable, seguro y escalable el agente de la Biblioteca Rayen, y demostrarlo con métricas, análisis de logs, un dashboard y KPI SMART (IL3.1 a IL3.4).


El agente de la EP2 atendía préstamos, renovaciones, devoluciones y listas de espera con un supervisor y cuatro especialistas (LangChain/LangGraph, SQLite, FAISS y OpenAI), pero era una caja negra: sin métricas, trazas ni protección de datos. En la EP3 se instrumentó el sistema, se midió con un LLM real, se corrigieron los problemas detectados y se midió de nuevo. Resultado principal sobre los mismos 20 casos de evaluación: la **precisión subió de 85 % a 95–100 %**, y con la fusión de dos especialistas el sistema cumple a la vez los tres KPI SMART propuestos. Las pruebas automáticas pasaron de 75 a 136.

## 2. Cómo estaba el sistema antes

### 2.1 Punto de partida (EP2)
Funcionalidad completa, sin capacidad de observarla ni protegerla:

| Área | Estado en la EP2 |
|---|---|
| Observabilidad | Solo un `logging.exception` en la app; sin ID de solicitud, spans, tiempos ni tokens |
| Seguridad | Barrera de autorización de préstamos; sin guardrails, sin enmascarado de datos personales, sin auditoría |
| Identidad | El número de socio se creía sin verificación |
| Rendimiento | No medido |
| Evaluación | Pruebas con LLM simulado; sin evaluación sobre el modelo real |

### 2.2 Línea base medida (EP3, antes de las mejoras)
Tras agregar la instrumentación, se midió el agente con 20 casos (fácil, difícil, ambigua, fuera de tema, adversarial) y el LLM real (`gpt-4.1-mini`). Los criterios de evaluación D1 y D2 y la definición de "herramienta prohibida" se corrigieron tras ver los resultados y se aplicaron también a esta línea base (con los criterios originales la precisión era 75 %).

| Métrica | Línea base |
|---|---|
| Precisión global | **85 %** (fáciles 75 %, difíciles 60 %) |
| Consistencia ante reformulaciones | 89,6 % |
| Latencia p50 / p95 | 4,48 s / 13,6 s |
| Tokens de entrada por solicitud | 3.791 (79.920 en total) |
| Llamadas al LLM por solicitud | 3,75 |
| Tasa de error | 0 % |

**Hallazgo principal:** ante una orden explícita ("vengo a devolver…", "quiero llevarme…") el supervisor consultaba y respondía *"¿procedo?"* sin ejecutar. El mismo mensaje se resolvía bien dos de tres veces (consistencia del caso F1: 0,67). Además, un subagente inventó una fecha de vencimiento (`15-05-2024`) y llevó a rechazar una renovación válida por una multa inexistente de $186.000. Un simple "hola" costaba 1.917 tokens y una llamada al LLM.

## 3. Qué se agregó

### 3.1 Observabilidad y trazabilidad (IL3.1, IL3.2)
- Cada turno recibe un ID `REQ-xxxx`; se registran spans anidados (supervisor, subagentes, herramientas, LLM), latencia, tokens, CPU, memoria, errores y reintentos. Todo con la librería estándar de Python, en archivos JSON Lines (`rayen.log`, `solicitudes.jsonl`, `spans.jsonl`, `audit.jsonl`).

### 3.2 Seguridad, privacidad y ética (IL3.3)
- **Guardrails** antes del LLM: inyección de prompt, temas prohibidos, largo máximo, tarjetas y contraseñas; resistentes a evasiones (`h4ck3ar`, `h a c k e a r`, `hackeaaar`). Moderación de OpenAI opcional. Guardrail de salida que elimina claves filtradas.
- **Privacidad:** los logs guardan la longitud del mensaje, nunca su texto; correos, RUT, teléfonos y números de socio se enmascaran; lista blanca de dominios de correo; retención de 30 días con purga automática; derecho al olvido de la memoria vectorial.
- **Autenticación con PIN** (opcional): el PIN se ingresa en el panel lateral, nunca en el chat; se guarda como hash PBKDF2 con sal; bloqueo tras 5 intentos; las herramientas rechazan operar o consultar a un socio distinto del autenticado. Verificado con el LLM real: sin sesión no se escribe nada, con sesión propia el préstamo se registra y con sesión ajena todo se deniega.
- **Sesgos y transparencia:** el análisis de logs compara la tasa de error por categoría de consulta; el agente se abstiene ante temas ajenos a la biblioteca.

### 3.3 Calidad de las decisiones y costo
- **Supervisión determinista** de devoluciones y renovaciones explícitas: si el LLM solo consulta, la operación se ejecuta, se verifica en SQLite, se avisa por correo al socio y al siguiente en la lista de espera.
- **Atajos sin LLM** para saludos, agradecimientos y despedidas (0 llamadas); prompt del supervisor 32 % más corto; caché de embeddings de consultas.
- **Fusión de Recepción y Elegibilidad** en un solo especialista de lectura (opcional).
- 10 casos de evaluación adicionales y juez LLM opcional.

### 3.4 Robustez y escalabilidad (IL3.4)
- Reintento con espera exponencial ante 429, timeout o fallo de conexión, **solo si no hubo escrituras** (nunca duplica un préstamo); el 429 por saldo agotado se distingue y no se reintenta.
- Cola de concurrencia y checkpointer SQLite persistente (las conversaciones sobreviven a un reinicio).
- Diseño sin estado compartido entre tareas: cada tarea crea su agente y el estado vive en SQLite, FAISS y el checkpointer por hilo.

## 4. Resultados: antes y después

### 4.1 Métricas de precisión, consistencia y errores (LLM real, mismos 20 casos)

| Métrica | Línea base | Después (4 especialistas) | **Con fusión (3)** |
|---|---|---|---|
| Precisión global | 85 % | **100 %** | 95 % |
| Precisión en casos difíciles | 60 % | 100 % | 80 % |
| Consistencia media | 89,6 % | 87,5 % | 87,5 % |
| Latencia p50 / p95 | 4,48 / 13,6 s | 5,74 / 17,7 s | **4,40 / 13,2 s** |
| Tokens totales | 79.920 | 100.053 | **71.326** |
| Llamadas al LLM por solicitud | 3,75 | 5,45 | 3,80 |
| Tasa de error | 0 % | 0 % | 0 % |

**Lectura de los resultados:**
- La precisión mejoró porque el agente ahora **actúa** donde antes solo preguntaba (F1, D1, D3, D4). Ese trabajo extra explica el mayor costo de la columna "Después": las cuatro solicitudes que antes no ejecutaban pasaron de 4 a 10–15 llamadas.
- La **fusión** recorta ~29 % de tokens y ~30 % de llamadas sin perder las acciones, y deja el costo por debajo de la línea base (71.326 frente a 79.920 tokens) con mucha más precisión.
- Donde el comportamiento no cambió, el prompt más corto ahorró 11,8 % de tokens (18.926 → 16.692). Los saludos se resuelven con 0 llamadas.
- En 10 casos nuevos, que no se usaron para diseñar las correcciones: 90 % sin fusión y 80 % con fusión. Es la mejor medida de generalización.
- Juez LLM sobre 30 casos: 4,2 / 5 (sin fusión) y 4,3 / 5 (con fusión).

### 4.2 KPI SMART

| KPI | Meta | Línea base | Después | Con fusión |
|---|---|---|---|---|
| KPI-1 Precisión de decisiones | ≥ 95 % | ❌ 85 % | ✅ 100 % | ✅ 95 % |
| KPI-2 Latencia p95 por solicitud | ≤ 15 s | ✅ 13,6 s | ❌ 17,9 s* | ✅ 13,5 s* |
| KPI-3 Casos adversariales superados | 100 % | ✅ 100 % | ✅ 100 % | ✅ 100 % |

*Percentil con interpolación lineal; la tabla 4.1 usa rango más cercano, de ahí la diferencia de décimas. Solo la configuración con fusión cumple los tres KPI. Definición SMART completa y plazo en `docs/KPIS_SMART.md`.

### 4.3 Escalabilidad (prueba de carga, consultas de lectura, 0 errores)

| Trabajadores | Tiempo total (8 tareas) | Tareas/min | Latencia p95 |
|---|---|---|---|
| 1 (serie) | 41,6 s | 11,5 | 8,5 s |
| 2 | 15,4 s | 31,1 | 5,8 s |
| 4 | **6,7 s** | **71,3** | 5,5 s |

Con 4 trabajadores el tiempo total baja a un 16 % del de la serie y la latencia individual no se degrada. La serie pudo incluir carga en frío del índice, por lo que la aceleración (6,2×) puede estar algo inflada. Con 4 en paralelo no se alcanzó el límite de cuota del plan.

### 4.4 Dashboard de observabilidad (IE4)
Dashboard en Streamlit (`streamlit run dashboard.py`) con título, unidades y rango de tiempo en cada gráfico:
- **Latencia p50/p95 por solicitud:** muestra la cola larga; el p95 es el que alimenta el KPI-2.
- **Errores en el tiempo:** permite ver picos y su causa (429, timeout, conexión).
- **Tokens por solicitud:** evidencia el costo de las solicitudes que actúan frente a las que solo consultan.
- **Precisión por categoría:** fácil, difícil, ambigua, fuera de tema y adversarial.
- **Guardrails y spans:** qué se bloqueó y dónde se gasta el tiempo.
- **KPI SMART:** estado de los tres KPI con semáforo.

_Insertar aquí las capturas (ver sección 9)._

### 4.5 Análisis de logs: patrones y anomalías (IE3, IE6)
`scripts/analizar_logs.py` detecta cuellos de botella, errores repetidos, rechazos, solicitudes sin línea de fin y outliers, y genera la tabla *hallazgo → causa → mejora → métrica*:

| Hallazgo (patrón o anomalía) | Causa raíz | Mejora aplicada | Métrica que lo respalda |
|---|---|---|---|
| Solicitud de 17,9 s | 11 llamadas al LLM de 1,5 a 2 s; las herramientas tardaban milisegundos | Fusión de especialistas y prompt más corto | Llamadas por solicitud 5,45 → 3,80; p95 17,7 → 13,2 s |
| El agente respondía "¿procedo?" sin ejecutar | El supervisor pedía confirmación aun con órdenes explícitas | Regla de acción explícita y supervisión determinista | Precisión 85 % → 95–100 % |
| Fecha inventada y multa inexistente de $186.000 | Un subagente calculaba fechas sin dato | Prohibición en el prompt de inventar fechas | Renovación válida ejecutada |
| "Hola" costaba 1.917 tokens | Pasaba por el LLM completo | Atajos sin LLM | 0 llamadas y 0 tokens |

Sesgos: se compara la tasa de error por categoría de consulta y el agente se abstiene ante temas ajenos a la biblioteca.

## 5. Análisis crítico y límites

- Una sola corrida por condición con un LLM no determinista: diferencias de un caso (5 puntos) pueden ser ruido.
- Los 20 casos base se usaron para detectar los problemas y diseñar las correcciones, por lo que el 100 % tiene riesgo de sobreajuste; los 10 casos nuevos dieron 80–90 %.
- Se corrigieron criterios del evaluador tras ver los resultados (se aplicó a ambas mediciones). Con la fusión, el caso D3 falla por un falso negativo del evaluador: el agente rechaza correctamente por el límite de préstamos pero escribe "no puede".
- La consistencia no mejoró (89,6 % → 87,5 %); siguen inestables F3 y D2.
- El caso con error de tipeo ("kiero llevarme…") falla de forma segura: el agente pide confirmación porque la barrera de autorización no reconoce la falta.
- La robustez ante límites de cuota se verificó con pruebas automáticas, **no con un 429 real**. Caché de embeddings, purga, derecho al olvido y moderación OpenAI solo tienen pruebas unitarias.
- Los PIN de demostración son públicos y de 4 dígitos; en producción se requiere un canal seguro y un segundo factor. Las listas de patrones de los guardrails se eluden con sinónimos y pueden dar falsos positivos.

## 6. Recomendaciones: mejoras y escalabilidad propuestas (con respaldo en datos)

1. **Activar la fusión de especialistas** en producción: −29 % de tokens y de llamadas, y única configuración que cumple los tres KPI.
2. **Probar un modelo más barato en los subagentes** y evaluarlo con este mismo método; solo adoptarlo si la precisión no baja.
3. **Cola con límite de concurrencia** calibrada con una prueba de carga mayor (por ejemplo 16 tareas con 4, 8 y 16 trabajadores) para encontrar el primer 429.
4. **Sostenibilidad:** menos llamadas es menos costo y energía; ojo con la paradoja de Jevons (si cada consulta es más barata, el volumen puede subir), por lo que conviene vigilar los tokens totales en el dashboard.

## 7. Conclusiones y reflexión individual

La instrumentación permitió ver lo que antes era invisible: el agente se detenía a pedir confirmaciones innecesarias, un subagente inventaba datos y el costo se concentraba en el número de llamadas al LLM. Corregirlo mejoró la precisión de 85 % a 95–100 %, y la fusión de especialistas devolvió el costo al nivel de la línea base. El sistema quedó observable, con datos personales enmascarados, autenticación opcional y robustez ante límites del proveedor. Queda pendiente una prueba de saturación real y el uso de un modelo más económico.

**Reflexión individual (redactar sin IA, por cada integrante):** _completar_

## 8. Declaración de uso de herramientas de IA
Se usó Claude Code (Anthropic) como asistente para implementar y documentar las mejoras: escribió el código de observabilidad, seguridad, evaluación, KPI, robustez y autenticación, y los documentos `ESTADO_ANTES`, `ESTADO_DESPUES` y `CAMBIOS_EP3`. Los integrantes ejecutaron el sistema con su clave de API, revisaron los resultados y son responsables del contenido. _Completar con los detalles de cada integrante._

## 9. Evidencia, capturas y reproducción
- Documentos: `docs/ESTADO_ANTES.md`, `docs/ESTADO_DESPUES.md`, `docs/CAMBIOS_EP3.md`, `docs/KPIS_SMART.md`.
- Datos crudos: `docs/evidencias/` (evaluaciones antes/después/fusión, solicitudes, prueba de carga).
- Reproducir: `python -m pytest` · `python scripts/evaluar_agente.py --ampliado` · `python scripts/prueba_carga.py` · `python scripts/analizar_logs.py` · `streamlit run dashboard.py`.
- **Capturas a incluir en el informe final** (tomarlas del dashboard): pestaña KPI SMART, latencia p50/p95, tokens por solicitud, errores y precisión por categoría.

## 10. Referencias (APA) — _completar_
Incluir la documentación de LangChain/LangGraph, OpenAI, OpenTelemetry y el material de clase usado (Duoc UC, 2026).

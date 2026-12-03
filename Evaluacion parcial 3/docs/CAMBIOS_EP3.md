# Registro de cambios — EP3 (Biblioteca Rayen)

Cambios respecto de la EP2, en orden cronológico (01-12-2026 y 02-12-2026). Los resultados medidos están en
[`ESTADO_ANTES.md`](ESTADO_ANTES.md) y [`ESTADO_DESPUES.md`](ESTADO_DESPUES.md). Pruebas automáticas: **75 → 136**.

## Fase 1 — Observabilidad, seguridad y escalabilidad (base de la EP3)

### Agregado
| Archivo | Qué hace |
|---|---|
| `rayen/observabilidad.py` | ID de solicitud (`REQ-xxxx`), spans anidados, logs con fecha/nivel/ID, métricas por solicitud (latencia, tokens, CPU, memoria, errores, herramientas) en JSONL; percentiles |
| `rayen/callbacks_llm.py` | Mide latencia y tokens de cada llamada al LLM (supervisor y subagentes) |
| `rayen/seguridad.py` | Guardrails de entrada y salida, enmascarado de PII, auditoría `audit.jsonl`, lista blanca de dominios de correo |
| `rayen/evaluacion.py` + `scripts/evaluar_agente.py` | Dataset con referencia verificable, precisión por categoría, consistencia ante reformulaciones |
| `rayen/analisis_logs.py` + `scripts/analizar_logs.py` | Detecta cuellos de botella, errores repetidos, rechazos, outliers y posibles sesgos; tabla hallazgo → mejora → métrica |
| `dashboard.py` | Dashboard Streamlit: latencia p50/p95, errores en el tiempo, tokens, precisión, guardrails, spans |
| `scripts/prueba_carga.py` | Cola en serie vs. paralelo (solo lecturas) |
| `tests/test_seguridad.py`, `test_observabilidad.py`, `test_evaluacion.py`, `test_analisis_logs.py` | 24 pruebas nuevas |

### Modificado
- `agente.py`: `ejecutar_turno` ahora es el punto de entrada observado (guardrails → agente → guardrail de salida); la lógica anterior pasó a `_turno_interno`.
- `herramientas.py`: las 12 herramientas llevan `@observada` (span, contador y auditoría de escrituras).
- `correo.py`: bloquea envíos a dominios fuera de la lista blanca.
- `modelos.py`: callback de observabilidad y tope opcional de tokens por rol (`RAYEN_MAX_TOKENS_*`).
- `app.py`: muestra guardrails y reintentos en "Cocina abierta".
- README de la EP2 movido a `docs/README_EP2_arquitectura.md`; nuevo README de la EP3.

## Fase 2 — Mejoras 1 a 4 (medidas contra la línea base)

### 1. Menos llamadas al LLM
- `rayen/atajos.py`: saludos, agradecimientos y despedidas se responden **sin LLM** (solo si el mensaje completo es trivial).
- Prompt del supervisor 32 % más corto (3.787 → 2.588 caracteres) y regla de **acción explícita**: si el socio pide claramente una operación, se ejecuta sin volver a preguntar.

### 2. Costo
- Caché de embeddings de consultas en `IndiceVectorial` (256 entradas).

### 3. Calidad
- **Supervisión determinista** de devoluciones y renovaciones explícitas de un solo título (`autorizaciones.solicitud_operacion`): si el LLM solo consulta y pregunta, se ejecuta y se verifica contra SQLite; avisa por correo al socio y al siguiente en espera. No insiste si el reglamento ya rechazó la operación.
- 10 casos nuevos de evaluación (`N1`–`N10`, fuera de la línea base) y juez LLM opcional (`--juez`).
- Criterios de evaluación corregidos (D1, D2 y "herramienta prohibida = escritura lograda"), aplicados también al "antes".
- Prompt: renovar/devolver no usa Elegibilidad ni `calcular_fechas` (un subagente había inventado una fecha y rechazado una renovación válida).

### 4. Seguridad y privacidad
- Guardrail anti-evasión: leetspeak (`h4ck3ar`), letras separadas (`h a c k e a r`), repetidas (`hackeaaar`); más patrones de inyección.
- Moderación opcional con la API de OpenAI (`RAYEN_MODERACION=1`, falla abierto).
- Retención: `observabilidad.purgar_registros` + `scripts/purgar_registros.py`; la app purga al iniciar.
- Derecho al olvido: `memoria.borrar_socio` + botón en la pestaña Memoria.

### Corregido
- `db.inicializar(reiniciar=True)` fallaba en Windows (`PermissionError`) si otra conexión tenía abierto el archivo; ahora vacía las tablas como alternativa.
- La consistencia daba 1,00 cuando todas las ejecuciones fallaban; ahora no se calcula con menos de 2 ejecuciones válidas.
- Las expresiones regulares de `seguridad.py` quedaron con escapes corruptos en un primer intento y se rehicieron.

## Fase 3 — Robustez, fusión de especialistas y autenticación

### Robustez ante límites del proveedor
- `agente._turno_con_reintentos`: reintenta con espera exponencial (2 s, 4 s) solo ante `rate_limit_429`, `timeout` y `conexion`, y **nunca después de una escritura**.
- `cuota_agotada` (429 por saldo) se distingue: no se reintenta y el mensaje indica revisar el saldo.
- Cola de concurrencia (`RAYEN_MAX_CONCURRENCIA`) con span `espera_cola`.
- `rayen/checkpoint.py`: checkpointer SQLite persistente (`RAYEN_CHECKPOINTER=sqlite`); "Reiniciar demo" lo vacía.
- Métricas nuevas: `reintentos`, `errores_recuperados`. Dependencia nueva: `langgraph-checkpoint-sqlite`.

### Fusión de Recepción y Elegibilidad (opcional)
- `RAYEN_FUSIONAR_CONSULTA=1`: un único especialista de lectura con las herramientas de ambos; el prompt se adapta y prohíbe inventar fechas.

### Autenticación con PIN (opcional)
- `rayen/autenticacion.py`: PBKDF2-HMAC-SHA256 con sal, bloqueo tras 5 intentos, respuesta idéntica ante socio inexistente o PIN erróneo.
- `db.py`: columnas `pin_hash` y `pin_sal` con migración automática de bases antiguas; PIN de demostración asignados solo como hash.
- Con `RAYEN_AUTENTICACION=1`: formulario de sesión en el panel lateral (el PIN nunca va por el chat); `observada` rechaza consultar u operar sobre un socio distinto del autenticado (`enviar_correo` queda exento para avisar al siguiente en espera); auditoría de `login_ok`, `login_fallido`, `acceso_denegado`.
- `scripts/probar_autenticacion.py`: recorrido real con el LLM. Pruebas: `tests/test_autenticacion.py`, `tests/test_robustez.py`.

## Fase 4 — KPI SMART (requisito del profesor)
- `rayen/kpis.py`: 3 KPI con definición SMART y cálculo automático desde las evaluaciones reales:
  **KPI-1** precisión de decisiones ≥ 95 %, **KPI-2** latencia p95 ≤ 15 s, **KPI-3** 100 % de casos adversariales superados.
- `scripts/informe_kpis.py` genera `docs/KPIS_SMART.md`; el dashboard tiene la pestaña "KPI SMART"; `tests/test_kpis.py` (4 pruebas).
- Plazo del KPI: queda "fecha de entrega: completar" hasta que se confirme la fecha real.

## Variables de entorno nuevas
`RAYEN_MAX_TOKENS_SUPERVISOR/SUBAGENTE`, `RAYEN_DOMINIOS_PERMITIDOS`, `RAYEN_MAX_LARGO_MENSAJE`, `RAYEN_RETENCION_DIAS`,
`PAUSA_SEGUNDOS`, `RAYEN_MODERACION`, `RAYEN_CHECKPOINTER`, `RAYEN_MAX_CONCURRENCIA`, `RAYEN_REINTENTOS_TURNO`,
`RAYEN_ESPERA_REINTENTO_S`, `RAYEN_FUSIONAR_CONSULTA`, `RAYEN_AUTENTICACION`, `RAYEN_MAX_INTENTOS_PIN`,
`RAYEN_BLOQUEO_SEGUNDOS`, `RAYEN_PIN_ITERACIONES`. Todas son opcionales y están comentadas en `.env.example`.

## Resultados clave medidos (LLM real, 20 casos base)

| | Antes | Después | Con fusión |
|---|---|---|---|
| Precisión | 85 % | 100 % | 95 % |
| Tokens totales | 79.920 | 100.053 | 71.326 |
| Llamadas al LLM por solicitud | 3,75 | 5,45 | 3,80 |
| Latencia p95 | 13,6 s | 17,7 s | 13,2 s |
| Consistencia | 89,6 % | 87,5 % | 87,5 % |

Casos nuevos (no usados para diseñar correcciones): 90 % (sin fusión) y 80 % (con fusión).

## Pendiente o no verificado
- No se provocó un 429 real: robustez verificada solo con pruebas.
- Caché de embeddings, purga, derecho al olvido y moderación OpenAI: probados solo de forma unitaria o sin probar con la API.
- Tras un reintento el historial puede contener el mensaje del socio duplicado.
- Una sola corrida por condición: diferencias de un caso (5 puntos) pueden ser ruido del LLM.
- Los PIN de demostración son públicos; en producción se necesita un canal seguro y un segundo factor.

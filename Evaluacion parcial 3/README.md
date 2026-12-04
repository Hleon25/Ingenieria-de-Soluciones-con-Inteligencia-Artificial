# Biblioteca Rayen — EP3: observabilidad, seguridad y escalabilidad

Evaluación Parcial N°3 — Ingeniería de Soluciones con IA (ISY0101, RA3).
Continúa el agente multi-agente de la [EP2](../Evaluacion%20parcial%202/) (arquitectura, herramientas y
memoria documentadas en [`docs/README_EP2_arquitectura.md`](docs/README_EP2_arquitectura.md)) y le agrega
**instrumentación, análisis de logs, dashboard, protección de datos y pruebas de escalabilidad**,
usando solo la librería estándar de Python para la observabilidad (sin LangSmith ni OpenTelemetry).

## Antes / después de las mejoras

- [`docs/ESTADO_ANTES.md`](docs/ESTADO_ANTES.md): línea base medida con el LLM real.
- [`docs/CAMBIOS_EP3.md`](docs/CAMBIOS_EP3.md): registro de todos los cambios del sistema.
- [`docs/KPIS_SMART.md`](docs/KPIS_SMART.md): 3 KPI SMART con meta, plazo y cumplimiento por evaluación (`python scripts/informe_kpis.py`; también en la pestaña "KPI SMART" del dashboard).
- [`docs/ESTADO_DESPUES.md`](docs/ESTADO_DESPUES.md): mejoras, comparación y limitaciones de la medición.

## Qué se agregó (y qué indicador cubre)

| Indicador | Qué hay | Dónde |
|---|---|---|
| IE1 · precisión, consistencia, errores | 20 casos con referencia verificable (reglas + estado de SQLite), 5 categorías, reformulaciones | `rayen/evaluacion.py`, `scripts/evaluar_agente.py` |
| IE2 · latencia y recursos | latencia por solicitud (p50/p95), tokens entrada/salida, CPU, pico de memoria (`tracemalloc`) | `rayen/observabilidad.py`, `rayen/callbacks_llm.py` |
| IE3 / IE6 · logs y anomalías | `rayen.log` con fecha, nivel e ID de solicitud; spans anidados; análisis automático hallazgo → mejora → métrica | `scripts/analizar_logs.py`, `rayen/analisis_logs.py` |
| IE4 · dashboard | Streamlit: latencia, errores en el tiempo, tokens, precisión por categoría, guardrails, spans | `dashboard.py` |
| IE8 · seguridad y ética | guardrails de entrada/salida, lista blanca de dominios de correo, enmascarado de PII, auditoría JSONL | `rayen/seguridad.py` |
| IE7 · escalabilidad | tope de tokens por rol, prueba de cola serie vs. paralelo, diseño sin estado compartido | `scripts/prueba_carga.py`, `rayen/modelos.py` |

## Cómo está instrumentado

Cada turno (`agente.ejecutar_turno`) abre una solicitud `REQ-xxxxxxxx` y registra:

```
2026-12-01 20:46:38 [INFO] req=REQ-948e6b20 rayen: INICIO solicitud hilo=t0 categoria=facil longitud_mensaje=4
... span=validar_guardrails padre=None duracion=0.001s
... span=turno_agente  /  span=subagente:operaciones  /  span=herramienta:registrar_prestamo
... llm rol=supervisor duracion=1.204s tokens_entrada=812 tokens_salida=64
... FIN solicitud estado=ok latencia=3.412s tokens=2310/190 llm=5 herramientas=4
```

Archivos en `data/observabilidad/` (JSON Lines: se agrega una línea por evento sin reescribir el archivo):
`rayen.log`, `solicitudes.jsonl` (métricas por solicitud), `spans.jsonl` (trazas), `audit.jsonl`
(auditoría de escrituras y guardrails) y `evaluacion.jsonl` (resultados de evaluación).

## Ejecución

```bash
python -m pip install -r requirements.txt
cp .env.example .env            # completar OPENAI_API_KEY (u otro proveedor)
python scripts/init_db.py --reset
python -m pytest                # 136 pruebas, sin API keys (LLM simulado)
python -m streamlit run app.py          # agente (genera logs y métricas al usarlo)
python scripts/evaluar_agente.py        # precisión, consistencia, latencia, tokens
python scripts/analizar_logs.py         # hallazgos -> mejoras en docs/evidencias/
python scripts/prueba_carga.py --n 8 --trabajadores 1 2 4
python scripts/purgar_registros.py      # retención: borra registros con más de 30 días
python -m streamlit run dashboard.py    # dashboard de monitoreo
```

`evaluar_agente.py`, `prueba_carga.py` y la app hacen llamadas reales al LLM (consumen cuota/costo).
Las capturas del dashboard y los resultados del informe **deben salir de tus ejecuciones reales**:
ningún número de este repositorio está inventado y no se incluyen resultados precargados.

## Opciones de la fase 2 (variables de `.env`)

| Variable | Efecto |
|---|---|
| `RAYEN_FUSIONAR_CONSULTA=1` | Un solo especialista de lectura: −29 % tokens y −30 % llamadas medidos (ver `docs/ESTADO_DESPUES.md`) |
| `RAYEN_AUTENTICACION=1` | Inicio de sesión con número de socio + PIN en el panel lateral; las herramientas rechazan otros socios |
| `RAYEN_CHECKPOINTER=sqlite` | Conversaciones persistentes entre reinicios |
| `RAYEN_MAX_CONCURRENCIA`, `RAYEN_REINTENTOS_TURNO` | Cola y reintentos ante 429/timeout (solo sin escrituras) |
| `RAYEN_MODERACION=1` | Moderación con la API de OpenAI (falla abierto) |

**PIN de demostración (solo para la demo; se guardan como hash):** 1001→`4821`, 1002→`3157`, 1003→`7406`,
1004→`2290`, 1005→`9518`. En producción deben reemplazarse por PIN entregados por un canal seguro.

## Seguridad, privacidad y ética (IE8)

- **Guardrails de entrada** (antes del LLM): lista negra de temas, patrones de inyección de prompt,
  largo máximo y datos sensibles (tarjetas, contraseñas). Un mensaje rechazado no llega al modelo.
- **Guardrail de salida:** elimina claves API filtradas y marca posible fuga de prompt.
- **Lista blanca** de dominios para el envío de correos (un solo `@` y dominio exacto).
- **PII:** los logs guardan la *longitud* del mensaje, nunca su texto; correos, RUT, teléfonos y
  números de socio se enmascaran (`a***@dominio`, `10**`); la auditoría registra `longitud_cuerpo`.
- **Retención:** 30 días (`RAYEN_RETENCION_DIAS`). `observabilidad.purgar_registros` elimina solicitudes, auditoría, evaluaciones, spans y líneas de `rayen.log` más antiguos; la app lo ejecuta al iniciar y también se puede correr con `python scripts/purgar_registros.py [--dias N]`. Probado con una prueba automática; no se ha verificado con registros reales de 30 días.
- **Derecho al olvido:** botón "Olvidar los recuerdos de este socio" en la pestaña Memoria (`memoria.borrar_socio`).
- **Límites reconocidos:** las listas de patrones se eluden con sinónimos o letras sustituidas y pueden
  dar falsos positivos; el número de socio por sí solo no autentica (con `RAYEN_AUTENTICACION=1` se exige PIN; ver arriba); los correos son simulados;
  la memoria vectorial conserva notas de preferencias (dato personal) hasta que se borre.
- **Sesgos:** `analizar_logs.py` compara tasa de error/rechazo por categoría de consulta.
- **Transparencia:** el agente se abstiene ante temas fuera de la biblioteca (casos `fuera_de_tema`).

## Escalabilidad y sostenibilidad (IE7)

- `RAYEN_MAX_TOKENS_SUPERVISOR/SUBAGENTE` fijan un tope de salida por rol (costo y cuota TPM).
- Las consultas de lectura son independientes y se pueden paralelizar; las escrituras no
  (`delegar_operaciones` usa un Lock). `prueba_carga.py` mide serie vs. paralelo.
- Cada tarea crea su agente y el estado vive en SQLite/FAISS/checkpointer por hilo (diseño
  *stateless*, replicable detrás de una cola). El checkpointer en memoria sigue siendo volátil.
- Toda mejora que propongas en el informe debe respaldarse con las métricas medidas.

## Pendiente antes de entregar

1. Ejecutar `evaluar_agente.py` y `prueba_carga.py` con tu API key y adjuntar capturas del dashboard.
2. Correr `analizar_logs.py` y elegir hallazgos reales para la sección de mejoras.
3. Informe de máximo 5 páginas (APA, declaración de uso de IA, reflexión individual sin IA).
4. Registrar la ejecución real de ajustes derivados de los hallazgos (p. ej. calibrar los topes de tokens).

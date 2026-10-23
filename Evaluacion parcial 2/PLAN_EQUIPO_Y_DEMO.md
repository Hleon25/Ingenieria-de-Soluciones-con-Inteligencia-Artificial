# Propuesta de coordinación para cuatro integrantes — EP2 ISY0101

**IMPORTANTE:** la pauta entregada dice trabajo en parejas. Confirmar con el docente
que el grupo de cuatro está autorizado. Si aceptó cuatro, todos deben intervenir
visiblemente durante la exposición de 10 minutos.

## División de trabajo

| Responsable | Trabajo verificable | Qué debe entregar |
|---|---|---|
| Integrante 1 — Integración API y estabilidad | Configurar OpenAI; comprobar `.env`, límites, timeouts, reintentos y ejecución de escenarios; revisar fallos de Groq | Prueba de conexión, configuración sin secretos, capturas y registro de errores controlados |
| Integrante 2 — Agente y herramientas | Revisar las 12 herramientas, validar consultas/escrituras, elegir escenarios y probar reglas del negocio | Pruebas `pytest`, evidencia de préstamo exitoso y bloqueado; descripción de cada herramienta |
| Integrante 3 — Memoria, RAG y planificación | Verificar persistencia en FAISS, cambio de sesión, recuperación semántica y replanificación cuando no hay ejemplares | Capturas del panel de memoria, de planes inicial/revisado y un diagrama de flujo actualizado |
| Integrante 4 — Informe, repositorio y exposición | Consolidar el README, ajustar diagramas, recopilar evidencias, formato APA y preparación de presentación | Informe **máximo 5 páginas**, enlace de repositorio y soporte visual; lista de validación final |

No es una división exclusiva: los cuatro deben comprender qué hace `create_agent`,
qué es ReAct y cuándo se llama a una herramienta. Las conclusiones/justificaciones
personales las debe escribir cada estudiante sin ayuda de IA, como indica la pauta.

## Demo sugerida (10 minutos totales, 2 min 30 s por persona)

1. **0:00–2:30 — Problema y arquitectura:** caso de biblioteca, agente vs chatbot,
   LangChain/LangGraph, SQLite, FAISS, OpenAI, Streamlit y correo simulado.
2. **2:30–5:00 — Herramientas y autonomía:** ejecutar préstamo disponible con socio
   1001, mostrar consulta, validación, escritura y archivo .eml generado.
3. **5:00–7:30 — Replanificación y memoria:** resetear demo y solicitar
   `El Eco del Silencio` con socio 1001; mostrar plan inicial, sin stock,
   lista de espera, correo y plan ajustado. Crear nueva conversación y
   comprobar recuerdo guardado previamente, si el LLM lo registró.
4. **7:30–10:00 — Pruebas y límites:** mostrar una negativa por multa con socio 1005,
   explicar pruebas automáticas, evidencias y límites de demo (correo simulado,
   checkpointer volátil, identidad no validada).

**Atención:** la calidad de los planes y la escritura de recuerdos dependen del LLM.
No afirmar que salieron bien hasta observar la ejecución en vivo. Si hay llamadas
anteriores que cambiaron la base, usar «Reiniciar demo» solo antes de empezar un
escenario nuevo y consciente de que también borra la memoria a largo plazo.

## Checklist de entrega

- [ ] Autorización docente para 4 integrantes
- [ ] `python -m pytest` sin errores
- [ ] `python scripts/verificar_openai.py` devuelve OK y dimensión vectorial
- [ ] Captura de préstamo exitoso y correo simulado
- [ ] Captura de préstamo rechazado con explicación
- [ ] Captura de plan inicial y de replanificación por falta de stock
- [ ] Captura de recuperación semántica tras nueva conversación
- [ ] README y Mermaid/diagramas coherentes con OpenAI
- [ ] Informe de máximo 5 páginas con referencias APA
- [ ] Declaración del uso de IA, reflexión individual propia de cada integrante
- [ ] Código sin `.env`, claves, historial local o artefactos temporales en Git
- [ ] Enlace al repo, entrega AVA y envío al correo del docente

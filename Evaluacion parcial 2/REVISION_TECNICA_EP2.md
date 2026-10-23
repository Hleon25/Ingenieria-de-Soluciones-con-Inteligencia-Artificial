# Revisión técnica de EP2 (versión integrada con OpenAI)

## Cambios aplicados

1. Configuración del LLM y de embeddings por proveedor (`OPENAI_API_KEY` en `.env`, o Groq/Mistral).
2. Parámetros de timeout y reintentos acotados para evitar esperas indefinidas ante 429/caídas.
3. Se informa un error entendible sin mostrar errores crudos del proveedor en la UI.
4. Índices FAISS detectan cambios de modelo y reindexan sus textos, en vez de reutilizar vectores incompatibles.
5. Se escapa contenido variable en el HTML de la sección «Cocina abierta»; la memoria general de socios no se muestra antes de identificar uno.
6. README y script de escenarios reflejan el modelo configurable.

## Observaciones pendientes

- Las 12 herramientas y reglas principales provienen del código original, no fueron reescritas.
- ReAct está mediado por el modelo y el prompt: `planificar_tareas` registra el plan,
  pero no garantiza de forma determinista la prioridad real de cada llamada.
- La memoria de corto plazo usa `InMemorySaver`: se pierde al reiniciar el servidor.
- El sistema es una **simulación académica**, no una plataforma pública autenticada:
  el número de socio no prueba la identidad y los correos `.eml` no se envían.
- No debe reenviarse automáticamente un turno si pudo ejecutar escrituras antes de un error.
- Se deben revisar reglas de concurrencia, transacciones e idempotencia antes de uso real.
- Actualizar los diagramas PNG si se presentan como arquitectura específica de OpenAI:
  los originales aún muestran Groq y Mistral. El Mermaid/README es la fuente editable.

## Evidencia y pruebas recomendadas

```powershell
python -m pip install -r requirements.txt
python -m pytest
python scripts/init_db.py --reset
python -m streamlit run app.py
python scripts/ejecutar_escenarios.py --solo 2
```

Documentar en `docs/evidencias/` capturas de: préstamo aprobado, préstamo rechazado,
replanificación por sin stock, correo simulado, recuperación semántica y cambio de sesión.

**Revisión en este entorno:** se comprobó la sintaxis con `compileall` y se efectuaron
verificaciones estáticas de la configuración. No se pudo instalar LangChain, LangGraph,
FAISS ni Streamlit aquí por indisponibilidad de red y, por tanto, **no se ejecutaron las
pruebas integrales ni llamadas reales a proveedores**. Validar todo lo anterior en el PC
antes de entregar y tomar evidencias de la ejecución real.

# Revisión técnica final, EP2 Biblioteca Rayen

Esta revisión está enfocada en la defensa funcional en vivo. No constituye un informe de entrega.

## Qué cambia y qué NO

- Transacciones `BEGIN IMMEDIATE` en `registrar_prestamo`, `agregar_lista_espera`, `registrar_renovacion` y `registrar_devolucion`, para serializar la comprobación y la escritura sobre SQLite.
- `registrar_prestamo` actualiza el estado del ejemplar de manera condicional; se evita registrar dos préstamos simultáneos sobre un mismo ejemplar o título para un mismo socio.
- `registrar_devolucion` procesa una devolución una sola vez, por lo que una repetición concurrente no puede volver a sumar la multa. Lo mismo para renovaciones y esperas.
- Se incorpora `rayen/diagnostico.py` para mostrar al usuario, ante un fallo de la API, las escrituras cuyo `ok=true` se observó en la traza. Si una llamada fue iniciada sin resultado confirmado, se advierte la incertidumbre y se pide revisar Datos/Correos.
- No se cambian modelos, claves, rutas de datos ni `.env`. Tampoco se eliminan préstamos, correos o memorias.

## Cómo instalar

1. Detener Streamlit con `Ctrl+C`.
2. Respaldar `app.py`, `rayen/operaciones.py`, `rayen/db.py` y la base de datos en `data/biblioteca.db` antes de copiar archivos.
3. Extraer el ZIP del parche encima de la carpeta `Evaluacion parcial 2`, manteniendo las subcarpetas `rayen/` y `tests/`.
4. Ejecutar `python -m pytest -q`; la versión anterior logró 34/34 y este parche incorpora **8 pruebas nuevas**, por lo que la nueva batería debería mostrar **42 pruebas aprobadas** si todas pasan.
5. Ejecutar `python -m streamlit run app.py`. **No usar `scripts/init_db.py --reset` ni pulsar `Reiniciar demo` si se quiere conservar la información de pruebas.**

## Cómo validar en vivo

### Caso A, duplicados

Tras un reinicio de demo *solo si deseas borrar los datos existentes*, Ana 1001 pide `La Última Frontera` dos veces. Se acepta la primera y se rechaza la segunda. En Datos figura solo un préstamo nuevo.

### Caso B, concurrencia (pytest)

`python -m pytest tests/test_resiliencia.py -q` ejecuta dos préstamos simultáneos, dos altas de espera simultáneas, dos devoluciones simultáneas y dos renovaciones simultáneas. En cada escenario solo una escritura debe quedar confirmada; las otras deben responder `ok=false`.

### Caso C, error después de escritura

La implementación muestra las escrituras cuyo resultado fue observado con `ok=true` antes de un error, pero **no garantiza recuperar el resultado de una escritura si la comunicación se interrumpió antes de recibir su confirmación**. En caso de duda, revisar Datos y Correos. No repetir todo el turno automáticamente.

## Limitaciones vigentes, explicarlas sin exagerar

- No hay login ni comprobación criptográfica de identidad: el número de socio escrito no es autenticación real. La separación de memoria por socio fue verificada en los escenarios probados, pero no garantiza control de acceso de producción.
- `InMemorySaver` no persiste el hilo conversacional al reiniciar; FAISS sí persiste los recuerdos personales.
- Los correos `.eml` son simulados y pueden duplicarse si se invoca deliberadamente dos veces `enviar_correo`; este parche **no** implementa idempotencia de notificaciones.
- SQLite y Streamlit son apropiados para demo local, no se afirma escalamiento multiinstancia o tolerancia total a fallos.
- `planificar_tareas` registra un plan sugerido por el LLM, pero no es un motor de planificación formal que imponga el orden de cada herramienta.
- Las 34 pruebas originales fueron ejecutadas por el equipo en Windows. Aquí las verificaciones locales independientes comprobaron el comportamiento de SQLite y las funciones nuevas, pero no fue posible ejecutar la batería de LangChain debido a dependencias ausentes. Por eso hay que ejecutar `pytest` en Windows después de aplicar el parche.

## Seguridad

Nunca incluir `.env`, las claves `sk-`, `data/` (información real o simulada del socio) ni `outbox/` en el repositorio. Si se compartió una clave de OpenAI, revocarla y sustituirla. Mantener `RAYEN_DATA_DIR` separado cuando prueben variantes experimentales.

# Agente de atención — Biblioteca Pública Municipal "Rayen"

Evaluación Parcial N°2 — Ingeniería de Soluciones con IA (ISY0101)

Continuación del sistema RAG de la [Evaluación Parcial 1](../Evaluacion%20parcial%201/).
En la EP1 se construyó un **catálogo inteligente** (búsqueda por significado).
En la EP2 se construye el **bibliotecario virtual completo**: un agente que
identifica al socio, aplica el reglamento, registra préstamos, renovaciones,
devoluciones y listas de espera, envía correos y recuerda las preferencias de
cada socio entre sesiones.

![Interfaz del agente](docs/diagramas/boceto_interfaz.png)
*Boceto de la interfaz: chat a la izquierda; a la derecha, la "cocina abierta" con el plan,
las herramientas usadas, la memoria recuperada, los correos y la base de datos.*

---

## Inicio rápido con OpenAI (revisión de integración)

1. Instalar Python 3.11+ y dependencias: `python -m pip install -r requirements.txt`.
2. Copiar `.env.example` a `.env` y asignar `OPENAI_API_KEY` **en local**. No compartirla ni subirla a Git.
3. Con `LLM_PROVIDER=openai` y `EMB_PROVIDER=openai`, el sistema usa `gpt-4.1-mini`
   para decisiones y `text-embedding-3-small` para catálogo y recuerdos.
4. Ejecutar `python scripts/init_db.py --reset` y `python -m streamlit run app.py`.
5. Validar conexión: `python scripts/verificar_openai.py` (hace dos solicitudes API).
6. Probar un préstamo, una lista de espera y recuperación de gustos en una nueva conversación.

**Proveedor alternativo:** Groq + Mistral siguen disponibles; cambiar `LLM_PROVIDER`,
`EMB_PROVIDER`, modelos y las API keys correspondientes en `.env`. El servicio de
OpenAI API se factura por separado de ChatGPT. El índice FAISS se reconstituye
al detectar un cambio de embeddings (requiere conexión al proveedor elegido).

**Diagnóstico de estabilidad:** timeouts y reintentos limitados son configurables.
No reenvíes automáticamente una solicitud que ya ejecutó herramientas de escritura,
para evitar operaciones duplicadas. Las trazas y excepciones quedan en la terminal,
y la UI muestra errores sin exponer respuestas del proveedor ni credenciales.

**Limitación de demostración:** la memoria conversacional del checkpointer es
volátil al reiniciar el servidor; la memoria vectorial FAISS sí persiste en disco.
Los correos son simulados y el número de socio NO autentica una identidad real.

## 1. Requerimiento organizacional

La biblioteca (≈400 visitas semanales, 3 bibliotecarios) atiende en el mesón
consultas repetitivas: ¿está disponible este libro?, quiero llevármelo, quiero
renovarlo, vengo a devolverlo. Cada atención exige revisar el catálogo, la ficha
del socio, el reglamento y avisar por correo. El agente automatiza ese **flujo de
atención de préstamos** de punta a punta, liberando al personal para casos complejos.

| Solicitud | Condición detectada por el agente | Decisión |
|---|---|---|
| Préstamo | Socio habilitado y libro disponible | Registra el préstamo y envía correo de confirmación |
| Préstamo | Libro sin ejemplares | Inscribe en lista de espera, ofrece alternativa similar disponible y avisa por correo |
| Préstamo | Libro inexistente | Lo informa y sugiere alternativas reales del catálogo (no inventa) |
| Préstamo | Socio con multa, préstamo vencido o en el límite | No registra; explica el motivo y envía correo de aviso |
| Renovación | Vencido, ya renovado, multa o alguien en espera | Rechaza explicando el motivo; si procede, renueva y confirma |
| Devolución | Con atraso / con lista de espera | Calcula la multa; reserva el ejemplar al siguiente en espera y le avisa |

## 2. Arquitectura y orquestación de componentes

```mermaid
flowchart LR
    U([Socio]) --> UI[Interfaz Streamlit<br/>app.py]
    UI --> SUP

    subgraph SUP[Supervisor · create_agent sobre LangGraph]
        direction TB
        MW1[MemoriaSocioMiddleware<br/>recupera recuerdos del socio]
        MW2[SummarizationMiddleware<br/>resume la conversación larga]
        LLMS{{LLM supervisor · ciclo ReAct}}
        CK[(Checkpointer<br/>memoria corto plazo)]
        MW1 --> MW2 --> LLMS
        LLMS <--> CK
    end

    LLMS -- delegar_recepcion --> REC
    LLMS -- delegar_elegibilidad --> ELE
    LLMS -- delegar_operaciones --> OPE
    LLMS -- delegar_notificaciones --> NOT
    REC & ELE & OPE & NOT -- resumen + detalle --> LLMS

    subgraph REC[Recepción · solo lectura]
        TC[buscar_catalogo<br/>consultar_disponibilidad<br/>consultar_socio]
    end
    subgraph ELE[Elegibilidad · solo lectura]
        TR[evaluar_elegibilidad<br/>calcular_fechas]
    end
    subgraph OPE[Operaciones · ÚNICO con escritura]
        TE[registrar_prestamo · registrar_renovacion<br/>registrar_devolucion · agregar_lista_espera]
        CEM[ControlEscriturasMiddleware<br/>autoriza contra el mensaje verbatim]
        CEM --> TE
    end
    subgraph NOT[Notificaciones]
        TN[enviar_correo]
    end

    TC --> FC[(FAISS catálogo)]
    TC --> DB[(SQLite<br/>biblioteca.db)]
    TE --> OP[operaciones.py<br/>+ reglas.py] --> DB
    TN --> OUT[/outbox/*.eml/]
    LLMS -- guardar_memoria --> FM[(FAISS memoria<br/>largo plazo)]
    TR --> RG[reglas.py]
    MW1 --> FM
    FC & FM -.embeddings.-> EM[OpenAI o Mistral]
```

*Los tres diagramas de esta sección también están como imagen PNG en [`docs/diagramas/`](docs/diagramas/); como cambió la arquitectura, hay que re-exportarlos desde este Mermaid actualizado antes de usarlos en el informe o la presentación — el Mermaid/README es la fuente editable.*

### 2.1 ¿Por qué jerárquico y no serial?

En la orquestación multi-agente hay (al menos) dos patrones típicos (p. ej. `Process.sequential`
vs `Process.hierarchical` en CrewAI):

| | Serial | Jerárquico (el que usa Rayen) |
|---|---|---|
| ¿Quién decide el orden? | El programador, orden fijo | Un Manager decide en tiempo real |
| ¿Puede re-intentar/re-delegar? | No | Sí |
| Consumo de tokens | Bajo | Medio-alto (varias llamadas extra al LLM) |
| Encaja con... | Pipelines de una sola pasada, siempre iguales | Flujos conversacionales con pasos variables por turno |

Rayen no siempre necesita las mismas etapas en cada turno ("¿tienen libros de ciencia
ficción?" solo necesita Recepción; un préstamo sin stock necesita Recepción, Operaciones
*y* una segunda vuelta a Recepción para ofrecer una alternativa). Un pipeline serial
ejecutaría igual las cuatro etapas en cada turno; un Manager jerárquico delega solo lo
que corresponde y puede volver a delegar si la situación cambia — exactamente el
comportamiento de "re-planificación" que esta sección ya documentaba antes de este
refactor. Por eso se implementó el patrón Jerárquico.

**¿Por qué LangGraph y no CrewAI, si el patrón es el mismo que `Process.hierarchical`?**
CrewAI está pensado para *kickoffs* de una pasada (recibe entradas, corre las tareas,
devuelve un resultado), no para un chat multi-turno con memoria de corto plazo persistente
por `thread_id` como el de Rayen. Migrar a CrewAI habría significado reconstruir ese manejo
de conversación desde cero. En vez de eso, el supervisor sigue siendo el mismo `create_agent`
de siempre — solo que sus herramientas ya no son las 9 herramientas de trabajo, sino 4
**herramientas de delegación** (`delegar_recepcion`, `delegar_elegibilidad`,
`delegar_operaciones`, `delegar_notificaciones`); cada una ejecuta internamente su propio
sub-agente efímero (sin checkpointer propio) y le devuelve al supervisor un resumen
compacto (lo que ve el LLM) más el detalle completo de lo que hizo (para la interfaz y los
tests), sin inflar el contexto del supervisor. Esto reutiliza al 100% el checkpointer, el
middleware de memoria/resumen y los 42 tests que ya existían antes del refactor.

**Cómo fluye un turno (patrón ReAct, ahora con delegación):**

1. El socio escribe en el chat; el mensaje entra al estado de la conversación (`thread_id`)
   y se propaga como contexto verbatim (`ContextoTurno`) a cada sub-agente.
2. `MemoriaSocioMiddleware` detecta si el socio ya fue identificado (directo o a través de
   una delegación anterior a Recepción) y busca en la memoria de largo plazo los recuerdos
   más **semánticamente** relacionados con el mensaje; los inyecta en el prompt del supervisor.
3. El supervisor **razona** y decide a qué especialista delegar (o registra un plan con
   `planificar_tareas`). El especialista resuelve con sus propias herramientas y reporta.
4. El supervisor **observa** el resumen de la delegación y decide el siguiente paso:
   delegar en otro especialista, re-delegar (p. ej. sin stock → buscar alternativa + inscribir
   en espera) o responder.
5. Las escrituras solo las hace el sub-agente de Operaciones, y pasan por `operaciones.py`,
   que **vuelve a validar el reglamento**: aunque el LLM se equivoque, no puede saltarse una
   regla. `ControlEscriturasMiddleware` además exige que el socio haya pedido ESE préstamo
   con sus propias palabras en este turno, no con la paráfrasis del supervisor.
6. El checkpointer guarda el estado del supervisor; si la conversación crece, se resume
   automáticamente. Los sub-agentes no tienen memoria propia: son efímeros, por turno.

### Ejemplo de orquestación: libro sin ejemplares

```mermaid
sequenceDiagram
    actor S as Socio 1001
    participant SUP as Supervisor (LLM)
    participant REC as Recepción
    participant OPE as Operaciones
    participant NOT as Notificaciones
    participant M as Memoria LP
    S->>SUP: "Soy 1001 y quiero El Eco del Silencio"
    SUP->>SUP: planificar_tareas([identificar, elegibilidad, préstamo, correo])
    SUP->>REC: delegar_recepcion(identificar socio + disponibilidad)
    REC->>REC: consultar_socio(1001) + consultar_disponibilidad(Eco)
    M-->>SUP: recuerdo: "le gusta la ciencia ficción espacial"
    REC-->>SUP: Ana Torres, sin multa · 0 disponibles
    Note over SUP: Condición cambia → re-planifica
    SUP->>SUP: planificar_tareas([lista de espera, alternativa, correo])
    SUP->>OPE: delegar_operaciones(accion="espera", 1001, Eco)
    OPE-->>SUP: inscrita, posición 1
    SUP->>REC: delegar_recepcion(buscar alternativa de ciencia ficción espacial)
    REC-->>SUP: La Última Frontera, estante A5, disponible
    SUP->>NOT: delegar_notificaciones(1001, "Lista de espera")
    NOT-->>SUP: correo enviado
    SUP-->>S: Quedaste 1ª en espera, te sugiero La Última Frontera (A5)
```

### Flujo de trabajo de la atención

```mermaid
flowchart TD
    I[Mensaje del socio] --> Q{¿Requiere operar<br/>sobre préstamos?}
    Q -- No --> B[buscar_catalogo → recomendar]
    Q -- Sí --> ID{¿Socio identificado?}
    ID -- No --> P[Pedir número de socio]
    ID -- Sí --> PL[planificar_tareas]
    PL --> T{Tipo de solicitud}
    T -- Préstamo --> E{evaluar_elegibilidad}
    E -- No --> AV[Explicar motivo + correo de aviso]
    E -- Sí --> D{consultar_disponibilidad}
    D -- Hay --> RP[registrar_prestamo + correo]
    D -- No hay --> LE[Re-planificar: lista de espera +<br/>alternativa + correo]
    D -- No existe --> AL[Informar + sugerir alternativas]
    T -- Renovación --> RR{registrar_renovacion}
    RR -- ok --> CR[Correo de confirmación]
    RR -- rechazo --> MR[Explicar motivo]
    T -- Devolución --> DV[registrar_devolucion]
    DV --> AT{¿Atraso?} -- Sí --> MU[Informar multa]
    DV --> SE{¿Alguien en espera?} -- Sí --> NE[Correo al siguiente socio]
```

## 3. Componentes y justificación

| Componente | Elección | Por qué (alineación con el flujo) |
|---|---|---|
| Framework de agente | **LangChain 1.x** (`create_agent`, construido sobre **LangGraph**) — arquitectura **multi-agente jerárquica**: 1 supervisor + 4 especialistas (Recepción, Elegibilidad, Operaciones, Notificaciones), cada uno su propio `create_agent` | Un Manager (supervisor) delega, revisa el resultado y puede re-delegar — mismo patrón que `Process.hierarchical` de CrewAI, pero sobre LangGraph (ver [2.1](#21-por-qué-jerárquico-y-no-serial)) para reutilizar el checkpointer y el middleware existentes. Solo Operaciones puede escribir en SQLite. |
| LLM | **OpenAI `gpt-4.1-mini`** o **Groq `openai/gpt-oss-120b`** | LLM configurable vía `.env`: OpenAI para la demostración, Groq como alternativa. Las llamadas están limitadas por timeout y reintentos. |
| Embeddings | **OpenAI `text-embedding-3-small`** o **Mistral `mistral-embed`** | Embeddings configurables. FAISS reconstruye sus vectores si cambia el modelo para evitar dimensiones incompatibles. |
| Índice vectorial | **FAISS** (`faiss-cpu`) directo | Búsqueda por similitud local y sin servidor. Se usa directamente porque `langchain-community` (que lo envolvía) está en proceso de retiro. |
| Datos operacionales | **SQLite** | Transacciones reales (préstamos, esperas) sin instalar un servidor; un solo archivo fácil de inspeccionar en la demo. |
| Memoria corto plazo | **Checkpointer de LangGraph** + **SummarizationMiddleware** | Mantiene el hilo de la conversación y lo resume al superar ~4.000 tokens (cuida el límite del plan gratuito). |
| Memoria largo plazo | **FAISS + Mistral**, filtrado por socio | Recuerdos persistentes recuperados por significado (no por palabra exacta). |
| Correo | Archivos **.eml** en `outbox/` | Formato estándar de correo, abrible en cualquier cliente; no envía nada a internet. |
| Interfaz | **Streamlit** | Interfaz práctica en Python; permite mostrar el razonamiento del agente en vivo. |

## 4. Herramientas (12) y qué agente las usa

El supervisor ya no tiene las 9 herramientas de trabajo directamente — delega con
`delegar_recepcion` / `delegar_elegibilidad` / `delegar_operaciones` / `delegar_notificaciones`,
y cada sub-agente efímero usa solo su propio subconjunto. `planificar_tareas` y
`guardar_memoria` son las únicas herramientas de trabajo que se quedan en el supervisor.

| Agente | Herramienta | Función |
|---|---|---|
| Supervisor | `planificar_tareas` | Registra el plan priorizado antes de delegar y lo ajusta si cambian las condiciones |
| Supervisor | `guardar_memoria` | Guarda una preferencia o hecho en la memoria de largo plazo |
| Recepción (solo lectura) | `buscar_catalogo` | Búsqueda semántica en el catálogo (incluye ejemplares disponibles) |
| Recepción (solo lectura) | `consultar_disponibilidad` | Ejemplares disponibles/prestados/reservados, personas en espera y próxima devolución |
| Recepción (solo lectura) | `consultar_socio` | Ficha del socio: multa, préstamos activos y esperas |
| Elegibilidad (solo lectura) | `evaluar_elegibilidad` | Aplica el reglamento y devuelve la decisión con sus motivos |
| Elegibilidad (solo lectura) | `calcular_fechas` | Vencimientos, días de atraso, multa estimada |
| Operaciones (único con escritura) | `registrar_prestamo` | Registra un préstamo (valida reglamento y reservas) |
| Operaciones (único con escritura) | `registrar_renovacion` | Extiende el plazo 14 días si las reglas lo permiten |
| Operaciones (único con escritura) | `registrar_devolucion` | Registra la devolución, calcula multa y reserva al siguiente en espera |
| Operaciones (único con escritura) | `agregar_lista_espera` | Inscribe al socio en la cola de un libro |
| Notificaciones | `enviar_correo` | Correo simulado (.eml) al email del socio |

## 5. Memoria y recuperación de contexto

- **Corto plazo — "la libreta del mostrador":** el checkpointer de LangGraph guarda los
  mensajes de cada conversación (`thread_id`). El agente recuerda lo dicho antes sin que el
  socio lo repita. Cuando la conversación supera ~4.000 tokens, `SummarizationMiddleware`
  resume lo antiguo y conserva los 10 mensajes más recientes.
- **Largo plazo — "el fichero de socios":** `guardar_memoria` almacena notas breves
  (gustos, hechos relevantes) como vectores en FAISS (`data/indices/memoria_socios/`).
  Persisten entre sesiones y reinicios del programa.
- **Recuperación semántica:** en cada mensaje, `MemoriaSocioMiddleware` busca los 4 recuerdos
  del socio más cercanos **en significado** al mensaje actual y los agrega al prompt. Ej.:
  "¿qué leo este fin de semana?" recupera "le gusta la ciencia ficción espacial".
  La búsqueda se filtra por número de socio: un socio nunca ve recuerdos de otro.

En la interfaz, **Nueva conversación** borra la memoria de corto plazo y conserva la de largo plazo,
lo que permite demostrar ambas.

## 6. Planificación y toma de decisiones

- Ante solicitudes de varias etapas, el agente llama primero a `planificar_tareas` con los pasos
  priorizados: **validar → escribir → notificar**.
- Si un resultado cambia la situación (rechazo, sin stock, libro inexistente), **re-planifica**
  antes de continuar (visible en el panel "Razonamiento").
- Las reglas de decisión están en el prompt de sistema (`rayen/agente.py`), y el reglamento
  se aplica en código (`rayen/reglas.py`) como barrera final.

**Reglamento (ficticio, configurable en `.env`):** préstamo de 14 días · máximo 3 préstamos activos ·
multa de $200 por día de atraso · 1 renovación · no se renueva si está vencido, si hay multa o si
otro socio espera el libro · al devolver, el ejemplar se reserva al primero en espera.

## 7. Datos de prueba

Los 12 libros son los mismos de la EP1 (con cantidad de ejemplares agregada).
Cinco socios ficticios, cada uno pensado para un escenario:

| Socio | Nombre | Situación inicial | Escenario que activa |
|---|---|---|---|
| 1001 | Ana Torres | Al día, 1 préstamo | Préstamo, espera, renovación, memoria |
| 1002 | Bruno Díaz | Préstamo vencido hace 6 días | Bloqueo por vencido, devolución con multa |
| 1003 | Carla Muñoz | Tiene el único "El Eco del Silencio" | Devolución que notifica al siguiente en espera |
| 1004 | Diego Rojas | 3 préstamos (límite) | Límite de préstamos, renovación rechazada por espera |
| 1005 | Elena Soto | Multa pendiente $1.500, en espera | Socio bloqueado por multa |

Las fechas se calculan respecto de "hoy", por lo que los escenarios funcionan cualquier día.

## 8. Instalación y ejecución

Requisitos: Python 3.11+ y una clave API de [OpenAI](https://platform.openai.com/api-keys)
(con facturación API habilitada), o claves alternativas de [Groq](https://console.groq.com/keys)
y [Mistral](https://console.mistral.ai/api-keys).

```bash
cd "Evaluacion parcial 2"
python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt

# Configurar las keys: copiar .env.example como .env y completarlo
#   Windows:     copy .env.example .env
#   macOS/Linux: cp .env.example .env

python scripts/init_db.py --reset   # crea la base de datos con los datos ficticios
streamlit run app.py                # abre la interfaz en el navegador
```

### Cambiar de proveedor (por ejemplo, a OpenAI)

Para usar OpenAI tanto en lenguaje como en embeddings, configurar en `.env`:

```dotenv
LLM_PROVIDER=openai
EMB_PROVIDER=openai
OPENAI_API_KEY=tu_clave_de_api
LLM_MODEL=gpt-4.1-mini
EMB_MODEL=text-embedding-3-small
```

No se debe colocar la clave dentro de `app.py` ni compartirla por chat.
Si ya existe un `.env` antiguo de Groq/Mistral, quitar los valores viejos de
`LLM_BASE_URL` y `EMB_BASE_URL` al migrar a OpenAI.

### 8.1 Configuración del modelo (supervisor vs sub-agentes)

La arquitectura jerárquica permite que el **supervisor** y los **4 sub-agentes**
(Recepción, Elegibilidad, Operaciones, Notificaciones) usen proveedor y modelo
distintos — útil para gastar menos créditos de pago (p. ej. supervisor en OpenAI,
sub-agentes gratis en Groq). Variables opcionales en `.env` (si no se configura
ninguna, ambos roles usan exactamente lo mismo que `LLM_PROVIDER`/`LLM_API_KEY`/
`LLM_MODEL`/`LLM_BASE_URL` definen hoy — no rompe ningún `.env` existente):

```dotenv
RAYEN_SUPERVISOR_PROVEEDOR=openai
RAYEN_SUPERVISOR_API_KEY=tu_clave_para_el_supervisor
RAYEN_MODELO_SUPERVISOR=gpt-4.1-mini
RAYEN_SUPERVISOR_BASE_URL=   # opcional, solo si el proveedor no es uno de los conocidos

RAYEN_SUBAGENTE_PROVEEDOR=groq
RAYEN_SUBAGENTE_API_KEY=tu_clave_de_groq
RAYEN_MODELO_SUBAGENTES=openai/gpt-oss-120b
```

**Cuántas llamadas al LLM hace un turno:** la jerarquía reemplaza 1 llamada del agente
único por varias. Para un préstamo exitoso simple (identificar socio + verificar
disponibilidad, registrar el préstamo, enviar el correo de confirmación): el supervisor
hace ~4 llamadas (una por cada delegación más la respuesta final) y cada una de las 3
delegaciones involucradas hace 2 llamadas internas (una para decidir qué herramienta usar,
otra para resumir) → **≈10 llamadas al LLM**, contra las ≈3-4 que hacía el agente único
antes de este refactor. Es el mismo costo (en tokens/latencia) que ya advertía el material
del curso para `Process.hierarchical`: más control y re-trabajo, a cambio de más llamadas.
Con planes gratuitos (Groq, Mistral) esto puede chocar antes con los límites por minuto —
si ves esperas largas o errores 429, es esperable, no un bug.

**`OPENAI_API_KEY` también cambia los embeddings, no solo el LLM.** Si la defines, por
defecto `EMB_PROVIDER` pasa de `mistral` (`mistral-embed`) a `openai`
(`text-embedding-3-small`) — son espacios vectoriales distintos, así que el índice FAISS
del catálogo y el de memoria se **reconstruyen automáticamente** la primera vez que se usan
tras el cambio (`rayen/indice_vectorial.py` detecta el cambio de modelo). Es un efecto
secundario real de una sola variable, fácil de pasar por alto.

## 9. Pruebas

| Tipo | Comando | Qué valida |
|---|---|---|
| Automáticas (sin keys) | `python -m pytest` | Reglamento, las 12 herramientas, memoria, concurrencia y la orquestación jerárquica (supervisor + 4 sub-agentes) con un LLM simulado (51 pruebas) |
| Escenarios con el LLM real | `python scripts/ejecutar_escenarios.py` | 9 escenarios de decisión; guarda la evidencia en `docs/evidencias/` |

## 10. Estructura

```
Evaluacion parcial 2/
├── app.py                     # Interfaz Streamlit
├── rayen/
│   ├── agente.py              # Supervisor + 4 sub-agentes, delegación, middleware, eventos
│   ├── herramientas.py        # Las 12 herramientas, agrupadas por agente
│   ├── modelos.py             # LLM por rol (supervisor vs sub-agentes)
│   ├── diagnostico.py         # Clasifica errores del proveedor; resume fallos parciales
│   ├── autorizaciones.py      # Reglas deterministas de autorización por intención
│   ├── operaciones.py         # Operaciones del negocio con validación del reglamento
│   ├── reglas.py               # Reglamento (funciones puras)
│   ├── memoria.py             # Memoria de largo plazo
│   ├── catalogo.py            # Búsqueda semántica del catálogo
│   ├── indice_vectorial.py    # Índice FAISS persistente
│   ├── correo.py              # Correo simulado (.eml)
│   ├── db.py                  # SQLite: esquema, datos y consultas
│   ├── datos_semilla.py       # Libros y socios ficticios
│   └── config.py              # Configuración (.env, modelos, reglas)
├── scripts/
│   ├── init_db.py             # Crea / reinicia la base de datos
│   └── ejecutar_escenarios.py # Corre los escenarios y guarda evidencia
├── tests/                     # Pruebas automáticas (pytest)
├── docs/
│   ├── diagramas/             # Bocetos y diagramas
│   └── evidencias/            # Resultados de los escenarios
├── outbox/                    # Correos simulados generados
├── data/                      # Base de datos e índices (se generan al ejecutar)
├── requirements.txt
└── .env.example
```

## 11. Limitaciones conocidas

- El plan gratuito de Groq limita los tokens por minuto (≈8.000 para `gpt-oss-120b`). Con
  varias consultas seguidas puede haber esperas; el cliente reintenta automáticamente.
- El catálogo y los socios son ficticios; no hay integración con un sistema bibliotecario real.
- No se implementa el pago de multas ni la autenticación real del socio (solo su número).
- La memoria de corto plazo vive en memoria del proceso: al cerrar la app se pierde la
  conversación (la de largo plazo sí persiste).
- La arquitectura jerárquica hace varias llamadas al LLM por turno en vez de una sola
  (ver [8.1](#81-configuración-del-modelo-supervisor-vs-sub-agentes)): más latencia y
  consumo de tokens que el agente único anterior, a cambio de aislar la escritura en un
  solo sub-agente y poder re-delegar cuando cambia la situación.

## Autores

- Humberto Leon
- Amaro Montero

## Referencias

- Chase, H. (2022). *LangChain* [Software]. LangChain, Inc. https://docs.langchain.com
- LangChain, Inc. (2025). *LangGraph: Persistence and memory* [Documentación]. https://docs.langchain.com/oss/python/langgraph/persistence
- Douze, M., Guzhva, A., Deng, C., Johnson, J., Szilvasy, G., Mazaré, P.-E., Lomeli, M., Hosseini, L., & Jégou, H. (2024). *The Faiss library*. arXiv. https://arxiv.org/abs/2401.08281
- Johnson, J., Douze, M., & Jégou, H. (2019). Billion-scale similarity search with GPUs. *IEEE Transactions on Big Data, 7*(3), 535–547. https://doi.org/10.1109/TBDATA.2019.2921572
- Lewis, P., Perez, E., Piktus, A., Petroni, F., Karpukhin, V., Goyal, N., Küttler, H., Lewis, M., Yih, W., Rocktäschel, T., Riedel, S., & Kiela, D. (2020). Retrieval-augmented generation for knowledge-intensive NLP tasks. *Advances in Neural Information Processing Systems, 33*, 9459–9474.
- Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2023). ReAct: Synergizing reasoning and acting in language models. *International Conference on Learning Representations (ICLR)*. https://arxiv.org/abs/2210.03629
- Groq, Inc. (2026). *GroqCloud documentation* [Documentación]. https://console.groq.com/docs
- Mistral AI. (2026). *Embeddings* [Documentación]. https://docs.mistral.ai/capabilities/embeddings/
- Streamlit Inc. (2026). *Streamlit documentation* [Documentación]. https://docs.streamlit.io
- SQLite Consortium. (2026). *SQLite documentation* [Documentación]. https://www.sqlite.org/docs.html

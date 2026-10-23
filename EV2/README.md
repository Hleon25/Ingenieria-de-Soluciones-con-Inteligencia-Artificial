# Sistema RAG — Biblioteca Pública Municipal "Rayen"

Evaluación Parcial N°1 — Ingeniería de Soluciones con IA (ISY0101)

Sistema de recomendación de libros basado en LLM y arquitectura RAG
(Retrieval-Augmented Generation), desarrollado para un caso organizacional
ficticio: una biblioteca municipal cuyo catálogo actual solo permite
búsqueda por coincidencia exacta de palabras.

> **Evaluación Parcial N°2 — Agente funcional:** la continuación del proyecto
> (agente LangChain con herramientas de consulta, escritura y razonamiento,
> memoria de corto y largo plazo, planificación adaptativa e interfaz Streamlit)
> está en [`Evaluacion parcial 2/`](Evaluacion%20parcial%202/). Su README
> contiene la arquitectura, los diagramas y las instrucciones de ejecución.
> Lo que sigue en este documento corresponde a la Evaluación Parcial N°1.

## Descripción del proyecto

El sistema responde preguntas de usuarios sobre un catálogo de libros,
evitando que el modelo invente títulos que la biblioteca no posee.
Incluye una capa de **agente clasificador** que decide si una consulta
requiere revisar el catálogo o puede responderse directamente.

Se implementaron dos etapas, como evolución de diseño:

1. **RAG básico** — recuperación por coincidencia de palabras clave.
2. **RAG semántico** — recuperación por embeddings (Mistral) + FAISS,
   que resuelve la limitación de la etapa anterior (encontrar libros
   relevantes aunque la pregunta no use las mismas palabras del catálogo).

## Arquitectura

![Arquitectura del sistema](Evaluacion%20parcial%201/arquitectura.png)

El flujo es: el usuario consulta → el **agente** decide si necesita el
catálogo → si es así, el módulo de **recuperación** (básico o semántico)
busca los libros relevantes → el módulo de **generación** (LLM) redacta
la respuesta final, usando solo el catálogo real como fuente de verdad.

## Estructura del repositorio

```
├── README.md
├── Evaluacion parcial 1/
│   ├── arquitectura.png
│   ├── Copia_de_1_basic_rag.ipynb          # RAG básico + agente clasificador
│   ├── Notebook_Embeddings.ipynb           # RAG semántico (embeddings + FAISS)
│   └── Informe_Tecnico_EP1_Biblioteca_Rayen.docx   # Informe técnico de la evaluación
└── Evaluacion parcial 2/                   # Agente funcional (ver su README)
    ├── app.py                              # Interfaz Streamlit
    ├── rayen/                              # Código del agente
    ├── scripts/                            # Base de datos y escenarios de prueba
    ├── tests/                              # Pruebas automáticas
    └── docs/                               # Diagramas y evidencias
```

## Requisitos

- Cuenta de Google (para ejecutar en Google Colab), o Python 3.10+ en local.
- Una API key gratuita de **Groq** (modelo de chat): https://console.groq.com/keys
- Una API key gratuita de **Mistral** (modelo de embeddings): https://console.mistral.ai/api-keys

## Cómo ejecutar

### Opción A — Google Colab (recomendado)

1. Abre cada notebook en Google Colab.
2. Ve al panel 🔑 **Secrets** (ícono de llave, a la izquierda) y agrega:

   | Secret | Valor |
   |---|---|
   | `LLM_API_KEY` | tu key de Groq |
   | `LLM_BASE_URL` | `https://api.groq.com/openai/v1` |
   | `LLM_MODEL` | `openai/gpt-oss-120b` |
   | `MISTRAL_API_KEY` | tu key de Mistral (solo necesaria en el notebook de embeddings) |

3. Ejecuta las celdas en orden (`Entorno de ejecución` → `Ejecutar todo`).

### Opción B — Local

1. Instala las dependencias:
   ```bash
   pip install openai python-dotenv faiss-cpu langchain langchain-classic langchain-community langchain-openai jupyter
   ```
2. Crea un archivo `.env` en la raíz del proyecto:
   ```
   LLM_API_KEY="tu_key_de_groq"
   LLM_BASE_URL="https://api.groq.com/openai/v1"
   LLM_MODEL="openai/gpt-oss-120b"
   MISTRAL_API_KEY="tu_key_de_mistral"
   ```
3. Corre los notebooks con Jupyter:
   ```bash
   jupyter notebook "Evaluacion parcial 1"
   ```

## Notebooks

| Notebook | Contenido |
|---|---|
| `Evaluacion parcial 1/Copia_de_1_basic_rag.ipynb` | Catálogo ficticio, recuperación por palabras clave, agente clasificador, pruebas con 5+ consultas |
| `Evaluacion parcial 1/Notebook_Embeddings.ipynb` | Recuperación semántica con embeddings (Mistral) + FAISS, comparación directa contra la etapa básica |

## Ejemplo de uso

```python
pregunta = "¿Tienes algún libro sobre inteligencia artificial en el espacio?"
respuesta = agente_biblioteca(client, pregunta, documents)
print(respuesta)
```

## Limitaciones conocidas

- El catálogo es simulado (12 libros ficticios), sin conexión a un sistema real de gestión bibliotecaria.
- El agente clasificador toma una única decisión binaria; no reformula ni reintenta búsquedas fallidas.
- Groq no ofrece embeddings, por lo que el sistema depende de dos proveedores distintos (Groq + Mistral).

## Autores

- Humberto Leon
- Amaro Montero

## Créditos

Basado en el material de curso de Ingeniería de Soluciones con IA (ISY0101),
DuocUC — repositorio de referencia:
[Ingeniería de Soluciones con Inteligencia Artificial](https://github.com/fvalenzuelag/Ingenier-a-de-Soluciones-con-Inteligencia-Artificial).

"""Prueba conexión con el proveedor configurado sin imprimir ni exponer claves.

Uso: python scripts/verificar_openai.py
Consume pocas solicitudes API facturables, solo cuando se ejecuta explícitamente.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rayen import config


def main() -> int:
    print("LLM:", config.proveedor_llm(), config.modelo_llm())
    print("Embeddings:", config.proveedor_embeddings(), config.modelo_embeddings())
    faltan = config.credenciales_faltantes()
    if faltan:
        print("Faltan variables:", ", ".join(faltan))
        return 1
    try:
        llm = config.get_llm()
        respuesta = llm.invoke("Responde solamente la palabra OK.")
        print("LLM conectado:", str(respuesta.content)[:100])
        vector = config.get_embeddings().embed_query("prueba de conexion con la biblioteca")
        print("Embeddings conectados: dimension", len(vector))
    except Exception as exc:
        # Evitar imprimir texto crudo de la excepción: algunos SDK pueden incluir URL/token.
        print("Fallo en llamada API:", type(exc).__name__)
        print("Revisar credenciales, facturación, límites, nombre del modelo y red.")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

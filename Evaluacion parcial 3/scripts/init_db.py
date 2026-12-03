"""Crea (o reinicia) la base de datos de la biblioteca con los datos ficticios.

Uso:
    python scripts/init_db.py            # crea la base si no existe
    python scripts/init_db.py --reset    # la borra y la vuelve a crear (y vacía outbox/)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rayen import correo, db  # noqa: E402

if __name__ == "__main__":
    reset = "--reset" in sys.argv
    db.inicializar(reiniciar=reset)
    if reset:
        correo.vaciar_bandeja()
    print(f"Base de datos lista: {len(db.listar_libros())} libros cargados.")

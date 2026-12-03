"""Checkpointer de la memoria de corto plazo: en memoria (por defecto) o SQLite persistente.

Con ``RAYEN_CHECKPOINTER=sqlite`` las conversaciones sobreviven a un reinicio del
servidor (archivo ``data/checkpoints.db``). Sin la variable, se conserva el
comportamiento de la EP2 (volátil).
"""
from __future__ import annotations

import os
import sqlite3

from langgraph.checkpoint.memory import InMemorySaver

from . import config


def persistente() -> bool:
    return os.getenv("RAYEN_CHECKPOINTER", "memoria").strip().lower() == "sqlite"


def ruta() -> str:
    config.data_dir().mkdir(parents=True, exist_ok=True)
    return str(config.data_dir() / "checkpoints.db")


def crear_checkpointer():
    if not persistente():
        return InMemorySaver()
    from langgraph.checkpoint.sqlite import SqliteSaver

    return SqliteSaver(sqlite3.connect(ruta(), check_same_thread=False))


def vaciar() -> None:
    """Borra las conversaciones guardadas (usado por 'Reiniciar demo')."""
    if not persistente():
        return
    con = sqlite3.connect(ruta())
    try:
        for tabla in ("checkpoints", "writes"):
            try:
                con.execute(f"DELETE FROM {tabla}")
            except sqlite3.OperationalError:
                pass
        con.commit()
    finally:
        con.close()

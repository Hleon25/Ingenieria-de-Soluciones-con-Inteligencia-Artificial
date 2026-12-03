"""Base de datos SQLite de la biblioteca: esquema, carga inicial y consultas.

Metáfora: es el "kárdex" de la biblioteca. Las herramientas del agente nunca
escriben SQL directamente; pasan por las funciones de este módulo y de
`operaciones.py`, que aplican las reglas del reglamento.
"""
from __future__ import annotations

import sqlite3
import unicodedata
from datetime import timedelta

from . import config
from .datos_semilla import LIBROS, LISTA_ESPERA_INICIAL, PRESTAMOS_INICIALES, SOCIOS

ESQUEMA = """
CREATE TABLE IF NOT EXISTS libros (
    id        INTEGER PRIMARY KEY,
    titulo    TEXT NOT NULL,
    autor     TEXT NOT NULL,
    estante   TEXT NOT NULL,
    genero    TEXT NOT NULL,
    sinopsis  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ejemplares (
    id               TEXT PRIMARY KEY,          -- ej. "L04-E1"
    libro_id         INTEGER NOT NULL REFERENCES libros(id),
    estado           TEXT NOT NULL DEFAULT 'disponible'
                     CHECK (estado IN ('disponible', 'prestado', 'reservado')),
    reservado_para   TEXT REFERENCES socios(numero)
);
CREATE TABLE IF NOT EXISTS socios (
    numero           TEXT PRIMARY KEY,
    nombre           TEXT NOT NULL,
    email            TEXT NOT NULL,
    multa_pendiente  INTEGER NOT NULL DEFAULT 0,
    activo           INTEGER NOT NULL DEFAULT 1,
    pin_hash         TEXT,
    pin_sal          TEXT
);
CREATE TABLE IF NOT EXISTS prestamos (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    ejemplar_id        TEXT NOT NULL REFERENCES ejemplares(id),
    socio_numero       TEXT NOT NULL REFERENCES socios(numero),
    fecha_prestamo     TEXT NOT NULL,
    fecha_vencimiento  TEXT NOT NULL,
    fecha_devolucion   TEXT,
    renovaciones       INTEGER NOT NULL DEFAULT 0,
    multa_generada     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS lista_espera (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    libro_id         INTEGER NOT NULL REFERENCES libros(id),
    socio_numero     TEXT NOT NULL REFERENCES socios(numero),
    fecha_solicitud  TEXT NOT NULL,
    estado           TEXT NOT NULL DEFAULT 'esperando'
                     CHECK (estado IN ('esperando', 'notificado', 'atendido', 'cancelado'))
);
"""


def conectar() -> sqlite3.Connection:
    config.data_dir().mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.db_path(), timeout=20)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def inicializar(reiniciar: bool = False) -> None:
    """Crea el esquema y carga los datos semilla (si la base está vacía)."""
    if reiniciar and config.db_path().exists():
        try:
            config.db_path().unlink()
        except PermissionError:
            # Windows: otra conexión (p. ej. la app Streamlit) mantiene abierto el archivo.
            # Se vacía el esquema en lugar de borrar el archivo.
            con = sqlite3.connect(config.db_path(), timeout=20)
            try:
                con.execute("PRAGMA foreign_keys = OFF")
                tablas = [r[0] for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                for t in tablas:
                    con.execute(f'DROP TABLE IF EXISTS "{t}"')
                con.commit()
            finally:
                con.close()
    with conectar() as con:
        con.executescript(ESQUEMA)
        _migrar_pin(con)
        if con.execute("SELECT COUNT(*) FROM libros").fetchone()[0] == 0:
            _cargar_semilla(con)
        _asegurar_pines_demo(con)


def _migrar_pin(con: sqlite3.Connection) -> None:
    """Bases creadas antes de la autenticación: agrega las columnas del PIN."""
    columnas = {f[1] for f in con.execute("PRAGMA table_info(socios)")}
    for col in ("pin_hash", "pin_sal"):
        if col not in columnas:
            con.execute(f"ALTER TABLE socios ADD COLUMN {col} TEXT")


def _asegurar_pines_demo(con: sqlite3.Connection) -> None:
    """Asigna (solo como hash) el PIN de demostración a los socios semilla que aún no tienen uno."""
    from . import autenticacion

    for numero in autenticacion.PINES_DEMO:
        fila = con.execute("SELECT pin_hash FROM socios WHERE numero=?", (numero,)).fetchone()
        if fila is not None and not fila["pin_hash"]:
            hash_pin, sal = autenticacion.credencial_demo(numero)
            con.execute("UPDATE socios SET pin_hash=?, pin_sal=? WHERE numero=?", (hash_pin, sal, numero))


def _cargar_semilla(con: sqlite3.Connection) -> None:
    hoy = config.hoy()
    for (lid, titulo, autor, estante, genero, sinopsis, n) in LIBROS:
        con.execute("INSERT INTO libros VALUES (?,?,?,?,?,?)",
                    (lid, titulo, autor, estante, genero, sinopsis))
        for e in range(1, n + 1):
            con.execute("INSERT INTO ejemplares (id, libro_id) VALUES (?,?)",
                        (f"L{lid:02d}-E{e}", lid))
    for (num, nombre, email, multa) in SOCIOS:
        con.execute("INSERT INTO socios (numero, nombre, email, multa_pendiente) VALUES (?,?,?,?)",
                    (num, nombre, email, multa))
    for (socio, lid, n_ej, hace_dias, renov) in PRESTAMOS_INICIALES:
        ej = f"L{lid:02d}-E{n_ej}"
        inicio = hoy - timedelta(days=hace_dias)
        vence = inicio + timedelta(days=config.DIAS_PRESTAMO * (1 + renov))
        con.execute(
            "INSERT INTO prestamos (ejemplar_id, socio_numero, fecha_prestamo, fecha_vencimiento, renovaciones)"
            " VALUES (?,?,?,?,?)", (ej, socio, inicio.isoformat(), vence.isoformat(), renov))
        con.execute("UPDATE ejemplares SET estado='prestado' WHERE id=?", (ej,))
    for (socio, lid, hace_dias) in LISTA_ESPERA_INICIAL:
        con.execute("INSERT INTO lista_espera (libro_id, socio_numero, fecha_solicitud) VALUES (?,?,?)",
                    (lid, socio, (hoy - timedelta(days=hace_dias)).isoformat()))


# ---------------------------------------------------------------------------
# Consultas de lectura
# ---------------------------------------------------------------------------
def _normalizar(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sin_tildes.lower().replace('"', "").replace("'", "").split())


def listar_libros() -> list[dict]:
    with conectar() as con:
        return [dict(r) for r in con.execute("SELECT * FROM libros ORDER BY id")]


def buscar_libro(titulo_o_id: str | int) -> dict | None:
    """Encuentra un libro por id o por título (sin importar tildes ni mayúsculas)."""
    texto = str(titulo_o_id).strip()
    libros = listar_libros()
    if texto.isdigit():
        return next((l for l in libros if l["id"] == int(texto)), None)
    buscado = _normalizar(texto)
    exacto = [l for l in libros if _normalizar(l["titulo"]) == buscado]
    if exacto:
        return exacto[0]
    parcial = [l for l in libros if buscado in _normalizar(l["titulo"])]
    return parcial[0] if len(parcial) == 1 else None


def obtener_socio(numero: str) -> dict | None:
    with conectar() as con:
        r = con.execute("SELECT * FROM socios WHERE numero=?", (str(numero).strip(),)).fetchone()
        return dict(r) if r else None


def prestamos_activos(numero_socio: str) -> list[dict]:
    with conectar() as con:
        filas = con.execute(
            """SELECT p.*, l.id AS libro_id, l.titulo FROM prestamos p
               JOIN ejemplares e ON e.id = p.ejemplar_id
               JOIN libros l ON l.id = e.libro_id
               WHERE p.socio_numero=? AND p.fecha_devolucion IS NULL
               ORDER BY p.fecha_vencimiento""", (numero_socio,))
        return [dict(f) for f in filas]


def ejemplares_de(libro_id: int) -> list[dict]:
    with conectar() as con:
        filas = con.execute(
            """SELECT e.*, p.fecha_vencimiento FROM ejemplares e
               LEFT JOIN prestamos p ON p.ejemplar_id = e.id AND p.fecha_devolucion IS NULL
               WHERE e.libro_id=? ORDER BY e.id""", (libro_id,))
        return [dict(f) for f in filas]


def lista_espera_de(libro_id: int, estados=("esperando", "notificado")) -> list[dict]:
    marcadores = ",".join("?" * len(estados))
    with conectar() as con:
        filas = con.execute(
            f"""SELECT le.*, s.nombre, s.email FROM lista_espera le
                JOIN socios s ON s.numero = le.socio_numero
                WHERE le.libro_id=? AND le.estado IN ({marcadores})
                ORDER BY le.fecha_solicitud, le.id""", (libro_id, *estados))
        return [dict(f) for f in filas]


def vista_socios() -> list[dict]:
    with conectar() as con:
        return [dict(f) for f in con.execute(
            """SELECT s.numero AS "N°", s.nombre AS Nombre, s.multa_pendiente AS "Multa $",
                      (SELECT COUNT(*) FROM prestamos p WHERE p.socio_numero=s.numero
                       AND p.fecha_devolucion IS NULL) AS "Préstamos activos"
               FROM socios s ORDER BY s.numero""")]


def vista_prestamos_activos() -> list[dict]:
    with conectar() as con:
        return [dict(f) for f in con.execute(
            """SELECT p.socio_numero AS Socio, l.titulo AS Libro, p.ejemplar_id AS Ejemplar,
                      p.fecha_vencimiento AS Vence, p.renovaciones AS Renov
               FROM prestamos p JOIN ejemplares e ON e.id=p.ejemplar_id JOIN libros l ON l.id=e.libro_id
               WHERE p.fecha_devolucion IS NULL ORDER BY p.fecha_vencimiento""")]


def vista_listas_espera() -> list[dict]:
    with conectar() as con:
        return [dict(f) for f in con.execute(
            """SELECT le.socio_numero AS Socio, l.titulo AS Libro, le.fecha_solicitud AS Desde,
                      le.estado AS Estado
               FROM lista_espera le JOIN libros l ON l.id=le.libro_id
               WHERE le.estado IN ('esperando','notificado') ORDER BY le.fecha_solicitud""")]


def esperas_del_socio(numero_socio: str) -> list[dict]:
    with conectar() as con:
        filas = con.execute(
            """SELECT le.*, l.titulo FROM lista_espera le JOIN libros l ON l.id = le.libro_id
               WHERE le.socio_numero=? AND le.estado IN ('esperando','notificado')""",
            (numero_socio,))
        return [dict(f) for f in filas]

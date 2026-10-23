"""Operaciones del negocio: lectura combinada y escrituras con reglas aplicadas.

Cada escritura vuelve a validar el reglamento (`reglas.py`) antes de tocar la
base de datos. Si el agente se equivoca e intenta algo prohibido, la operación
lo rechaza y le devuelve el motivo, para que el agente ajuste su plan.
Todas devuelven un dict con `ok` (bool) y `mensaje` (texto breve).
"""
from __future__ import annotations

from datetime import date

from . import config, db, reglas


def _fmt(d: date | str) -> str:
    d = date.fromisoformat(d) if isinstance(d, str) else d
    return d.strftime("%d-%m-%Y")


def _resolver(numero_socio: str, libro: str | int | None = None):
    """Valida que existan el socio y (opcionalmente) el libro."""
    socio = db.obtener_socio(numero_socio)
    if not socio:
        return None, None, {"ok": False, "mensaje": f"No existe un socio con el número {numero_socio}."}
    if libro is None:
        return socio, None, None
    lib = db.buscar_libro(libro)
    if not lib:
        return socio, None, {"ok": False, "mensaje": f"El libro '{libro}' no existe en el catálogo."}
    return socio, lib, None


# ---------------------------------------------------------------------------
# Lectura
# ---------------------------------------------------------------------------
def disponibilidad(libro: str | int) -> dict:
    lib = db.buscar_libro(libro)
    if not lib:
        return {"ok": False, "mensaje": f"El libro '{libro}' no existe en el catálogo."}
    ejemplares = db.ejemplares_de(lib["id"])
    disponibles = [e for e in ejemplares if e["estado"] == "disponible"]
    prestados = [e for e in ejemplares if e["estado"] == "prestado"]
    reservados = [e for e in ejemplares if e["estado"] == "reservado"]
    espera = db.lista_espera_de(lib["id"], estados=("esperando",))
    proxima = min((e["fecha_vencimiento"] for e in prestados if e["fecha_vencimiento"]), default=None)
    return {
        "ok": True,
        "libro_id": lib["id"], "titulo": lib["titulo"], "estante": lib["estante"],
        "total": len(ejemplares), "disponibles": len(disponibles),
        "prestados": len(prestados), "reservados": len(reservados),
        "personas_en_espera": len(espera),
        "proxima_devolucion": _fmt(proxima) if proxima else None,
    }


def ficha_socio(numero_socio: str) -> dict:
    socio, _, err = _resolver(numero_socio)
    if err:
        return err
    hoy = config.hoy()
    activos = db.prestamos_activos(socio["numero"])
    return {
        "ok": True,
        "numero": socio["numero"], "nombre": socio["nombre"], "email": socio["email"],
        "multa_pendiente": socio["multa_pendiente"],
        "prestamos_activos": [
            {"titulo": p["titulo"], "vence": _fmt(p["fecha_vencimiento"]),
             "vencido": date.fromisoformat(p["fecha_vencimiento"]) < hoy,
             "renovaciones": p["renovaciones"]}
            for p in activos
        ],
        "en_lista_espera": [
            {"titulo": e["titulo"], "estado": e["estado"]} for e in db.esperas_del_socio(socio["numero"])
        ],
    }


def elegibilidad(numero_socio: str) -> dict:
    socio, _, err = _resolver(numero_socio)
    if err:
        return err
    res = reglas.evaluar_elegibilidad(socio, db.prestamos_activos(socio["numero"]), config.hoy())
    return {"ok": True, **res}


# ---------------------------------------------------------------------------
# Escritura
# ---------------------------------------------------------------------------
def registrar_prestamo(numero_socio: str, libro: str | int) -> dict:
    """Préstamo atómico y serializable entre escritores SQLite.

    BEGIN IMMEDIATE obtiene el turno de escritura ANTES de comprobar préstamos
    activos y stock. Dos solicitudes concurrentes ya no pueden observar ambas
    el mismo ejemplar como disponible y confirmar dos préstamos.
    """
    socio, lib, err = _resolver(numero_socio, libro)
    if err:
        return err
    hoy = config.hoy()
    with db.conectar() as con:
        con.execute("BEGIN IMMEDIATE")
        activos = db.prestamos_activos(socio["numero"])
        if any(p["libro_id"] == lib["id"] for p in activos):
            return {"ok": False, "mensaje": f"El socio ya tiene prestado '{lib['titulo']}'."}
        evaluacion = reglas.evaluar_elegibilidad(socio, activos, hoy)
        if not evaluacion["puede_prestar"]:
            return {"ok": False, "mensaje": "Préstamo rechazado: " + "; ".join(evaluacion["motivos"]) + "."}

        ejemplares = db.ejemplares_de(lib["id"])
        elegido = next((e for e in ejemplares
                        if e["estado"] == "reservado" and e["reservado_para"] == socio["numero"]), None)
        if not elegido:
            espera = db.lista_espera_de(lib["id"], estados=("esperando",))
            otros_esperando = [e for e in espera if e["socio_numero"] != socio["numero"]]
            if not otros_esperando:
                elegido = next((e for e in ejemplares if e["estado"] == "disponible"), None)
        if not elegido:
            disp = disponibilidad(lib["id"])
            return {"ok": False, "sin_stock": True,
                    "mensaje": f"No hay ejemplares disponibles de '{lib['titulo']}'"
                               + (f"; la próxima devolución es el {disp['proxima_devolucion']}."
                                  if disp["proxima_devolucion"] else ".")}

        vence = reglas.calcular_vencimiento(hoy)
        if elegido["estado"] == "reservado":
            cambio = con.execute(
                "UPDATE ejemplares SET estado='prestado', reservado_para=NULL "
                "WHERE id=? AND estado='reservado' AND reservado_para=?",
                (elegido["id"], socio["numero"]))
        else:
            cambio = con.execute(
                "UPDATE ejemplares SET estado='prestado', reservado_para=NULL "
                "WHERE id=? AND estado='disponible'", (elegido["id"],))
        if cambio.rowcount != 1:
            return {"ok": False, "mensaje": "El ejemplar cambió de estado; vuelve a consultar disponibilidad."}
        con.execute(
            "INSERT INTO prestamos (ejemplar_id, socio_numero, fecha_prestamo, fecha_vencimiento)"
            " VALUES (?,?,?,?)", (elegido["id"], socio["numero"], hoy.isoformat(), vence.isoformat()))
        con.execute("UPDATE lista_espera SET estado='atendido' WHERE libro_id=? AND socio_numero=?"
                    " AND estado IN ('esperando','notificado')", (lib["id"], socio["numero"]))
    return {"ok": True, "titulo": lib["titulo"], "estante": lib["estante"], "ejemplar": elegido["id"],
            "fecha_vencimiento": _fmt(vence),
            "mensaje": f"Préstamo registrado: '{lib['titulo']}' (ejemplar {elegido['id']}, estante "
                       f"{lib['estante']}) a {socio['nombre']}. Debe devolverse el {_fmt(vence)}."}


def _prestamo_activo_de(socio: dict, lib: dict) -> dict | None:
    return next((p for p in db.prestamos_activos(socio["numero"]) if p["libro_id"] == lib["id"]), None)


def registrar_renovacion(numero_socio: str, libro: str | int) -> dict:
    """Renovación con bloqueo de escritor para no renovar dos veces en paralelo."""
    socio, lib, err = _resolver(numero_socio, libro)
    if err:
        return err
    with db.conectar() as con:
        con.execute("BEGIN IMMEDIATE")
        prestamo = _prestamo_activo_de(socio, lib)
        if not prestamo:
            return {"ok": False, "mensaje": f"{socio['nombre']} no tiene prestado '{lib['titulo']}'."}
        hay_espera = any(e["socio_numero"] != socio["numero"]
                         for e in db.lista_espera_de(lib["id"], estados=("esperando",)))
        ev = reglas.evaluar_renovacion(prestamo, hay_espera, socio["multa_pendiente"], config.hoy())
        if not ev["puede_renovar"]:
            return {"ok": False, "mensaje": "Renovación rechazada: " + "; ".join(ev["motivos"]) + "."}
        nuevo = reglas.calcular_vencimiento(date.fromisoformat(prestamo["fecha_vencimiento"]))
        cambiado = con.execute(
            "UPDATE prestamos SET fecha_vencimiento=?, renovaciones=renovaciones+1 "
            "WHERE id=? AND fecha_devolucion IS NULL AND renovaciones=?",
            (nuevo.isoformat(), prestamo["id"], prestamo["renovaciones"]))
        if cambiado.rowcount != 1:
            return {"ok": False, "mensaje": "El préstamo fue modificado; vuelve a consultar."}
    return {"ok": True, "titulo": lib["titulo"], "fecha_vencimiento": _fmt(nuevo),
            "mensaje": f"Renovación registrada: '{lib['titulo']}' ahora vence el {_fmt(nuevo)}."}


def registrar_devolucion(numero_socio: str, libro: str | int) -> dict:
    """Devolución atómica para no sumar dos veces una multa bajo concurrencia."""
    socio, lib, err = _resolver(numero_socio, libro)
    if err:
        return err
    hoy = config.hoy()
    with db.conectar() as con:
        con.execute("BEGIN IMMEDIATE")
        prestamo = _prestamo_activo_de(socio, lib)
        if not prestamo:
            return {"ok": False, "mensaje": f"{socio['nombre']} no tiene prestado '{lib['titulo']}'."}
        vence = date.fromisoformat(prestamo["fecha_vencimiento"])
        atraso = reglas.dias_de_atraso(vence, hoy)
        multa = reglas.calcular_multa(vence, hoy)
        siguiente = next(iter(db.lista_espera_de(lib["id"], estados=("esperando",))), None)

        cambiado = con.execute(
            "UPDATE prestamos SET fecha_devolucion=?, multa_generada=? "
            "WHERE id=? AND fecha_devolucion IS NULL",
            (hoy.isoformat(), multa, prestamo["id"]))
        if cambiado.rowcount != 1:
            return {"ok": False, "mensaje": "La devolución ya fue procesada; consulta los registros."}
        con.execute("UPDATE socios SET multa_pendiente = multa_pendiente + ? WHERE numero=?",
                    (multa, socio["numero"]))
        if siguiente:
            con.execute("UPDATE ejemplares SET estado='reservado', reservado_para=? WHERE id=?",
                        (siguiente["socio_numero"], prestamo["ejemplar_id"]))
            con.execute("UPDATE lista_espera SET estado='notificado' WHERE id=?", (siguiente["id"],))
        else:
            con.execute("UPDATE ejemplares SET estado='disponible' WHERE id=?", (prestamo["ejemplar_id"],))

    mensaje = f"Devolución registrada: '{lib['titulo']}'."
    if atraso:
        mensaje += f" Llegó con {atraso} día(s) de atraso: multa de ${multa:,}.".replace(",", ".")
    else:
        mensaje += " Sin atraso."
    if siguiente:
        mensaje += (f" El ejemplar quedó reservado para {siguiente['nombre']} (socio "
                    f"{siguiente['socio_numero']}), primero en lista de espera: debe ser notificado.")
    return {"ok": True, "titulo": lib["titulo"], "dias_atraso": atraso, "multa": multa,
            "siguiente_en_espera": ({"numero": siguiente["socio_numero"], "nombre": siguiente["nombre"]}
                                    if siguiente else None),
            "mensaje": mensaje}


def agregar_lista_espera(numero_socio: str, libro: str | int) -> dict:
    """Reserva turno de escritura antes de comprobar una espera duplicada."""
    socio, lib, err = _resolver(numero_socio, libro)
    if err:
        return err
    with db.conectar() as con:
        con.execute("BEGIN IMMEDIATE")
        if _prestamo_activo_de(socio, lib):
            return {"ok": False, "mensaje": f"{socio['nombre']} ya tiene prestado '{lib['titulo']}'."}
        espera = db.lista_espera_de(lib["id"], estados=("esperando", "notificado"))
        if any(e["socio_numero"] == socio["numero"] for e in espera):
            return {"ok": False, "mensaje": f"{socio['nombre']} ya está en la lista de espera de '{lib['titulo']}'."}
        if disponibilidad(lib["id"])["disponibles"] > 0 and not espera:
            return {"ok": False, "mensaje": f"Hay ejemplares disponibles de '{lib['titulo']}': "
                                            "corresponde registrar un préstamo, no una espera."}
        con.execute("INSERT INTO lista_espera (libro_id, socio_numero, fecha_solicitud) VALUES (?,?,?)",
                    (lib["id"], socio["numero"], config.hoy().isoformat()))
        posicion = len([e for e in espera if e["estado"] == "esperando"]) + 1
    return {"ok": True, "titulo": lib["titulo"], "posicion": posicion,
            "mensaje": f"{socio['nombre']} quedó en la posición {posicion} de la lista de espera "
                       f"de '{lib['titulo']}'."}

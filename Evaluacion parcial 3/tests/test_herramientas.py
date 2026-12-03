"""Pruebas de las 10 herramientas, invocadas igual que las invoca el agente.
Cada prueba corresponde a un escenario del flujo de atención."""
import json

from rayen import correo, herramientas as h


def llamar(herramienta, **kwargs):
    return json.loads(herramienta.invoke(kwargs))


def test_hay_12_herramientas_en_3_familias():
    assert len(h.HERRAMIENTAS_CONSULTA) == 3
    assert len(h.HERRAMIENTAS_ESCRITURA) == 6
    assert len(h.HERRAMIENTAS_RAZONAMIENTO) == 3


def test_solo_operaciones_tiene_herramientas_que_escriben_en_sqlite():
    """Arquitectura jerárquica: de los 4 grupos por agente, solo Operaciones puede
    mutar la base de datos de préstamos. Recepción, Elegibilidad y Notificaciones son
    de solo lectura (o escriben fuera de SQLite, como el correo)."""
    escritura_sqlite = {"registrar_prestamo", "registrar_renovacion",
                        "registrar_devolucion", "agregar_lista_espera"}
    assert {t.name for t in h.HERRAMIENTAS_OPERACIONES} == escritura_sqlite
    otros_grupos = h.HERRAMIENTAS_RECEPCION + h.HERRAMIENTAS_ELEGIBILIDAD + h.HERRAMIENTAS_NOTIFICACIONES
    assert escritura_sqlite.isdisjoint({t.name for t in otros_grupos})


# ---------------- Consulta ----------------
def test_buscar_catalogo_semantico():
    res = llamar(h.buscar_catalogo, consulta="libro de terror con cuevas", cantidad=2)
    assert res[0]["titulo"] == "Manual del Miedo"
    assert "disponibles" in res[0]


def test_consultar_socio_inexistente():
    assert llamar(h.consultar_socio, numero_socio="9999")["ok"] is False


def test_disponibilidad_por_titulo_sin_tildes():
    d = llamar(h.consultar_disponibilidad, libro="el eco del silencio")
    assert d["disponibles"] == 0 and d["proxima_devolucion"] == "23-10-2026"


# ---------------- Escenario 1: disponible -> préstamo ----------------
def test_prestamo_exitoso():
    r = llamar(h.registrar_prestamo, numero_socio="1001", libro="La Última Frontera")
    assert r["ok"] and r["fecha_vencimiento"] == "01-11-2026"


# ---------------- Escenario 2: prestado -> lista de espera ----------------
def test_sin_stock_y_lista_de_espera():
    r = llamar(h.registrar_prestamo, numero_socio="1001", libro="El Eco del Silencio")
    assert not r["ok"] and r["sin_stock"]
    e = llamar(h.agregar_lista_espera, numero_socio="1001", libro="El Eco del Silencio")
    assert e["ok"] and e["posicion"] == 1


def test_no_permite_espera_si_hay_stock():
    assert not llamar(h.agregar_lista_espera, numero_socio="1001", libro="Raíces de Cobre")["ok"]


# ---------------- Escenario 3: libro inexistente ----------------
def test_libro_inexistente():
    r = llamar(h.registrar_prestamo, numero_socio="1001", libro="Cien años de soledad")
    assert not r["ok"] and "no existe" in r["mensaje"]


# ---------------- Escenario 4: socio bloqueado ----------------
def test_socio_con_multa_no_puede_prestar():
    assert not llamar(h.evaluar_elegibilidad, numero_socio="1005")["puede_prestar"]
    assert not llamar(h.registrar_prestamo, numero_socio="1005", libro="Raíces de Cobre")["ok"]


def test_socio_en_limite_no_puede_prestar():
    r = llamar(h.registrar_prestamo, numero_socio="1004", libro="Raíces de Cobre")
    assert not r["ok"] and "máximo" in r["mensaje"]


# ---------------- Escenario 5: renovación ----------------
def test_renovacion_exitosa_y_solo_una_vez():
    r = llamar(h.registrar_renovacion, numero_socio="1001", libro="Algoritmos del Alma")
    assert r["ok"] and r["fecha_vencimiento"] == "07-11-2026"
    assert not llamar(h.registrar_renovacion, numero_socio="1001", libro="Algoritmos del Alma")["ok"]


def test_renovacion_rechazada_por_lista_de_espera():
    r = llamar(h.registrar_renovacion, numero_socio="1004", libro="El Último Faro")
    assert not r["ok"] and "espera" in r["mensaje"]


# ---------------- Escenario 6: devolución ----------------
def test_devolucion_con_atraso_genera_multa():
    r = llamar(h.registrar_devolucion, numero_socio="1002", libro="Manual del Miedo")
    assert r["ok"] and r["dias_atraso"] == 6 and r["multa"] == 1200
    assert llamar(h.consultar_socio, numero_socio="1002")["multa_pendiente"] == 1200


def test_devolucion_reserva_para_el_siguiente_en_espera():
    llamar(h.agregar_lista_espera, numero_socio="1001", libro="El Eco del Silencio")
    r = llamar(h.registrar_devolucion, numero_socio="1003", libro="El Eco del Silencio")
    assert r["siguiente_en_espera"]["numero"] == "1001"
    # otro socio no puede llevarse el ejemplar reservado...
    assert not llamar(h.registrar_prestamo, numero_socio="1003", libro="El Eco del Silencio")["ok"]
    # ...pero la persona en espera sí
    assert llamar(h.registrar_prestamo, numero_socio="1001", libro="El Eco del Silencio")["ok"]


# ---------------- Correo y razonamiento ----------------
def test_enviar_correo_crea_eml():
    r = llamar(h.enviar_correo, numero_socio="1001", asunto="Confirmación de préstamo", cuerpo="Hola Ana")
    assert r["ok"]
    bandeja = correo.listar_bandeja()
    assert len(bandeja) == 1 and "ana.torres" in bandeja[0]["para"]


def test_calcular_fechas():
    assert llamar(h.calcular_fechas)["vencimiento_prestamo_nuevo"] == "01-11-2026"
    r = llamar(h.calcular_fechas, fecha_vencimiento="12-10-2026")
    assert r["dias_atraso"] == 6 and r["multa_estimada"] == 1200

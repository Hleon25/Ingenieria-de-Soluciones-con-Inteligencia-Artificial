"""Autenticación con PIN: hashing, bloqueo, migración y control de acceso en las herramientas."""
import json
import sqlite3

import pytest
from langchain_core.messages import AIMessage

from rayen import agente as ag
from rayen import autenticacion, db, seguridad
from rayen import observabilidad as obs
from rayen import herramientas as h
from tests.test_agente import ModeloGuionado, llamada


@pytest.fixture(autouse=True)
def limpiar_intentos():
    autenticacion.reiniciar_intentos()
    yield
    autenticacion.reiniciar_intentos()


def test_el_pin_se_guarda_solo_como_hash():
    con = db.conectar()
    fila = con.execute("SELECT pin_hash, pin_sal FROM socios WHERE numero='1001'").fetchone()
    con.close()
    assert fila["pin_hash"] and fila["pin_sal"] and "4821" not in fila["pin_hash"]
    assert autenticacion.hashear_pin("4821", fila["pin_sal"]) == fila["pin_hash"]


def test_login_correcto_e_incorrecto(entorno):
    assert autenticacion.verificar("1001", "4821") == {"ok": True, "numero": "1001"}
    malo = autenticacion.verificar("1001", "0000")
    assert not malo["ok"] and malo["mensaje"] == autenticacion.verificar("9999", "1234")["mensaje"]  # no revela si existe
    registros = [f["evento"] for f in obs.leer_jsonl(seguridad.ruta_auditoria())]
    assert "login_ok" in registros and "login_fallido" in registros
    assert "4821" not in json.dumps(obs.leer_jsonl(seguridad.ruta_auditoria()))


def test_bloqueo_tras_intentos_fallidos(entorno):
    for _ in range(autenticacion.MAX_INTENTOS):
        autenticacion.verificar("1002", "0000")
    r = autenticacion.verificar("1002", "3157")  # aun con el PIN correcto, está bloqueado
    assert not r["ok"] and "Demasiados intentos" in r["mensaje"]
    assert autenticacion.verificar("1001", "4821")["ok"]  # otro socio no se ve afectado


def test_migracion_agrega_columnas_a_una_base_antigua(entorno):
    """Simula una base creada antes de la autenticación (socios sin columnas de PIN)."""
    con = sqlite3.connect(db.config.db_path())
    con.execute("ALTER TABLE socios DROP COLUMN pin_hash")
    con.execute("ALTER TABLE socios DROP COLUMN pin_sal")
    con.commit()
    con.close()
    db.inicializar()  # migra: agrega columnas y asigna los PIN de demostración
    assert autenticacion.verificar("1001", "4821")["ok"]
    assert len(db.vista_socios()) == 5  # los datos existentes se conservan


def _con_auth(monkeypatch):
    monkeypatch.setenv("RAYEN_AUTENTICACION", "1")


def test_sin_sesion_las_herramientas_con_socio_se_deniegan(entorno, monkeypatch):
    _con_auth(monkeypatch)
    sol = obs.iniciar_solicitud("t", "x", socio_autenticado=None)
    r = json.loads(h.consultar_socio.invoke({"numero_socio": "1001"}))
    assert r["ok"] is False and "iniciado sesión" in r["mensaje"]
    obs.finalizar_solicitud(sol)
    assert any(f["evento"] == "acceso_denegado" for f in obs.leer_jsonl(seguridad.ruta_auditoria()))


def test_con_sesion_solo_se_accede_al_propio_socio(entorno, monkeypatch):
    _con_auth(monkeypatch)
    sol = obs.iniciar_solicitud("t", "x", socio_autenticado="1001")
    propio = json.loads(h.consultar_socio.invoke({"numero_socio": "1001"}))
    ajeno = json.loads(h.consultar_socio.invoke({"numero_socio": "1005"}))
    prestamo_ajeno = json.loads(h.registrar_prestamo.invoke({"numero_socio": "1005", "libro": "La Última Frontera"}))
    obs.finalizar_solicitud(sol)
    assert propio["ok"] is True and "multa_pendiente" in propio
    assert ajeno["ok"] is False and "propio número" in ajeno["mensaje"] and "multa_pendiente" not in ajeno
    assert prestamo_ajeno["ok"] is False and not db.prestamos_activos("1005")


def test_enviar_correo_al_siguiente_en_espera_sigue_permitido(entorno, monkeypatch):
    _con_auth(monkeypatch)
    sol = obs.iniciar_solicitud("t", "x", socio_autenticado="1003")
    r = json.loads(h.enviar_correo.invoke({"numero_socio": "1001", "asunto": "Disponible", "cuerpo": "Tu libro"}))
    obs.finalizar_solicitud(sol)
    assert r["ok"] is True


def test_sin_autenticacion_requerida_todo_funciona_como_antes(entorno, monkeypatch):
    monkeypatch.delenv("RAYEN_AUTENTICACION", raising=False)
    sol = obs.iniciar_solicitud("t", "x")
    assert json.loads(h.consultar_socio.invoke({"numero_socio": "1005"}))["ok"] is True
    obs.finalizar_solicitud(sol)


def test_supervisor_determinista_solo_opera_para_el_socio_autenticado(entorno, monkeypatch):
    _con_auth(monkeypatch)
    agente = ag.crear_agente(llm=ModeloGuionado(guion=[AIMessage("¿Procedo?")] * 3))
    # Sin sesión: aunque el mensaje diga "soy 1002", no se ejecuta la devolución
    ev = list(ag.ejecutar_turno(agente, "a1", "Soy 1002, vengo a devolver Manual del Miedo."))
    assert not any(e["tipo"] == "resultado" and e["nombre"] == "registrar_devolucion" for e in ev)
    assert any(p["titulo"] == "Manual del Miedo" for p in db.prestamos_activos("1002"))
    # Con sesión del socio 1002: sí
    ev = list(ag.ejecutar_turno(agente, "a2", "Vengo a devolver Manual del Miedo.", socio_autenticado="1002"))
    assert any(e["tipo"] == "resultado" and e["nombre"] == "registrar_devolucion" for e in ev)
    # Con sesión de OTRO socio: la herramienta se niega aunque el mensaje nombre a 1002
    db.inicializar(reiniciar=True)
    ev = list(ag.ejecutar_turno(agente, "a3", "Soy 1002, vengo a devolver Manual del Miedo.", socio_autenticado="1001"))
    assert any(p["titulo"] == "Manual del Miedo" for p in db.prestamos_activos("1002"))


def test_el_prompt_informa_el_socio_autenticado(entorno, monkeypatch):
    _con_auth(monkeypatch)
    sol = obs.iniciar_solicitud("t", "x", socio_autenticado="1001")
    assert "socio autenticado en esta sesión = 1001" in ag.construir_prompt_supervisor()
    obs.finalizar_solicitud(sol)
    sol = obs.iniciar_solicitud("t", "x")
    assert "= NINGUNO" in ag.construir_prompt_supervisor()
    obs.finalizar_solicitud(sol)

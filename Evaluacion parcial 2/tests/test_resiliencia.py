"""Regresión de concurrencia y fallos. No hace llamadas externas a OpenAI."""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from rayen import db, diagnostico, operaciones


def test_dos_prestamos_simultaneos_mismo_socio_y_titulo():
    inicio = Barrier(2)

    def intentar():
        inicio.wait(timeout=5)
        return operaciones.registrar_prestamo("1001", "La Última Frontera")

    with ThreadPoolExecutor(max_workers=2) as piscina:
        futuros = [piscina.submit(intentar) for _ in range(2)]
        resultados = [f.result(timeout=25) for f in futuros]

    assert sum(bool(r["ok"]) for r in resultados) == 1
    assert len([p for p in db.prestamos_activos("1001") if p["titulo"] == "La Última Frontera"]) == 1
    assert operaciones.disponibilidad("La Última Frontera")["disponibles"] == 1


def test_dos_inscripciones_simultaneas_espera_mismo_socio():
    inicio = Barrier(2)

    def intentar():
        inicio.wait(timeout=5)
        return operaciones.agregar_lista_espera("1001", "El Eco del Silencio")

    with ThreadPoolExecutor(max_workers=2) as piscina:
        futuros = [piscina.submit(intentar) for _ in range(2)]
        resultados = [f.result(timeout=25) for f in futuros]

    assert sum(bool(r["ok"]) for r in resultados) == 1
    assert len([e for e in db.lista_espera_de(1) if e["socio_numero"] == "1001"]) == 1


def test_error_informa_prestamo_confirmado_antes_de_fallar():
    eventos = [{"tipo": "herramienta", "nombre": "registrar_prestamo", "args": {}},
               {"tipo": "resultado", "nombre": "registrar_prestamo",
                "contenido": json.dumps({"ok": True, "titulo": "La Última Frontera"})}]
    informe = diagnostico.resumir_fallo(eventos)
    assert "registrar_prestamo" in informe and "La Última Frontera" in informe
    assert "No repitas" in informe


def test_error_con_escritura_incierta_no_inventa_exito():
    eventos = [{"tipo": "herramienta", "nombre": "registrar_devolucion", "args": {}}]
    informe = diagnostico.resumir_fallo(eventos)
    assert "no se recibió su resultado" in informe
    assert "confirmadas" not in informe


def test_dos_devoluciones_simultaneas_no_duplican_multa():
    inicio = Barrier(2)

    def devolver():
        inicio.wait(timeout=5)
        return operaciones.registrar_devolucion("1002", "Manual del Miedo")

    with ThreadPoolExecutor(max_workers=2) as piscina:
        futuros = [piscina.submit(devolver) for _ in range(2)]
        resultados = [f.result(timeout=25) for f in futuros]

    assert sum(bool(r["ok"]) for r in resultados) == 1
    assert db.obtener_socio("1002")["multa_pendiente"] == 1200
    assert not any(p["titulo"] == "Manual del Miedo" for p in db.prestamos_activos("1002"))


def test_dos_renovaciones_simultaneas_aplican_una_sola():
    inicio = Barrier(2)

    def renovar():
        inicio.wait(timeout=5)
        return operaciones.registrar_renovacion("1001", "Algoritmos del Alma")

    with ThreadPoolExecutor(max_workers=2) as piscina:
        futuros = [piscina.submit(renovar) for _ in range(2)]
        resultados = [f.result(timeout=25) for f in futuros]

    assert sum(bool(r["ok"]) for r in resultados) == 1
    prestamo = next(p for p in db.prestamos_activos("1001") if p["titulo"] == "Algoritmos del Alma")
    assert prestamo["renovaciones"] == 1


def test_reintento_manual_despues_de_escritura_no_duplica_prestamo():
    """Equivale a repetir la solicitud después de que la API falló al responder."""
    primero = operaciones.registrar_prestamo("1001", "La Última Frontera")
    repetido = operaciones.registrar_prestamo("1001", "La Última Frontera")
    assert primero["ok"] is True and repetido["ok"] is False
    assert len([p for p in db.prestamos_activos("1001") if p["titulo"] == "La Última Frontera"]) == 1


def test_error_sin_operacion_no_afirma_que_se_escribio():
    informe = diagnostico.resumir_fallo([{"tipo": "herramienta", "nombre": "buscar_catalogo"}])
    assert "No se observó una escritura confirmada" in informe

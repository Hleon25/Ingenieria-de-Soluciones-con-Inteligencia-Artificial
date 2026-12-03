from rayen import analisis_logs as al
from rayen import observabilidad as obs


def test_analisis_detecta_sin_fin_errores_y_spans(entorno):
    s = obs.iniciar_solicitud("h", "hola")
    with obs.span("llm:supervisor"):
        pass
    obs.registrar_error("rate_limit_429")
    obs.finalizar_solicitud(s, "error")
    obs.iniciar_solicitud("h2", "x")  # nunca se cierra
    r = al.analizar()
    assert r["errores"] == {"rate_limit_429": 1} and len(r["sin_fin"]) == 1
    textos = " ".join(h["hallazgo"] for h in al.hallazgos(r))
    assert "rate_limit_429" in textos and "sin línea FIN" in textos
    assert "| Hallazgo |" in al.a_markdown(r)

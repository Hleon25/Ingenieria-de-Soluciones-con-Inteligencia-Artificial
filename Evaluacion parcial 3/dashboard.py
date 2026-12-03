"""Dashboard de monitoreo del agente Rayen (IE4).

Lee los JSONL de ``data/observabilidad/`` y muestra, con título, unidades y una
conclusión por gráfico: latencia p50/p95, errores en el tiempo, tokens por
solicitud, precisión por tipo de pregunta, guardrails y spans.

Ejecutar:  streamlit run dashboard.py
"""
import pandas as pd
import streamlit as st

from rayen import analisis_logs, kpis
from rayen import observabilidad as obs

st.set_page_config(page_title="Rayen · Observabilidad", page_icon="📈", layout="wide")
st.title("📈 Observabilidad del agente · Biblioteca Rayen")
st.caption("Fuente: data/observabilidad/*.jsonl · actualiza con el botón de recarga de Streamlit (R).")

sols = pd.DataFrame(obs.leer_jsonl(obs.ruta_solicitudes()))
spans = pd.DataFrame(obs.leer_jsonl(obs.ruta_spans()))
evals = obs.leer_jsonl(obs.carpeta() / "evaluacion.jsonl")

if sols.empty:
    st.info("Aún no hay solicitudes registradas. Usa la app (`streamlit run app.py`) o "
            "`python scripts/evaluar_agente.py` para generar datos.")
    st.stop()

sols["ts"] = pd.to_datetime(sols["ts"])
sols["tokens_total"] = sols["tokens_entrada"] + sols["tokens_salida"]
categorias = sorted(sols["categoria"].unique())
elegidas = st.sidebar.multiselect("Categoría de la solicitud", categorias, default=categorias)
sols = sols[sols["categoria"].isin(elegidas)]
st.sidebar.caption(f"Rango: {sols['ts'].min():%d-%m %H:%M} → {sols['ts'].max():%d-%m %H:%M}")

lat = sols["latencia_s"].tolist()
c = st.columns(5)
c[0].metric("Solicitudes", len(sols))
c[1].metric("Latencia p50 (s)", f"{obs.percentil(lat, 50):.2f}")
c[2].metric("Latencia p95 (s)", f"{obs.percentil(lat, 95):.2f}")
c[3].metric("Tasa de error", f"{(sols['estado'] == 'error').mean():.0%}")
c[4].metric("Tokens por solicitud (media)", f"{sols['tokens_total'].mean():.0f}")

t0, t1, t2, t3, t4, t5 = st.tabs(["🎯 KPI SMART", "⏱️ Latencia", "❗ Errores y guardrails", "🔤 Tokens y recursos",
                                  "✅ Precisión y consistencia", "🧵 Spans"])

with t0:
    hist = kpis.historial()
    if not hist:
        st.info("Ejecuta `python scripts/evaluar_agente.py --ampliado` para calcular los KPI.")
    else:
        ult = hist[-1]
        st.caption(f"Última evaluación: **{ult['etiqueta']}** · metas SMART fijadas en rayen/kpis.py")
        cols = st.columns(len(ult["kpis"]))
        for col, k in zip(cols, ult["kpis"]):
            meta = f"{k['operador']} {k['meta']:g} {k['unidad']}"
            col.metric(f"{k['id']} · {k['nombre']}", f"{k['valor']:g} {k['unidad']}",
                       delta=("Cumple · meta " if k["cumple"] else "No cumple · meta ") + meta,
                       delta_color="normal" if k["cumple"] else "inverse")
        st.subheader("Evolución del cumplimiento por evaluación")
        tabla = [{"evaluación": h["etiqueta"], **{x["id"]: f"{'✅' if x['cumple'] else '❌'} {x['valor']:g} {x['unidad']}" for x in h["kpis"]}} for h in hist]
        st.dataframe(tabla, hide_index=True, use_container_width=True)
        st.caption("Conclusión: un KPI en rojo señala qué mejora priorizar; el detalle SMART está en docs/KPIS_SMART.md.")

with t1:
    st.subheader("Latencia por solicitud (segundos)")
    st.line_chart(sols.set_index("ts")["latencia_s"], y_label="segundos")
    st.caption("Conclusión: el promedio oculta la cola; compara p50 y p95 de arriba. Picos = solicitudes con reintentos o prompts largos.")
    por_cat = sols.groupby("categoria")["latencia_s"].agg(
        p50=lambda s: obs.percentil(s.tolist(), 50), p95=lambda s: obs.percentil(s.tolist(), 95))
    st.subheader("p50 y p95 por categoría de consulta (s)")
    st.bar_chart(por_cat, y_label="segundos")

with t2:
    st.subheader("Estado de las solicitudes")
    st.bar_chart(sols["estado"].value_counts(), y_label="solicitudes")
    errs = sols.explode("errores").dropna(subset=["errores"])
    st.subheader("Errores por tipo (frecuencia)")
    if errs.empty:
        st.success("Sin errores registrados en el rango seleccionado.")
    else:
        st.bar_chart(errs["errores"].value_counts(), y_label="ocurrencias")
        st.subheader("Errores en el tiempo (por minuto)")
        st.line_chart(errs.set_index("ts").resample("1min").size(), y_label="errores/min")
    st.subheader("Rechazos de guardrails por tipo")
    g = sols["guardrail"].dropna().value_counts()
    st.bar_chart(g, y_label="rechazos") if not g.empty else st.caption("Ningún guardrail activado.")

with t3:
    st.subheader("Tokens por solicitud (entrada y salida)")
    st.bar_chart(sols.set_index("id")[["tokens_entrada", "tokens_salida"]], y_label="tokens")
    st.caption("Conclusión: las solicitudes con más tokens son las que más cuestan y más se acercan al límite de cuota (TPM).")
    st.subheader("CPU por solicitud (s) y memoria pico (KB)")
    st.dataframe(sols[["id", "categoria", "cpu_s", "memoria_pico_kb", "llamadas_llm", "llamadas_herramientas"]],
                 hide_index=True, use_container_width=True)

with t4:
    if not evals:
        st.info("Ejecuta `python scripts/evaluar_agente.py` para ver precisión y consistencia.")
    else:
        ult = evals[-1]
        st.caption(f"Última evaluación: {ult['fecha']} · modelo {ult['modelo']}")
        res = ult["resumen"]
        k = st.columns(3)
        k[0].metric("Precisión global", f"{res['precision_global']:.0%}")
        k[1].metric("Consistencia media", "—" if res["consistencia_media"] is None else f"{res['consistencia_media']:.0%}")
        k[2].metric("Casos", res["casos"])
        st.subheader("Precisión por tipo de pregunta (%)")
        st.bar_chart(pd.Series(res["precision_por_categoria"]) * 100, y_label="% de casos correctos")
        if ult["consistencia"]:
            st.subheader("Consistencia por caso (1 = misma decisión ante reformulaciones)")
            st.bar_chart(pd.Series({k: v["consistencia"] for k, v in ult["consistencia"].items()}))
        fallos = [c for c in ult["casos"] if not c["ok"]]
        st.subheader(f"Casos fallidos ({len(fallos)})")
        st.dataframe(pd.DataFrame(fallos)[["caso", "categoria", "mensaje", "fallas"]] if fallos else pd.DataFrame(),
                     hide_index=True, use_container_width=True)
        if len(evals) > 1:
            st.subheader("Evolución de la precisión entre evaluaciones")
            st.line_chart(pd.Series([e["resumen"]["precision_global"] for e in evals],
                                    index=[e["fecha"] for e in evals]))

with t5:
    if spans.empty:
        st.info("Sin spans registrados.")
    else:
        st.subheader("Duración media por span (s) — el más largo es el cuello de botella")
        st.bar_chart(spans.groupby("nombre")["duracion_s"].mean().sort_values(ascending=False), y_label="segundos")
        st.subheader("Hallazgos → mejora → métrica")
        st.dataframe(pd.DataFrame(analisis_logs.hallazgos(analisis_logs.analizar())), hide_index=True,
                     use_container_width=True)

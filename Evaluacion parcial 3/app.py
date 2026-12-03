"""Interfaz Streamlit del agente de la Biblioteca "Rayen".

Izquierda: chat con el bibliotecario virtual.
Derecha: "cocina abierta" — lo que el agente hace por dentro en cada turno
(plan, herramientas, memoria recuperada), la bandeja de correos simulados y
el estado de la base de datos.

Ejecutar:  streamlit run app.py
"""
import json
import logging
import uuid
from html import escape

import streamlit as st

from rayen import agente as ag
from rayen import autenticacion, checkpoint, config, correo, db, memoria, diagnostico, observabilidad

st.set_page_config(page_title="Biblioteca Rayen · Agente", page_icon="📚", layout="wide")

st.markdown("""
<style>
  .block-container {padding-top: 1.6rem;}
  .paso {border-left: 3px solid #8a6d3b; padding: .25rem .7rem; margin: .35rem 0;
         background: rgba(138,109,59,.08); border-radius: 0 6px 6px 0; font-size: .92rem;}
  .paso.plan {border-color: #2e7d6b; background: rgba(46,125,107,.09);}
  .paso.mem  {border-color: #5a5fc4; background: rgba(90,95,196,.09);}
  .paso.deleg {border-color: #8a3fc4; background: rgba(138,63,196,.09);}
  .paso.ok   {border-color: #3c8d3c;}
  .paso.err  {border-color: #c0392b; background: rgba(192,57,43,.08);}
  .etq {font-size: .72rem; letter-spacing: .06em; text-transform: uppercase; opacity: .75;}
</style>
""", unsafe_allow_html=True)

FAMILIA = {
    "buscar_catalogo": "consulta", "consultar_disponibilidad": "consulta", "consultar_socio": "consulta",
    "registrar_prestamo": "escritura", "registrar_renovacion": "escritura",
    "registrar_devolucion": "escritura", "agregar_lista_espera": "escritura",
    "enviar_correo": "escritura", "guardar_memoria": "escritura (memoria)",
    "evaluar_elegibilidad": "razonamiento", "calcular_fechas": "razonamiento",
}

ESCENARIOS = {
    "Préstamo disponible (Ana)": "Hola, soy la socia 1001. Quiero llevarme La Última Frontera.",
    "Libro prestado → espera (Ana)": "Soy 1001 y quiero pedir El Eco del Silencio.",
    "Libro inexistente": "¿Tienen Cien años de soledad? Me gusta el realismo mágico.",
    "Socio con multa (Elena)": "Soy la socia 1005, quiero llevarme Raíces de Cobre.",
    "Límite de préstamos (Diego)": "Soy el socio 1004, quiero pedir Manual del Miedo y renovar El Último Faro.",
    "Devolución con atraso (Bruno)": "Soy 1002, vengo a devolver Manual del Miedo.",
    "Devolución con espera (Carla)": "Soy la socia 1003 y vengo a devolver El Eco del Silencio.",
    "Renovación (Ana)": "Soy 1001, ¿puedo renovar Algoritmos del Alma?",
    "Recomendación + memoria": "Soy 1001. Me encanta la ciencia ficción espacial, ¿qué me recomiendas?",
}


# ---------------------------------------------------------------------------
# Estado de la sesión
# ---------------------------------------------------------------------------
def nuevo_hilo():
    st.session_state.thread_id = str(uuid.uuid4())[:8]
    st.session_state.chat = []
    st.session_state.eventos = []


faltan_keys = config.credenciales_faltantes()
if faltan_keys:
    st.error("Faltan variables en el archivo .env: **" + ", ".join(faltan_keys) + "**. "
             "Copia `.env.example` como `.env`, completa tus keys y vuelve a ejecutar `streamlit run app.py`.")
    st.stop()

if "agente" not in st.session_state:
    db.inicializar()
    observabilidad.purgar_registros()  # política de retención (RAYEN_RETENCION_DIAS)
    st.session_state.agente = ag.crear_agente()
    nuevo_hilo()

# ---------------------------------------------------------------------------
# Barra lateral
# ---------------------------------------------------------------------------
with st.sidebar:
    st.title("📚 Biblioteca Rayen")
    st.caption("Agente de atención de préstamos · EP3 ISY0101 · observable")
    st.markdown(f"**Modelo:** `{config.modelo_llm()}`  \n"
                f"**Proveedor:** `{config.proveedor_llm()}`  \n"
                f"**Embeddings:** `{config.modelo_embeddings()}`  \n"
                f"**Hoy:** {config.hoy():%d-%m-%Y} · **Conversación:** `{st.session_state.thread_id}`")

    st.caption("📈 Métricas: `streamlit run dashboard.py` · 🧾 Logs: data/observabilidad/")
    if autenticacion.requerida():
        st.divider()
        st.markdown("**🔐 Sesión del socio**")
        if st.session_state.get("socio_auth"):
            st.success(f"Sesión iniciada: socio {st.session_state.socio_auth}")
            if st.button("Cerrar sesión", use_container_width=True):
                st.session_state.socio_auth = None
                nuevo_hilo()
                st.rerun()
        else:
            with st.form("login", clear_on_submit=True):
                num = st.text_input("Número de socio")
                pin = st.text_input("PIN", type="password", max_chars=8,
                                    help="El PIN se ingresa solo aquí, nunca en el chat.")
                if st.form_submit_button("Iniciar sesión", use_container_width=True):
                    r = autenticacion.verificar(num, pin)
                    if r["ok"]:
                        st.session_state.socio_auth = r["numero"]
                        nuevo_hilo()
                        st.rerun()
                    else:
                        st.error(r["mensaje"])
        st.divider()
    if st.button("Nueva conversación", use_container_width=True,
                 help="Borra la memoria de corto plazo. La de largo plazo se conserva."):
        nuevo_hilo()
        st.rerun()
    if st.button("Reiniciar demo", use_container_width=True,
                 help="Restaura la base de datos, vacía los correos y borra la memoria de largo plazo."):
        db.inicializar(reiniciar=True)
        correo.vaciar_bandeja()
        memoria.borrar_todo()
        checkpoint.vaciar()
        st.session_state.agente = ag.crear_agente()
        nuevo_hilo()
        st.rerun()

    st.divider()
    st.markdown("**Escenarios de prueba**")
    for nombre, texto in ESCENARIOS.items():
        if st.button(nombre, use_container_width=True):
            st.session_state.pendiente = texto


# ---------------------------------------------------------------------------
# Render de eventos ("cocina abierta")
# ---------------------------------------------------------------------------
def render_evento(e, contenedor):
    if e["tipo"] == "delegacion":
        args = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in e["args"].items())
        contenedor.markdown(f'<div class="paso deleg"><span class="etq">Delegó en · '
                            f'{escape(e["agente"].capitalize())}</span><br><code>{escape(args)}</code></div>',
                            unsafe_allow_html=True)
    elif e["tipo"] == "guardrail":
        contenedor.markdown(f'<div class="paso err"><span class="etq">Guardrail · {escape(e["categoria"])}</span><br>'
                            f'Solicitud bloqueada antes de llegar al modelo.</div>', unsafe_allow_html=True)
    elif e["tipo"] == "reintento":
        contenedor.markdown(f'<div class="paso err"><span class="etq">Reintento {e["intento"]}</span><br>'
                            f'Proveedor limitado ({escape(e["causa"])}); se reintenta en {e["espera_s"]:.0f} s.</div>',
                            unsafe_allow_html=True)
    elif e["tipo"] == "error":
        contenedor.markdown(f'<div class="paso err"><span class="etq">Error del proveedor</span><br>'
                            f'{escape(e["mensaje"])}</div>', unsafe_allow_html=True)
    elif e["tipo"] == "plan":
        pasos = "".join(f"<li>{escape(str(p))}</li>" for p in e["pasos"])
        contenedor.markdown(f'<div class="paso plan"><span class="etq">Plan</span><ol>{pasos}</ol></div>',
                            unsafe_allow_html=True)
    elif e["tipo"] == "memoria":
        notas = "<br>".join(f"• {escape(str(r['nota']))}" for r in e["recuerdos"]) or "Sin recuerdos previos."
        contenedor.markdown(f'<div class="paso mem"><span class="etq">Memoria largo plazo · socio '
                            f'{escape(str(e["socio"]))}</span><br>{notas}</div>', unsafe_allow_html=True)
    elif e["tipo"] == "herramienta":
        args = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in e["args"].items())
        contenedor.markdown(f'<div class="paso"><span class="etq">Herramienta · '
                            f'{escape(FAMILIA.get(e["nombre"], ""))}</span><br><code>{escape(e["nombre"])}({escape(args)})</code></div>',
                            unsafe_allow_html=True)
    elif e["tipo"] == "resultado":
        try:
            datos = json.loads(e["contenido"])
        except json.JSONDecodeError:
            datos = e["contenido"]
        ok = not (isinstance(datos, dict) and datos.get("ok") is False)
        if isinstance(datos, dict) and datos.get("mensaje"):
            resumen = datos["mensaje"]
        elif isinstance(datos, list):
            resumen = f"{len(datos)} libro(s): " + ", ".join(
                f"{d.get('titulo')} ({d.get('disponibles')} disp.)" for d in datos if isinstance(d, dict))
        elif isinstance(datos, dict) and "titulo" in datos:
            resumen = f"{datos['titulo']}: {datos.get('disponibles')} disponible(s) de {datos.get('total')}"
        elif isinstance(datos, dict) and "nombre" in datos:
            resumen = f"{datos['nombre']} · multa ${datos.get('multa_pendiente', 0)} · {len(datos.get('prestamos_activos', []))} préstamo(s)"
        elif isinstance(datos, dict) and "puede_prestar" in datos:
            resumen = "Puede pedir préstamos" if datos["puede_prestar"] else "No puede: " + "; ".join(datos["motivos"])
        else:
            resumen = "ver detalle"
        contenedor.markdown(f'<div class="paso {"ok" if ok else "err"}"><span class="etq">Resultado · '
                            f'{escape(e["nombre"])}</span><br>{escape(str(resumen))}</div>', unsafe_allow_html=True)
        with contenedor.expander("Detalle", expanded=False):
            st.json(datos)
    elif e["tipo"] == "resumen":
        contenedor.info("La conversación se resumió para ahorrar contexto (memoria de corto plazo).")


# ---------------------------------------------------------------------------
# Diseño principal
# ---------------------------------------------------------------------------
col_chat, col_panel = st.columns([3, 2], gap="large")

ALTO = 600

with col_chat:
    st.subheader("Atención al socio")
    caja_chat = st.container(height=ALTO, border=True)
with caja_chat:
    if not st.session_state.chat:
        st.caption("Escribe tu consulta o elige un escenario en la barra lateral. "
                   "Para préstamos, indica tu número de socio (ej. 1001).")
    for rol, texto in st.session_state.chat:
        st.chat_message(rol, avatar="🧑" if rol == "user" else "📚").markdown(texto)

mensaje = st.chat_input("Escribe tu mensaje…") or st.session_state.pop("pendiente", None)

with col_panel:
    st.subheader("Cocina abierta")
    tabs = st.tabs(["🧠 Razonamiento", "🗂️ Memoria", "✉️ Correos", "📚 Datos"])
    tab_raz, tab_mem, tab_mail, tab_db = [t.container(height=ALTO - 52, border=False) for t in tabs]

if mensaje:
    st.session_state.chat.append(("user", mensaje))
    with caja_chat:
        st.chat_message("user", avatar="🧑").markdown(mensaje)
    st.session_state.eventos = []
    respuesta = None
    with tab_raz:
        en_vivo = st.container()
    with caja_chat:
        with st.status("El agente está trabajando…", expanded=False) as estado:
            try:
                for ev in ag.ejecutar_turno(st.session_state.agente, st.session_state.thread_id, mensaje,
                                          socio_autenticado=st.session_state.get("socio_auth")):
                    st.session_state.eventos.append(ev)
                    if ev["tipo"] == "respuesta":
                        respuesta = ev["texto"]
                    else:
                        render_evento(ev, en_vivo)
                        if ev["tipo"] == "herramienta":
                            estado.update(label=f"Usando {ev['nombre']}…")
                        elif ev["tipo"] == "delegacion":
                            estado.update(label=f"Delegando en {ev['agente']}…")
                estado.update(label="Listo", state="complete")
            except Exception:  # red de seguridad: fallos de programación inesperados, no de proveedor
                # Los errores de proveedor (429, auth, timeout) ya los captura y traduce
                # ejecutar_turno como un evento "error" — este bloque es el último resguardo.
                estado.update(label="Error", state="error")
                observabilidad.LOGGER.exception("Error inesperado durante el turno del agente")
                respuesta = ("⚠️ No se pudo completar este turno por un error interno inesperado.\n\n"
                             + diagnostico.resumir_fallo(st.session_state.eventos))
    st.session_state.chat.append(("assistant", respuesta or "(sin respuesta)"))
    st.rerun()

with tab_raz:
    if st.session_state.eventos:
        st.caption("Pasos del último turno, en orden de ejecución.")
        for ev in st.session_state.eventos:
            if ev["tipo"] != "respuesta":
                render_evento(ev, st)
    else:
        st.caption("Aquí verás el plan, las herramientas usadas y sus resultados.")

with tab_mem:
    estado_agente = st.session_state.agente.get_state(
        {"configurable": {"thread_id": st.session_state.thread_id}}).values
    socio = estado_agente.get("socio_actual")
    st.markdown("**Corto plazo** (esta conversación): "
                f"{len(estado_agente.get('messages', []))} mensajes en el estado · socio identificado: "
                f"`{socio or '—'}`")
    st.markdown("**Largo plazo** (persistente, búsqueda semántica):")
    try:
        filas = memoria.listar(socio) if socio else []
    except Exception:
        filas = []
    if filas:
        st.dataframe(filas, hide_index=True, use_container_width=True)
        if st.button("🗑️ Olvidar los recuerdos de este socio", help="Derecho al olvido: borra su memoria de largo plazo."):
            n = memoria.borrar_socio(socio)
            st.success(f"Se eliminaron {n} recuerdo(s) del socio {socio}.")
            st.rerun()
    else:
        st.caption("Aún no hay recuerdos guardados.")

with tab_mail:
    bandeja = correo.listar_bandeja()
    st.caption(f"{len(bandeja)} correo(s) en outbox/ (simulados, archivos .eml)")
    for m in bandeja:
        with st.expander(f"✉️ {m['asunto']} → {m['para']}"):
            st.caption(m["fecha"])
            st.text(m["cuerpo"])

with tab_db:
    st.markdown("**Socios**")
    st.dataframe(db.vista_socios(), hide_index=True, use_container_width=True)
    st.markdown("**Préstamos activos**")
    st.dataframe(db.vista_prestamos_activos(), hide_index=True, use_container_width=True)
    st.markdown("**Listas de espera**")
    esperas = db.vista_listas_espera()
    if esperas:
        st.dataframe(esperas, hide_index=True, use_container_width=True)
    else:
        st.caption("Sin personas en espera.")

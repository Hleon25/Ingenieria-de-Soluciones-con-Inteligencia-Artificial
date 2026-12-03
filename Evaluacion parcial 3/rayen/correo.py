"""Correo simulado: cada correo se guarda como archivo .eml en `outbox/`.

No se envía nada a internet. Un archivo .eml es el formato estándar de un
correo: se puede abrir con Outlook, Thunderbird o cualquier cliente de correo.
"""
from __future__ import annotations

import re
from datetime import datetime
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path

from . import config, db, seguridad

REMITENTE = "Biblioteca Municipal Rayen <atencion@biblioteca-rayen.cl>"


def enviar(numero_socio: str, asunto: str, cuerpo: str) -> dict:
    socio = db.obtener_socio(numero_socio)
    if not socio:
        return {"ok": False, "mensaje": f"No existe un socio con el número {numero_socio}."}
    if not seguridad.dominio_correo_permitido(socio["email"]):
        seguridad.auditar("correo_bloqueado", motivo="dominio_no_permitido",
                          destino=seguridad.enmascarar_correo(socio["email"]))
        return {"ok": False, "mensaje": "El dominio del correo del socio no está autorizado para envíos."}
    ahora = datetime.now()
    msg = EmailMessage()
    msg["From"] = REMITENTE
    msg["To"] = f"{socio['nombre']} <{socio['email']}>"
    msg["Subject"] = asunto
    msg["Date"] = format_datetime(ahora.astimezone())
    msg.set_content(cuerpo)

    carpeta = config.outbox_dir()
    carpeta.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", asunto.lower())[:40].strip("-") or "correo"
    ruta = carpeta / f"{ahora:%Y%m%d-%H%M%S-%f}_{socio['numero']}_{slug}.eml"
    ruta.write_bytes(bytes(msg))
    return {"ok": True, "archivo": ruta.name,
            "mensaje": f"Correo '{asunto}' enviado a {socio['email']} (simulado: {ruta.name})."}


def listar_bandeja() -> list[dict]:
    """Correos enviados, del más reciente al más antiguo (para la interfaz)."""
    from email import policy
    from email.parser import BytesParser

    carpeta = config.outbox_dir()
    if not carpeta.exists():
        return []
    correos = []
    for ruta in sorted(carpeta.glob("*.eml"), reverse=True):
        m = BytesParser(policy=policy.default).parse(ruta.open("rb"))
        correos.append({"archivo": ruta.name, "para": m["To"], "asunto": m["Subject"],
                        "fecha": m["Date"], "cuerpo": m.get_content()})
    return correos


def vaciar_bandeja() -> None:
    for ruta in Path(config.outbox_dir()).glob("*.eml"):
        ruta.unlink()

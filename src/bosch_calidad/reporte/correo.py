"""Envío del reporte y de las alertas.

Configuración SOLO por variables de entorno (nada de credenciales en el repo):
    SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD, SMTP_STARTTLS (1/0)
    REPORTE_DE      remitente
    REPORTE_PARA    destinatarios del reporte, separados por coma
    ALERTA_PARA     destinatarios de las alertas (si falta, se usa REPORTE_PARA)

Sin SMTP_HOST o sin destinatarios, el mensaje se guarda como .eml en la bandeja
de salida local: se puede abrir con Outlook para ver exactamente qué se enviaría.
"""
from __future__ import annotations

import html
import mimetypes
import os
import smtplib
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

from .datos import ReporteSemana, resumir_alertas


@dataclass
class ConfigCorreo:
    host: str = ""
    puerto: int = 587
    usuario: str = ""
    contrasena: str = ""
    starttls: bool = True
    de: str = "reportes-calidad@planta.example"
    para: list[str] = field(default_factory=list)
    alerta_para: list[str] = field(default_factory=list)

    @classmethod
    def desde_entorno(cls) -> "ConfigCorreo":
        lista = lambda v: [x.strip() for x in os.environ.get(v, "").split(",") if x.strip()]  # noqa: E731
        para = lista("REPORTE_PARA")
        return cls(host=os.environ.get("SMTP_HOST", ""), puerto=int(os.environ.get("SMTP_PORT", "587")),
                   usuario=os.environ.get("SMTP_USER", ""), contrasena=os.environ.get("SMTP_PASSWORD", ""),
                   starttls=os.environ.get("SMTP_STARTTLS", "1") != "0",
                   de=os.environ.get("REPORTE_DE", cls.de), para=para, alerta_para=lista("ALERTA_PARA") or para)

    def puede_enviar(self, alerta: bool = False) -> bool:
        return bool(self.host and (self.alerta_para if alerta else self.para))


def construir_mensaje(asunto: str, texto: str, cuerpo_html: str, de: str, para: list[str],
                      adjuntos: list[Path] = ()) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = asunto
    msg["From"] = de
    msg["To"] = ", ".join(para) if para else "sin-destinatarios@planta.example"
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="planta.example")
    msg.set_content(texto)
    msg.add_alternative(cuerpo_html, subtype="html")
    for ruta in adjuntos:
        ruta = Path(ruta)
        tipo, _ = mimetypes.guess_type(ruta.name)
        principal, sub = (tipo or "application/octet-stream").split("/", 1)
        msg.add_attachment(ruta.read_bytes(), maintype=principal, subtype=sub, filename=ruta.name)
    return msg


def entregar(msg: EmailMessage, cfg: ConfigCorreo, bandeja: Path, alerta: bool = False) -> dict:
    if cfg.puede_enviar(alerta):
        destinatarios = cfg.alerta_para if alerta else cfg.para
        with smtplib.SMTP(cfg.host, cfg.puerto, timeout=60) as s:
            if cfg.starttls:
                s.starttls()
            if cfg.usuario:
                s.login(cfg.usuario, cfg.contrasena)
            s.send_message(msg, to_addrs=destinatarios)
        return {"modo": "smtp", "destinatarios": len(destinatarios)}
    bandeja = Path(bandeja)
    bandeja.mkdir(parents=True, exist_ok=True)
    nombre = f"{datetime.now():%Y%m%d-%H%M%S}-{'alerta' if alerta else 'reporte'}.eml"
    archivo = bandeja / nombre
    archivo.write_bytes(bytes(msg))
    return {"modo": "bandeja", "archivo": str(archivo)}


def mensaje_reporte(r: ReporteSemana, cfg: ConfigCorreo, adjuntos: list[Path]) -> EmailMessage:
    estado = {"arriba": "ARRIBA del límite superior", "debajo": "debajo del límite inferior",
              "en control": "en control", "sin historia": "sin historia suficiente"}[r.laney.estado]
    delta = r.delta_ppm
    delta_txt = f"{delta:+,.0f} PPM vs la semana anterior" if delta is not None else "sin semana anterior"
    marca = "[ATENCIÓN] " if r.laney.estado == "arriba" or r.alertas_estacion else ""
    asunto = f"{marca}Reporte semanal de calidad · {r.etiqueta} · {r.ppm:,.0f} PPM"
    senal = [e for e in r.estaciones if e["senal"]][:3]
    lineas_est = [f"- {e['estacion']}: {e['fallas']} fallas, {e['esperadas']:.1f} esperadas ({e['lift']:.2f}x)" for e in senal]
    texto = "\n".join([
        f"Reporte semanal de calidad, {r.etiqueta}.",
        "",
        f"PPM: {r.ppm:,.0f} ({delta_txt}).",
        f"Piezas: {r.piezas:,}. Fallas: {r.fallas:,}.",
        f"Carta p' de Laney: {estado} (LCS {1e6 * r.laney.lcs:,.0f} PPM).",
        "",
        "Estaciones con señal de exceso de fallas:" if lineas_est else "Ninguna estación con señal de exceso de fallas.",
        *lineas_est,
        "",
        ("Alerta temprana (estaciones que empeoraron más que la planta):" if r.alertas_estacion
         else "Alerta temprana: ninguna estación empeoró más que la planta."),
        *[f"- {x}" for x in resumir_alertas(r.alertas_estacion)[:5]],
        "",
        "Adjuntos: Excel con tabla dinámica y PDF de dos páginas.",
        "Generado automáticamente. Las métricas por estación son asociaciones, no causas.",
    ])
    filas = "".join(f"<tr><td style='padding:4px 12px 4px 0'>{html.escape(a)}</td><td style='text-align:right'><b>{html.escape(b)}</b></td></tr>"
                    for a, b in [("PPM", f"{r.ppm:,.0f}"), ("Variación", delta_txt), ("Piezas", f"{r.piezas:,}"),
                                 ("Fallas", f"{r.fallas:,}"), ("Carta p′ de Laney", estado)])
    alertas_html = "".join(f"<li>{html.escape(x)}</li>" for x in resumir_alertas(r.alertas_estacion)[:5]) or "<li>Ninguna.</li>"
    est_html = "".join(f"<li>{html.escape(x[2:])}</li>" for x in lineas_est) or "<li>Ninguna estación con señal.</li>"
    cuerpo = f"""<div style="font-family:Segoe UI,Arial,sans-serif;color:#121a22;font-size:14px">
<p style="font-size:18px;font-weight:600;margin:0 0 8px">Reporte semanal de calidad · {html.escape(r.etiqueta)}</p>
<table style="border-collapse:collapse;margin-bottom:12px">{filas}</table>
<p style="margin:0 0 4px"><b>Estaciones con señal de exceso de fallas</b></p><ul style="margin-top:0">{est_html}</ul>
<p style="margin:0 0 4px"><b>Alerta temprana</b>: estaciones que empeoraron más que la planta</p><ul style="margin-top:0">{alertas_html}</ul>
<p style="color:#4b5866;font-size:12px">Adjuntos: Excel con tabla dinámica y PDF. Generado automáticamente.
Las métricas por estación son asociaciones, no causas.</p></div>"""
    return construir_mensaje(asunto, texto, cuerpo, cfg.de, cfg.para, adjuntos)


def mensaje_alerta(error: str, detalle: str, log: Path, cfg: ConfigCorreo) -> EmailMessage:
    asunto = "[ALERTA] Falló el reporte semanal de calidad"
    texto = (f"El reporte semanal no se generó.\n\nError: {error}\n\nÚltimas líneas del detalle:\n{detalle}\n\n"
             f"Log completo en el equipo que ejecuta la tarea: {log}\n")
    cuerpo = (f"<div style='font-family:Segoe UI,Arial,sans-serif;color:#121a22'><p style='font-size:16px'><b>El reporte semanal no se generó.</b></p>"
              f"<p>Error: <code>{html.escape(error)}</code></p><pre style='background:#eef1f4;padding:8px;font-size:12px'>{html.escape(detalle)}</pre>"
              f"<p style='color:#4b5866;font-size:12px'>Log completo: {html.escape(str(log))}</p></div>")
    return construir_mensaje(asunto, texto, cuerpo, cfg.de, cfg.alerta_para)

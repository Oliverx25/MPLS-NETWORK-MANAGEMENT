"""Configuración del NMS leída del entorno.

Los valores por defecto corresponden al laboratorio mpls-nos.
python-dotenv carga ``nms/.env`` si existe, sin pisar variables ya definidas.
Este módulo no imprime comunidades ni tokens.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

CARPETA_NMS = Path(__file__).resolve().parent
CARPETA_REPO = CARPETA_NMS.parent


def _texto(entorno: dict[str, str], clave: str, defecto: str) -> str:
    bruto = entorno.get(clave)
    if bruto is None or str(bruto).strip() == "":
        return defecto
    return str(bruto).strip()


def _primero(entorno: dict[str, str], claves: tuple[str, ...], defecto: str = "") -> str:
    """Primera variable no vacía. Las nuevas tienen prioridad sobre los alias."""
    for clave in claves:
        valor = _texto(entorno, clave, "")
        if valor:
            return valor
    return defecto


def _entero(entorno: dict[str, str], clave: str, defecto: int) -> int:
    bruto = entorno.get(clave)
    if bruto is None or str(bruto).strip() == "":
        return defecto
    return int(str(bruto).strip())


def _decimal(entorno: dict[str, str], clave: str, defecto: float) -> float:
    bruto = entorno.get(clave)
    if bruto is None or str(bruto).strip() == "":
        return defecto
    return float(str(bruto).strip())


def _ruta(valor: str) -> Path:
    ruta = Path(valor)
    if not ruta.is_absolute():
        ruta = (CARPETA_NMS / ruta).resolve()
    return ruta


@dataclass(frozen=True)
class Configuracion:
    intervalo: float
    concurrencia: int
    timeout_snmp: float
    reintentos_snmp: int
    muestras_incidente: int
    puerto: int
    host: str
    comunidad_snmp: str
    puerto_snmp: int
    ros_usuario: str
    ros_clave: str
    url_grafana: str
    whatsapp_habilitado: bool
    whatsapp_proveedor: str
    callmebot_apikey: str
    callmebot_phone: str
    meta_token: str
    meta_phone_number_id: str
    meta_hacia: str
    meta_version: str
    meta_waba_id: str
    twilio_sid: str
    twilio_token: str
    twilio_desde: str
    twilio_hacia: str
    telegram_habilitado: bool
    telegram_token: str
    telegram_chat_id: str
    reintentos_aviso: int
    zona_notificacion: str
    cache_indices_segundos: float
    ruta_topologia: Path
    ruta_anotaciones: Path
    ruta_despliegue: Path | None
    ruta_sqlite: Path

    def credenciales_completas(self) -> bool:
        return all((self.twilio_sid, self.twilio_token, self.twilio_desde, self.twilio_hacia))

    def telegram_listo(self) -> bool:
        return bool(self.telegram_token and self.telegram_chat_id)

    def meta_listo(self) -> bool:
        return bool(self.meta_token and self.meta_phone_number_id and self.meta_hacia and self.meta_version)

    def claves_meta_faltantes(self) -> str:
        """Nombres de variables, nunca sus valores."""
        faltan = []
        if not self.meta_token:
            faltan.append("META_ACCESS_TOKEN")
        if not self.meta_phone_number_id:
            faltan.append("META_PHONE_NUMBER_ID")
        if not self.meta_hacia:
            faltan.append("META_WHATSAPP_TO")
        if not self.meta_version:
            faltan.append("META_API_VERSION")
        return ", ".join(faltan)

    def callmebot_listo(self) -> bool:
        digitos = "".join(caracter for caracter in self.callmebot_phone if caracter.isdigit())
        return bool(self.callmebot_apikey and digitos)

    def canal_resuelto(self) -> str:
        """callmebot, meta, twilio, telegram, sin_credenciales o modo_prueba.

        Si WHATSAPP_PROVIDER está vacío se conserva el comportamiento anterior:
        CallMeBot cuando hay apikey y teléfono. Con el proveedor meta no hay
        respaldo automático a CallMeBot ni a Twilio. Sin secretos.
        """
        proveedor = self.whatsapp_proveedor
        if self.whatsapp_habilitado and (
            proveedor == "callmebot" or (proveedor in ("", "callmebot") and self.callmebot_listo())
        ):
            return "callmebot" if self.callmebot_listo() else "sin_credenciales"
        if self.whatsapp_habilitado and proveedor != "twilio":
            explicito = proveedor == "meta"
            implicito = proveedor == "" and bool(self.meta_token and self.meta_phone_number_id)
            if explicito or implicito:
                return "meta" if self.meta_listo() else "sin_credenciales"
        if self.whatsapp_habilitado and proveedor != "meta" and self.credenciales_completas():
            return "twilio"
        if self.telegram_habilitado and self.telegram_listo():
            return "telegram"
        if self.whatsapp_habilitado and proveedor == "twilio":
            return "sin_credenciales"
        return "modo_prueba"

    def texto_publico(self) -> str:
        """Resumen sin comunidad SNMP, apikey, teléfono, tokens ni credenciales."""
        aviso = "si" if self.whatsapp_habilitado else "no"
        telegram = "si" if self.telegram_habilitado else "no"
        canal = self.canal_resuelto()
        meta = ""
        if self.whatsapp_proveedor == "meta" or canal == "meta":
            meta = f" meta_api={self.meta_version or 'sin_version'}"
        return (
            f"intervalo={self.intervalo}s concurrencia={self.concurrencia} "
            f"host={self.host} puerto={self.puerto} whatsapp={aviso} "
            f"canal={canal}{meta} telegram={telegram} "
            f"zona={self.zona_notificacion} "
            f"grafana={self.url_grafana}"
        )

    def __repr__(self) -> str:
        return f"Configuracion({self.texto_publico()})"


def cargar_configuracion(entorno: dict[str, str] | None = None) -> Configuracion:
    if entorno is None:
        load_dotenv(CARPETA_NMS / ".env", override=False)
        entorno = dict(os.environ)

    despliegue = _texto(entorno, "NMS_TOPOLOGY_DATA", "")
    whatsapp = _texto(entorno, "WHATSAPP_ENABLED", "false").lower() == "true"
    telegram = _texto(entorno, "TELEGRAM_ENABLED", "false").lower() == "true"
    proveedor = _texto(entorno, "WHATSAPP_PROVIDER", "").lower()
    return Configuracion(
        intervalo=_decimal(entorno, "NMS_INTERVALO", 5),
        concurrencia=_entero(entorno, "NMS_CONCURRENCIA", 8),
        timeout_snmp=_decimal(entorno, "NMS_SNMP_TIMEOUT", 2),
        reintentos_snmp=_entero(entorno, "NMS_SNMP_REINTENTOS", 1),
        muestras_incidente=max(1, _entero(entorno, "NMS_MUESTRAS_INCIDENTE", 3)),
        puerto=_entero(entorno, "NMS_PUERTO", 8050),
        host=_texto(entorno, "NMS_HOST", "0.0.0.0"),
        comunidad_snmp=_texto(entorno, "NMS_COMUNIDAD_SNMP", "mpls-ro"),
        puerto_snmp=_entero(entorno, "NMS_SNMP_PUERTO", 161),
        ros_usuario=_texto(entorno, "ROS_USUARIO", "admin"),
        ros_clave=_texto(entorno, "ROS_CLAVE", "admin"),
        url_grafana=_texto(entorno, "NMS_GRAFANA_URL", "http://127.0.0.1:3001"),
        whatsapp_habilitado=whatsapp,
        whatsapp_proveedor=proveedor,
        callmebot_apikey=_texto(entorno, "CALLMEBOT_APIKEY", ""),
        callmebot_phone=_texto(entorno, "CALLMEBOT_PHONE", ""),
        meta_token=_primero(entorno, ("META_ACCESS_TOKEN", "META_WHATSAPP_TOKEN")),
        meta_phone_number_id=_primero(
            entorno, ("META_PHONE_NUMBER_ID", "META_WHATSAPP_PHONE_NUMBER_ID")
        ),
        meta_hacia=_texto(entorno, "META_WHATSAPP_TO", ""),
        meta_version=_texto(entorno, "META_API_VERSION", "v21.0"),
        meta_waba_id=_texto(entorno, "META_WABA_ID", ""),
        twilio_sid=_texto(entorno, "TWILIO_ACCOUNT_SID", ""),
        twilio_token=_texto(entorno, "TWILIO_AUTH_TOKEN", ""),
        twilio_desde=_texto(entorno, "TWILIO_WHATSAPP_FROM", ""),
        twilio_hacia=_texto(entorno, "TWILIO_WHATSAPP_TO", ""),
        telegram_habilitado=telegram,
        telegram_token=_texto(entorno, "TELEGRAM_BOT_TOKEN", ""),
        telegram_chat_id=_texto(entorno, "TELEGRAM_CHAT_ID", ""),
        reintentos_aviso=max(1, _entero(entorno, "NMS_NOTIFICACION_REINTENTOS", 2)),
        zona_notificacion=_texto(entorno, "NMS_NOTIFICATION_TIMEZONE", "America/Mexico_City"),
        cache_indices_segundos=_decimal(entorno, "NMS_CACHE_INDICES", 60),
        ruta_topologia=_ruta(_texto(entorno, "NMS_TOPOLOGIA", str(CARPETA_REPO / "mpls-nos.clab.yml"))),
        ruta_anotaciones=_ruta(
            _texto(entorno, "NMS_ANOTACIONES", str(CARPETA_REPO / "mpls-nos.clab.yml.annotations.json"))
        ),
        ruta_despliegue=_ruta(despliegue) if despliegue else None,
        ruta_sqlite=_ruta(_texto(entorno, "NMS_SQLITE", "datos/nms.sqlite")),
    )

"""Avisos desacoplados del gestor de incidentes.

El canal de la entrega es WhatsApp por CallMeBot.
Orden: CallMeBot, si WhatsApp está habilitado y el proveedor es callmebot,
o si hay apikey y teléfono y el proveedor está vacío o es callmebot; si no,
Meta, si está configurado; si no, Twilio, si está configurado; si no,
Telegram; si no, modo prueba. El modo prueba no marca entregado.

CallMeBot marca entregado solo con HTTP 200 y un cuerpo que, en minúsculas,
contiene «message sent», «message queued» o «queued», y no dice error.
Meta marca entregado solo con HTTP 200 y messages[0].id. Twilio solo si el
estado consultado es delivered o read. Telegram solo si ok es true y hay
message_id.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

REGISTRO = logging.getLogger("nms.aviso")

ESTADOS_ENTREGADOS = {"delivered", "read"}


@dataclass(frozen=True)
class ResultadoAviso:
    entregado: bool
    sid: str | None
    estado_solicitud: str
    error: str | None
    clasificacion: str


def formatear_mensaje(
    *,
    fase: str,
    identificador: int | str,
    dispositivo: str | None,
    interfaz: str | None,
    enlace: str | None,
    estado: str,
    marca_tiempo: str,
    duracion: str | None = None,
) -> str:
    titulo = "RECUPERACIÓN" if fase == "recuperacion" else "INCIDENTE"
    lineas = [
        f"NMS mpls-nos · {titulo}",
        f"Identificador: {identificador}",
        f"Dispositivo: {dispositivo or '—'}",
        f"Interfaz: {interfaz or '—'}",
        f"Enlace: {enlace or '—'}",
        f"Estado: {estado}",
        "Detección: SNMP",
        f"Hora: {marca_tiempo}",
    ]
    if fase == "recuperacion":
        lineas.append(f"Duración: {duracion or '—'}")
    return "\n".join(lineas)


def _limpiar(texto: str | None, secreto: str) -> str | None:
    if texto is None:
        return None
    if secreto:
        return texto.replace(secreto, "***")
    return texto


def _canal(numero: str) -> str:
    numero = numero.strip()
    if numero.startswith("whatsapp:"):
        return numero
    return "whatsapp:" + numero


def normalizar_destino(numero: str) -> str:
    """Deja solo dígitos. No inventa el prefijo 521."""
    texto = numero.strip()
    if texto.lower().startswith("whatsapp:"):
        texto = texto.split(":", 1)[1]
    return "".join(caracter for caracter in texto if caracter.isdigit())


class NotificadorPrueba:
    """Genera el texto y no llama al proveedor."""

    def __init__(self, motivo: str = "modo_prueba") -> None:
        self.motivo = motivo
        self.textos: list[str] = []

    def enviar(self, texto: str) -> ResultadoAviso:
        self.textos.append(texto)
        return ResultadoAviso(
            entregado=False,
            sid=None,
            estado_solicitud=self.motivo,
            error=None,
            clasificacion=self.motivo,
        )


class NotificadorWhatsAppTwilio:
    def __init__(self, cliente, origen: str, destino: str, reintentos: int = 2, token: str = "") -> None:
        self._cliente = cliente
        self._origen = _canal(origen)
        self._destino = _canal(destino)
        self._reintentos = max(1, reintentos)
        self._token = token

    def enviar(self, texto: str) -> ResultadoAviso:
        ultimo = "sin intento"
        for _ in range(self._reintentos):
            try:
                mensaje = self._cliente.messages.create(
                    to=self._destino,
                    from_=self._origen,
                    body=texto,
                )
                sid = getattr(mensaje, "sid", None)
                estado = str(getattr(mensaje, "status", "") or "")
                entregado = estado.lower() in ESTADOS_ENTREGADOS
                if sid and not entregado:
                    estado, entregado = self._comprobar(sid, estado)
                clasificacion = "entregada" if entregado else "aceptada"
                return ResultadoAviso(
                    entregado=entregado,
                    sid=str(sid) if sid else None,
                    estado_solicitud=estado or "accepted",
                    error=None,
                    clasificacion=clasificacion,
                )
            except Exception as exc:
                ultimo = _limpiar(str(exc), self._token) or "fallo del proveedor"
        return ResultadoAviso(
            entregado=False,
            sid=None,
            estado_solicitud="fallo",
            error=ultimo,
            clasificacion="fallo",
        )

    def _comprobar(self, sid: str, estado_previo: str) -> tuple[str, bool]:
        try:
            contexto = self._cliente.messages(sid)
            fresco = contexto.fetch()
            estado = str(getattr(fresco, "status", "") or estado_previo)
        except Exception:
            return estado_previo, False
        return estado, estado.lower() in ESTADOS_ENTREGADOS


class NotificadorTelegram:
    """POST a la Bot API oficial. No registra el token, el chat id ni la URL."""

    def __init__(self, token: str, chat_id: str, reintentos: int = 2) -> None:
        self._token = token
        self._chat_id = chat_id
        self._reintentos = max(1, reintentos)

    def enviar(self, texto: str) -> ResultadoAviso:
        ultimo = "sin intento"
        for _ in range(self._reintentos):
            try:
                codigo, cuerpo = self._post(texto)
            except Exception:
                ultimo = "HTTP sin respuesta"
                continue
            if codigo == 200:
                return self._interpretar(cuerpo)
            ultimo = self._error_http(codigo, cuerpo)
        self._registrar_error(ultimo)
        return ResultadoAviso(
            entregado=False,
            sid=None,
            estado_solicitud="fallo",
            error=ultimo,
            clasificacion="fallo",
        )

    def _post(self, texto: str) -> tuple[int, str]:
        carga = json.dumps(
            {
                "chat_id": self._chat_id,
                "text": texto,
                "disable_web_page_preview": True,
            }
        ).encode("utf-8")
        peticion = urllib.request.Request(
            f"https://api.telegram.org/bot{self._token}/sendMessage",
            data=carga,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(peticion, timeout=10) as respuesta:
                cuerpo = respuesta.read().decode("utf-8", errors="replace")
                codigo = getattr(respuesta, "status", None) or respuesta.getcode()
                return int(codigo), cuerpo
        except urllib.error.HTTPError as exc:
            crudo = exc.read() if exc.fp is not None else b""
            cuerpo = crudo.decode("utf-8", errors="replace")
            return int(exc.code), cuerpo

    def _interpretar(self, cuerpo: str) -> ResultadoAviso:
        try:
            datos = json.loads(cuerpo)
        except json.JSONDecodeError:
            datos = None
        resultado = datos.get("result") if isinstance(datos, dict) else None
        message_id = resultado.get("message_id") if isinstance(resultado, dict) else None
        if isinstance(datos, dict) and datos.get("ok") is True and message_id is not None:
            return ResultadoAviso(
                entregado=True,
                sid=str(message_id),
                estado_solicitud="entregado",
                error=None,
                clasificacion="entregado",
            )
        mensaje = self._error_http(200, cuerpo)
        self._registrar_error(mensaje)
        return ResultadoAviso(
            entregado=False,
            sid=None,
            estado_solicitud="solicitado",
            error=mensaje,
            clasificacion="solicitado",
        )

    def _error_http(self, codigo: int, cuerpo: str) -> str:
        texto = "sin mensaje"
        try:
            datos = json.loads(cuerpo)
        except json.JSONDecodeError:
            datos = None
        if isinstance(datos, dict):
            descripcion = datos.get("description")
            if isinstance(descripcion, str) and descripcion.strip():
                texto = descripcion.strip().splitlines()[0][:180]
        texto = self._ocultar(texto)
        if "api.telegram.org" in texto or "/bot" in texto:
            texto = "sin mensaje"
        return f"HTTP {codigo}: {texto}"

    def _ocultar(self, texto: str) -> str:
        limpio = texto
        if self._token:
            limpio = limpio.replace(self._token, "***")
        if self._chat_id:
            limpio = limpio.replace(self._chat_id, "***")
        return limpio

    def _registrar_error(self, mensaje: str) -> None:
        REGISTRO.warning("aviso Telegram no entregado: %s", mensaje)


class NotificadorWhatsAppMeta:
    """POST de texto libre a la Cloud API. No registra token, identificador ni URL."""

    _VERSION = "v21.0"

    def __init__(self, token: str, phone_number_id: str, destino: str, reintentos: int = 2) -> None:
        self._token = token
        self._phone_number_id = phone_number_id
        self._destino = normalizar_destino(destino)
        self._reintentos = max(1, reintentos)

    def enviar(self, texto: str) -> ResultadoAviso:
        if not self._destino:
            self._registrar_error("destino vacio")
            return ResultadoAviso(False, None, "fallo", "destino vacio", "fallo")
        ultimo = "sin intento"
        for _ in range(self._reintentos):
            try:
                codigo, cuerpo = self._post(texto)
            except Exception:
                ultimo = "HTTP sin respuesta"
                continue
            if codigo == 200:
                return self._interpretar(cuerpo)
            ultimo = self._error_http(codigo, cuerpo)
            if codigo < 500:
                break
        self._registrar_error(ultimo)
        return ResultadoAviso(
            entregado=False,
            sid=None,
            estado_solicitud="fallo",
            error=ultimo,
            clasificacion="fallo",
        )

    def _post(self, texto: str) -> tuple[int, str]:
        carga = json.dumps(
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": self._destino,
                "type": "text",
                "text": {"preview_url": False, "body": texto},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        peticion = urllib.request.Request(
            f"https://graph.facebook.com/{self._VERSION}/{self._phone_number_id}/messages",
            data=carga,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(peticion, timeout=10) as respuesta:
                cuerpo = respuesta.read().decode("utf-8", errors="replace")
                codigo = getattr(respuesta, "status", None) or respuesta.getcode()
                return int(codigo), cuerpo
        except urllib.error.HTTPError as exc:
            crudo = exc.read() if exc.fp is not None else b""
            cuerpo = crudo.decode("utf-8", errors="replace")
            return int(exc.code), cuerpo

    def _interpretar(self, cuerpo: str) -> ResultadoAviso:
        identificador = self._id_mensaje(cuerpo)
        if identificador:
            return ResultadoAviso(
                entregado=True,
                sid=identificador,
                estado_solicitud="entregado",
                error=None,
                clasificacion="entregado",
            )
        mensaje = self._error_http(200, cuerpo)
        self._registrar_error(mensaje)
        return ResultadoAviso(
            entregado=False,
            sid=None,
            estado_solicitud="solicitado",
            error=mensaje,
            clasificacion="solicitado",
        )

    def _id_mensaje(self, cuerpo: str) -> str | None:
        try:
            datos = json.loads(cuerpo)
        except json.JSONDecodeError:
            return None
        mensajes = datos.get("messages") if isinstance(datos, dict) else None
        if not isinstance(mensajes, list) or not mensajes or not isinstance(mensajes[0], dict):
            return None
        identificador = mensajes[0].get("id")
        if identificador is None or str(identificador).strip() == "":
            return None
        return str(identificador)

    def _error_http(self, codigo: int, cuerpo: str) -> str:
        texto = "sin mensaje"
        codigo_error = None
        try:
            datos = json.loads(cuerpo)
        except json.JSONDecodeError:
            datos = None
        error = datos.get("error") if isinstance(datos, dict) else None
        if isinstance(error, dict):
            mensaje = error.get("message")
            if isinstance(mensaje, str) and mensaje.strip():
                texto = mensaje.strip().splitlines()[0][:180]
            if error.get("code") is not None:
                codigo_error = error.get("code")
        texto = self._ocultar(texto)
        if codigo_error is None:
            return f"HTTP {codigo}: {texto}"
        return f"HTTP {codigo}: {texto} (code {codigo_error})"

    def _ocultar(self, texto: str) -> str:
        limpio = texto
        for secreto in (self._token, self._phone_number_id, self._destino):
            if secreto:
                limpio = limpio.replace(secreto, "***")
        if "graph.facebook.com" in limpio or "access_token" in limpio.lower():
            return "sin mensaje"
        return limpio

    def _registrar_error(self, mensaje: str) -> None:
        REGISTRO.warning("aviso WhatsApp Meta no entregado: %s", self._ocultar(mensaje))


class NotificadorWhatsAppCallMeBot:
    """GET a api.callmebot.com. No registra la apikey, el teléfono ni la URL."""

    _URL = "https://api.callmebot.com/whatsapp.php"
    _MARCAS_EXITO = ("message sent", "message queued", "queued")

    def __init__(self, apikey: str, phone: str, reintentos: int = 2) -> None:
        self._apikey = apikey
        self._phone = normalizar_destino(phone)
        self._reintentos = max(1, reintentos)

    def enviar(self, texto: str) -> ResultadoAviso:
        if not self._apikey or not self._phone:
            self._registrar_error("credenciales incompletas")
            return ResultadoAviso(False, None, "error", "credenciales incompletas", "sin_credenciales")
        ultimo = "sin intento"
        codigo_final: int | None = None
        cuerpo_final = ""
        for _ in range(self._reintentos):
            try:
                codigo, cuerpo = self._get(texto)
            except Exception as exc:
                ultimo = self._error_excepcion(exc)
                codigo_final = None
                continue
            if codigo == 200 and self._confirmado(cuerpo):
                return ResultadoAviso(
                    entregado=True,
                    sid=self._identificador(cuerpo),
                    estado_solicitud="entregado",
                    error=None,
                    clasificacion="entregado",
                )
            codigo_final = codigo
            cuerpo_final = cuerpo
            ultimo = self._texto_error(codigo, cuerpo)
            if codigo < 500:
                break
        self._registrar_error(ultimo)
        estado, clasificacion = self._clasificar(codigo_final, cuerpo_final)
        return ResultadoAviso(False, None, estado, ultimo, clasificacion)

    def _get(self, texto: str) -> tuple[int, str]:
        consulta = urllib.parse.urlencode(
            (("phone", self._phone), ("text", texto), ("apikey", self._apikey))
        )
        peticion = urllib.request.Request(f"{self._URL}?{consulta}", method="GET")
        try:
            with urllib.request.urlopen(peticion, timeout=10) as respuesta:
                cuerpo = respuesta.read().decode("utf-8", errors="replace")
                codigo = getattr(respuesta, "status", None) or respuesta.getcode()
                return int(codigo), cuerpo
        except urllib.error.HTTPError as exc:
            try:
                crudo = exc.read() if exc.fp is not None else b""
            except Exception:
                crudo = b""
            return int(exc.code), crudo.decode("utf-8", errors="replace")

    def _confirmado(self, cuerpo: str) -> bool:
        bajo = cuerpo.lower()
        if "error" in bajo:
            return False
        return any(marca in bajo for marca in self._MARCAS_EXITO)

    def _identificador(self, cuerpo: str) -> str:
        return " ".join(self._sanear(cuerpo).split())[:80]

    def _clasificar(self, codigo: int | None, cuerpo: str) -> tuple[str, str]:
        if codigo == 200 and "error" not in cuerpo.lower():
            return "solicitado", "solicitado"
        return "error", "error"

    def _texto_error(self, codigo: int, cuerpo: str) -> str:
        detalle = self._sanear(cuerpo)
        return f"HTTP {codigo}: {detalle}"

    def _error_excepcion(self, exc: Exception) -> str:
        crudo = str(exc)
        if "://" in crudo or "callmebot" in crudo.lower() or "apikey=" in crudo.lower():
            return "HTTP sin respuesta"
        return self._sanear(crudo) or "HTTP sin respuesta"

    def _secretos(self) -> tuple[str, ...]:
        vistos: list[str] = []
        for bruto in (self._apikey, self._phone):
            if not bruto:
                continue
            for variante in (
                bruto,
                urllib.parse.quote(bruto, safe=""),
                urllib.parse.quote_plus(bruto),
            ):
                if variante and variante not in vistos:
                    vistos.append(variante)
        return tuple(vistos)

    def _sanear(self, texto: str) -> str:
        limpio = texto or ""
        for secreto in self._secretos():
            limpio = limpio.replace(secreto, "***")
        limpio = re.sub(r"https?://\S+", "", limpio, flags=re.IGNORECASE)
        limpio = re.sub(r"(?i)\bapikey=[^\s&]*", "", limpio)
        if (
            (self._apikey and self._apikey in limpio)
            or "callmebot.com" in limpio.lower()
            or "://" in limpio
            or "apikey=" in limpio.lower()
        ):
            return "sin mensaje"
        limpio = " ".join(limpio.split())
        if not limpio or set(limpio) <= set("*."):
            return "sin mensaje"
        return limpio[:180]

    def _registrar_error(self, mensaje: str) -> None:
        REGISTRO.warning("aviso CallMeBot no entregado: %s", self._sanear(mensaje))


def crear_notificador(configuracion):
    canal = configuracion.canal_resuelto()
    if canal == "callmebot":
        return NotificadorWhatsAppCallMeBot(
            configuracion.callmebot_apikey,
            configuracion.callmebot_phone,
            reintentos=configuracion.reintentos_aviso,
        )
    if canal == "meta":
        return NotificadorWhatsAppMeta(
            configuracion.meta_token,
            configuracion.meta_phone_number_id,
            configuracion.meta_hacia,
            reintentos=configuracion.reintentos_aviso,
        )
    if canal == "twilio":
        from twilio.http.http_client import TwilioHttpClient
        from twilio.rest import Client

        http = TwilioHttpClient(timeout=10, max_retries=0)
        cliente = Client(configuracion.twilio_sid, configuracion.twilio_token, http_client=http)
        return NotificadorWhatsAppTwilio(
            cliente,
            configuracion.twilio_desde,
            configuracion.twilio_hacia,
            reintentos=configuracion.reintentos_aviso,
            token=configuracion.twilio_token,
        )
    if canal == "telegram":
        return NotificadorTelegram(
            configuracion.telegram_token,
            configuracion.telegram_chat_id,
            reintentos=configuracion.reintentos_aviso,
        )
    return NotificadorPrueba(canal)

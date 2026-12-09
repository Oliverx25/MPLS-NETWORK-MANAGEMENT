"""Avisos desacoplados del gestor de incidentes.

El proveedor activo sale de WHATSAPP_PROVIDER. Si esa variable está vacía se
conserva el orden anterior: CallMeBot cuando hay apikey y teléfono; si no,
Meta; si no, Twilio; si no, Telegram; si no, modo prueba. Con
WHATSAPP_PROVIDER=meta no hay respaldo automático a CallMeBot.
Si WHATSAPP_ENABLED no es true, no se envía. El modo prueba no marca entregado.

CallMeBot marca entregado con un código 2xx y un cuerpo que, en minúsculas,
contiene «message sent», «message queued» o «queued», y no dice error.
El 210 es la cola del propio CallMeBot: el mensaje quedó aceptado.
Meta, con HTTP 200 y messages[0].id, guarda el wamid y clasifica la solicitud
como aceptada. Eso no es la entrega al teléfono. Twilio solo si el estado
consultado es delivered o read. Telegram solo si ok es true y hay message_id.
"""

from __future__ import annotations

import http.client
import json
import logging
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from alertas import LECTURA, TITULO, nivel_de_alerta, resumen_alerta

REGISTRO = logging.getLogger("nms.aviso")

ESTADOS_ENTREGADOS = {"delivered", "read"}


@dataclass(frozen=True)
class ResultadoAviso:
    entregado: bool
    sid: str | None
    estado_solicitud: str
    error: str | None
    clasificacion: str
    codigo_http: int | None = None


def _etiqueta_incidente(identificador: int | str) -> str:
    texto = str(identificador).strip()
    if texto.upper().startswith("INC-"):
        return texto
    return f"INC-{texto}"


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
    severidad: str | None = None,
    tipo: str | None = None,
) -> str:
    """Texto del aviso con el marcado nativo de WhatsApp.

    Los valores salen del incidente. La severidad es la clasificación que
    el gestor ya produce.
    """
    nivel = nivel_de_alerta(fase, severidad, tipo, estado)
    if fase == "recuperacion":
        encabezado = "✅ *SERVICIO RESTABLECIDO*"
    else:
        encabezado = "🚨 *ALERTA DE RED MPLS*"
    lineas = [
        encabezado,
        resumen_alerta(fase, severidad, tipo, estado),
        f"*Incidente:* {_etiqueta_incidente(identificador)}",
        f"*Dispositivo:* {dispositivo or '—'}",
        f"*Interfaz:* {interfaz or '—'}",
        f"*Enlace:* {enlace or '—'}",
        f"*Estado:* {LECTURA.get(estado, estado)}",
        f"*Severidad:* {TITULO[nivel]}",
        "*Detección:* SNMP",
        f"*Fecha:* {marca_tiempo}",
    ]
    if fase == "recuperacion":
        lineas.append(f"*Duración:* {duracion or '—'}")
    lineas.append("NMS | MPLS Enterprise")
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


class ErrorConexion(Exception):
    """La conexión no se estableció. Un reintento limitado no duplica el mensaje."""


class ErrorLectura(Exception):
    """La petición pudo haber salido. No se reintenta."""


def intercambiar_https(
    host: str,
    ruta: str,
    carga: bytes,
    encabezados: dict[str, str],
    timeout_conexion: float,
    timeout_lectura: float,
) -> tuple[int, str]:
    """POST HTTPS. El timeout de conexión y el de lectura van separados."""
    crudo = None
    try:
        crudo = socket.create_connection((host, 443), timeout=timeout_conexion)
        crudo.settimeout(timeout_lectura)
        seguro = ssl.create_default_context().wrap_socket(crudo, server_hostname=host)
        seguro.settimeout(timeout_lectura)
    except TimeoutError:
        if crudo is not None:
            crudo.close()
        raise ErrorConexion("timeout de conexion")
    except OSError:
        if crudo is not None:
            crudo.close()
        raise ErrorConexion("conexion no establecida")

    conexion = http.client.HTTPSConnection(host, 443, timeout=timeout_lectura)
    conexion.sock = seguro
    try:
        conexion.request("POST", ruta, body=carga, headers=encabezados)
        respuesta = conexion.getresponse()
        datos = respuesta.read()
        return int(respuesta.status), datos.decode("utf-8", errors="replace")
    except TimeoutError:
        raise ErrorLectura("timeout de lectura")
    except (http.client.HTTPException, OSError):
        raise ErrorLectura("respuesta incompleta")
    finally:
        conexion.close()


class NotificadorWhatsAppMeta:
    """POST de texto libre a la Cloud API. No registra token, identificador ni URL.

    HTTP 200 con wamid es solicitud aceptada, no entrega al teléfono.
    Reintenta solo 5xx, 429 y un timeout de conexión. Un timeout de lectura
    no se reintenta: la petición pudo haberse procesado.
    """

    _TIMEOUT_CONEXION = 5.0
    _TIMEOUT_LECTURA = 10.0
    _HOST = "graph.facebook.com"
    _AUTH = {190, 102, 463, 467}
    _POLITICA = {131047}
    _DESTINO = {131026, 131030, 131021, 133010}
    _LIMITE = {4, 17, 32, 613, 80007, 130429, 131048, 131056}

    def __init__(
        self,
        token: str,
        phone_number_id: str,
        destino: str,
        reintentos: int = 2,
        version: str = "v21.0",
    ) -> None:
        self._token = (token or "").strip()
        identificador = (phone_number_id or "").strip()
        self._phone_number_id = identificador if identificador.isdigit() else ""
        self._destino = normalizar_destino(destino)
        self._reintentos = max(1, reintentos)
        version_limpia = (version or "").strip()
        self._version = version_limpia if re.fullmatch(r"v\d+\.\d+", version_limpia) else ""

    def _listo(self) -> bool:
        return bool(self._token and self._phone_number_id and self._destino and self._version)

    def enviar(self, texto: str) -> ResultadoAviso:
        if not self._listo():
            self._registrar_config()
            return ResultadoAviso(
                False, None, "configuracion", "credenciales incompletas", "configuracion"
            )
        ultimo = "sin intento"
        clase = "fallo"
        codigo_http: int | None = None
        codigo_error = None
        traza = None
        intento = 0
        while intento < self._reintentos:
            intento += 1
            try:
                codigo_http, cuerpo = self._post(texto)
            except ErrorLectura as exc:
                detalle = self._ocultar(str(exc)) or "timeout de lectura"
                self._registrar(None, None, None, "timeout_lectura", detalle)
                return ResultadoAviso(False, None, "timeout_lectura", detalle, "timeout_lectura")
            except ErrorConexion as exc:
                ultimo = self._ocultar(str(exc)) or "timeout de conexion"
                clase = "timeout_conexion"
                codigo_http = None
                codigo_error = None
                traza = None
                if intento >= self._reintentos:
                    break
                self._pausa(intento)
                continue
            except Exception:
                ultimo = "error de transporte"
                clase = "fallo"
                break
            if codigo_http == 200:
                return self._interpretar(cuerpo, codigo_http)
            ultimo, codigo_error, traza = self._detalle(codigo_http, cuerpo)
            clase, reintentar = self._clasificar(codigo_http, codigo_error, ultimo)
            if not reintentar or intento >= self._reintentos:
                break
            self._pausa(intento)
        self._registrar(codigo_http, codigo_error, traza, clase, ultimo)
        return ResultadoAviso(False, None, clase, ultimo, clase, codigo_http)

    def _pausa(self, intento: int) -> None:
        time.sleep(min(2.0, 0.4 * (2 ** max(0, intento - 1))))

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
        return intercambiar_https(
            self._HOST,
            f"/{self._version}/{self._phone_number_id}/messages",
            carga,
            {
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
            },
            self._TIMEOUT_CONEXION,
            self._TIMEOUT_LECTURA,
        )

    def _interpretar(self, cuerpo: str, codigo: int) -> ResultadoAviso:
        identificador = self._id_mensaje(cuerpo)
        if identificador:
            REGISTRO.info("Meta aceptó la solicitud HTTP %s", codigo)
            return ResultadoAviso(False, identificador, "aceptada", None, "aceptada", codigo)
        detalle, codigo_error, traza = self._detalle(codigo, cuerpo)
        self._registrar(codigo, codigo_error, traza, "inesperada", detalle)
        return ResultadoAviso(False, None, "inesperada", detalle, "inesperada", codigo)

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

    def _detalle(self, codigo: int, cuerpo: str) -> tuple[str, int | None, str | None]:
        texto = "sin mensaje"
        codigo_error = None
        fbtrace = None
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
                try:
                    codigo_error = int(error.get("code"))
                except (TypeError, ValueError):
                    codigo_error = None
            traza = error.get("fbtrace_id")
            if isinstance(traza, str) and traza.strip():
                fbtrace = traza.strip()[:80]
        texto = self._ocultar(texto)
        if fbtrace:
            fbtrace = self._ocultar(fbtrace)
            if fbtrace == "sin mensaje":
                fbtrace = None
        pieza = f"HTTP {codigo}: {texto}"
        if codigo_error is not None:
            pieza = f"{pieza} (code {codigo_error})"
        if fbtrace:
            pieza = f"{pieza} fbtrace_id={fbtrace}"
        return self._ocultar(pieza), codigo_error, fbtrace

    def _clasificar(self, http: int, codigo_error: int | None, mensaje: str) -> tuple[str, bool]:
        bajo = (mensaje or "").lower()
        if http == 401 or codigo_error in self._AUTH:
            return "autenticacion", False
        if codigo_error in self._POLITICA or "re-engagement" in bajo:
            return "politica", False
        if http == 429 or codigo_error in self._LIMITE:
            return "limite", True
        if codigo_error in self._DESTINO or ("recipient" in bajo and codigo_error not in self._LIMITE):
            return "destinatario", False
        if 500 <= http <= 599:
            return "fallo", True
        return "fallo", False

    def _ocultar(self, texto: str) -> str:
        limpio = texto or ""
        for secreto in (self._token, self._phone_number_id, self._destino):
            if secreto:
                limpio = limpio.replace(secreto, "***")
        if self._token and f"Bearer {self._token}" in limpio:
            limpio = limpio.replace(f"Bearer {self._token}", "Bearer ***")
        bajo = limpio.lower()
        if "graph.facebook.com" in limpio or "access_token" in bajo or "authorization" in bajo:
            return "sin mensaje"
        return limpio

    def _registrar_config(self) -> None:
        REGISTRO.error("configuración Meta incompleta; el monitoreo SNMP continúa")

    def _registrar(
        self,
        codigo_http: int | None,
        codigo_error: int | None,
        fbtrace: str | None,
        clasificacion: str,
        detalle: str,
    ) -> None:
        REGISTRO.warning(
            "aviso WhatsApp Meta no entregado: HTTP %s code=%s fbtrace_id=%s clasificacion=%s detalle=%s",
            codigo_http if codigo_http is not None else "-",
            codigo_error if codigo_error is not None else "-",
            fbtrace or "-",
            clasificacion,
            self._ocultar(detalle),
        )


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
            if 200 <= codigo < 300 and self._confirmado(cuerpo):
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
        if codigo is not None and 200 <= codigo < 300 and "error" not in cuerpo.lower():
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
        if not configuracion.meta_waba_id:
            REGISTRO.warning(
                "META_WABA_ID no está definido; el envío usa el identificador de número"
            )
        return NotificadorWhatsAppMeta(
            configuracion.meta_token,
            configuracion.meta_phone_number_id,
            configuracion.meta_hacia,
            reintentos=configuracion.reintentos_aviso,
            version=configuracion.meta_version,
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
    if canal == "sin_credenciales" and configuracion.whatsapp_proveedor == "meta":
        REGISTRO.error(
            "configuración Meta incompleta (%s); el monitoreo SNMP continúa",
            configuracion.claves_meta_faltantes() or "credenciales",
        )
    return NotificadorPrueba(canal)

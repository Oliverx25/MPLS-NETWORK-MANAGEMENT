import json

from config import cargar_configuracion
from notifier import (
    NotificadorPrueba,
    NotificadorTelegram,
    NotificadorWhatsAppCallMeBot,
    NotificadorWhatsAppMeta,
    NotificadorWhatsAppTwilio,
    crear_notificador,
    formatear_mensaje,
    normalizar_destino,
)


def test_mensaje_en_espanol_trae_los_campos_del_plan():
    zona = "America/Mexico_City"
    texto = formatear_mensaje(
        fase="deteccion",
        identificador=7,
        dispositivo="pe1, p",
        interfaz="pe1:ether3",
        enlace="p:ether2--pe1:ether3",
        estado="DOWN",
        marca_tiempo="2026-12-07T23:00:00+00:00",
        severidad="critica",
        tipo="enlace",
        zona=zona,
    )
    for fragmento in (
        "🔴 *ALERTA CRÍTICA*",
        "*INC-7 · Enlace fuera de servicio*",
        "PE1 ↔ P",
        "```PE1:ether3 ↔ P:ether2```",
        "Fuera de servicio (DOWN)",
        "Severidad: Crítica",
        "Detección: SNMP",
        "07 dic 2026 · 17:00:00",
        "_NOC · MPLS Enterprise_",
    ):
        assert fragmento in texto
    assert "2026-12-07T23:00:00+00:00" not in texto
    recuperacion = formatear_mensaje(
        fase="recuperacion",
        identificador=7,
        dispositivo="pe1, p",
        interfaz="pe1:ether3",
        enlace="p:ether2--pe1:ether3",
        estado="recuperado",
        marca_tiempo="2026-12-07T23:05:00+00:00",
        inicio="2026-12-07T23:00:00+00:00",
        duracion_segundos=300,
        estado_operativo="UP",
        severidad="critica",
        tipo="enlace",
        zona=zona,
    )
    assert "🟢 *ENLACE RESTABLECIDO*" in recuperacion
    assert "El enlace vuelve a estar operativo." in recuperacion
    assert "⏱ *Duración: 5 min*" in recuperacion
    advertencia = formatear_mensaje(
        fase="deteccion",
        identificador=8,
        dispositivo="pe1, p2",
        interfaz="pe1:ether4",
        enlace="p2:ether4--pe1:ether4",
        estado="ADMIN_DOWN",
        marca_tiempo="2026-12-08T21:00:00+00:00",
        severidad="advertencia",
        tipo="admin_down",
        zona=zona,
    )
    assert "ADVERTENCIA DE RED" in advertencia
    assert "No se ha confirmado una caída total" in advertencia
    assert "ALERTA CRÍTICA" not in advertencia
    corte = formatear_mensaje(
        fase="deteccion",
        identificador=9,
        dispositivo="pe1",
        interfaz=None,
        enlace=None,
        estado="UNREACHABLE",
        marca_tiempo="2026-12-08T21:00:00+00:00",
        severidad="critica",
        tipo="dispositivo",
        zona=zona,
    )
    assert "DISPOSITIVO INACCESIBLE" in corte
    assert "Sin respuesta SNMP (UNREACHABLE)" in corte
    assert "Corte de comunicación" in corte
    assert "ALERTA CRÍTICA" not in corte


def test_modo_prueba_no_construye_el_cliente_de_twilio(monkeypatch):
    llamadas = []

    def prohibido(*_args, **_kwargs):
        llamadas.append(True)
        raise AssertionError("Twilio no debe construirse")

    def red_prohibida(*_args, **_kwargs):
        raise AssertionError("sin token de Meta no se llama a Graph")

    monkeypatch.setattr("twilio.rest.Client", prohibido)
    monkeypatch.setattr("urllib.request.urlopen", red_prohibida)
    configuracion = cargar_configuracion(
        {
            "WHATSAPP_ENABLED": "false",
            "TWILIO_ACCOUNT_SID": "ACxxx",
            "TWILIO_AUTH_TOKEN": "secreto-no-imprimir",
            "TWILIO_WHATSAPP_FROM": "whatsapp:+1000",
            "TWILIO_WHATSAPP_TO": "whatsapp:+2000",
        }
    )
    notificador = crear_notificador(configuracion)
    assert isinstance(notificador, NotificadorPrueba)
    resultado = notificador.enviar("hola")
    assert resultado.entregado is False
    assert resultado.sid is None
    assert resultado.estado_solicitud == "modo_prueba"
    assert llamadas == []
    assert "secreto-no-imprimir" not in configuracion.texto_publico()
    assert "secreto-no-imprimir" not in repr(configuracion)


def test_solicitud_aceptada_no_es_entrega():
    class Mensaje:
        sid = "SM123"
        status = "queued"

    class Mensajes:
        def __init__(self):
            self.creaciones = 0

        def create(self, **kwargs):
            self.creaciones += 1
            assert kwargs["body"]
            assert kwargs["from_"].startswith("whatsapp:")
            return Mensaje()

        def __call__(self, sid):
            assert sid == "SM123"
            return self

        def fetch(self):
            return Mensaje()

    mensajes = Mensajes()

    class Cliente:
        messages = mensajes

    resultado = NotificadorWhatsAppTwilio(Cliente(), "+1000", "+2000", reintentos=2).enviar("aviso")
    assert mensajes.creaciones == 1
    assert resultado.sid == "SM123"
    assert resultado.entregado is False
    assert resultado.clasificacion == "aceptada"
    assert resultado.estado_solicitud == "queued"


def test_entrega_solo_si_el_estado_lo_confirma():
    class Mensaje:
        def __init__(self, status):
            self.sid = "SM999"
            self.status = status

    class Mensajes:
        def create(self, **_kwargs):
            return Mensaje("queued")

        def __call__(self, _sid):
            return self

        def fetch(self):
            return Mensaje("delivered")

    class Cliente:
        messages = Mensajes()

    resultado = NotificadorWhatsAppTwilio(Cliente(), "whatsapp:+1", "whatsapp:+2").enviar("aviso")
    assert resultado.entregado is True
    assert resultado.clasificacion == "entregada"


def test_normalizar_destino_no_inventa_el_prefijo_521():
    assert normalizar_destino("whatsapp:+52 55-1234-5678") == "525512345678"
    assert normalizar_destino("5215512345678") == "5215512345678"
    assert not normalizar_destino("+52 55-0000-0000").startswith("521")


def test_seleccion_prioriza_meta_luego_twilio_y_telegram_queda_de_respaldo(monkeypatch):
    construidos = []

    def cliente_falso(*_args, **_kwargs):
        construidos.append(True)
        return object()

    def red_prohibida(*_args, **_kwargs):
        raise AssertionError("elegir canal no debe enviar")

    monkeypatch.setattr("twilio.rest.Client", cliente_falso)
    monkeypatch.setattr("urllib.request.urlopen", red_prohibida)
    credenciales = {
        "TWILIO_ACCOUNT_SID": "ACxxx",
        "TWILIO_AUTH_TOKEN": "secreto-twilio",
        "TWILIO_WHATSAPP_FROM": "whatsapp:+1000",
        "TWILIO_WHATSAPP_TO": "whatsapp:+2000",
        "WHATSAPP_ENABLED": "true",
        "TELEGRAM_BOT_TOKEN": "token-de-prueba",
        "TELEGRAM_CHAT_ID": "424242",
        "TELEGRAM_ENABLED": "true",
        "META_WHATSAPP_TOKEN": "token-meta-secreto",
        "META_WHATSAPP_PHONE_NUMBER_ID": "1099887766",
        "META_WHATSAPP_TO": "whatsapp:+52 55-1111-2222",
    }
    con_meta = cargar_configuracion(credenciales)
    elegido = crear_notificador(con_meta)
    assert isinstance(elegido, NotificadorWhatsAppMeta)
    assert elegido._destino == "525511112222"
    assert construidos == []
    publico = con_meta.texto_publico()
    assert "canal=meta" in publico
    assert "telegram=si" in publico
    for secreto in (
        "token-meta-secreto",
        "1099887766",
        "525511112222",
        "token-de-prueba",
        "424242",
        "secreto-twilio",
        "graph.facebook.com",
    ):
        assert secreto not in publico
        assert secreto not in repr(con_meta)

    forzado = cargar_configuracion({**credenciales, "WHATSAPP_PROVIDER": "meta"})
    assert isinstance(crear_notificador(forzado), NotificadorWhatsAppMeta)

    twilio = cargar_configuracion({**credenciales, "WHATSAPP_PROVIDER": "twilio"})
    assert isinstance(crear_notificador(twilio), NotificadorWhatsAppTwilio)
    assert construidos == [True]

    sin_meta = cargar_configuracion(
        {
            **credenciales,
            "META_WHATSAPP_TOKEN": "",
            "META_WHATSAPP_PHONE_NUMBER_ID": "",
            "META_WHATSAPP_TO": "",
        }
    )
    assert isinstance(crear_notificador(sin_meta), NotificadorWhatsAppTwilio)
    assert construidos == [True, True]

    solo_telegram = cargar_configuracion({**credenciales, "WHATSAPP_ENABLED": "false"})
    assert isinstance(crear_notificador(solo_telegram), NotificadorTelegram)
    assert construidos == [True, True]

    incompleto = cargar_configuracion(
        {
            "TELEGRAM_ENABLED": "true",
            "TELEGRAM_BOT_TOKEN": "",
            "TELEGRAM_CHAT_ID": "",
            "WHATSAPP_ENABLED": "false",
            "META_WHATSAPP_TOKEN": "",
        }
    )
    prueba = crear_notificador(incompleto)
    assert isinstance(prueba, NotificadorPrueba)
    resultado = prueba.enviar("hola")
    assert resultado.entregado is False
    assert resultado.sid is None
    assert resultado.estado_solicitud == "modo_prueba"

    meta_a_medias = cargar_configuracion(
        {
            "WHATSAPP_ENABLED": "true",
            "WHATSAPP_PROVIDER": "meta",
            "META_WHATSAPP_TOKEN": "",
            "TELEGRAM_ENABLED": "true",
            "TELEGRAM_BOT_TOKEN": "token-de-prueba",
            "TELEGRAM_CHAT_ID": "424242",
        }
    )
    a_medias = crear_notificador(meta_a_medias)
    assert isinstance(a_medias, NotificadorPrueba)
    assert a_medias.motivo == "sin_credenciales"
    assert a_medias.enviar("hola").entregado is False


class _RespuestaHttp:
    def __init__(self, cuerpo: dict):
        self.status = 200
        self._cuerpo = json.dumps(cuerpo).encode()

    def read(self):
        return self._cuerpo

    def getcode(self):
        return 200

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_telegram_exito_guarda_message_id_y_ok_falso_no_entrega(monkeypatch, caplog):
    token = "token-de-prueba"
    chat = "424242"
    enviados = []
    respuestas = [
        {"ok": True, "result": {"message_id": 77}},
        {"ok": False, "description": "Bad Request: chat not found"},
        {"ok": True, "result": {"chat": {"id": 1}}},
    ]

    def urlopen(peticion, timeout=None):
        enviados.append(peticion)
        assert timeout == 10
        return _RespuestaHttp(respuestas.pop(0))

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    notificador = NotificadorTelegram(token, chat, reintentos=2)
    with caplog.at_level("WARNING"):
        exito = notificador.enviar("alerta")
        rechazado = notificador.enviar("alerta")
        sin_id = notificador.enviar("alerta")
    assert exito.entregado is True
    assert exito.sid == "77"
    assert exito.clasificacion == "entregado"
    assert exito.estado_solicitud == "entregado"
    assert rechazado.entregado is False
    assert rechazado.sid is None
    assert rechazado.clasificacion == "solicitado"
    assert rechazado.error == "HTTP 200: Bad Request: chat not found"
    assert sin_id.entregado is False
    assert sin_id.sid is None
    carga = json.loads(enviados[0].data.decode())
    assert carga == {
        "chat_id": chat,
        "text": "alerta",
        "disable_web_page_preview": True,
    }
    assert enviados[0].get_method() == "POST"
    assert enviados[0].full_url.endswith("/sendMessage")
    assert token not in caplog.text
    assert chat not in caplog.text
    assert "api.telegram.org/bot" not in caplog.text
    assert token not in (rechazado.error or "")


def test_callmebot_tiene_prioridad_y_sin_apikey_no_llama(monkeypatch):
    def red_prohibida(*_args, **_kwargs):
        raise AssertionError("elegir canal no debe enviar")

    monkeypatch.setattr("urllib.request.urlopen", red_prohibida)
    apikey = "apikey-no-imprimir"
    base = {
        "WHATSAPP_ENABLED": "true",
        "CALLMEBOT_APIKEY": apikey,
        "CALLMEBOT_PHONE": "521 5512345678",
        "META_WHATSAPP_TOKEN": "token-meta-secreto",
        "META_WHATSAPP_PHONE_NUMBER_ID": "1099887766",
        "META_WHATSAPP_TO": "525511112222",
        "TWILIO_ACCOUNT_SID": "ACxxx",
        "TWILIO_AUTH_TOKEN": "secreto-twilio",
        "TWILIO_WHATSAPP_FROM": "whatsapp:+1000",
        "TWILIO_WHATSAPP_TO": "whatsapp:+2000",
        "TELEGRAM_ENABLED": "true",
        "TELEGRAM_BOT_TOKEN": "token-de-prueba",
        "TELEGRAM_CHAT_ID": "424242",
    }
    explicito = cargar_configuracion({**base, "WHATSAPP_PROVIDER": "callmebot"})
    elegido = crear_notificador(explicito)
    assert isinstance(elegido, NotificadorWhatsAppCallMeBot)
    assert elegido._phone == "5215512345678"
    assert explicito.canal_resuelto() == "callmebot"
    assert apikey not in explicito.texto_publico()
    assert apikey not in repr(explicito)
    assert "5215512345678" not in explicito.texto_publico()

    implicito = cargar_configuracion({**base, "WHATSAPP_PROVIDER": ""})
    assert isinstance(crear_notificador(implicito), NotificadorWhatsAppCallMeBot)

    incompleto = cargar_configuracion(
        {
            "WHATSAPP_ENABLED": "true",
            "WHATSAPP_PROVIDER": "callmebot",
            "CALLMEBOT_APIKEY": apikey,
            "CALLMEBOT_PHONE": "",
            "META_WHATSAPP_TOKEN": "token-meta-secreto",
            "META_WHATSAPP_PHONE_NUMBER_ID": "1099887766",
            "META_WHATSAPP_TO": "525511112222",
        }
    )
    prueba = crear_notificador(incompleto)
    assert isinstance(prueba, NotificadorPrueba)
    assert prueba.motivo == "sin_credenciales"
    assert prueba.enviar("hola").entregado is False
    assert apikey not in incompleto.texto_publico()
    assert apikey not in repr(incompleto)


def test_callmebot_message_queued_entrega_y_el_error_no_guarda_la_apikey(monkeypatch, caplog):
    import io
    import urllib.error
    import urllib.parse
    from email.message import Message

    apikey = "apikey-super-secreta"
    phone = "5215512345678"
    modo = {"valor": "ok"}
    llamadas = []

    class Respuesta:
        def __init__(self, cuerpo: str):
            self.status = 200
            self._cuerpo = cuerpo.encode()

        def read(self):
            return self._cuerpo

        def getcode(self):
            return 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def urlopen(peticion, timeout=None):
        llamadas.append(peticion)
        assert timeout == 10
        assert peticion.get_method() == "GET"
        consulta = urllib.parse.parse_qs(urllib.parse.urlparse(peticion.full_url).query)
        assert consulta["phone"] == [phone]
        assert consulta["text"] == ["alerta"]
        assert consulta["apikey"] == [apikey]
        assert peticion.full_url.startswith("https://api.callmebot.com/whatsapp.php?")
        if modo["valor"] == "ok":
            return Respuesta("Message queued.")
        if modo["valor"] == "cola":
            respuesta = Respuesta(
                "<p>Message to: +1000<p>Text to send: alerta"
                "<p><b>Message queued.</b> You will receive it in a few seconds."
            )
            respuesta.status = 210
            return respuesta
        if modo["valor"] == "error":
            return Respuesta(
                "ERROR: phone rejected. "
                f"apikey={apikey} https://api.callmebot.com/whatsapp.php?apikey={apikey}&phone={phone}"
            )
        raise urllib.error.HTTPError(
            f"https://api.callmebot.com/whatsapp.php?phone={phone}&text=alerta&apikey={apikey}",
            500,
            "Internal Server Error",
            Message(),
            io.BytesIO(
                f"ERROR apikey={apikey} https://api.callmebot.com/whatsapp.php?apikey={apikey}".encode()
            ),
        )

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    notificador = NotificadorWhatsAppCallMeBot(apikey, phone, reintentos=2)
    with caplog.at_level("WARNING"):
        exito = notificador.enviar("alerta")
        assert exito.entregado is True
        assert exito.sid == "Message queued."
        assert exito.sid is not None and len(exito.sid) <= 80
        assert exito.clasificacion == "entregado"
        assert apikey not in (exito.sid or "")
        assert len(llamadas) == 1

        modo["valor"] = "error"
        rechazo = notificador.enviar("alerta")
        assert rechazo.entregado is False
        assert rechazo.sid is None
        assert rechazo.estado_solicitud == "error"
        assert apikey not in (rechazo.error or "")
        assert "apikey=" not in (rechazo.error or "")
        assert "https://" not in (rechazo.error or "")
        assert len(llamadas) == 2

        antes = len(llamadas)
        modo["valor"] = "http"
        fallo = notificador.enviar("alerta")
        assert fallo.entregado is False
        assert fallo.sid is None
        assert fallo.estado_solicitud == "error"
        assert apikey not in (fallo.error or "")
        assert "apikey=" not in (fallo.error or "")
        assert "callmebot.com" not in (fallo.error or "")
        assert "https://" not in (fallo.error or "")
        assert len(llamadas) - antes == 2

        modo["valor"] = "cola"
        encolado = notificador.enviar("alerta")
        assert encolado.entregado is True
        assert encolado.clasificacion == "entregado"

    assert apikey not in caplog.text
    assert "apikey=" not in caplog.text
    assert "callmebot.com" not in caplog.text
    assert phone not in caplog.text

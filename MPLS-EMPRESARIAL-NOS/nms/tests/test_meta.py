"""Proveedor Meta WhatsApp Cloud API, con HTTP simulado."""

import json
import socket
import ssl

import http.client

from config import cargar_configuracion
from database import BaseDatos
from incident_manager import GestorIncidentes, NodoObservado
from notifier import (
    ErrorConexion,
    ErrorLectura,
    NotificadorPrueba,
    NotificadorWhatsAppCallMeBot,
    NotificadorWhatsAppMeta,
    NotificadorWhatsAppTwilio,
    crear_notificador,
    intercambiar_https,
)

TOKEN = "token-ficticio-de-prueba"
PHONE_ID = "000111222333444"
DESTINO = "520000000001"
WAMID = "wamid.HBgLPRUEBA"


def _meta(reintentos: int = 2, version: str = "v25.0") -> NotificadorWhatsAppMeta:
    return NotificadorWhatsAppMeta(
        TOKEN, PHONE_ID, DESTINO, reintentos=reintentos, version=version
    )


def _capturar(monkeypatch, respuestas):
    llamadas = []
    pausas = []

    def intercambiar(host, ruta, carga, encabezados, timeout_conexion, timeout_lectura):
        llamadas.append(
            {
                "host": host,
                "ruta": ruta,
                "carga": json.loads(carga.decode()),
                "encabezados": dict(encabezados),
                "timeout_conexion": timeout_conexion,
                "timeout_lectura": timeout_lectura,
            }
        )
        resultado = respuestas.pop(0)
        if isinstance(resultado, Exception):
            raise resultado
        return resultado

    monkeypatch.setattr("notifier.intercambiar_https", intercambiar)
    monkeypatch.setattr("notifier.time.sleep", lambda segundos: pausas.append(segundos))
    return llamadas, pausas


def _cuerpo_ok(identificador=WAMID) -> tuple[int, str]:
    return 200, json.dumps({"messaging_product": "whatsapp", "messages": [{"id": identificador}]})


def _error(http: int, codigo: int, mensaje: str, fbtrace: str | None = None) -> tuple[int, str]:
    error = {"message": mensaje, "code": codigo}
    if fbtrace:
        error["fbtrace_id"] = fbtrace
    return http, json.dumps({"error": error})


def _abrir(tmp_path, notificador):
    base = BaseDatos(tmp_path / "nms.sqlite")
    gestor = GestorIncidentes(base, notificador, 1)
    gestor.procesar([NodoObservado("pe1", True, False)], [])
    return gestor, base


def test_envio_exitoso_construye_endpoint_bearer_y_payload(monkeypatch):
    llamadas, pausas = _capturar(monkeypatch, [_cuerpo_ok()])
    resultado = _meta().enviar("alerta de prueba")
    assert resultado.codigo_http == 200
    assert resultado.sid == WAMID
    assert resultado.entregado is False
    assert resultado.clasificacion == "aceptada"
    assert resultado.estado_solicitud == "aceptada"
    assert pausas == []
    peticion = llamadas[0]
    assert peticion["host"] == "graph.facebook.com"
    assert peticion["ruta"] == f"/v25.0/{PHONE_ID}/messages"
    assert TOKEN not in peticion["ruta"]
    assert peticion["encabezados"]["Authorization"] == f"Bearer {TOKEN}"
    assert peticion["encabezados"]["Content-Type"] == "application/json"
    assert peticion["timeout_conexion"] == 5
    assert peticion["timeout_lectura"] == 10
    cuerpo = peticion["carga"]
    assert cuerpo["messaging_product"] == "whatsapp"
    assert cuerpo["recipient_type"] == "individual"
    assert cuerpo["to"] == DESTINO
    assert cuerpo["type"] == "text"
    assert cuerpo["text"]["preview_url"] is False
    assert cuerpo["text"]["body"] == "alerta de prueba"


def test_token_invalido_no_se_reintenta_ni_se_registra(monkeypatch, caplog):
    llamadas, pausas = _capturar(
        monkeypatch,
        [_error(401, 190, f"Invalid OAuth access token {TOKEN}")],
    )
    with caplog.at_level("WARNING"):
        resultado = _meta(reintentos=3).enviar("alerta")
    assert len(llamadas) == 1
    assert pausas == []
    assert resultado.clasificacion == "autenticacion"
    assert resultado.entregado is False
    assert resultado.sid is None
    assert resultado.codigo_http == 401
    assert TOKEN not in (resultado.error or "")
    assert TOKEN not in caplog.text
    assert "Authorization" not in caplog.text
    assert "code=190" in caplog.text


def test_timeout_de_lectura_no_se_reintenta_y_el_de_conexion_si(monkeypatch):
    lecturas, pausas_lectura = _capturar(monkeypatch, [ErrorLectura("timeout de lectura")])
    lectura = _meta(reintentos=3).enviar("alerta")
    assert len(lecturas) == 1
    assert pausas_lectura == []
    assert lectura.clasificacion == "timeout_lectura"
    assert lectura.entregado is False
    assert lectura.sid is None

    conexiones, pausas = _capturar(
        monkeypatch,
        [ErrorConexion("timeout de conexion"), _cuerpo_ok("wamid.DOS")],
    )
    conexion = _meta(reintentos=2).enviar("alerta")
    assert len(conexiones) == 2
    assert pausas == [0.4]
    assert conexion.clasificacion == "aceptada"
    assert conexion.sid == "wamid.DOS"

    agotadas, _pausas = _capturar(
        monkeypatch,
        [ErrorConexion("timeout de conexion"), ErrorConexion("timeout de conexion")],
    )
    fallo = _meta(reintentos=2).enviar("alerta")
    assert len(agotadas) == 2
    assert fallo.clasificacion == "timeout_conexion"
    assert fallo.sid is None


def test_codigo_10_es_permiso_permanente_y_el_path_es_el_phone_number_id(monkeypatch):
    waba = "000999888777666"
    llamadas, pausas = _capturar(
        monkeypatch,
        [_error(400, 10, f"(#10) Viewer cannot access the provided Paid Message Account {waba}")],
    )
    resultado = _meta(reintentos=3).enviar("alerta")
    assert len(llamadas) == 1
    assert pausas == []
    assert resultado.clasificacion == "permiso"
    assert resultado.codigo_http == 400
    assert resultado.sid is None
    assert resultado.entregado is False
    peticion = llamadas[0]
    assert peticion["ruta"] == f"/v25.0/{PHONE_ID}/messages"
    assert waba not in peticion["ruta"]
    assert "waba" not in json.dumps(peticion["carga"]).lower()
    assert "paid" not in json.dumps(peticion["carga"]).lower()
    assert set(peticion["encabezados"]) == {"Authorization", "Content-Type"}


def test_destinatario_no_autorizado_es_permanente(monkeypatch):
    llamadas, pausas = _capturar(monkeypatch, [_error(400, 131030, "Recipient not in allowed list")])
    resultado = _meta(reintentos=3).enviar("alerta")
    assert len(llamadas) == 1
    assert pausas == []
    assert resultado.clasificacion == "destinatario"
    assert resultado.codigo_http == 400
    assert "131030" in (resultado.error or "")


def test_limite_de_solicitudes_reintenta_y_guarda_wamid(monkeypatch):
    llamadas, pausas = _capturar(
        monkeypatch,
        [_error(429, 130429, "Rate limit hit", "traza-ficticia"), _cuerpo_ok()],
    )
    resultado = _meta().enviar("alerta")
    assert len(llamadas) == 2
    assert pausas == [0.4]
    assert resultado.clasificacion == "aceptada"
    assert resultado.sid == WAMID
    assert resultado.entregado is False

    agotadas, _pausas = _capturar(
        monkeypatch,
        [_error(429, 4, "Application request limit reached"), _error(429, 4, "Application request limit reached")],
    )
    fallo = _meta().enviar("alerta")
    assert len(agotadas) == 2
    assert fallo.clasificacion == "limite"
    assert fallo.sid is None

    servidor, pausa_servidor = _capturar(
        monkeypatch,
        [_error(503, 2, "Service temporarily unavailable"), _cuerpo_ok("wamid.TRES")],
    )
    recuperado = _meta().enviar("alerta")
    assert len(servidor) == 2
    assert pausa_servidor == [0.4]
    assert recuperado.sid == "wamid.TRES"
    assert recuperado.clasificacion == "aceptada"


def test_respuesta_inesperada_no_marca_aceptada(monkeypatch):
    llamadas, _pausas = _capturar(monkeypatch, [(200, json.dumps({"ok": True}))])
    resultado = _meta(reintentos=3).enviar("alerta")
    assert len(llamadas) == 1
    assert resultado.clasificacion == "inesperada"
    assert resultado.sid is None
    assert resultado.entregado is False
    assert resultado.codigo_http == 200


def test_whatsapp_deshabilitado_no_llama_a_meta(monkeypatch):
    def prohibido(*_args, **_kwargs):
        raise AssertionError("no debe llamar a Graph")

    monkeypatch.setattr("notifier.intercambiar_https", prohibido)
    configuracion = cargar_configuracion(
        {
            "WHATSAPP_ENABLED": "false",
            "WHATSAPP_PROVIDER": "meta",
            "META_ACCESS_TOKEN": TOKEN,
            "META_PHONE_NUMBER_ID": PHONE_ID,
            "META_WHATSAPP_TO": DESTINO,
            "META_API_VERSION": "v25.0",
        }
    )
    notificador = crear_notificador(configuracion)
    assert isinstance(notificador, NotificadorPrueba)
    assert notificador.enviar("hola").entregado is False
    assert configuracion.canal_resuelto() == "modo_prueba"


def test_credenciales_incompletas_no_tumban_el_incidente(tmp_path, caplog, monkeypatch):
    def prohibido(*_args, **_kwargs):
        raise AssertionError("sin credenciales no se llama a Graph")

    monkeypatch.setattr("notifier.intercambiar_https", prohibido)
    configuracion = cargar_configuracion(
        {
            "WHATSAPP_ENABLED": "true",
            "WHATSAPP_PROVIDER": "meta",
            "META_ACCESS_TOKEN": "",
            "META_PHONE_NUMBER_ID": PHONE_ID,
            "META_WHATSAPP_TO": DESTINO,
            "CALLMEBOT_APIKEY": "apikey-no-usar",
            "CALLMEBOT_PHONE": "5215500000000",
        }
    )
    with caplog.at_level("ERROR"):
        notificador = crear_notificador(configuracion)
    assert isinstance(notificador, NotificadorPrueba)
    assert not isinstance(notificador, NotificadorWhatsAppCallMeBot)
    assert notificador.motivo == "sin_credenciales"
    assert "META_ACCESS_TOKEN" in caplog.text
    assert "monitoreo SNMP" in caplog.text
    assert "apikey-no-usar" not in caplog.text
    _gestor, base = _abrir(tmp_path, notificador)
    fila = base.abiertos()[0]
    assert fila["estado"] == "abierto"
    assert fila["notificacion_deteccion"] == "sin_credenciales"
    assert fila["entregado_deteccion"] == 0


def test_proveedor_meta_no_cae_a_callmebot_ni_a_twilio(monkeypatch):
    def prohibido(*_args, **_kwargs):
        raise AssertionError("elegir canal no debe enviar")

    monkeypatch.setattr("notifier.intercambiar_https", prohibido)
    monkeypatch.setattr("twilio.rest.Client", lambda *_args, **_kwargs: object())
    base = {
        "WHATSAPP_ENABLED": "true",
        "META_API_VERSION": "v25.0",
        "META_PHONE_NUMBER_ID": PHONE_ID,
        "META_WABA_ID": "000999888777666",
        "META_ACCESS_TOKEN": TOKEN,
        "META_WHATSAPP_TO": f"whatsapp:+{DESTINO[:2]} {DESTINO[2:]}",
        "CALLMEBOT_APIKEY": "apikey-no-usar",
        "CALLMEBOT_PHONE": "5215500000000",
        "TWILIO_ACCOUNT_SID": "ACxxx",
        "TWILIO_AUTH_TOKEN": "secreto-twilio",
        "TWILIO_WHATSAPP_FROM": "whatsapp:+1000",
        "TWILIO_WHATSAPP_TO": "whatsapp:+2000",
    }
    meta = cargar_configuracion({**base, "WHATSAPP_PROVIDER": "meta"})
    elegido = crear_notificador(meta)
    assert isinstance(elegido, NotificadorWhatsAppMeta)
    assert elegido._version == "v25.0"
    assert elegido._destino == DESTINO
    assert TOKEN not in meta.texto_publico()
    assert PHONE_ID not in meta.texto_publico()

    implicito = cargar_configuracion({**base, "WHATSAPP_PROVIDER": "", "CALLMEBOT_APIKEY": "", "CALLMEBOT_PHONE": ""})
    assert isinstance(crear_notificador(implicito), NotificadorWhatsAppMeta)

    callmebot = cargar_configuracion({**base, "WHATSAPP_PROVIDER": ""})
    assert isinstance(crear_notificador(callmebot), NotificadorWhatsAppCallMeBot)

    twilio = cargar_configuracion({**base, "WHATSAPP_PROVIDER": "twilio"})
    assert isinstance(crear_notificador(twilio), NotificadorWhatsAppTwilio)


def test_no_reenvia_si_meta_ya_acepto(tmp_path, monkeypatch):
    llamadas, _pausas = _capturar(monkeypatch, [_cuerpo_ok(), _cuerpo_ok()])
    notificador = _meta()
    gestor, base = _abrir(tmp_path, notificador)
    gestor.procesar([NodoObservado("pe1", True, False)], [])
    assert len(llamadas) == 1
    GestorIncidentes(base, notificador, 1)
    assert len(llamadas) == 1
    fila = base.abiertos()[0]
    assert fila["sid_deteccion"] == WAMID
    assert fila["notificacion_deteccion"] == "aceptada"
    assert fila["entregado_deteccion"] == 0


def test_error_de_meta_no_impide_registrar_el_incidente(tmp_path, monkeypatch):
    llamadas, _pausas = _capturar(monkeypatch, [ErrorLectura("timeout de lectura")])
    _gestor, base = _abrir(tmp_path, _meta(reintentos=3))
    assert len(llamadas) == 1
    fila = base.abiertos()[0]
    assert fila["estado"] == "abierto"
    assert fila["notificacion_deteccion"] == "timeout_lectura"
    assert base.contar_abiertos() == 1

    class Roto:
        def enviar(self, _texto):
            raise RuntimeError("meta cayo")

    base_rota = BaseDatos(tmp_path / "rota.sqlite")
    gestor = GestorIncidentes(base_rota, Roto(), 1)
    gestor.procesar([NodoObservado("pe1", True, False)], [])
    assert base_rota.contar_abiertos() == 1
    assert base_rota.abiertos()[0]["notificacion_deteccion"] == "fallo"


def test_fbtrace_se_registra_sin_token(monkeypatch, caplog):
    _capturar(monkeypatch, [_error(400, 190, "token expired", "AbCdEf123")])
    with caplog.at_level("WARNING"):
        resultado = _meta().enviar("alerta")
    assert resultado.clasificacion == "autenticacion"
    assert "fbtrace_id=AbCdEf123" in (resultado.error or "")
    assert "fbtrace_id=AbCdEf123" in caplog.text
    assert TOKEN not in caplog.text
    assert "graph.facebook.com" not in caplog.text


def test_intercambiar_separa_timeout_de_conexion_y_de_lectura(monkeypatch):
    def conexion_agotada(*_args, **_kwargs):
        raise TimeoutError("connect")

    monkeypatch.setattr(socket, "create_connection", conexion_agotada)
    try:
        intercambiar_https("graph.facebook.com", "/v25.0/1/messages", b"{}", {}, 5, 10)
    except ErrorConexion as exc:
        assert str(exc) == "timeout de conexion"
    else:
        raise AssertionError("debía ser timeout de conexión")

    class _Socket:
        def settimeout(self, _valor):
            return None

        def close(self):
            return None

    class _Contexto:
        def wrap_socket(self, sock, server_hostname=None):
            return sock

    class _Conexion:
        def __init__(self, *_args, **_kwargs):
            self.sock = None

        def request(self, *_args, **_kwargs):
            raise TimeoutError("read")

        def close(self):
            return None

    monkeypatch.setattr(socket, "create_connection", lambda *_a, **_k: _Socket())
    monkeypatch.setattr(ssl, "create_default_context", lambda: _Contexto())
    monkeypatch.setattr(http.client, "HTTPSConnection", _Conexion)
    try:
        intercambiar_https("graph.facebook.com", "/v25.0/1/messages", b"{}", {}, 5, 10)
    except ErrorLectura as exc:
        assert str(exc) == "timeout de lectura"
    else:
        raise AssertionError("debía ser timeout de lectura")


def test_alias_antiguo_sigue_seleccionando_meta():
    configuracion = cargar_configuracion(
        {
            "WHATSAPP_ENABLED": "true",
            "WHATSAPP_PROVIDER": "meta",
            "META_WHATSAPP_TOKEN": TOKEN,
            "META_WHATSAPP_PHONE_NUMBER_ID": PHONE_ID,
            "META_WHATSAPP_TO": DESTINO,
        }
    )
    assert configuracion.canal_resuelto() == "meta"
    assert configuracion.meta_version == "v21.0"
    assert configuracion.meta_token == TOKEN

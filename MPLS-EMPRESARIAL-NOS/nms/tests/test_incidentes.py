from conftest import TOPOLOGIA
from database import BaseDatos
from incident_manager import GestorIncidentes, nodos_desde_muestras
from inventory import cargar_inventario
from link_monitor import EnlaceObservado, ExtremoObservado, evaluar
from notifier import NotificadorPrueba, NotificadorTelegram, NotificadorWhatsAppMeta, NotificadorWhatsAppTwilio
from poller import Sondeador
from snmp_manager import MuestraInterfaz, MuestraNodo, muestra_inalcanzable


def _iface(nombre: str, admin: int, oper: int) -> MuestraInterfaz:
    return MuestraInterfaz(1, nombre, nombre, admin, oper, 0, 0, 0, 0, 64)


def _gestor(tmp_path, umbral=3, notificador=None):
    base = BaseDatos(tmp_path / "nms.sqlite")
    aviso = notificador or NotificadorPrueba()
    return GestorIncidentes(base, aviso, umbral), aviso, base


def _muestra(nombre: str, interfaces: dict) -> MuestraNodo:
    return MuestraNodo(nombre, "172.20.22.11", True, None, nombre, "RouterOS", 100, 1.0, "t", interfaces)


def _ciclo_nucleo(oper_pe: int, oper_p: int, admin_pe: int = 1):
    inventario = cargar_inventario(TOPOLOGIA)
    muestras = {
        "pe1": _muestra("pe1", {"ether3": _iface("ether3", admin_pe, oper_pe)}),
        "p": _muestra("p", {"ether2": _iface("ether2", 1, oper_p)}),
    }
    enlaces = [enlace for enlace in evaluar(inventario, muestras) if enlace.identificador == "p:ether2--pe1:ether3"]
    return inventario, muestras, enlaces


def test_linea_base_no_alerta_al_arrancar_y_si_tras_la_ventana(tmp_path):
    gestor, aviso, base = _gestor(tmp_path, umbral=3)
    inventario, muestras, enlaces = _ciclo_nucleo(2, 2)
    nodos = nodos_desde_muestras(inventario, muestras)
    gestor.procesar(nodos, enlaces)
    assert base.contar_abiertos() == 0
    assert aviso.textos == []
    gestor.procesar(nodos, enlaces)
    assert base.contar_abiertos() == 0
    gestor.procesar(nodos, enlaces)
    assert base.contar_abiertos() == 1
    assert len(aviso.textos) == 1
    assert "ALERTA CRÍTICA" in aviso.textos[0]
    assert "Detección: SNMP" in aviso.textos[0]


def test_un_incidente_por_enlace_aunque_los_dos_extremos_caigan(tmp_path):
    gestor, aviso, base = _gestor(tmp_path, umbral=1)
    inventario, muestras, enlaces = _ciclo_nucleo(2, 2)
    assert enlaces[0].extremo_a.estado == "DOWN"
    assert enlaces[0].extremo_b.estado == "DOWN"
    nodos = nodos_desde_muestras(inventario, muestras)
    for _ in range(4):
        gestor.procesar(nodos, enlaces)
    abiertos = base.abiertos()
    assert len(abiertos) == 1
    assert abiertos[0]["tipo"] == "enlace"
    assert abiertos[0]["enlace"] == "p:ether2--pe1:ether3"
    assert len(aviso.textos) == 1


def test_recuperacion_avisa_una_vez_y_guarda_duracion(tmp_path):
    gestor, aviso, base = _gestor(tmp_path, umbral=2)
    inventario, muestras, caido = _ciclo_nucleo(2, 2)
    nodos = nodos_desde_muestras(inventario, muestras)
    gestor.procesar(nodos, caido)
    gestor.procesar(nodos, caido)
    _, muestras_up, sano = _ciclo_nucleo(1, 1)
    nodos_up = nodos_desde_muestras(inventario, muestras_up)
    gestor.procesar(nodos_up, sano)
    assert base.contar_abiertos() == 1
    gestor.procesar(nodos_up, sano)
    assert base.contar_abiertos() == 0
    historial = base.listar("recuperado")
    assert len(historial) == 1
    assert historial[0]["duracion_segundos"] is not None
    assert historial[0]["duracion_segundos"] >= 0
    assert "T" in historial[0]["inicio"]
    assert historial[0]["inicio"] not in aviso.textos[1]
    assert len(aviso.textos) == 2
    assert "ENLACE RESTABLECIDO" in aviso.textos[1]
    assert "El enlace vuelve a estar operativo." in aviso.textos[1]
    assert "Duración:" in aviso.textos[1]
    assert "Inicio:" in aviso.textos[1]
    assert "Resolución:" in aviso.textos[1]
    assert "Operativo (UP)" in aviso.textos[1]


def test_admin_down_de_un_puerto_de_enlace(tmp_path):
    gestor, aviso, base = _gestor(tmp_path, umbral=1)
    inventario, muestras, enlaces = _ciclo_nucleo(2, 1, admin_pe=2)
    assert enlaces[0].estado == "ADMIN_DOWN"
    gestor.procesar(nodos_desde_muestras(inventario, muestras), enlaces)
    fila = base.abiertos()[0]
    assert fila["tipo"] == "admin_down"
    assert fila["severidad"] == "advertencia"
    assert "ADVERTENCIA" in aviso.textos[0]
    assert "FALLA CRÍTICA" not in aviso.textos[0]


def test_gestion_no_abre_incidente(tmp_path):
    gestor, aviso, base = _gestor(tmp_path, umbral=1)
    enlace = EnlaceObservado(
        "p:ether1--pe1:ether1",
        ExtremoObservado("pe1", "ether1", "DOWN", True),
        ExtremoObservado("p", "ether1", "DOWN", True),
        "DOWN",
        "ambos_extremos",
        vigilado=False,
    )
    gestor.procesar([], [enlace, enlace])
    assert base.contar_abiertos() == 0
    assert aviso.textos == []


def test_inalcanzable_abre_incidente_de_dispositivo_y_no_tumba_enlaces(tmp_path):
    inventario = cargar_inventario(TOPOLOGIA)

    class SnmpFalso:
        def consultar(self, nodo, interfaces_esperadas=None, marca=""):
            return muestra_inalcanzable(nodo.nombre, nodo.direccion_gestion, "timeout", marca or "t")

    aviso = NotificadorPrueba()
    base = BaseDatos(tmp_path / "nms.sqlite")
    incidentes = GestorIncidentes(base, aviso, 3)
    sondeador = Sondeador(inventario, SnmpFalso(), incidentes, 5, 2)
    try:
        for _ in range(3):
            foto = sondeador.ejecutar_ciclo()
        assert all(enlace.estado != "DOWN" for enlace in foto.enlaces.values())
        assert all(not muestra.interfaces for muestra in foto.nodos.values())
        abiertos = base.abiertos()
        assert len(abiertos) == 10
        assert sum(1 for fila in abiertos if fila["tipo"] == "dispositivo") == 8
        assert sum(1 for fila in abiertos if fila["tipo"] == "servicio") == 2
        assert all(fila["notificacion_deteccion"] == "modo_prueba" for fila in abiertos)
        assert len(aviso.textos) == 10
        assert sum("DISPOSITIVO INACCESIBLE" in texto for texto in aviso.textos) == 8
        assert sum("no llega a su servidor" in texto for texto in aviso.textos) == 2
        assert all("ALERTA CRÍTICA" not in texto for texto in aviso.textos)
    finally:
        sondeador.detener()


def test_fallo_del_proveedor_no_borra_el_incidente(tmp_path):
    class Mensajes:
        def __init__(self):
            self.intentos = 0

        def create(self, **_kwargs):
            self.intentos += 1
            raise RuntimeError("proveedor caido token-super-secreto")

        def __call__(self, _sid):
            raise AssertionError("no debe consultar entrega sin sid")

    class Cliente:
        def __init__(self):
            self.messages = Mensajes()

    cliente = Cliente()
    notificador = NotificadorWhatsAppTwilio(
        cliente, "whatsapp:+1000", "whatsapp:+2000", reintentos=2, token="token-super-secreto"
    )
    gestor, _aviso, base = _gestor(tmp_path, umbral=1, notificador=notificador)
    inventario, muestras, enlaces = _ciclo_nucleo(2, 2)
    gestor.procesar(nodos_desde_muestras(inventario, muestras), enlaces)
    fila = base.abiertos()[0]
    assert fila["estado"] == "abierto"
    assert fila["notificacion_deteccion"] == "fallo"
    assert cliente.messages.intentos == 2
    assert "token-super-secreto" not in (fila["error_notificacion"] or "")
    avisos = base.avisos_de(fila["id"])
    assert avisos and avisos[0]["estado_solicitud"] == "fallo"


def test_telegram_urllib_guarda_message_id_y_el_error_http_no_borra_el_incidente(tmp_path, monkeypatch, caplog):
    import io
    import json
    import urllib.error
    from email.message import Message

    token = "token-super-secreto"
    chat = "424242"
    modo = {"valor": "exito"}
    intentos_http = {"n": 0}
    textos = []

    class Respuesta:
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

    def urlopen(peticion, timeout=None):
        textos.append(json.loads(peticion.data.decode())["text"])
        if modo["valor"] == "exito":
            return Respuesta({"ok": True, "result": {"message_id": 91}})
        if modo["valor"] == "falso":
            return Respuesta({"ok": False, "description": "Bad Request: chat not found"})
        intentos_http["n"] += 1
        cuerpo = json.dumps(
            {"ok": False, "description": "Forbidden: bot was blocked by the user"}
        ).encode()
        raise urllib.error.HTTPError(
            peticion.full_url,
            403,
            "Forbidden",
            Message(),
            io.BytesIO(cuerpo),
        )

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    notificador = NotificadorTelegram(token, chat, reintentos=2)
    with caplog.at_level("WARNING"):
        gestor, _aviso, base = _gestor(tmp_path, umbral=1, notificador=notificador)
        inventario, muestras, enlaces = _ciclo_nucleo(2, 2)
        gestor.procesar(nodos_desde_muestras(inventario, muestras), enlaces)
        fila = base.abiertos()[0]
        assert fila["estado"] == "abierto"
        assert fila["notificacion_deteccion"] == "entregado"
        assert fila["entregado_deteccion"] == 1
        assert fila["sid_deteccion"] == "91"
        assert "ALERTA CRÍTICA" in textos[0]
        assert "INC-" in textos[0]
        assert "Fuera de servicio (DOWN)" in textos[0]
        assert "Detección: SNMP" in textos[0]
        assert "PE1:ether3" in textos[0]
        assert "P:ether2" in textos[0]

        modo["valor"] = "falso"
        rechazado = notificador.enviar("alerta")
        assert rechazado.entregado is False
        assert rechazado.sid is None
        assert rechazado.clasificacion == "solicitado"

        modo["valor"] = "http"
        gestor_http, _aviso_http, base_http = _gestor(
            tmp_path / "http", umbral=1, notificador=notificador
        )
        gestor_http.procesar(nodos_desde_muestras(inventario, muestras), enlaces)
        fallo = base_http.abiertos()[0]
        assert fallo["estado"] == "abierto"
        assert fallo["entregado_deteccion"] == 0
        assert fallo["sid_deteccion"] is None
        assert fallo["notificacion_deteccion"] == "fallo"
        assert fallo["error_notificacion"] == "HTTP 403: Forbidden: bot was blocked by the user"
        assert intentos_http["n"] == 2
        assert base_http.contar_abiertos() == 1

    assert token not in caplog.text
    assert chat not in caplog.text
    assert "api.telegram.org/bot" not in caplog.text
    assert token not in (fallo["error_notificacion"] or "")


def test_meta_guarda_el_id_y_el_error_400_no_marca_entregado(tmp_path, monkeypatch, caplog):
    import json

    token = "token-meta-super-secreto"
    phone_id = "109988776655"
    digitos = "525512345678"
    modo = {"valor": "exito"}
    llamadas = []

    def intercambiar(host, ruta, carga, encabezados, timeout_conexion, timeout_lectura):
        llamadas.append(ruta)
        assert host == "graph.facebook.com"
        assert ruta == f"/v21.0/{phone_id}/messages"
        assert "?" not in ruta
        assert encabezados["Authorization"] == f"Bearer {token}"
        assert encabezados["Content-Type"] == "application/json"
        assert timeout_conexion == 5
        assert timeout_lectura == 10
        cuerpo = json.loads(carga.decode())
        assert cuerpo["messaging_product"] == "whatsapp"
        assert cuerpo["recipient_type"] == "individual"
        assert cuerpo["to"] == digitos
        assert not cuerpo["to"].startswith("521")
        assert cuerpo["type"] == "text"
        assert cuerpo["text"]["preview_url"] is False
        assert "ALERTA CRÍTICA" in cuerpo["text"]["body"]
        assert "Detección: SNMP" in cuerpo["text"]["body"]
        if modo["valor"] == "exito":
            return 200, json.dumps(
                {
                    "messaging_product": "whatsapp",
                    "contacts": [{"input": digitos, "wa_id": digitos}],
                    "messages": [{"id": "wamid.HBgLTEST"}],
                }
            )
        volcado = (
            token
            + phone_id
            + digitos
            + f"https://graph.facebook.com/v21.0/{phone_id}/messages?access_token={token}"
        ) * 20
        return 400, json.dumps(
            {
                "error": {
                    "message": "(#131047) Re-engagement message",
                    "code": 131047,
                    "debug": volcado,
                }
            }
        )

    monkeypatch.setattr("notifier.intercambiar_https", intercambiar)
    notificador = NotificadorWhatsAppMeta(
        token,
        phone_id,
        "whatsapp:+52 55-1234-5678",
        reintentos=2,
    )
    with caplog.at_level("WARNING"):
        gestor, _aviso, base = _gestor(tmp_path, umbral=1, notificador=notificador)
        inventario, muestras, enlaces = _ciclo_nucleo(2, 2)
        gestor.procesar(nodos_desde_muestras(inventario, muestras), enlaces)
        fila = base.abiertos()[0]
        assert fila["estado"] == "abierto"
        assert fila["notificacion_deteccion"] == "aceptada"
        assert fila["entregado_deteccion"] == 0
        assert fila["estado_solicitud_deteccion"] == "aceptada"
        assert fila["sid_deteccion"] == "wamid.HBgLTEST"
        assert len(llamadas) == 1

        modo["valor"] = "error"
        gestor_http, _aviso_http, base_http = _gestor(
            tmp_path / "http", umbral=1, notificador=notificador
        )
        gestor_http.procesar(nodos_desde_muestras(inventario, muestras), enlaces)
        fallo = base_http.abiertos()[0]
        assert fallo["estado"] == "abierto"
        assert fallo["entregado_deteccion"] == 0
        assert fallo["sid_deteccion"] is None
        assert fallo["notificacion_deteccion"] == "politica"
        assert fallo["error_notificacion"] == "HTTP 400: (#131047) Re-engagement message (code 131047)"
        assert len(llamadas) == 2
        assert base_http.contar_abiertos() == 1

    assert token not in caplog.text
    assert phone_id not in caplog.text
    assert digitos not in caplog.text
    assert "access_token" not in caplog.text
    assert "graph.facebook.com" not in caplog.text
    assert token not in (fallo["error_notificacion"] or "")
    assert phone_id not in (fallo["error_notificacion"] or "")
    assert digitos not in (fallo["error_notificacion"] or "")
    assert len(fallo["error_notificacion"] or "") < 180

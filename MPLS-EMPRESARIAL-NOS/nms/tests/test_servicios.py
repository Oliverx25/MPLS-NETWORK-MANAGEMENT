import json

from conftest import TOPOLOGIA
from incident_manager import GestorIncidentes
from inventory import cargar_inventario
from notifier import NotificadorPrueba
from servicios import SERVICIOS, camino_abierto, evaluar_servicios, ping_contesta
from simulacion import cortar_trafico, fijar_snmp
from database import BaseDatos


def _estados_sanos():
    estados = {}
    for servicio in SERVICIOS:
        estados[servicio.acceso] = "UP"
        estados[servicio.salida] = "UP"
        estados[servicio.lan] = "UP"
        for ruta in servicio.nucleo:
            for hop in ruta:
                estados[hop] = "UP"
    return estados


def test_el_nucleo_admin_corta_las_dos_sedes():
    estados = _estados_sanos()
    estados["p:ether2--pe1:ether3"] = "ADMIN_DOWN"
    estados["p2:ether4--pe1:ether4"] = "ADMIN_DOWN"
    assert camino_abierto(estados, SERVICIOS[0]) is False
    assert camino_abierto(estados, SERVICIOS[1]) is False
    observados = evaluar_servicios(estados, {"a": None, "b": None})
    assert [item.cortado for item in observados] == [True, True]


def test_un_camino_del_nucleo_alcanza():
    estados = _estados_sanos()
    estados["p:ether2--pe1:ether3"] = "ADMIN_DOWN"
    assert camino_abierto(estados, SERVICIOS[0]) is True


def test_el_ping_manda_sobre_el_camino():
    sanos = _estados_sanos()
    cortados = evaluar_servicios(sanos, {"a": False, "b": True})
    assert cortados[0].cortado is True
    assert cortados[0].detalle.startswith("el ping")
    assert cortados[1].cortado is False


def test_ping_con_perdida_total_no_contesta():
    cuerpo = json.dumps([{"host": "10.20.20.10", "packet-loss": "100", "received": "0", "sent": "1"}])
    assert ping_contesta(cuerpo) is False
    assert ping_contesta(json.dumps([{"received": "1", "packet-loss": "0"}])) is True


def test_servicio_cortado_abre_corte_de_comunicacion(tmp_path):
    from servicios import ServicioObservado

    base = BaseDatos(tmp_path / "nms.sqlite")
    aviso = NotificadorPrueba()
    gestor = GestorIncidentes(base, aviso, 1)
    gestor.procesar([], [], [ServicioObservado("a", "sede A → srv-a", True, "ping")])
    fila = base.abiertos()[0]
    assert fila["tipo"] == "servicio"
    assert "CORTE DE COMUNICACIÓN" in aviso.textos[0]
    assert "no llega a su servidor" in aviso.textos[0]
    gestor.procesar([], [], [ServicioObservado("a", "sede A → srv-a", False, "ok")])
    assert base.contar_abiertos() == 0
    assert "Volvió la comunicación de la sede" in aviso.textos[1]


def test_cortar_trafico_no_deshabilita_puertos():
    inventario = cargar_inventario(TOPOLOGIA)
    llamadas = []

    class Respuesta:
        def __init__(self, cuerpo):
            self._cuerpo = cuerpo

        def read(self):
            return self._cuerpo

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def abrir(solicitud, timeout):
        cuerpo = solicitud.data.decode() if solicitud.data else ""
        llamadas.append((solicitud.full_url, cuerpo))
        if solicitud.full_url.endswith("/filter"):
            return Respuesta(b"[]")
        return Respuesta(b"{}")

    texto = cortar_trafico(inventario, "a", "admin", "admin", abrir)
    assert "sin apagar puertos" in texto
    assert not any("disabled" in cuerpo for _, cuerpo in llamadas)
    altas = [json.loads(cuerpo) for url, cuerpo in llamadas if url.endswith("/add")]
    assert {alta["chain"] for alta in altas} == {"forward", "output"}
    assert all(alta["dst-address"] == "10.20.20.10" for alta in altas)


def test_snmp_off_no_toca_interfaces():
    inventario = cargar_inventario(TOPOLOGIA)
    vistos = []

    class Respuesta:
        def read(self):
            return b"{}"

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def abrir(solicitud, timeout):
        vistos.append((solicitud.full_url, json.loads(solicitud.data.decode())))
        return Respuesta()

    assert fijar_snmp(inventario, "ce1", False, "admin", "admin", abrir) == "SNMP de ce1 apagado"
    assert vistos == [("http://172.20.22.21/rest/snmp/set", {"enabled": "false"})]


def test_el_ping_sale_con_la_ip_de_la_lan():
    from simulacion import ping_destino

    class Respuesta:
        def read(self):
            return b'[{"received":"1","packet-loss":"0"}]'

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    vistos = []

    def abrir(solicitud, timeout):
        vistos.append(json.loads(solicitud.data.decode()))
        return Respuesta()

    assert ping_destino("172.20.22.21", "10.20.20.10", "admin", "admin", abrir, origen="10.10.10.1") is True
    assert vistos == [{"address": "10.20.20.10", "count": "1", "src-address": "10.10.10.1"}]

import time

from snmp_manager import (
    OID_IF_ADMIN,
    OID_IF_DESCR,
    OID_IF_HC_IN,
    OID_IF_HC_OUT,
    OID_IF_IN_ERRORS,
    OID_IF_IN_OCTETS,
    OID_IF_NAME,
    OID_IF_OPER,
    OID_IF_OUT_ERRORS,
    OID_IF_OUT_OCTETS,
    OID_SYS_DESCR,
    OID_SYS_NAME,
    OID_SYS_UPTIME,
    ErrorAgente,
    GestorSnmp,
)


class _Nodo:
    nombre = "pe1"
    direccion_gestion = "172.20.22.11"


class TransporteScript:
    def __init__(self, responder):
        self.responder = responder
        self.llamadas = []

    def consultar(self, direccion, puerto, comunidad, timeout, reintentos, oids, prefijos):
        self.llamadas.append({"oids": list(oids), "prefijos": list(prefijos)})
        return self.responder(list(oids), list(prefijos))


def _responder_32(oids, prefijos):
    if prefijos:
        return {f"{OID_IF_NAME}.3": "ether3", f"{OID_IF_DESCR}.3": "ether3"}
    if OID_SYS_NAME in oids:
        return {OID_SYS_NAME: "pe1", OID_SYS_DESCR: "RouterOS", OID_SYS_UPTIME: 1000}
    if any(oid.startswith(OID_IF_HC_IN) for oid in oids):
        return {oid: None for oid in oids}
    return {
        f"{OID_IF_ADMIN}.3": 1,
        f"{OID_IF_OPER}.3": 1,
        f"{OID_IF_IN_OCTETS}.3": 100,
        f"{OID_IF_OUT_OCTETS}.3": 200,
        f"{OID_IF_IN_ERRORS}.3": 0,
        f"{OID_IF_OUT_ERRORS}.3": 1,
        f"{OID_IF_DESCR}.3": "ether3",
    }


def test_si_el_contador_de_64_bits_falla_se_marca_el_de_32():
    gestor = GestorSnmp("mpls-ro", transporte=TransporteScript(_responder_32))
    muestra = gestor.consultar(_Nodo(), ["ether3"], "t")
    assert muestra.alcanzable is True
    assert muestra.ancho_contador == 32
    assert muestra.interfaces["ether3"].ancho_contador == 32
    assert muestra.interfaces["ether3"].octetos_rx == 100
    assert muestra.interfaces["ether3"].octetos_tx == 200


def test_agente_sin_respuesta_no_rellena_interfaces_down():
    def responder(_oids, _prefijos):
        raise ErrorAgente("No SNMP response received before timeout")

    gestor = GestorSnmp("mpls-ro", transporte=TransporteScript(responder))
    muestra = gestor.consultar(_Nodo(), ["ether3"], "t")
    assert muestra.alcanzable is False
    assert muestra.interfaces == {}
    assert "mpls-ro" not in (muestra.error or "")


def test_la_cache_de_ifindex_evita_el_segundo_recorrido():
    transporte = TransporteScript(_responder_32)
    gestor = GestorSnmp("mpls-ro", cache_segundos=60, transporte=transporte)
    gestor.consultar(_Nodo(), ["ether3"], "t1")
    time.sleep(0.01)
    gestor.consultar(_Nodo(), ["ether3"], "t2")
    recorridos = [llamada for llamada in transporte.llamadas if llamada["prefijos"]]
    assert len(recorridos) == 1

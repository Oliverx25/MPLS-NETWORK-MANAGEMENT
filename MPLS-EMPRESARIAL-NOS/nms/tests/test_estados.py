from conftest import TOPOLOGIA
from inventory import cargar_inventario
from link_monitor import (
    clasificar_interfaz,
    correlacionar_enlace,
    enlace_vigilado,
    evaluar,
    interfaz_excluida,
)
from snmp_manager import MuestraInterfaz, MuestraNodo


def _iface(nombre: str, admin: int, oper: int) -> MuestraInterfaz:
    return MuestraInterfaz(
        indice=1,
        nombre=nombre,
        descripcion=nombre,
        admin=admin,
        oper=oper,
        octetos_rx=0,
        octetos_tx=0,
        errores_rx=0,
        errores_tx=0,
        ancho_contador=64,
    )


def _muestra(nombre: str, interfaces: dict[str, MuestraInterfaz], alcanzable: bool = True) -> MuestraNodo:
    return MuestraNodo(
        nombre=nombre,
        direccion="172.20.22.11",
        alcanzable=alcanzable,
        error=None if alcanzable else "timeout",
        sys_name=nombre,
        sys_descr="RouterOS",
        sys_uptime=1000,
        instante=1.0,
        marca_tiempo="2026-12-07T00:00:00+00:00",
        interfaces=interfaces,
    )


def test_clasificacion_de_interfaz():
    assert clasificar_interfaz(1, 1) == "UP"
    assert clasificar_interfaz(1, 2) == "DOWN"
    assert clasificar_interfaz(2, 2) == "ADMIN_DOWN"
    assert clasificar_interfaz(1, 7) == "DEGRADED"
    assert clasificar_interfaz(1, 4) == "UNKNOWN"
    assert clasificar_interfaz(2, 2, nodo_inalcanzable=True) == "UNREACHABLE"


def test_nodo_inalcanzable_no_tumba_las_interfaces():
    inventario = cargar_inventario(TOPOLOGIA)
    muestras = {
        nodo.nombre: _muestra(nodo.nombre, {}, alcanzable=False)
        for nodo in inventario.nodos_snmp()
    }
    enlaces = {enlace.identificador: enlace for enlace in evaluar(inventario, muestras)}
    assert all(enlace.estado != "DOWN" for enlace in enlaces.values())
    hacia_cliente = next(enlace for enlace in enlaces.values() if enlace.extremo_a.nodo == "pc-a")
    assert hacia_cliente.extremo_a.estado == "SIN_AGENTE"
    assert hacia_cliente.extremo_b.estado == "UNREACHABLE"
    assert hacia_cliente.estado == "UNREACHABLE"
    assert hacia_cliente.alcance == "un_extremo"
    nucleo = next(enlace for enlace in enlaces.values() if enlace.identificador == "p:ether2--pe1:ether3")
    assert nucleo.estado == "UNREACHABLE"
    assert nucleo.alcance == "ambos_extremos"
    assert nucleo.extremo_a.estado == "UNREACHABLE"
    assert nucleo.extremo_b.estado == "UNREACHABLE"


def test_correlacion_de_dos_extremos_y_de_un_solo_agente():
    assert correlacionar_enlace("UP", "UP", True, True) == ("UP", "ambos_extremos")
    assert correlacionar_enlace("DOWN", "UP", True, True) == ("DOWN", "ambos_extremos")
    assert correlacionar_enlace("DOWN", "DOWN", True, True) == ("DOWN", "ambos_extremos")
    assert correlacionar_enlace("ADMIN_DOWN", "DOWN", True, True) == ("ADMIN_DOWN", "ambos_extremos")
    assert correlacionar_enlace("UNREACHABLE", "UP", True, True) == ("UNREACHABLE", "ambos_extremos")
    assert correlacionar_enlace("UP", "SIN_AGENTE", True, False) == ("UP", "un_extremo")
    assert correlacionar_enlace("DOWN", "SIN_AGENTE", True, False) == ("DOWN", "un_extremo")


def test_enlace_con_el_cliente_usa_solo_el_ce():
    inventario = cargar_inventario(TOPOLOGIA)
    muestras = {
        "ce1": _muestra("ce1", {"ether3": _iface("ether3", 1, 1), "ether2": _iface("ether2", 1, 1)}),
    }
    enlace = next(item for item in evaluar(inventario, muestras) if item.extremo_a.nodo == "pc-a")
    assert enlace.extremo_a.estado == "SIN_AGENTE"
    assert enlace.extremo_b.estado == "UP"
    assert enlace.estado == "UP"
    assert enlace.alcance == "un_extremo"
    assert "pc-a" not in {nodo.nombre for nodo in inventario.nodos_snmp()}


def test_gestion_y_loopback_no_se_vigilan():
    assert interfaz_excluida("ether1")
    assert interfaz_excluida("loopback0")
    assert interfaz_excluida("lo")
    assert not interfaz_excluida("ether3")
    inventario = cargar_inventario(TOPOLOGIA)
    assert all(enlace_vigilado(enlace, inventario.nodos) for enlace in inventario.enlaces)
    from inventory import Enlace, Extremo

    gestion = Enlace("pe1:ether1--p:ether1", Extremo("pe1", "ether1"), Extremo("p", "ether1"))
    assert enlace_vigilado(gestion, inventario.nodos) is False

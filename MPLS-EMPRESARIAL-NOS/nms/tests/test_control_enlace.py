import json

import pytest

from conftest import TOPOLOGIA
from config import cargar_configuracion
from control_enlace import ControlError, aplicar, listar, resolver
from inventory import cargar_inventario


class _Respuesta:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return b"{}"


def _inventario():
    return cargar_inventario(TOPOLOGIA)


def test_un_puerto_chr_resuelve_su_gestion():
    pares = resolver(_inventario(), ["pe1", "ether3"])
    assert [(nodo.nombre, interfaz, nodo.direccion_gestion) for nodo, interfaz in pares] == [
        ("pe1", "ether3", "172.20.22.11")
    ]


def test_ether1_y_el_cliente_no_se_tocan():
    inventario = _inventario()
    with pytest.raises(ControlError, match="gestión"):
        resolver(inventario, ["pe1", "ether1"])
    with pytest.raises(ControlError, match="no es un CHR"):
        resolver(inventario, ["pc-a", "eth1"])


def test_el_enlace_incluye_cada_extremo_chr():
    pares = resolver(_inventario(), ["p:ether2--pe1:ether3"])
    assert [(nodo.nombre, interfaz) for nodo, interfaz in pares] == [("p", "ether2"), ("pe1", "ether3")]


def test_el_enlace_hacia_el_cliente_solo_toca_el_ce():
    pares = resolver(_inventario(), ["ce1:ether3--pc-a:eth1"])
    assert [(nodo.nombre, interfaz) for nodo, interfaz in pares] == [("ce1", "ether3")]


def test_aplicar_envia_disabled_y_no_restaura():
    llamadas = []

    def abrir(solicitud, timeout):
        llamadas.append(
            {
                "url": solicitud.full_url,
                "cuerpo": json.loads(solicitud.data.decode()),
                "timeout": timeout,
            }
        )
        return _Respuesta()

    hechos = aplicar(_inventario(), ["pe1:ether3"], True, "admin", "admin", abrir)
    assert hechos == ["pe1 ether3 apagada"]
    assert llamadas == [
        {
            "url": "http://172.20.22.11/rest/interface/set",
            "cuerpo": {"numbers": "ether3", "disabled": "true"},
            "timeout": 8,
        }
    ]


def test_lista_nombra_el_enlace_de_pe1():
    texto = "\n".join(listar(_inventario()))
    assert "p:ether2--pe1:ether3  ->  p ether2, pe1 ether3" in texto


def test_la_clave_rest_no_sale_en_el_texto_publico():
    configuracion = cargar_configuracion({"ROS_CLAVE": "secreto-rest", "ROS_USUARIO": "operador"})
    assert configuracion.ros_usuario == "operador"
    assert configuracion.ros_clave == "secreto-rest"
    assert "secreto-rest" not in configuracion.texto_publico()

from pathlib import Path

import yaml

from conftest import ANOTACIONES, DESPLIEGUE, TOPOLOGIA
from inventory import cargar_inventario


def test_fixture_tiene_doce_nodos_mas_inet():
    inventario = cargar_inventario(TOPOLOGIA)
    assert inventario.nombre == "mpls-nos"
    assert len(inventario.nodos) == 13
    assert set(inventario.nodos) == {
        "pe1", "pe2", "p", "p2", "ce1", "ce2", "ce-b1", "ce-b2",
        "pc-a", "srv-a", "pc-b", "srv-b", "inet",
    }
    assert len(inventario.enlaces) == 15


def test_roles_ip_e_imagen_salen_del_yaml():
    inventario = cargar_inventario(TOPOLOGIA)
    pe1 = inventario.nodos["pe1"]
    assert pe1.rol == "PE"
    assert pe1.empresa == "ISP"
    assert pe1.direccion_gestion == "172.20.22.11"
    assert pe1.imagen == "mikrotik/chr:7.24.5"
    assert pe1.admite_snmp is True
    ce1 = inventario.nodos["ce1"]
    assert (ce1.rol, ce1.empresa, ce1.sede) == ("CE", "A", "sucursal")
    assert inventario.nodos["ce2"].sede == "centro de datos"
    assert inventario.nodos["ce-b1"].empresa == "B"
    assert inventario.nodos["p"].rol == "P"
    assert inventario.nodos["pc-a"].admite_snmp is False
    assert inventario.nodos["pc-a"].imagen == "python:3.12-alpine"
    inet = inventario.nodos["inet"]
    assert inet.rol == "externo"
    assert inet.admite_snmp is False


def test_extremo_en_forma_de_mapa_conserva_nodo_e_interfaz(tmp_path: Path):
    documento = yaml.safe_load(TOPOLOGIA.read_text(encoding="utf-8"))
    documento["topology"]["links"][0] = {
        "type": "veth",
        "endpoints": [
            {"node": "pc-a", "interface": "eth1", "mac": "02:10:10:00:00:0a"},
            {"node": "ce1", "interface": "ether3"},
        ],
    }
    ruta = tmp_path / "topo.clab.yml"
    ruta.write_text(yaml.safe_dump(documento), encoding="utf-8")
    inventario = cargar_inventario(ruta)
    pares = {
        (enlace.extremo_a.nodo, enlace.extremo_a.interfaz, enlace.extremo_b.nodo, enlace.extremo_b.interfaz)
        for enlace in inventario.enlaces
    }
    assert ("pc-a", "eth1", "ce1", "ether3") in pares
    assert len(inventario.enlaces) == 15


def test_el_enlace_no_se_copia_a_mano():
    inventario = cargar_inventario(TOPOLOGIA)
    pares = {(enlace.extremo_a.nodo, enlace.extremo_a.interfaz, enlace.extremo_b.nodo, enlace.extremo_b.interfaz) for enlace in inventario.enlaces}
    assert ("pc-a", "eth1", "ce1", "ether3") in pares
    assert ("pe1", "ether3", "p", "ether2") in pares
    assert ("ce1", "ether4", "inet", "eth1") in pares


def test_un_nodo_nuevo_en_el_yaml_aparece(tmp_path: Path):
    documento = yaml.safe_load(TOPOLOGIA.read_text(encoding="utf-8"))
    documento["topology"]["nodes"]["extra"] = {
        "kind": "linux",
        "image": "python:3.12-alpine",
        "mgmt-ipv4": "172.20.22.99",
    }
    ruta = tmp_path / "topo.clab.yml"
    ruta.write_text(yaml.safe_dump(documento), encoding="utf-8")
    inventario = cargar_inventario(ruta)
    assert "extra" in inventario.nodos
    assert inventario.nodos["extra"].direccion_gestion == "172.20.22.99"
    assert inventario.nodos["extra"].rol == "desconocido"
    assert inventario.nodos["extra"].admite_snmp is False


def test_chr_desconocido_si_admite_snmp(tmp_path: Path):
    documento = yaml.safe_load(TOPOLOGIA.read_text(encoding="utf-8"))
    documento["topology"]["nodes"]["pe3"] = {"kind": "mikrotik_chr", "mgmt-ipv4": "172.20.22.15"}
    ruta = tmp_path / "topo.clab.yml"
    ruta.write_text(yaml.safe_dump(documento), encoding="utf-8")
    nodo = cargar_inventario(ruta).nodos["pe3"]
    assert nodo.admite_snmp is True
    assert nodo.imagen == "mikrotik/chr:7.24.5"
    assert nodo.rol == "desconocido"


def test_topology_data_no_es_la_fuente_de_los_enlaces():
    inventario = cargar_inventario(TOPOLOGIA, DESPLIEGUE)
    assert inventario.nodos["pe1"].desplegado is True
    assert inventario.nodos["pc-a"].desplegado is True
    assert inventario.nodos["ce1"].desplegado is False
    assert inventario.nodos["inet"].desplegado is False
    assert all("fantasma" not in enlace.identificador for enlace in inventario.enlaces)
    assert len(inventario.enlaces) == 15


def test_sin_topology_data_el_despliegue_queda_sin_contrastar():
    inventario = cargar_inventario(TOPOLOGIA)
    assert all(nodo.desplegado is None for nodo in inventario.nodos.values())


def test_anotaciones_de_fixture_se_leen():
    assert ANOTACIONES.is_file()

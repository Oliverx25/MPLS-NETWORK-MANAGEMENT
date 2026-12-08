from conftest import ANOTACIONES, TOPOLOGIA
from inventory import cargar_inventario
from topology import (
    USA_POSICION_RELATIVA,
    cargar_anotaciones,
    construir_elementos,
    coordenada_relativa,
)


def test_posiciones_preset_y_grupo():
    inventario = cargar_inventario(TOPOLOGIA)
    anotaciones = cargar_anotaciones(ANOTACIONES)
    elementos, firma = construir_elementos(inventario, anotaciones)
    por_id = {elemento["data"]["id"]: elemento for elemento in elementos}
    assert por_id["pe1"]["position"] == {"x": 480, "y": 310}
    assert "parent" not in por_id["pe1"]["data"]
    assert por_id["pc-a"]["data"]["parent"] == "grp-a-suc"
    assert por_id["ce1"]["data"]["parent"] == "grp-a-suc"
    assert por_id["grp-a-suc"]["data"]["label"].startswith("Empresa A")
    assert "inet" in por_id
    assert USA_POSICION_RELATIVA is False
    assert por_id["pc-a"]["position"] == {"x": 36, "y": 88}
    otra_firma = construir_elementos(inventario, anotaciones)[1]
    assert firma == otra_firma


def test_coordenada_relativa_al_centro_del_grupo():
    caja = cargar_anotaciones(ANOTACIONES).grupos["grp-a-suc"]
    assert coordenada_relativa(36, 88, caja) == (36 - 208, 88 - 124)


def test_la_hoja_no_cambia_la_firma_de_elementos():
    from topology import construir_hoja

    inventario = cargar_inventario(TOPOLOGIA)
    anotaciones = cargar_anotaciones(ANOTACIONES)
    _elementos, firma = construir_elementos(inventario, anotaciones)
    hoja = construir_hoja(inventario, anotaciones, {}, {"pe1": "DOWN"})
    assert any("caído" in str(regla.get("style", {}).get("label", "")) for regla in hoja)
    assert construir_elementos(inventario, anotaciones)[1] == firma

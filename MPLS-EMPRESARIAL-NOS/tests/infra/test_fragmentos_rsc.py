#!/usr/bin/env python3
"""Los .rsc que importa Containerlab contienen el fragmento canónico.

No habla con los routers. Solo compara texto, para que el bloque de
configs/snmp, configs/dhcp y configs/nat no se desvíe del archivo real.
"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROUTERS = ("pe1", "p", "pe2", "p2", "ce1", "ce2", "ce-b1", "ce-b2")
CES = ("ce1", "ce2", "ce-b1", "ce-b2")
SUCURSALES = ("ce1", "ce-b1")

MACS = {
    "ce1": "02:10:10:00:00:0a",
    "ce-b1": "02:10:10:00:00:0b",
    "ce2": "02:20:20:00:00:0a",
    "ce-b2": "02:20:20:00:00:0b",
}


def leer(ruta: Path) -> str:
    return ruta.read_text(encoding="utf-8")


class Fragmentos(unittest.TestCase):
    def test_snmp_en_los_ocho(self) -> None:
        bloque = leer(ROOT / "configs" / "snmp" / "agente.rsc")
        self.assertIn("name=mpls-ro", bloque)
        self.assertIn("addresses=172.20.22.0/24", bloque)
        self.assertIn("write-access=no", bloque)
        self.assertNotIn("write-access=yes", bloque)
        for nombre in ROUTERS:
            texto = leer(ROOT / "configs" / f"{nombre}.rsc")
            self.assertIn(bloque, texto, nombre)

    def test_dhcp_solo_en_su_ce(self) -> None:
        for nombre in CES:
            bloque = leer(ROOT / "configs" / "dhcp" / f"{nombre}.rsc")
            texto = leer(ROOT / "configs" / f"{nombre}.rsc")
            self.assertIn(bloque, texto, nombre)
            self.assertIn("interface=ether3", bloque)
            self.assertIn(MACS[nombre], bloque.lower())
        for nombre in ("pe1", "pe2", "p", "p2"):
            texto = leer(ROOT / "configs" / f"{nombre}.rsc")
            self.assertNotIn("dhcp-server", texto, nombre)

    def test_nat_solo_en_sucursales(self) -> None:
        for nombre in SUCURSALES:
            bloque = leer(ROOT / "configs" / "nat" / f"{nombre}.rsc")
            texto = leer(ROOT / "configs" / f"{nombre}.rsc")
            self.assertIn(bloque, texto, nombre)
            self.assertIn("out-interface=ether4", bloque)
            self.assertIn("src-address=10.10.10.0/24", bloque)
            self.assertNotIn("0.0.0.0/0", bloque)
        for nombre in ("ce2", "ce-b2", "pe1", "pe2", "p", "p2"):
            texto = leer(ROOT / "configs" / f"{nombre}.rsc")
            self.assertNotIn("masquerade", texto, nombre)
            self.assertNotIn("203.0.113", texto, nombre)
            self.assertNotIn("198.51.100", texto, nombre)

    def test_filtros_bgp_siguen_igual(self) -> None:
        ce1 = leer(ROOT / "configs" / "ce1.rsc")
        self.assertIn(
            'chain=hacia-pe rule="if (dst==10.10.10.0/24) {accept} else {reject}"',
            ce1,
        )
        ceb1 = leer(ROOT / "configs" / "ce-b1.rsc")
        self.assertIn(
            'chain=hacia-pe rule="if (dst==10.10.10.0/24) {accept} else {reject}"',
            ceb1,
        )
        for nombre in ROUTERS:
            texto = leer(ROOT / "configs" / f"{nombre}.rsc")
            self.assertNotIn("dst-address=0.0.0.0/0", texto, nombre)

    def test_topologia_local_y_mac(self) -> None:
        topo = leer(ROOT / "mpls-nos.clab.yml")
        self.assertNotIn("../MPLS-EMPRESARIAL/", topo)
        self.assertIn("apps/pedidos:/opt/pedidos:ro", topo)
        self.assertIn("scripts/arranque-cliente.sh:/usr/local/bin/arranque.sh:ro", topo)
        self.assertIn("scripts/arranque-inet.sh:/usr/local/bin/arranque-inet.sh:ro", topo)
        bajo = topo.lower()
        for mac in MACS.values():
            self.assertIn(mac, bajo)
        self.assertIn("203.0.113.10/24", leer(ROOT / "scripts" / "arranque-inet.sh"))
        self.assertIn("ip_forward=0", leer(ROOT / "scripts" / "arranque-inet.sh"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

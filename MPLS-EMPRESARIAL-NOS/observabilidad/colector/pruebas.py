#!/usr/bin/env python3
"""Pruebas de la clasificación, sin tocar el laboratorio."""

from __future__ import annotations

import json
import unittest

from colector import (
    clasificar_bfd,
    clasificar_ruta,
    enlaces_del_camino,
    origen_del_enlace,
    papel_enlace,
    vista_enlace,
    estado_enlace,
    extraer_json,
    filas_ospf,
    interpretar_ruta_vrf,
    interpretar_sonda,
    segundos_texto,
    secciones,
)


class Clasificacion(unittest.TestCase):
    def test_principal_respaldo_y_otro(self) -> None:
        def doc(ip: str, iface: str, metrica: int) -> dict:
            return {
                "10.255.255.3/32": [
                    {
                        "selected": True,
                        "metric": metrica,
                        "nexthops": [{"fib": True, "active": True, "ip": ip, "interfaceName": iface}],
                    }
                ]
            }

        principal = clasificar_ruta(doc("10.0.12.1", "ether3", 31))
        self.assertEqual(principal["clase"], 1)
        self.assertEqual(principal["extremo"], "P1")
        respaldo = clasificar_ruta(doc("10.0.14.1", "ether4", 71))
        self.assertEqual(respaldo["clase"], 2)
        self.assertEqual(respaldo["extremo"], "P2")
        # El respaldo lejano también sale por ether3. No es el camino principal.
        lejos = clasificar_ruta(doc("10.0.12.1", "ether3", 101))
        self.assertEqual(lejos["clase"], 3)
        self.assertEqual(clasificar_ruta({})["clase"], 0)
        self.assertEqual(clasificar_ruta({"10.255.255.3/32": []})["clase"], 0)

    def test_bfd_solo_la_sesion_p1_p2(self) -> None:
        doc = [
            {"peer": "10.0.12.0", "interface": "ether2", "status": "up"},
            {"peer": "10.0.24.1", "interface": "ether4", "status": "up"},
        ]
        self.assertEqual(clasificar_bfd(doc)["estado"], 1)
        doc[1]["status"] = "down"
        self.assertEqual(clasificar_bfd(doc)["estado"], 0)
        self.assertEqual(clasificar_bfd([doc[0]])["estado"], 0)

    def test_sonda(self) -> None:
        ok = "200\n{\"empresa\": \"A\", \"estado\": \"ok\"}\n__ms__12\n__codigo__200\n"
        self.assertEqual(interpretar_sonda(ok, "A"), {"estado": 1, "latencia": 0.012})
        self.assertEqual(interpretar_sonda(ok, "B")["estado"], 2)
        self.assertIsNotNone(interpretar_sonda(ok, "B")["latencia"])
        caída = "sin respuesta: timed out\n__ms__2000\n__codigo__0\n"
        self.assertEqual(interpretar_sonda(caída, "A"), {"estado": 0, "latencia": None})
        self.assertEqual(interpretar_sonda("500\n{}\n__ms__4\n", "A")["estado"], 0)
        rara = "200\n{\"estado\": \"ok\"}\n__ms__4\n"
        self.assertEqual(interpretar_sonda(rara, "A")["estado"], 0)

    def test_aviso_de_vtysh_no_rompe_el_json(self) -> None:
        texto = "\n".join(
            [
                "---RUTA---",
                "% Can't open configuration file /etc/frr/vtysh.conf.",
                json.dumps({"10.255.255.3/32": []}),
                "---OSPF---",
                json.dumps({"neighbors": {}}),
            ]
        )
        partes = secciones(texto)
        self.assertEqual(extraer_json(partes["RUTA"]), {"10.255.255.3/32": []})
        self.assertEqual(extraer_json(partes["OSPF"])["neighbors"], {})


class Inventario(unittest.TestCase):
    def test_ospf_ausente_sigue_en_el_denominador(self) -> None:
        doc = {
            "neighbors": {
                "10.255.255.2": [
                    {"ifaceName": "ether3", "converged": "Full", "state": "Full", "upTimeInMsec": 5000}
                ]
            }
        }
        filas = [fila for fila in filas_ospf("pe1", doc) if fila["inventario"] == "si"]
        self.assertEqual(len(filas), 2)
        por_vecino = {fila["vecino"]: fila for fila in filas}
        self.assertEqual(por_vecino["P1"]["valor"], 1)
        self.assertEqual(por_vecino["P2"]["valor"], 2)
        self.assertEqual(por_vecino["P2"]["estado"], "ausente")
        self.assertEqual(por_vecino["P1"]["segundos"], 5)
        caidas = filas_ospf("pe1", None)
        self.assertTrue(all(fila["valor"] == 3 for fila in caidas))
        self.assertEqual(len(caidas), 2)

    def test_tiempos_y_camino(self) -> None:
        self.assertEqual(segundos_texto("10h56m04s"), 10 * 3600 + 56 * 60 + 4)
        self.assertEqual(segundos_texto("00:17:47"), 17 * 60 + 47)
        self.assertEqual(enlaces_del_camino({"clase": 1}), {"PE1 — P1", "P1 — P2", "P2 — PE2"})
        self.assertEqual(enlaces_del_camino({"clase": 2}), {"PE1 — P2", "P2 — PE2"})
        self.assertEqual(
            enlaces_del_camino({"clase": 3, "metrica": 101, "interfaz": "ether3"}),
            {"PE1 — P1", "P1 — PE2"},
        )
        self.assertEqual(enlaces_del_camino({"clase": 0}), set())
        self.assertEqual(origen_del_enlace({"clase": 1}, "PE1 — P1"), "instalado")
        self.assertEqual(origen_del_enlace({"clase": 1}, "P2 — PE2"), "inferido")
        self.assertEqual(origen_del_enlace({"clase": 1}, "P1 — PE2"), "no")
        self.assertEqual(
            origen_del_enlace({"clase": 3, "metrica": 101, "interfaz": "ether3"}, "P1 — PE2"),
            "inferido",
        )
        self.assertEqual(vista_enlace(3, "no"), 0)
        self.assertEqual(vista_enlace(0, "no"), 1)
        self.assertEqual(vista_enlace(1, "instalado"), 3)
        self.assertEqual(vista_enlace(1, "inferido"), 4)
        principal = {"clase": 1}
        self.assertEqual(papel_enlace(principal, "PE1 — P1"), 3)
        self.assertEqual(papel_enlace(principal, "P2 — PE2"), 6)
        self.assertEqual(papel_enlace(principal, "PE1 — P2"), 2)
        self.assertEqual(papel_enlace({"clase": 2}, "P2 — PE2"), 7)
        self.assertEqual(papel_enlace({"clase": 0}, "PE1 — P1"), 1)
        self.assertEqual(papel_enlace(None, "PE1 — P1"), 0)

    def test_etiquetas_de_la_vrf_salen_del_json(self) -> None:
        doc = {
            "10.20.20.0/24": [
                {
                    "selected": True,
                    "uptime": "00:01:02",
                    "nexthops": [
                        {"recursive": True, "ip": "10.255.255.3", "labels": [80]},
                        {"fib": True, "ip": "10.0.12.1", "interfaceName": "ether3", "labels": [19, 80]},
                    ],
                }
            ]
        }
        ruta = interpretar_ruta_vrf(doc, "CUST")
        self.assertEqual(ruta["valor"], 1)
        self.assertEqual(ruta["siguiente_salto"], "10.0.12.1")
        self.assertEqual(ruta["interfaz"], "ether3")
        self.assertEqual(ruta["etiqueta_transporte"], "19")
        self.assertEqual(ruta["etiqueta_vpn"], "80")
        self.assertEqual(ruta["salto_bgp"], "10.255.255.3")
        self.assertEqual(ruta["segundos"], 62)
        vacia = interpretar_ruta_vrf({}, "CUST")
        self.assertEqual(vacia["valor"], 2)
        self.assertEqual(estado_enlace([], (("PE1", "P1", "eth2"), ("P1", "PE1", "eth1"))), 3)


if __name__ == "__main__":
    unittest.main()

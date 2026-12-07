#!/usr/bin/env python3
"""Corta P1–P2 con pérdida del 100 % y mide el cambio de ruta en PE1.

La interfaz del contenedor sigue arriba. El corte usa netem sobre la veth
de datos: p eth3 (RouterOS ether4) y p2 eth1 (RouterOS ether2). Al salir,
aunque una medición falle, se retira el netem y se vuelve a pedir BFD
en OSPF.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request
import base64
from pathlib import Path

TOPO = Path(__file__).resolve().parents[1] / "mpls-nos.clab.yml"
REPETICIONES = int(sys.argv[1]) if len(sys.argv) > 1 else 3
AUTH = "Basic " + base64.b64encode(b"admin:admin").decode()

# Plantillas OSPF que en el arranque tienen use-bfd. (nodo, interfaz ROS)
BFD_OSPF = (
    ("172.20.22.11", "ether3"),
    ("172.20.22.12", "ether2"),
    ("172.20.22.12", "ether4"),
    ("172.20.22.14", "ether2"),
    ("172.20.22.14", "ether3"),
    ("172.20.22.13", "ether4"),
)


def ros(ip: str, ruta: str, metodo: str = "GET", cuerpo: dict | None = None):
    datos = None if cuerpo is None else json.dumps(cuerpo).encode()
    solicitud = urllib.request.Request(
        f"http://{ip}{ruta}",
        data=datos,
        method=metodo,
        headers={"Authorization": AUTH, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(solicitud, timeout=15) as respuesta:
        bruto = respuesta.read()
        if not bruto:
            return None
        return json.loads(bruto)


def ruta_pe1() -> tuple[str, str]:
    for fila in ros("172.20.22.11", "/rest/routing/route"):
        if (
            fila.get("dst-address") == "10.255.255.3/32"
            and fila.get("routing-table") == "main"
            and fila.get("belongs-to") == "core"
        ):
            puerta = str(fila.get("gateway") or "")
            return puerta.split("%", 1)[0], str(fila.get("ospf.metric") or "")
    return "", ""


def bfd_p1_p2() -> bool:
    for fila in ros("172.20.22.12", "/rest/routing/bfd/session"):
        if str(fila.get("remote-address") or "").startswith("10.0.24.1"):
            return str(fila.get("state")) == "up"
    return False


def plantillas() -> list[tuple[str, str, str]]:
    encontradas = []
    for ip, interfaz in BFD_OSPF:
        for fila in ros(ip, "/rest/routing/ospf/interface-template"):
            if str(fila.get("interfaces")) == interfaz:
                encontradas.append((ip, str(fila[".id"]), interfaz))
    return encontradas


def uso_bfd(activo: bool) -> None:
    valor = "yes" if activo else "no"
    for ip, ident, _ in plantillas():
        ros(ip, f"/rest/routing/ospf/interface-template/{ident}", "PATCH", {"use-bfd": valor})


def netem(accion: str) -> None:
    base = ["containerlab", "tools", "netem", accion, "-t", str(TOPO)]
    extremos = (("-n", "p", "-i", "eth3"), ("-n", "p2", "-i", "eth1"))
    for extra in extremos:
        orden = base + list(extra)
        if accion == "set":
            orden += ["--loss", "100"]
        subprocess.run(orden, check=False, capture_output=True, text=True)


def esperar(predicado, limite: float) -> bool:
    inicio = time.monotonic()
    while time.monotonic() - inicio < limite:
        if predicado():
            return True
        time.sleep(0.2)
    return False


def salud(nodo: str) -> str:
    orden = [
        "docker",
        "exec",
        "-e",
        "TIMEOUT=2",
        f"clab-mpls-nos-{nodo}",
        "python3",
        "/opt/pedidos/cliente.py",
        "salud",
    ]
    hecho = subprocess.run(orden, capture_output=True, text=True)
    return (hecho.stdout or hecho.stderr).strip().splitlines()[0] if (hecho.stdout or hecho.stderr) else "sin salida"


def adyacencia_p1_p2() -> bool:
    salto, metrica = ruta_pe1()
    if (salto, metrica) != ("10.0.12.1", "31"):
        return False
    for fila in ros("172.20.22.12", "/rest/routing/ospf/neighbor"):
        if (
            fila.get("router-id") == "10.255.255.4"
            and fila.get("interface") == "ether4"
            and fila.get("state") == "Full"
        ):
            return True
    return False


def medir(nombre: str, ping_cuenta: int, ping_intervalo: str, exigir_adyacencia: bool = False) -> None:
    predicado = adyacencia_p1_p2 if exigir_adyacencia else (lambda: ruta_pe1() == ("10.0.12.1", "31"))
    if not esperar(predicado, 90):
        raise SystemExit(f"{nombre}: el principal 31 no estaba instalado")
    if exigir_adyacencia:
        time.sleep(5)
    ping = subprocess.Popen(
        [
            "docker", "exec", "clab-mpls-nos-pc-a",
            "ping", "-c", str(ping_cuenta), "-i", ping_intervalo, "-W", "1", "10.20.20.10",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    time.sleep(0.4)
    inicio = time.perf_counter()
    netem("set")
    cambio = None
    while time.perf_counter() - inicio < 90:
        salto, metrica = ruta_pe1()
        if salto == "10.0.14.1" and metrica == "71":
            cambio = time.perf_counter() - inicio
            break
        time.sleep(0.05)
    pedido = salud("pc-a")
    salida, _ = ping.communicate(timeout=120)
    perdidos = "desconocido"
    for linea in salida.splitlines():
        if "packet loss" in linea or "packets received" in linea:
            perdidos = linea.strip()
    print(
        f"{nombre} cambio_ms={None if cambio is None else round(cambio * 1000)} "
        f"ruta={ruta_pe1()} salud_A={pedido} ping={perdidos}",
        flush=True,
    )
    netem("reset")
    if not esperar(lambda: ruta_pe1() == ("10.0.12.1", "31"), 90):
        raise SystemExit(f"{nombre}: el principal no volvió")


def main() -> None:
    print("antes", ruta_pe1(), "bfd", bfd_p1_p2(), flush=True)
    try:
        for numero in range(1, REPETICIONES + 1):
            medir(f"bfd-{numero}", 25, "0.2")
        uso_bfd(False)
        time.sleep(1)
        medir("sin-bfd-1", 80, "0.5", exigir_adyacencia=True)
    finally:
        netem("reset")
        try:
            uso_bfd(True)
        except Exception as exc:
            print(f"no pude reponer use-bfd: {exc}", file=sys.stderr)
        if not esperar(lambda: ruta_pe1() == ("10.0.12.1", "31") and bfd_p1_p2(), 90):
            print("el principal o BFD no volvieron", ruta_pe1(), bfd_p1_p2(), file=sys.stderr)
        print("despues", ruta_pe1(), "bfd", bfd_p1_p2(), flush=True)


if __name__ == "__main__":
    main()
